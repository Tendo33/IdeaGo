"""Analyze endpoint — starts pipeline and streams progress via SSE.

分析端点：启动管道并通过 SSE 实时推送进度。
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sse_starlette.sse import EventSourceResponse

from ideago.api.dependencies import (
    active_analysis_count,
    active_analysis_count_for_user,
    cleanup_report_runs,
    get_cache,
    get_or_create_report_run,
    get_orchestrator,
    get_pipeline_task_for_report,
    get_report_run,
    is_processing_report,
    register_pipeline_task,
    release_processing_report,
    remove_pipeline_task,
    reserve_processing_report,
)
from ideago.api.errors import AppError, ErrorCode
from ideago.api.report_access import assert_report_owner
from ideago.api.runtime_state import ReportRunState
from ideago.api.schemas import AnalyzeRequest, AnalyzeResponse
from ideago.auth.dependencies import get_current_user
from ideago.auth.models import AuthUser
from ideago.auth.supabase_admin import (
    check_and_increment_quota,
    refund_quota_charge,
)
from ideago.config.settings import get_settings
from ideago.http import supabase
from ideago.http.errors import DependencyUnavailableError
from ideago.models.research import ResearchReport
from ideago.notifications.service import notify_quota_warning, notify_report_ready
from ideago.observability.error_catalog import log_error_event
from ideago.observability.log_config import get_logger
from ideago.observability.metrics import metrics as app_metrics
from ideago.pipeline.events import EventType, PipelineEvent

logger = get_logger(__name__)

router = APIRouter(tags=["analyze"])
_TERMINAL_EVENTS = {EventType.REPORT_READY, EventType.ERROR, EventType.CANCELLED}
_STATUS_ONLY_INITIAL_DELAY_SECONDS = 2.0
_STATUS_ONLY_MAX_DELAY_SECONDS = 15.0
_STATUS_ONLY_MAX_WAIT_SECONDS = 180
_ACTIVE_STREAM_PING_INTERVAL_SECONDS = 15
_EXISTING_SLOT_CONFIRM_TIMEOUT_SECONDS = 10.5
_EXISTING_SLOT_CONFIRM_INITIAL_DELAY_SECONDS = 0.1
_EXISTING_SLOT_CONFIRM_MAX_DELAY_SECONDS = 1.5
_RESERVE_RETRY_MAX = 3
_CANCEL_WATCH_INTERVAL_SECONDS = 3.0


def _assert_capacity_available(user_id: str) -> None:
    """Reject new analyses when too much work is already in flight.

    Rate limiting bounds how fast requests arrive; it says nothing about how
    much work is already running. An analysis takes minutes and fans out to
    several concurrent source fetches and LLM calls, so at 10 requests/minute a
    single user could hold ten of them at once on a single-process server.
    Admission control is what actually bounds the load.
    """
    settings = get_settings()

    per_user = active_analysis_count_for_user(user_id)
    if per_user >= settings.max_concurrent_analyses_per_user:
        app_metrics.increment_event("analysis_start_failed", reason="user_at_capacity")
        raise AppError(
            429,
            ErrorCode.ANALYSIS_CAPACITY_EXCEEDED,
            f"You already have {per_user} analyses running. "
            "Wait for one to finish before starting another.",
        )

    total = active_analysis_count()
    if total >= settings.max_concurrent_analyses:
        app_metrics.increment_event(
            "analysis_start_failed", reason="server_at_capacity"
        )
        raise AppError(
            503,
            ErrorCode.ANALYSIS_CAPACITY_EXCEEDED,
            "The server is at analysis capacity. Please retry shortly.",
        )


async def _refund_quota_charge_for_report(report_id: str, user_id: str) -> None:
    refunded = await refund_quota_charge(user_id)
    if not refunded:
        logger.warning("Failed to refund quota charge for report {}", report_id)


async def _persist_terminal_status(
    report_id: str,
    status: str,
    query: str = "",
    *,
    error_code: str | None = None,
    message: str | None = None,
    user_id: str = "",
) -> None:
    try:
        await get_cache().put_status(
            report_id,
            status,
            query,
            error_code=error_code,
            message=message,
            user_id=user_id,
        )
    except DependencyUnavailableError as exc:
        app_metrics.increment_event(
            "analysis_status_persist_failed", reason=f"terminal_{status}"
        )
        log_error_event(
            logger,
            error_code="ANALYSIS_TERMINAL_STATUS_PERSIST_FAILED",
            subsystem="analysis",
            message=f"Failed to persist terminal status '{status}'",
            details={
                "report_id": report_id,
                "status": status,
                "dependency": exc.dependency or "supabase_report_status",
            },
        )


async def _mark_cancelled(
    report_id: str,
    *,
    fallback_query: str = "",
    fallback_user_id: str = "",
) -> None:
    """Persist cancelled state and broadcast terminal cancellation event."""
    run_state = get_or_create_report_run(report_id)
    if not run_state.is_terminal:
        await run_state.publish(
            PipelineEvent(
                type=EventType.CANCELLED,
                stage="pipeline",
                message="Analysis cancelled by user",
                data={"report_id": report_id},
            )
        )
    cache = get_cache()
    existing_user_id = fallback_user_id
    existing_query = fallback_query
    existing_status = await cache.get_status(report_id)
    if existing_status:
        existing_user_id = existing_status.get("user_id", "") or existing_user_id
        existing_query = existing_status.get("query", "") or existing_query
    await _persist_terminal_status(
        report_id,
        "cancelled",
        existing_query,
        error_code="PIPELINE_CANCELLED",
        message="Analysis cancelled by user",
        user_id=existing_user_id,
    )


class _RunStateCallback:
    """Push pipeline events into report runtime state for SSE consumption."""

    def __init__(self, report_id: str) -> None:
        self._report_id = report_id

    async def on_event(self, event: PipelineEvent) -> None:
        run_state = get_or_create_report_run(self._report_id)
        await run_state.publish(event)


def _was_served_from_cache(run_state: ReportRunState) -> bool:
    """True when the report came straight from cache, doing no LLM work."""
    return any(
        event.type == EventType.REPORT_READY and bool(event.data.get("cache_hit"))
        for event in run_state.history_snapshot()
    )


def _was_persisted_by_pipeline(run_state: ReportRunState) -> bool:
    """True when persist_report_node already wrote complete status & report."""
    return any(
        event.type == EventType.REPORT_READY and not bool(event.data.get("cache_hit"))
        for event in run_state.history_snapshot()
    )


# Quota warnings fired on every request once usage crossed the threshold, so a
# user near their limit received one email per analysis. One per user per UTC
# day is the intent. Kept in-process: the quota itself resets daily, the cost of
# a missed warning is low, and a dedicated table would be disproportionate.
_quota_warning_sent: dict[str, str] = {}
_QUOTA_WARNING_MAX_ENTRIES = 5000


def _claim_quota_warning(user_id: str, *, today: str | None = None) -> bool:
    """Return True at most once per user per day."""
    if not user_id:
        return False
    day = today or datetime.now(UTC).strftime("%Y-%m-%d")
    if _quota_warning_sent.get(user_id) == day:
        return False
    if len(_quota_warning_sent) >= _QUOTA_WARNING_MAX_ENTRIES:
        # Yesterday's entries can never match again; drop them.
        for key, value in list(_quota_warning_sent.items()):
            if value != day:
                _quota_warning_sent.pop(key, None)
        if len(_quota_warning_sent) >= _QUOTA_WARNING_MAX_ENTRIES:
            _quota_warning_sent.clear()
    _quota_warning_sent[user_id] = day
    return True


async def _status_is_cancelled(report_id: str) -> bool:
    """True when shared report status already records a user cancellation."""
    status = await get_cache().get_status(report_id)
    if not status:
        return False
    return str(status.get("status", "")).strip().lower() == "cancelled"


async def _watch_shared_cancellation(
    report_id: str, run_task: asyncio.Task[object]
) -> None:
    """Cancel the local orchestrator task when another worker persisted cancel."""
    while not run_task.done():
        await asyncio.sleep(_CANCEL_WATCH_INTERVAL_SECONDS)
        if run_task.done():
            return
        if await _status_is_cancelled(report_id):
            run_task.cancel()
            return


async def _run_pipeline(
    query: str,
    report_id: str,
    user_id: str = "",
    user_email: str = "",
    force_refresh: bool = False,
) -> None:
    """Background task: run the pipeline and push events to the queue."""
    run_state = get_or_create_report_run(report_id)
    callback = _RunStateCallback(report_id)
    run_task: asyncio.Task[object] | None = None
    watch_task: asyncio.Task[None] | None = None
    try:
        orchestrator = get_orchestrator()
        # Per-stage timeouts do not bound the total. Each LLM call retries up to
        # three times per endpoint and every configured fallback endpoint
        # multiplies that again, so the arithmetic worst case runs to ~10
        # minutes with no fallbacks and beyond 20 with two. A run that long
        # holds an admission slot the whole time, which would turn the capacity
        # cap into a slow deadlock. This is the outer bound.
        run_task = asyncio.create_task(
            orchestrator.run(
                query,
                callback=callback,
                report_id=report_id,
                user_id=user_id,
                force_refresh=force_refresh,
            )
        )
        if supabase.is_configured():
            watch_task = asyncio.create_task(
                _watch_shared_cancellation(report_id, run_task)
            )
        report = await asyncio.wait_for(
            run_task,
            timeout=get_settings().analysis_total_timeout_seconds,
        )
        if (
            run_state.history and run_state.history[-1].type == EventType.CANCELLED
        ) or await _status_is_cancelled(report_id):
            logger.info("Skipping completion for cancelled report {}", report_id)
            return
        already_persisted = _was_persisted_by_pipeline(run_state)
        if not already_persisted:
            await _persist_terminal_status(
                report_id,
                "complete",
                query,
                message="Report ready",
                user_id=user_id,
            )
        logger.info("Pipeline completed for report {}", report.id)
        if _was_served_from_cache(run_state):
            # Nothing was spent producing this, so nothing should be charged.
            app_metrics.increment_event("quota_refunded", reason="cache_hit")
            await _refund_quota_charge_for_report(report_id, user_id)
        if user_email:
            try:
                await notify_report_ready(user_email, report_id, query)
            except Exception:
                logger.debug("Failed to send report-ready notification")
    except asyncio.CancelledError:
        logger.info("Pipeline cancelled for report {}", report_id)
        if run_task is not None and not run_task.done():
            run_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await run_task
        if not await _status_is_cancelled(report_id):
            await _refund_quota_charge_for_report(report_id, user_id)
            await _mark_cancelled(
                report_id,
                fallback_query=query,
                fallback_user_id=user_id,
            )
    except TimeoutError:
        # wait_for already cancelled the pipeline; only the caller sees a
        # timeout. A user-initiated cancel still arrives as CancelledError
        # through wait_for, so the two stay distinguishable.
        budget = get_settings().analysis_total_timeout_seconds
        logger.warning(
            "Pipeline exceeded its {}s budget for report {}", budget, report_id
        )
        app_metrics.increment_event("analysis_timed_out", reason="total_budget")
        await _refund_quota_charge_for_report(report_id, user_id)
        message = f"Analysis exceeded its {budget}s time budget. Please retry."
        await _persist_terminal_status(
            report_id,
            "failed",
            query,
            error_code=ErrorCode.PIPELINE_TIMEOUT.value,
            message=message,
            user_id=user_id,
        )
        await run_state.publish(
            PipelineEvent(
                type=EventType.ERROR,
                stage="pipeline",
                message=message,
                data={
                    "report_id": report_id,
                    "error_code": ErrorCode.PIPELINE_TIMEOUT.value,
                },
            )
        )
    except Exception:
        logger.exception("Pipeline failed for report {}", report_id)
        await _refund_quota_charge_for_report(report_id, user_id)
        await _persist_terminal_status(
            report_id,
            "failed",
            query,
            error_code="PIPELINE_FAILURE",
            message="Pipeline failed. Please retry.",
            user_id=user_id,
        )
        await run_state.publish(
            PipelineEvent(
                type=EventType.ERROR,
                stage="pipeline",
                message="Pipeline failed. Please retry.",
                data={
                    "report_id": report_id,
                    "error_code": "PIPELINE_FAILURE",
                },
            )
        )
    finally:
        if watch_task is not None:
            watch_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await watch_task
        await release_processing_report(report_id)
        await remove_pipeline_task(report_id)
        cleanup_report_runs()


@router.post("/analyze", response_model=AnalyzeResponse)
async def start_analysis(
    request: AnalyzeRequest,
    user: AuthUser = Depends(get_current_user),
) -> AnalyzeResponse:
    """Start a competitor research pipeline for the given idea."""
    query = request.query.strip()
    _assert_capacity_available(user.id)

    if not request.force_refresh and user.id:
        lookup_fn = getattr(get_cache(), "get_by_query", None)
        if callable(lookup_fn):
            existing_cached = await lookup_fn(query, user_id=user.id)
            if isinstance(existing_cached, ResearchReport):
                logger.info(
                    "Fast-returning existing cached report {} for repeat query",
                    existing_cached.id,
                )
                return AnalyzeResponse(report_id=existing_cached.id)

    query_hash = hashlib.sha256(query.encode()).hexdigest()[:16]
    report_id = ""
    for _ in range(_RESERVE_RETRY_MAX):
        candidate_report_id = str(uuid.uuid4())
        try:
            existing_report_id = await reserve_processing_report(
                query_hash, candidate_report_id, user_id=user.id
            )
        except DependencyUnavailableError:
            app_metrics.increment_event(
                "analysis_start_failed", reason="reservation_unavailable"
            )
            raise
        if existing_report_id is None:
            report_id = candidate_report_id
            break
        if await _confirm_existing_report_is_active(existing_report_id):
            return AnalyzeResponse(report_id=existing_report_id)
        logger.info(
            "Detected stale dedup reservation for report {}. Retrying reserve.",
            existing_report_id,
        )

    if not report_id:
        app_metrics.increment_event(
            "analysis_start_failed", reason="reservation_failed"
        )
        raise AppError(
            503,
            ErrorCode.INTERNAL_ERROR,
            "Unable to reserve analysis slot. Please retry.",
        )

    # One atomic check-and-increment. A separate read beforehand cost an extra
    # round trip and opened a race window: the read could pass, concurrent
    # requests could exhaust the quota, and this request would still charge.
    try:
        charged_quota = await check_and_increment_quota(user.id)
    except DependencyUnavailableError:
        app_metrics.increment_event("analysis_start_failed", reason="quota_unavailable")
        await release_processing_report(report_id)
        raise
    if not charged_quota.allowed:
        app_metrics.increment_event(
            "analysis_start_failed",
            reason=getattr(charged_quota, "error", "") or "quota_exceeded",
        )
        await release_processing_report(report_id)
        raise AppError(
            429,
            ErrorCode.QUOTA_EXCEEDED,
            f"Daily limit reached ({charged_quota.plan_limit} analyses per day)",
        )

    try:
        cache = get_cache()
        await cache.put_status(
            report_id,
            "processing",
            query,
            message="Analysis is in progress",
            user_id=user.id,
        )

        get_or_create_report_run(report_id)

        warning_threshold = get_settings().quota_warning_threshold
        if (
            charged_quota.usage_count
            >= int(charged_quota.plan_limit * warning_threshold)
            and user.email
            and _claim_quota_warning(user.id)
        ):
            try:
                await notify_quota_warning(
                    user.email, charged_quota.usage_count, charged_quota.plan_limit
                )
            except Exception:
                logger.debug("Failed to send quota warning notification")

        task = asyncio.create_task(
            _run_pipeline(
                query,
                report_id,
                user.id,
                user_email=user.email,
                force_refresh=request.force_refresh,
            )
        )
        await register_pipeline_task(report_id, task, user_id=user.id)
    except DependencyUnavailableError as exc:
        app_metrics.increment_event(
            "analysis_status_persist_failed",
            reason=exc.dependency or "supabase_report_status",
        )
        log_error_event(
            logger,
            error_code="ANALYSIS_STATUS_PERSIST_FAILED",
            subsystem="analysis",
            message="Failed to persist initial processing status",
            details={
                "report_id": report_id,
                "dependency": exc.dependency or "supabase_report_status",
            },
        )
        await _refund_quota_charge_for_report(report_id, user.id)
        await release_processing_report(report_id)
        raise
    except Exception:
        await _refund_quota_charge_for_report(report_id, user.id)
        await release_processing_report(report_id)
        raise
    return AnalyzeResponse(report_id=report_id)


async def _status_terminal_event(
    report_id: str, *, user_id: str = ""
) -> PipelineEvent | None:
    """Resolve status-file (or persisted report) state into a terminal SSE event."""
    cache = get_cache()
    status = await cache.get_status(report_id)
    if not status:
        existing_report = await cache.get_by_id(report_id, user_id=user_id)
        if isinstance(existing_report, ResearchReport):
            return PipelineEvent(
                type=EventType.REPORT_READY,
                stage="complete",
                message="Report ready",
                data={"report_id": report_id, "cache_hit": True},
            )
        return None
    state = status.get("status")
    if state == "complete":
        return PipelineEvent(
            type=EventType.REPORT_READY,
            stage="complete",
            message="Report ready",
            data={"report_id": report_id},
        )
    if state == "cancelled":
        return PipelineEvent(
            type=EventType.CANCELLED,
            stage="pipeline",
            message=status.get("message", "Analysis cancelled by user"),
            data={"report_id": report_id},
        )
    if state == "failed":
        return PipelineEvent(
            type=EventType.ERROR,
            stage="pipeline",
            message=status.get("message", "Pipeline failed"),
            data={
                "report_id": report_id,
                "error_code": status.get("error_code", "PIPELINE_FAILURE"),
            },
        )
    return None


async def _confirm_existing_report_is_active(report_id: str) -> bool:
    """Confirm dedup hit points to a still-active report.

    When the original request fails quota, it releases the processing slot
    before writing processing status. This probe waits until the slot is either
    confirmed active (status written) or released (stale dedup hit).

    Backs off exponentially: a fixed 0.1s poll over a 10.5s window meant up to
    ~105 PostgREST reads per attempt, and with retries a caller could sit here
    for ~31s — past the client's own 30s timeout — while generating hundreds of
    requests. Backoff keeps the same worst-case latency at a fraction of the
    request volume.
    """
    cache = get_cache()
    deadline = time.monotonic() + _EXISTING_SLOT_CONFIRM_TIMEOUT_SECONDS
    delay = _EXISTING_SLOT_CONFIRM_INITIAL_DELAY_SECONDS
    while True:
        status = await cache.get_status(report_id)
        if status:
            status_value = str(status.get("status", "")).strip().lower()
            if status_value == "processing":
                return True
            if status_value in {"complete", "failed", "cancelled"}:
                return False
        if not await is_processing_report(report_id):
            return False
        if time.monotonic() >= deadline:
            # Slot still held after the quota-timeout window; treat as active to
            # avoid duplicate task creation under transient visibility delay.
            return True
        await asyncio.sleep(delay)
        delay = min(delay * 2, _EXISTING_SLOT_CONFIRM_MAX_DELAY_SECONDS)


async def _heal_orphaned_processing_status(
    report_id: str,
    status: dict | None,
) -> PipelineEvent:
    """Persist failed stale status immediately when no active slot/runtime exists."""
    query = str(status.get("query", "") or "") if isinstance(status, dict) else ""
    user_id = str(status.get("user_id", "") or "") if isinstance(status, dict) else ""
    message = (
        "Analysis is still marked processing but no active "
        "runtime was found. Please retry."
    )
    await _persist_terminal_status(
        report_id,
        "failed",
        query,
        error_code="PIPELINE_PROCESSING_STALE",
        message=message,
        user_id=user_id,
    )
    return PipelineEvent(
        type=EventType.ERROR,
        stage="pipeline",
        message=message,
        data={
            "report_id": report_id,
            "error_code": "PIPELINE_PROCESSING_STALE",
        },
    )


async def _stream_events(report_id: str, *, user_id: str = "") -> AsyncGenerator[dict]:
    """Yield replay + live SSE events for a report run."""
    run_state = get_report_run(report_id)
    if run_state is None:
        # No in-process runtime for this report (another worker, or a restart).
        # If neither this process nor the shared processing slot registry holds
        # the report, it is an orphaned status left behind by a restart — heal
        # immediately instead of stalling the browser for 180 seconds.
        waited = 0.0
        delay = _STATUS_ONLY_INITIAL_DELAY_SECONDS
        while True:
            status = await get_cache().get_status(report_id)
            if status and status.get("status") == "processing":
                if not await is_processing_report(report_id):
                    healed = await _heal_orphaned_processing_status(report_id, status)
                    yield {
                        "event": healed.type.value,
                        "data": healed.to_sse(),
                    }
                    return
                if waited >= _STATUS_ONLY_MAX_WAIT_SECONDS:
                    stale_terminal = await _heal_orphaned_processing_status(
                        report_id, status
                    )
                    yield {
                        "event": stale_terminal.type.value,
                        "data": stale_terminal.to_sse(),
                    }
                    return
                yield {"event": "ping", "data": "{}"}
                await asyncio.sleep(delay)
                waited += delay
                delay = min(delay * 2, _STATUS_ONLY_MAX_DELAY_SECONDS)
                continue

            terminal = await _status_terminal_event(report_id, user_id=user_id)
            if terminal is None:
                terminal = PipelineEvent(
                    type=EventType.ERROR,
                    stage="pipeline",
                    message="No active analysis found for this report",
                    data={"report_id": report_id},
                )
            yield {"event": terminal.type.value, "data": terminal.to_sse()}
            return

    queue = run_state.subscribe()
    try:
        snapshot = run_state.history_snapshot()
        seen_ids = {id(event) for event in snapshot}
        saw_terminal = False
        for event in snapshot:
            yield {"event": event.type.value, "data": event.to_sse()}
            if event.type in _TERMINAL_EVENTS:
                saw_terminal = True
        if saw_terminal:
            return

        while True:
            try:
                queued_event: PipelineEvent = await asyncio.wait_for(
                    queue.get(), timeout=_ACTIVE_STREAM_PING_INTERVAL_SECONDS
                )
                if id(queued_event) in seen_ids:
                    continue
                yield {"event": queued_event.type.value, "data": queued_event.to_sse()}
                if queued_event.type in _TERMINAL_EVENTS:
                    break
            except TimeoutError:
                if run_state.is_terminal and queue.empty():
                    terminal = await _status_terminal_event(report_id, user_id=user_id)
                    if terminal is not None:
                        yield {"event": terminal.type.value, "data": terminal.to_sse()}
                    break
                yield {"event": "ping", "data": "{}"}
    finally:
        run_state.unsubscribe(queue)
        cleanup_report_runs()


@router.get("/reports/{report_id}/stream")
async def stream_progress(
    report_id: str,
    user: AuthUser = Depends(get_current_user),
) -> EventSourceResponse:
    """SSE endpoint — stream pipeline progress events for a report."""
    await assert_report_owner(get_cache(), report_id, user.id)
    return EventSourceResponse(_stream_events(report_id, user_id=user.id))


@router.delete("/reports/{report_id}/cancel")
async def cancel_analysis(
    report_id: str,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Cancel an in-progress analysis task."""
    await assert_report_owner(get_cache(), report_id, user.id)
    task = await get_pipeline_task_for_report(report_id)
    report_is_processing = await is_processing_report(report_id)
    if (task is None or task.done()) and not report_is_processing:
        raise AppError(
            404,
            ErrorCode.ANALYSIS_NOT_FOUND,
            "No active analysis found for this report",
        )

    existing_status = await get_cache().get_status(report_id)
    existing_query = existing_status.get("query", "") if existing_status else ""
    # Persist cancellation first so a worker that does not own the asyncio
    # task can see it through shared status and stop before writing complete.
    await _mark_cancelled(
        report_id,
        fallback_query=existing_query,
        fallback_user_id=user.id,
    )
    await _refund_quota_charge_for_report(report_id, user.id)
    if task is not None and not task.done():
        task.cancel()
    else:
        await release_processing_report(report_id)

    logger.info("Analysis cancelled for report {}", report_id)
    return {"status": "cancelled"}
