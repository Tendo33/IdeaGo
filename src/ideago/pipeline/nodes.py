"""LangGraph node implementations for the research pipeline."""

from __future__ import annotations

import asyncio
import time
from collections import Counter, deque
from datetime import UTC, datetime
from math import ceil
from typing import Any, cast

from ideago.cache.base import ReportRepository
from ideago.config.settings import get_settings
from ideago.models.research import (
    CommercialSignal,
    Competitor,
    EvidenceItem,
    PainSignal,
    Platform,
    QueryPlan,
    RawResult,
    ResearchReport,
    SourceResult,
    SourceStatus,
)
from ideago.observability.log_config import emit_observability_event, get_logger
from ideago.pipeline.aggregator import (
    Aggregator,
    build_failed_aggregation_result,
)
from ideago.pipeline.events import EventType, PipelineEvent, ProgressCallback
from ideago.pipeline.exceptions import (
    AggregationError,
    ExtractionError,
    IntentParsingError,
)
from ideago.pipeline.extractor import Extractor
from ideago.pipeline.graph_state import GraphState
from ideago.pipeline.intent_parser import IntentParser
from ideago.pipeline.merger import merge_competitors
from ideago.pipeline.nodes_confidence import (
    build_confidence_metrics,
    build_confidence_penalty_reasons,
    build_relative_freshness_hint,
)
from ideago.pipeline.nodes_extraction import (
    degrade_raw_to_competitors,
    extraction_degraded_message,
)
from ideago.pipeline.nodes_orchestration import (
    build_orchestrated_queries,
    build_query_family_coverage,
)
from ideago.pipeline.nodes_report_assembly import (
    apply_recommendation_quality_guard,
    build_cost_breakdown,
    build_evidence_summary,
    build_report_meta,
)
from ideago.pipeline.pre_filter import filter_raw_results
from ideago.pipeline.query_planning import (
    QueryPlanner,
    build_plan_anchor_coverage,
    build_plan_family_coverage,
)
from ideago.sources.base import DataSource
from ideago.sources.registry import SourceRegistry

logger = get_logger(__name__)
_DEFAULT_ADAPTIVE_WINDOW_SIZE = 6
_DEGRADE_CONSECUTIVE_FAILURES = 2
_RECOVERY_SUCCESS_STREAK = 3


async def _emit(
    callback: ProgressCallback | None,
    event_type: EventType,
    stage: str,
    message: str,
    data: dict[str, Any] | None = None,
) -> None:
    if callback:
        await callback.on_event(
            PipelineEvent(
                type=event_type,
                stage=stage,
                message=message,
                data=data or {},
            )
        )


class _SourceAdaptiveController:
    """In-memory adaptive budget controller for source querying."""

    def __init__(
        self,
        *,
        runtime_metrics: dict[str, dict[str, Any]],
        source_timeout: int,
        window_size: int = _DEFAULT_ADAPTIVE_WINDOW_SIZE,
    ) -> None:
        self._runtime_metrics = runtime_metrics
        self._source_timeout = source_timeout
        self._window_size = max(4, window_size)

    def get_budget(
        self,
        *,
        platform_name: str,
        queries: list[str],
        default_source_query_concurrency: int,
    ) -> tuple[list[str], int]:
        if not queries:
            return [], max(1, default_source_query_concurrency)
        state = self._ensure_state(platform_name)
        level = int(state.get("degrade_level", 0))
        if level <= 0:
            return queries, max(1, default_source_query_concurrency)

        reduced_query_count = max(1, ceil(len(queries) / 2))
        reduced_concurrency = max(1, default_source_query_concurrency // 2)
        return queries[:reduced_query_count], reduced_concurrency

    def record(
        self,
        *,
        platform_name: str,
        status: SourceStatus,
        duration_ms: int,
    ) -> None:
        state = self._ensure_state(platform_name)
        history: deque[dict[str, Any]] = state["history"]
        history.append({"status": status.value, "duration_ms": max(0, duration_ms)})
        if len(history) > self._window_size:
            history.popleft()
        self._recompute_state(platform_name, state)

    def _ensure_state(self, platform_name: str) -> dict[str, Any]:
        existing = self._runtime_metrics.get(platform_name)
        if existing is None:
            existing = {
                "history": deque(),
                "degrade_level": 0,
                "failure_streak": 0,
                "success_streak": 0,
            }
            self._runtime_metrics[platform_name] = existing
        return existing

    def _recompute_state(self, platform_name: str, state: dict[str, Any]) -> None:
        history: deque[dict[str, Any]] = state["history"]
        if not history:
            return
        latest_status = SourceStatus(history[-1]["status"])
        is_failure = latest_status in {SourceStatus.FAILED, SourceStatus.TIMEOUT}
        is_success = latest_status == SourceStatus.OK

        state["failure_streak"] = (
            int(state.get("failure_streak", 0)) + 1 if is_failure else 0
        )
        state["success_streak"] = (
            int(state.get("success_streak", 0)) + 1 if is_success else 0
        )

        timeout_count = sum(
            1 for item in history if item["status"] == SourceStatus.TIMEOUT.value
        )
        fail_count = sum(
            1
            for item in history
            if item["status"] in {SourceStatus.TIMEOUT.value, SourceStatus.FAILED.value}
        )
        duration_values = sorted(int(item["duration_ms"]) for item in history)
        p95_index = max(0, ceil(0.95 * len(duration_values)) - 1)
        p95_duration_ms = duration_values[p95_index] if duration_values else 0
        timeout_like = self._source_timeout * 1000

        should_degrade = (
            int(state.get("failure_streak", 0)) >= _DEGRADE_CONSECUTIVE_FAILURES
            or (len(history) >= 3 and (timeout_count / len(history)) >= 0.5)
            or (len(history) >= 4 and p95_duration_ms >= int(timeout_like * 0.9))
        )
        should_recover = (
            int(state.get("success_streak", 0)) >= _RECOVERY_SUCCESS_STREAK
            and (fail_count / len(history)) <= 0.34
            and p95_duration_ms <= int(timeout_like * 0.7)
        )

        level_before = int(state.get("degrade_level", 0))
        if should_degrade:
            state["degrade_level"] = 1
        elif level_before > 0 and should_recover:
            state["degrade_level"] = 0

        level_after = int(state.get("degrade_level", 0))
        if level_after != level_before:
            action = "enabled" if level_after > level_before else "disabled"
            logger.info(
                "Adaptive degradation {} for {}: failure_streak={}, timeout_ratio={}, p95_ms={}",
                action,
                platform_name,
                int(state.get("failure_streak", 0)),
                round(timeout_count / len(history), 3),
                p95_duration_ms,
            )


class PipelineNodes:
    """Node implementation bundle bound to runtime dependencies."""

    def __init__(
        self,
        *,
        intent_parser: IntentParser,
        query_planner: QueryPlanner,
        extractor: Extractor,
        aggregator: Aggregator,
        registry: SourceRegistry,
        cache: ReportRepository,
        callback: ProgressCallback | None,
        source_timeout: int,
        extraction_timeout: int,
        aggregation_timeout: int,
        max_results_per_source: int,
        extractor_max_results_per_source: int,
        max_concurrent_llm: int,
        source_global_concurrency: int,
        source_runtime_metrics: dict[str, dict[str, Any]],
    ) -> None:
        self._intent_parser = intent_parser
        self._query_planner = query_planner
        self._extractor = extractor
        self._aggregator = aggregator
        self._registry = registry
        self._cache = cache
        self._callback = callback
        self._source_timeout = source_timeout
        self._extraction_timeout = extraction_timeout
        self._aggregation_timeout = aggregation_timeout
        self._fetch_max_results = max_results_per_source
        self._extractor_max_results = extractor_max_results_per_source
        self._llm_semaphore = asyncio.Semaphore(max_concurrent_llm)
        self._source_semaphore = asyncio.Semaphore(max(1, source_global_concurrency))
        self._adaptive = _SourceAdaptiveController(
            runtime_metrics=source_runtime_metrics,
            source_timeout=source_timeout,
        )
        settings = get_settings()
        self._source_query_caps = settings.get_source_query_caps()
        self._family_default_weights = settings.get_query_family_default_weights()
        self._orchestration_profiles = settings.get_orchestration_profiles()
        self._source_max_age_days = settings.source_max_age_days

    async def raw_cache_lookup_node(self, state: GraphState) -> GraphState:
        """L1 fast-cache lookup by normalized raw query before invoking Intent LLM."""
        started_at_ms = int(
            state.get("pipeline_started_at_ms", int(time.monotonic() * 1000))
        )
        if state.get("force_refresh"):
            return {
                "is_cache_hit": False,
                "pipeline_started_at_ms": started_at_ms,
            }

        lookup_fn = getattr(self._cache, "get_by_query", None)
        if not callable(lookup_fn):
            return {
                "is_cache_hit": False,
                "pipeline_started_at_ms": started_at_ms,
            }

        user_id = state.get("user_id", "")
        report_id = state.get("report_id")
        cached = await lookup_fn(state["query"], user_id=user_id)
        if not isinstance(cached, ResearchReport):
            return {
                "is_cache_hit": False,
                "pipeline_started_at_ms": started_at_ms,
            }

        logger.info("L1 raw-query cache hit for report {}", cached.id)
        if report_id and cached.id != report_id:
            now = datetime.now(UTC)
            cached = cached.model_copy(
                update={
                    "id": report_id,
                    "query": state["query"],
                    "created_at": now,
                    "updated_at": now,
                }
            )
            await self._cache.put(cached, user_id=user_id)
        await _emit(
            self._callback,
            EventType.REPORT_READY,
            "cache",
            "Found cached report",
            {"report_id": cached.id, "cache_hit": True},
        )
        return {
            "is_cache_hit": True,
            "report": cached,
            "pipeline_started_at_ms": started_at_ms,
        }

    async def parse_intent_node(self, state: GraphState) -> GraphState:
        """Parse natural language query into structured intent."""
        query = state["query"]
        started_at_ms = int(
            state.get("pipeline_started_at_ms", int(time.monotonic() * 1000))
        )
        llm_usage = _normalize_llm_usage(state.get("llm_usage"))
        await _emit(
            self._callback,
            EventType.INTENT_STARTED,
            "intent_parsing",
            "Analyzing your idea...",
        )
        try:
            intent = await self._intent_parser.parse(query)
            llm_usage = _merge_llm_usage(
                llm_usage,
                self._intent_parser.pop_llm_metrics_for_current_task(),
            )
            pop_plan = getattr(
                self._intent_parser, "pop_query_plan_for_current_task", None
            )
            precomputed_plan = pop_plan() if callable(pop_plan) else None
        except IntentParsingError:
            logger.exception("Intent parsing failed")
            await _emit(
                self._callback,
                EventType.ERROR,
                "intent_parsing",
                "Failed to analyze your idea",
            )
            raise

        await _emit(
            self._callback,
            EventType.INTENT_PARSED,
            "intent_parsing",
            f"Identified: {intent.app_type} - {', '.join(intent.keywords_en)}",
            {
                "keywords": intent.keywords_en,
                "app_type": intent.app_type,
                "target_scenario": intent.target_scenario,
            },
        )
        out: GraphState = {
            "intent": intent,
            "pipeline_started_at_ms": started_at_ms,
            "llm_usage": llm_usage,
        }
        if isinstance(precomputed_plan, QueryPlan):
            out["query_plan"] = precomputed_plan
        return out

    async def plan_queries_node(self, state: GraphState) -> GraphState:
        """Create a typed query plan before platform adaptation and source fetch."""
        intent = state["intent"]
        llm_usage = _normalize_llm_usage(state.get("llm_usage"))
        await _emit(
            self._callback,
            EventType.QUERY_PLANNING_STARTED,
            "query_planning",
            "Planning retrieval queries...",
        )
        precomputed_plan = state.get("query_plan")
        if (
            isinstance(precomputed_plan, QueryPlan)
            and type(self._query_planner) is QueryPlanner
        ):
            query_plan = precomputed_plan
        else:
            query_plan = await self._query_planner.plan(intent)
            llm_usage = _merge_llm_usage(
                llm_usage,
                self._query_planner.pop_llm_metrics_for_current_task(),
            )
        await _emit(
            self._callback,
            EventType.QUERY_PLANNING_COMPLETED,
            "query_planning",
            f"Planned {len(query_plan.query_groups)} query groups",
            {
                "count": len(query_plan.query_groups),
                "families": [group.family.value for group in query_plan.query_groups],
            },
        )
        return {"query_plan": query_plan, "llm_usage": llm_usage}

    async def cache_lookup_node(self, state: GraphState) -> GraphState:
        """Resolve cache hit/miss for parsed intent."""
        intent = state["intent"]
        report_id = state.get("report_id")
        user_id = state.get("user_id", "")

        if state.get("force_refresh"):
            # The caller explicitly asked for fresh evidence; a cached answer
            # would defeat the point. Quota is charged normally because the
            # pipeline really does run.
            logger.info("Bypassing cache for key {} (force_refresh)", intent.cache_key)
            return {"is_cache_hit": False}

        cached = await self._cache.get(intent.cache_key, user_id=user_id)
        if cached is None:
            return {"is_cache_hit": False}

        logger.info("Cache hit for key {}", intent.cache_key)
        if report_id and cached.id != report_id:
            now = datetime.now(UTC)
            cached = cached.model_copy(
                update={
                    "id": report_id,
                    "query": state["query"],
                    "created_at": now,
                    "updated_at": now,
                }
            )
            await self._cache.put(cached, user_id=user_id)
        await _emit(
            self._callback,
            EventType.REPORT_READY,
            "cache",
            "Found cached report",
            # Flagged so the caller can refund the quota charge: a cache hit
            # costs no LLM work, and charging for it reads to the user as paying
            # twice for the same answer.
            {"report_id": cached.id, "cache_hit": True},
        )
        return {"is_cache_hit": True, "report": cached}

    async def retrieve_and_extract_node(self, state: GraphState) -> GraphState:
        """Stream per-source fetch → pre-filter → LLM extraction without stage barriers.

        Native sources enter quality ranking and LLM extraction immediately as
        soon as their own HTTP fetch completes instead of waiting for slower
        sources. Tavily fetches concurrently and runs cross-source native URL
        deduplication right after native HTTP fetches finish (while native LLM
        extractions are already in flight).
        """
        intent = state["intent"]
        query_plan = state.get("query_plan")
        llm_usage = _normalize_llm_usage(state.get("llm_usage"))
        sources = self._registry.get_available()

        raw_by_source: dict[str, list[RawResult]] = {}
        filtered_by_source: dict[str, list[RawResult]] = {}
        runtime_orchestration_by_source: dict[str, dict[str, Any]] = {}
        source_result_by_platform: dict[str, SourceResult] = {}

        native_sources = [s for s in sources if s.platform != Platform.TAVILY]
        remaining_native_fetches = len(native_sources)
        native_fetches_done = asyncio.Event()
        if remaining_native_fetches == 0:
            native_fetches_done.set()

        def _mark_native_fetch_done() -> None:
            nonlocal remaining_native_fetches
            remaining_native_fetches -= 1
            if remaining_native_fetches <= 0:
                native_fetches_done.set()

        async def _fetch_single(source: DataSource) -> SourceResult | None:
            platform_name = source.platform.value
            base_queries, orchestration_payload = build_orchestrated_queries(
                platform=source.platform,
                intent=intent,
                query_plan=query_plan,
                source_query_caps=self._source_query_caps,
                family_default_weights=self._family_default_weights,
                orchestration_profiles=self._orchestration_profiles,
            )
            default_query_concurrency = source.max_concurrent_queries
            orchestration_payload_any = cast(dict[str, Any], orchestration_payload)
            skipped_reason = str(
                orchestration_payload_any.get("skipped_reason", "") or ""
            )
            if skipped_reason:
                runtime_orchestration_by_source[platform_name] = {
                    "source_role": str(
                        orchestration_payload_any.get("source_role", "general")
                    ),
                    "source_cap": max(
                        1, int(orchestration_payload_any.get("source_cap", 1))
                    ),
                    "role_cap": max(
                        1, int(orchestration_payload_any.get("role_cap", 1))
                    ),
                    "effective_cap": max(
                        1, int(orchestration_payload_any.get("effective_cap", 1))
                    ),
                    "selected_query_count": 0,
                    "selected_family_counts": {},
                    "default_query_concurrency": default_query_concurrency,
                    "runtime_query_concurrency": default_query_concurrency,
                    "skipped_reason": skipped_reason,
                }
                return None

            await _emit(
                self._callback,
                EventType.SOURCE_STARTED,
                f"{platform_name}_search",
                f"Searching {platform_name}...",
            )
            start = time.monotonic()
            queries, runtime_query_concurrency = self._adaptive.get_budget(
                platform_name=platform_name,
                queries=base_queries,
                default_source_query_concurrency=default_query_concurrency,
            )
            runtime_orchestration_by_source[platform_name] = {
                "source_role": str(
                    orchestration_payload_any.get("source_role", "general")
                ),
                "source_cap": max(
                    1, int(orchestration_payload_any.get("source_cap", 1))
                ),
                "role_cap": max(1, int(orchestration_payload_any.get("role_cap", 1))),
                "effective_cap": max(
                    1, int(orchestration_payload_any.get("effective_cap", 1))
                ),
                "selected_query_count": len(queries),
                "selected_family_counts": build_query_family_coverage(queries),
                "default_query_concurrency": default_query_concurrency,
                "runtime_query_concurrency": runtime_query_concurrency,
            }
            diagnostics: dict[str, Any] = {}
            try:
                async with self._source_semaphore:
                    results = await asyncio.wait_for(
                        source.search(
                            queries,
                            limit=self._fetch_max_results,
                            max_concurrency=runtime_query_concurrency,
                            diagnostics=diagnostics,
                        ),
                        timeout=self._source_timeout,
                    )
                duration_ms = int((time.monotonic() - start) * 1000)
                raw_by_source[platform_name] = results
                if diagnostics.get("used_agent_reach_fallback"):
                    runtime_orchestration_by_source[platform_name][
                        "used_agent_reach_fallback"
                    ] = True
                if "agent_reach_charged_usd" in diagnostics:
                    runtime_orchestration_by_source[platform_name][
                        "agent_reach_charged_usd"
                    ] = diagnostics["agent_reach_charged_usd"]
                if diagnostics.get("agent_reach_cache_hit"):
                    runtime_orchestration_by_source[platform_name][
                        "agent_reach_cache_hit"
                    ] = True
                has_partial_failure = bool(diagnostics.get("partial_failure", False))
                used_public_fallback = bool(
                    diagnostics.get("used_public_fallback", False)
                )
                failed_queries = diagnostics.get("failed_queries", [])
                timed_out_queries = diagnostics.get("timed_out_queries", [])
                status = (
                    SourceStatus.DEGRADED
                    if has_partial_failure or used_public_fallback
                    else SourceStatus.OK
                )
                error_msg = None
                if has_partial_failure:
                    error_msg = (
                        f"Partial source failure ({len(failed_queries)} failed, "
                        f"{len(timed_out_queries)} timed out queries)"
                    )
                    logger.warning(
                        "Source partial failure: platform={}, failed_queries={}, timed_out_queries={}",
                        platform_name,
                        failed_queries,
                        timed_out_queries,
                    )
                elif used_public_fallback:
                    fallback_reason = str(
                        diagnostics.get("fallback_reason", "missing_credentials")
                    )
                    error_msg = (
                        f"Using public Reddit fallback (reason={fallback_reason})"
                    )
                await _emit(
                    self._callback,
                    EventType.SOURCE_COMPLETED,
                    f"{platform_name}_search",
                    f"Found {len(results)} results from {platform_name}",
                    {"platform": platform_name, "count": len(results)},
                )
                source_result = SourceResult(
                    platform=source.platform,
                    status=status,
                    raw_count=len(results),
                    error_msg=error_msg,
                    duration_ms=duration_ms,
                )
                self._adaptive.record(
                    platform_name=platform_name,
                    status=source_result.status,
                    duration_ms=duration_ms,
                )
                return source_result
            except TimeoutError:
                duration_ms = int((time.monotonic() - start) * 1000)
                logger.warning("{} search timed out", platform_name)
                await _emit(
                    self._callback,
                    EventType.SOURCE_FAILED,
                    f"{platform_name}_search",
                    f"{platform_name} search timed out",
                )
                source_result = SourceResult(
                    platform=source.platform,
                    status=SourceStatus.TIMEOUT,
                    error_msg="Timeout",
                    duration_ms=duration_ms,
                )
                self._adaptive.record(
                    platform_name=platform_name,
                    status=source_result.status,
                    duration_ms=duration_ms,
                )
                return source_result
            except Exception as exc:
                duration_ms = int((time.monotonic() - start) * 1000)
                logger.warning("{} search failed: {}", platform_name, exc)
                await _emit(
                    self._callback,
                    EventType.SOURCE_FAILED,
                    f"{platform_name}_search",
                    f"{platform_name} search failed",
                )
                source_result = SourceResult(
                    platform=source.platform,
                    status=SourceStatus.FAILED,
                    error_msg=str(exc),
                    duration_ms=duration_ms,
                )
                self._adaptive.record(
                    platform_name=platform_name,
                    status=source_result.status,
                    duration_ms=duration_ms,
                )
                return source_result

        async def _extract_single(
            platform_name: str,
            ranked_results: list[RawResult],
        ) -> tuple[
            str,
            list[Competitor],
            list[PainSignal],
            list[CommercialSignal],
            list[EvidenceItem],
            dict[str, Any],
        ]:
            await _emit(
                self._callback,
                EventType.EXTRACTION_STARTED,
                f"{platform_name}_extraction",
                f"Extracting insights from {platform_name}...",
            )
            logger.info(
                "Extractor input for {}: {} ranked results",
                platform_name,
                len(ranked_results),
            )
            try:
                async with self._llm_semaphore:
                    structured = await asyncio.wait_for(
                        self._extractor.extract_structured(ranked_results, intent),
                        timeout=self._extraction_timeout,
                    )
                logger.info(
                    "Extracted {} structured competitors from {}",
                    len(structured.competitors),
                    platform_name,
                )
                await _emit(
                    self._callback,
                    EventType.EXTRACTION_COMPLETED,
                    f"{platform_name}_extraction",
                    f"Extracted {len(structured.competitors)} competitors from {platform_name}",
                    {"platform": platform_name, "count": len(structured.competitors)},
                )
                return (
                    platform_name,
                    structured.competitors,
                    structured.pain_signals,
                    structured.commercial_signals,
                    [*structured.evidence_items, *structured.migration_signals],
                    self._extractor.pop_llm_metrics_for_current_task(),
                )
            except (TimeoutError, ExtractionError) as exc:
                logger.warning(
                    "Extraction failed for {}: {}, degrading to raw results",
                    platform_name,
                    exc,
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Unexpected extraction error for {}, degrading to raw results",
                    platform_name,
                )

            degraded = degrade_raw_to_competitors(
                ranked_results,
                output_language=intent.output_language,
            )
            sr = source_result_by_platform.get(platform_name)
            if sr is not None:
                sr.status = SourceStatus.DEGRADED
                sr.error_msg = extraction_degraded_message(intent.output_language)
            logger.info(
                "Falling back to {} degraded competitors from {}",
                len(degraded),
                platform_name,
            )
            return (
                platform_name,
                degraded,
                [],
                [],
                [],
                self._extractor.pop_llm_metrics_for_current_task(),
            )

        async def _stream_source_pipeline(
            source: DataSource,
        ) -> (
            tuple[
                str,
                list[Competitor],
                list[PainSignal],
                list[CommercialSignal],
                list[EvidenceItem],
                dict[str, Any],
            ]
            | None
        ):
            platform_name = source.platform.value
            is_tavily = source.platform == Platform.TAVILY
            try:
                sr = await _fetch_single(source)
                if sr is not None:
                    source_result_by_platform[platform_name] = sr
            finally:
                if not is_tavily:
                    _mark_native_fetch_done()

            raw_items = raw_by_source.get(platform_name, [])
            if not raw_items:
                return None

            if is_tavily:
                await native_fetches_done.wait()
                dedupe_input = {
                    k: v for k, v in raw_by_source.items() if k != Platform.TAVILY.value
                }
                dedupe_input[Platform.TAVILY.value] = raw_items
                ranked_map = filter_raw_results(
                    dedupe_input,
                    max_per_source=self._extractor_max_results,
                    max_age_days=self._source_max_age_days,
                )
                ranked = ranked_map.get(Platform.TAVILY.value, [])
                if not ranked:
                    tavily_sr = source_result_by_platform.get(Platform.TAVILY.value)
                    if tavily_sr is not None:
                        source_result_by_platform[Platform.TAVILY.value] = (
                            tavily_sr.model_copy(update={"raw_count": 0})
                        )
                    return None
            else:
                ranked_map = filter_raw_results(
                    {platform_name: raw_items},
                    max_per_source=self._extractor_max_results,
                    max_age_days=self._source_max_age_days,
                )
                ranked = ranked_map.get(platform_name, [])
                if not ranked:
                    return None

            filtered_by_source[platform_name] = ranked
            return await _extract_single(platform_name, ranked)

        pipeline_outcomes = await asyncio.gather(
            *[_stream_source_pipeline(source) for source in sources],
            return_exceptions=True,
        )

        source_results: list[SourceResult] = []
        for source, outcome in zip(sources, pipeline_outcomes, strict=False):
            sr = source_result_by_platform.get(source.platform.value)
            if sr is not None:
                source_results.append(sr)
            elif isinstance(outcome, Exception):
                logger.error("Unexpected fetch error: {}", outcome)
                source_results.append(
                    SourceResult(
                        platform=source.platform,
                        status=SourceStatus.FAILED,
                        error_msg=str(outcome),
                    )
                )

        query_family_coverage: dict[str, int] = {}
        source_role_budget_usage: dict[str, dict[str, Any]] = {}
        for platform_name, payload in runtime_orchestration_by_source.items():
            family_counts = payload.get("selected_family_counts", {})
            if isinstance(family_counts, dict):
                for family_name, raw_count in family_counts.items():
                    family_key = str(family_name).strip()
                    if not family_key:
                        continue
                    query_family_coverage[family_key] = query_family_coverage.get(
                        family_key, 0
                    ) + max(0, int(raw_count))
            budget_entry: dict[str, Any] = {
                "source_role": str(payload.get("source_role", "general")),
                "source_cap": max(1, int(payload.get("source_cap", 1))),
                "role_cap": max(1, int(payload.get("role_cap", 1))),
                "effective_cap": max(1, int(payload.get("effective_cap", 1))),
                "selected_query_count": max(
                    0, int(payload.get("selected_query_count", 0))
                ),
                "default_query_concurrency": max(
                    1, int(payload.get("default_query_concurrency", 1))
                ),
                "runtime_query_concurrency": max(
                    1, int(payload.get("runtime_query_concurrency", 1))
                ),
            }
            if payload.get("skipped_reason"):
                budget_entry["skipped_reason"] = str(payload["skipped_reason"])
            if payload.get("used_agent_reach_fallback"):
                budget_entry["used_agent_reach_fallback"] = True
            if "agent_reach_charged_usd" in payload:
                budget_entry["agent_reach_charged_usd"] = payload[
                    "agent_reach_charged_usd"
                ]
            if payload.get("agent_reach_cache_hit"):
                budget_entry["agent_reach_cache_hit"] = True
            source_role_budget_usage[platform_name] = budget_entry

        degraded_like_count = sum(
            1
            for result in source_results
            if result.status
            in {SourceStatus.DEGRADED, SourceStatus.FAILED, SourceStatus.TIMEOUT}
        )
        total_sources = len(source_results)
        degraded_ratio = (
            (degraded_like_count / total_sources) if total_sources > 0 else 0.0
        )
        status_counts = dict(Counter(result.status.value for result in source_results))
        planner_family_coverage = (
            build_plan_family_coverage(query_plan) if query_plan is not None else {}
        )
        planner_anchor_coverage = (
            build_plan_anchor_coverage(query_plan)
            if query_plan is not None
            else {"exact_entities": [], "comparison_anchors": []}
        )
        emit_observability_event(
            logger,
            "retrieval_orchestration_summary",
            {
                "query_family_coverage": query_family_coverage,
                "planner_family_coverage": planner_family_coverage,
                "planner_anchor_coverage": planner_anchor_coverage,
                "source_role_budget_usage": source_role_budget_usage,
                "degraded_ratio": round(degraded_ratio, 3),
                "status_counts": status_counts,
            },
        )

        total_before = sum(len(v) for v in raw_by_source.values())
        total_after = sum(len(v) for v in filtered_by_source.values())
        logger.info(
            "Ranked and selected top {} per source: {} → {} results across {} sources",
            self._extractor_max_results,
            total_before,
            total_after,
            len(filtered_by_source),
        )

        all_competitors: list[Competitor] = []
        extracted_pain_signals: list[PainSignal] = []
        extracted_commercial_signals: list[CommercialSignal] = []
        extracted_evidence_items: list[EvidenceItem] = []
        extracted_count_by_source: dict[str, int] = {}

        for outcome in pipeline_outcomes:
            if isinstance(outcome, tuple):
                (
                    platform_name,
                    competitors,
                    pain_signals,
                    commercial_signals,
                    evidence_items,
                    extractor_metrics,
                ) = outcome
                all_competitors.extend(competitors)
                extracted_pain_signals.extend(pain_signals)
                extracted_commercial_signals.extend(commercial_signals)
                extracted_evidence_items.extend(evidence_items)
                extracted_count_by_source[platform_name] = len(competitors)
                for sr in source_results:
                    if sr.platform.value == platform_name:
                        sr.competitors = competitors
                llm_usage = _merge_llm_usage(llm_usage, extractor_metrics)
            elif isinstance(outcome, Exception):
                logger.error("Unexpected streaming pipeline error: {}", outcome)

        if extracted_count_by_source:
            logger.info(
                "Per-source extracted content counts: {}",
                extracted_count_by_source,
            )

        return {
            "source_results": source_results,
            "raw_by_source": raw_by_source,
            "filtered_by_source": filtered_by_source,
            "all_competitors": all_competitors,
            "extracted_pain_signals": extracted_pain_signals,
            "extracted_commercial_signals": extracted_commercial_signals,
            "extracted_evidence_items": extracted_evidence_items,
            "llm_usage": llm_usage,
        }

    async def merge_node(self, state: GraphState) -> GraphState:
        """Deterministic dedup + score adjustment (no LLM)."""
        all_competitors = state.get("all_competitors", [])
        merged = merge_competitors(all_competitors)
        logger.info(
            "Merge: {} raw → {} unique competitors",
            len(all_competitors),
            len(merged),
        )
        return {"merged_competitors": merged}

    async def analyze_node(self, state: GraphState) -> GraphState:
        """LLM-only market analysis on pre-merged competitors."""
        merged = state.get("merged_competitors", [])
        query = state["query"]
        output_language = state["intent"].output_language
        extracted_pain_signals = state.get("extracted_pain_signals", [])
        extracted_commercial_signals = state.get("extracted_commercial_signals", [])
        extracted_evidence_items = state.get("extracted_evidence_items", [])
        llm_usage = _normalize_llm_usage(state.get("llm_usage"))

        await _emit(
            self._callback,
            EventType.AGGREGATION_STARTED,
            "aggregation",
            "Analyzing market landscape...",
        )

        agg_started_at = time.monotonic()
        try:
            async with self._llm_semaphore:
                agg_result = await asyncio.wait_for(
                    self._aggregator.analyze(
                        merged,
                        query,
                        output_language=output_language,
                        pain_signals=extracted_pain_signals,
                        commercial_signals=extracted_commercial_signals,
                        evidence_items=extracted_evidence_items,
                    ),
                    timeout=self._aggregation_timeout,
                )
            llm_usage = _merge_llm_usage(
                llm_usage,
                self._aggregator.pop_llm_metrics_for_current_task(),
            )
        except (TimeoutError, AggregationError) as exc:
            elapsed = time.monotonic() - agg_started_at
            logger.warning(
                "Analysis failed: {} (type={}, elapsed={}s), using merged competitors without analysis",
                exc,
                type(exc).__name__,
                round(elapsed, 2),
            )
            agg_result = build_failed_aggregation_result(
                competitors=merged,
                output_language=output_language,
                pain_signals=list(extracted_pain_signals),
                commercial_signals=list(extracted_commercial_signals),
                evidence_items=list(extracted_evidence_items),
            )
            llm_usage = _merge_llm_usage(
                llm_usage,
                self._aggregator.pop_llm_metrics_for_current_task(),
            )

        await _emit(
            self._callback,
            EventType.AGGREGATION_COMPLETED,
            "aggregation",
            f"Found {len(agg_result.competitors)} unique competitors",
            {"count": len(agg_result.competitors)},
        )
        return {"aggregation_result": agg_result, "llm_usage": llm_usage}

    async def assemble_report_node(self, state: GraphState) -> GraphState:
        """Assemble final report object from graph state."""
        agg_result = state["aggregation_result"]
        source_results = state.get("source_results", [])
        llm_usage = _normalize_llm_usage(state.get("llm_usage"))
        started_at_ms = int(
            state.get("pipeline_started_at_ms", int(time.monotonic() * 1000))
        )
        pipeline_latency_ms = max(0, int(time.monotonic() * 1000) - started_at_ms)
        report_pain_signals = (
            list(agg_result.pain_signals)
            if agg_result.pain_signals
            else list(state.get("extracted_pain_signals", []))
        )
        report_commercial_signals = (
            list(agg_result.commercial_signals)
            if agg_result.commercial_signals
            else list(state.get("extracted_commercial_signals", []))
        )
        report_evidence_items = (
            list(agg_result.evidence_items)
            if agg_result.evidence_items
            else list(state.get("extracted_evidence_items", []))
        )
        confidence = build_confidence_metrics(
            agg_result.competitors,
            source_results,
            evidence_items=report_evidence_items,
            pain_signals=report_pain_signals,
            commercial_signals=report_commercial_signals,
            uncertainty_notes=agg_result.uncertainty_notes,
            generated_at=datetime.now(UTC),
            output_language=state["intent"].output_language,
        )
        recommendation_type, go_no_go, quality_warnings = (
            apply_recommendation_quality_guard(
                recommendation_type=agg_result.recommendation_type,
                go_no_go=agg_result.go_no_go,
                confidence=confidence,
                output_language=state["intent"].output_language,
            )
        )
        evidence_summary = build_evidence_summary(
            competitors=agg_result.competitors,
            evidence_items=report_evidence_items,
            source_results=source_results,
            uncertainty_notes=agg_result.uncertainty_notes,
        )
        cost_breakdown = build_cost_breakdown(
            llm_usage=llm_usage,
            source_results=source_results,
            pipeline_latency_ms=pipeline_latency_ms,
        )
        report_meta = build_report_meta(llm_usage, quality_warnings=quality_warnings)
        report_kwargs: dict[str, Any] = {
            "query": state["query"],
            "intent": state["intent"],
            "source_results": source_results,
            "competitors": agg_result.competitors,
            "pain_signals": report_pain_signals,
            "commercial_signals": report_commercial_signals,
            "whitespace_opportunities": agg_result.whitespace_opportunities,
            "opportunity_score": agg_result.opportunity_score,
            "market_summary": agg_result.market_summary,
            "go_no_go": go_no_go,
            "recommendation_type": recommendation_type,
            "differentiation_angles": agg_result.differentiation_angles,
            "confidence": confidence,
            "evidence_summary": evidence_summary,
            "cost_breakdown": cost_breakdown,
            "report_meta": report_meta,
        }
        if state.get("report_id"):
            report_kwargs["id"] = state["report_id"]
        report = ResearchReport(**report_kwargs)
        freshness_hint = build_relative_freshness_hint(
            created_at=report.created_at,
            now=datetime.now(UTC),
            output_language=state["intent"].output_language,
        )
        report = report.model_copy(
            update={
                "confidence": report.confidence.model_copy(
                    update={"freshness_hint": freshness_hint}
                )
            }
        )
        degraded_like_count = sum(
            1
            for source_result in source_results
            if source_result.status
            in {SourceStatus.DEGRADED, SourceStatus.FAILED, SourceStatus.TIMEOUT}
        )
        total_sources = len(source_results)
        degraded_ratio = (
            (degraded_like_count / total_sources) if total_sources > 0 else 0.0
        )
        emit_observability_event(
            logger,
            "report_trust_summary",
            {
                "report_id": report.id,
                "degraded_ratio": round(degraded_ratio, 3),
                "confidence_score": report.confidence.score,
                "degradation_penalty": report.confidence.degradation_penalty,
                "contradiction_penalty": report.confidence.contradiction_penalty,
                "confidence_penalty_reasons": build_confidence_penalty_reasons(
                    confidence=report.confidence,
                    source_results=source_results,
                    uncertainty_notes=agg_result.uncertainty_notes,
                    output_language=state["intent"].output_language,
                ),
            },
        )
        return {"report": report}

    async def persist_report_node(self, state: GraphState) -> GraphState:
        """Persist report and terminal status, then emit the ready event.

        Ordering matters. ``REPORT_READY`` is the client's cue to fetch the
        report, so everything the client will look for must already be durable
        when it fires. Previously the status row was written afterwards, by the
        caller, which left a window where the stream said "ready" but
        ``GET /reports/{id}`` still answered "processing" — the reason the
        frontend grew three layers of reconciliation polling.

        These are still two writes rather than one transaction, but they now
        both complete before the event, which closes the observable window.
        """
        report = state["report"]
        user_id = state.get("user_id", "")
        await asyncio.gather(
            self._cache.put(report, user_id=user_id),
            self._cache.put_status(
                report.id,
                "complete",
                report.query,
                message="Report ready",
                user_id=user_id,
            ),
        )
        await _emit(
            self._callback,
            EventType.REPORT_READY,
            "complete",
            "Report ready",
            {"report_id": report.id},
        )
        return {}


def _empty_llm_usage() -> dict[str, Any]:
    return {
        "llm_calls": 0,
        "llm_retries": 0,
        "endpoint_failovers": 0,
        "tokens_prompt": 0,
        "tokens_completion": 0,
        "fallback_used": False,
        "endpoints_tried": [],
        "last_error_class": "",
    }


def _normalize_llm_usage(raw: object) -> dict[str, Any]:
    usage = _empty_llm_usage()
    if not isinstance(raw, dict):
        return usage
    usage["llm_calls"] = max(0, int(raw.get("llm_calls", 0) or 0))
    usage["llm_retries"] = max(0, int(raw.get("llm_retries", 0) or 0))
    usage["endpoint_failovers"] = max(0, int(raw.get("endpoint_failovers", 0) or 0))
    usage["tokens_prompt"] = max(0, int(raw.get("tokens_prompt", 0) or 0))
    usage["tokens_completion"] = max(0, int(raw.get("tokens_completion", 0) or 0))
    usage["fallback_used"] = bool(raw.get("fallback_used", False))
    endpoints = raw.get("endpoints_tried", [])
    if isinstance(endpoints, list):
        usage["endpoints_tried"] = [
            str(item) for item in endpoints if str(item).strip()
        ]
    usage["last_error_class"] = str(raw.get("last_error_class", "") or "")
    return usage


def _normalize_llm_metrics(raw: object) -> dict[str, Any]:
    metrics = _empty_llm_usage()
    if not isinstance(raw, dict):
        return metrics
    metrics["llm_calls"] = max(0, int(raw.get("llm_calls", 0) or 0))
    metrics["llm_retries"] = max(0, int(raw.get("llm_retries", 0) or 0))
    metrics["endpoint_failovers"] = max(0, int(raw.get("endpoint_failovers", 0) or 0))
    metrics["tokens_prompt"] = max(0, int(raw.get("tokens_prompt", 0) or 0))
    metrics["tokens_completion"] = max(0, int(raw.get("tokens_completion", 0) or 0))
    metrics["fallback_used"] = bool(raw.get("fallback_used", False))
    endpoints = raw.get("endpoints_tried", [])
    if isinstance(endpoints, list):
        metrics["endpoints_tried"] = [
            str(item) for item in endpoints if str(item).strip()
        ]
    metrics["last_error_class"] = str(raw.get("last_error_class", "") or "")
    return metrics


def _merge_llm_usage(current: object, incoming: object) -> dict[str, Any]:
    lhs = _normalize_llm_usage(current)
    rhs = _normalize_llm_metrics(incoming)
    merged = _empty_llm_usage()
    merged["llm_calls"] = int(lhs["llm_calls"]) + int(rhs["llm_calls"])
    merged["llm_retries"] = int(lhs["llm_retries"]) + int(rhs["llm_retries"])
    merged["endpoint_failovers"] = int(lhs["endpoint_failovers"]) + int(
        rhs["endpoint_failovers"]
    )
    merged["tokens_prompt"] = int(lhs["tokens_prompt"]) + int(rhs["tokens_prompt"])
    merged["tokens_completion"] = int(lhs["tokens_completion"]) + int(
        rhs["tokens_completion"]
    )
    merged["fallback_used"] = bool(lhs["fallback_used"]) or bool(rhs["fallback_used"])
    merged["endpoints_tried"] = list(
        dict.fromkeys([*lhs["endpoints_tried"], *rhs["endpoints_tried"]])
    )
    merged["last_error_class"] = (
        str(rhs["last_error_class"]) or str(lhs["last_error_class"]) or ""
    )
    return merged
