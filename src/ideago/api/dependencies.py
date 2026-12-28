"""Shared FastAPI dependencies — singleton services wired from config.

FastAPI 依赖注入：从配置构建单例服务实例。
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from typing import TYPE_CHECKING

import httpx

from ideago.api.runtime_state import (
    PipelineTaskRegistry,
    ProcessingDedupRegistry,
    ReportRunRegistry,
    ReportRunState,
)
from ideago.cache.base import ReportRepository
from ideago.config.settings import get_settings
from ideago.http import supabase
from ideago.http.errors import DependencyUnavailableError
from ideago.models.research import Platform
from ideago.observability.error_catalog import log_error_event
from ideago.observability.log_config import get_logger

if TYPE_CHECKING:
    from ideago.pipeline.langgraph_engine import LangGraphEngine

logger = get_logger(__name__)

_orchestrator: LangGraphEngine | None = None
_cache: ReportRepository | None = None
_runtime_state_lock = threading.RLock()
_REPORT_RUN_TTL_SECONDS = 600
_report_run_registry = ReportRunRegistry(
    ttl_seconds=_REPORT_RUN_TTL_SECONDS,
    lock=_runtime_state_lock,
)
_processing_dedup_registry = ProcessingDedupRegistry(_runtime_state_lock)
_DEDUP_DEPENDENCY = "supabase_processing_dedup"
_pipeline_task_registry = PipelineTaskRegistry(_runtime_state_lock)


def get_cache() -> ReportRepository:
    global _cache
    if _cache is None:
        settings = get_settings()
        if supabase.is_configured():
            from ideago.cache.supabase_cache import SupabaseReportRepository

            _cache = SupabaseReportRepository(
                ttl_hours=settings.anonymous_cache_ttl_hours,
            )
        else:
            if settings.environment == "production":
                raise RuntimeError(
                    "FileCache cannot be used in production. "
                    "Configure SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
                )
            from ideago.cache.file_cache import FileCache

            logger.warning(
                "Using local FileCache (dev-only). "
                "Configure Supabase for multi-tenant data isolation."
            )
            _cache = FileCache(
                settings.cache_dir,
                settings.anonymous_cache_ttl_hours,
                max_entries=settings.file_cache_max_entries,
            )
    return _cache


def get_orchestrator() -> LangGraphEngine:
    global _orchestrator
    if _orchestrator is None:
        from ideago.llm.chat_model import ChatModelClient
        from ideago.pipeline.aggregator import Aggregator
        from ideago.pipeline.extractor import Extractor
        from ideago.pipeline.intent_parser import IntentParser
        from ideago.pipeline.langgraph_engine import LangGraphEngine
        from ideago.pipeline.query_planning import QueryPlanner
        from ideago.sources.agent_reach_client import AgentReachCloudClient
        from ideago.sources.appstore_source import AppStoreSource
        from ideago.sources.bilibili_source import BilibiliSource
        from ideago.sources.github_source import GitHubSource
        from ideago.sources.hackernews_source import HackerNewsSource
        from ideago.sources.producthunt_source import ProductHuntSource
        from ideago.sources.reddit_source import RedditSource
        from ideago.sources.registry import SourceRegistry
        from ideago.sources.tavily_source import TavilySource
        from ideago.sources.x_source import XSource
        from ideago.sources.xiaohongshu_source import XiaohongshuSource

        settings = get_settings()
        llm = ChatModelClient.from_settings(settings)
        max_age = settings.source_max_age_days
        agent_reach_client = AgentReachCloudClient(
            api_key=settings.agent_reach_api_key,
            base_url=settings.agent_reach_base_url,
            timeout=settings.source_timeout_seconds,
            poll_wait_seconds=settings.agent_reach_poll_wait_seconds,
        )
        enabled_agent_reach = settings.get_agent_reach_enabled_platforms()
        registry = SourceRegistry()
        registry.register(
            GitHubSource(
                token=settings.github_token,
                timeout=settings.source_timeout_seconds,
                max_concurrent_queries=settings.source_query_concurrency,
                max_age_days=max_age,
            )
        )
        registry.register(
            TavilySource(
                api_key=settings.tavily_api_key,
                base_url=settings.tavily_base_url,
                timeout=settings.source_timeout_seconds,
                max_concurrent_queries=settings.source_query_concurrency,
                max_age_days=max_age,
            )
        )
        registry.register(
            HackerNewsSource(
                timeout=settings.source_timeout_seconds,
                max_concurrent_queries=settings.source_query_concurrency,
                max_age_days=max_age,
            )
        )
        registry.register(
            AppStoreSource(
                timeout=settings.source_timeout_seconds,
                max_concurrent_queries=settings.source_query_concurrency,
                country=settings.appstore_country,
            )
        )
        registry.register(
            ProductHuntSource(
                dev_token=settings.producthunt_dev_token,
                posted_after_days=settings.producthunt_posted_after_days,
                timeout=settings.source_timeout_seconds,
                max_concurrent_queries=settings.source_query_concurrency,
            )
        )
        registry.register(
            RedditSource(
                client_id=settings.reddit_client_id,
                client_secret=settings.reddit_client_secret,
                timeout=settings.source_timeout_seconds,
                max_concurrent_queries=settings.source_query_concurrency,
                enable_public_fallback=settings.reddit_enable_public_fallback,
                public_fallback_limit=settings.reddit_public_fallback_limit,
                public_fallback_delay_seconds=settings.reddit_public_fallback_delay_seconds,
                max_age_days=max_age,
                agent_reach_client=agent_reach_client,
                enable_agent_reach_fallback=settings.reddit_enable_agent_reach_fallback,
            )
        )
        registry.register(
            XiaohongshuSource(
                client=agent_reach_client,
                enabled=Platform.XIAOHONGSHU.value in enabled_agent_reach,
                max_concurrent_queries=settings.source_query_concurrency,
            )
        )
        registry.register(
            BilibiliSource(
                client=agent_reach_client,
                enabled=Platform.BILIBILI.value in enabled_agent_reach,
                max_concurrent_queries=settings.source_query_concurrency,
            )
        )
        registry.register(
            XSource(
                client=agent_reach_client,
                enabled=Platform.X.value in enabled_agent_reach,
                max_concurrent_queries=settings.source_query_concurrency,
            )
        )

        _orchestrator = LangGraphEngine(
            intent_parser=IntentParser(llm),
            query_planner=QueryPlanner(llm),
            extractor=Extractor(llm),
            aggregator=Aggregator(llm),
            registry=registry,
            cache=get_cache(),
            checkpoint_db_path=settings.langgraph_checkpoint_db_path,
            source_timeout=settings.source_timeout_seconds,
            extraction_timeout=settings.extraction_timeout_seconds,
            aggregation_timeout=settings.aggregation_timeout_seconds,
            max_results_per_source=settings.max_results_per_source,
            extractor_max_results_per_source=settings.extractor_max_results_per_source,
            source_global_concurrency=settings.source_global_concurrency,
            max_concurrent_llm=settings.extractor_max_concurrent_llm,
            checkpoint_db_url=settings.supabase_db_url,
        )
    return _orchestrator


async def close_sources() -> None:
    """Close every source and checkpoint connection the orchestrator created."""
    if _orchestrator is None:
        return
    with contextlib.suppress(Exception):
        await _orchestrator.close()
    for source in _orchestrator.get_all_sources():
        try:
            await source.close()
        except Exception:
            logger.warning("Failed to close source {}", source.platform.value)


def cleanup_report_runs() -> None:
    """Drop finished report run states after TTL to avoid memory growth."""
    _report_run_registry.cleanup_stale()


def get_or_create_report_run(report_id: str) -> ReportRunState:
    """Get or create runtime event state for a report."""
    return _report_run_registry.get_or_create(report_id)


def get_report_run(report_id: str) -> ReportRunState | None:
    """Get runtime event state for a report if present."""
    return _report_run_registry.get(report_id)


async def _pg_reserve(key: str, report_id: str, user_id: str) -> str | None:
    """Try to reserve a slot via Supabase RPC. Returns existing report_id or None."""
    try:
        resp = await supabase.rpc(
            "reserve_processing_slot",
            {"p_key": key, "p_report_id": report_id, "p_user_id": user_id},
        )
        if resp.status_code == 200:
            result = resp.json()
            return result if isinstance(result, str) else None
        log_error_event(
            logger,
            error_code="DEDUP_PG_RESERVE_FAILED",
            subsystem="processing_dedup",
            details={"status_code": resp.status_code},
            message="reserve_processing_slot RPC returned non-200",
        )
        raise DependencyUnavailableError(
            "dedup reservation unavailable", dependency=_DEDUP_DEPENDENCY
        )
    except DependencyUnavailableError:
        raise
    except httpx.TimeoutException:
        log_error_event(
            logger,
            error_code="DEDUP_PG_RESERVE_TIMEOUT",
            subsystem="processing_dedup",
            message="reserve_processing_slot RPC timeout",
        )
        raise DependencyUnavailableError(
            "dedup reservation unavailable", dependency=_DEDUP_DEPENDENCY
        ) from None
    except httpx.HTTPError:
        log_error_event(
            logger,
            error_code="DEDUP_PG_RESERVE_HTTP_ERROR",
            subsystem="processing_dedup",
            message="reserve_processing_slot RPC HTTP error",
            include_exception=True,
        )
        raise DependencyUnavailableError(
            "dedup reservation unavailable", dependency=_DEDUP_DEPENDENCY
        ) from None
    except Exception:
        log_error_event(
            logger,
            error_code="DEDUP_PG_RESERVE_UNEXPECTED",
            subsystem="processing_dedup",
            message="reserve_processing_slot RPC unexpected error",
            include_exception=True,
        )
        raise DependencyUnavailableError(
            "dedup reservation unavailable", dependency=_DEDUP_DEPENDENCY
        ) from None


async def _pg_release(report_id: str) -> None:
    """Release PG-backed processing slot for a report."""
    try:
        await supabase.rpc("release_processing_slot", {"p_report_id": report_id})
    except httpx.TimeoutException:
        log_error_event(
            logger,
            error_code="DEDUP_PG_RELEASE_TIMEOUT",
            subsystem="processing_dedup",
            message="release_processing_slot RPC timeout",
        )
    except httpx.HTTPError:
        log_error_event(
            logger,
            error_code="DEDUP_PG_RELEASE_HTTP_ERROR",
            subsystem="processing_dedup",
            message="release_processing_slot RPC HTTP error",
            include_exception=True,
        )
    except Exception:
        log_error_event(
            logger,
            error_code="DEDUP_PG_RELEASE_UNEXPECTED",
            subsystem="processing_dedup",
            message="release_processing_slot RPC unexpected error",
            include_exception=True,
        )


async def _pg_is_processing(report_id: str) -> bool:
    """Check PG-backed processing state."""
    try:
        resp = await supabase.rpc("is_report_processing", {"p_report_id": report_id})
        if resp.status_code == 200:
            return resp.json() is True
        log_error_event(
            logger,
            error_code="DEDUP_PG_IS_PROCESSING_FAILED",
            subsystem="processing_dedup",
            details={"status_code": resp.status_code},
            message="is_report_processing RPC returned non-200",
        )
    except httpx.TimeoutException:
        log_error_event(
            logger,
            error_code="DEDUP_PG_IS_PROCESSING_TIMEOUT",
            subsystem="processing_dedup",
            message="is_report_processing RPC timeout",
        )
    except httpx.HTTPError:
        log_error_event(
            logger,
            error_code="DEDUP_PG_IS_PROCESSING_HTTP_ERROR",
            subsystem="processing_dedup",
            message="is_report_processing RPC HTTP error",
            include_exception=True,
        )
    except Exception:
        log_error_event(
            logger,
            error_code="DEDUP_PG_IS_PROCESSING_UNEXPECTED",
            subsystem="processing_dedup",
            message="is_report_processing RPC unexpected error",
            include_exception=True,
        )
    return False


async def reserve_processing_report(
    query_hash: str, report_id: str, *, user_id: str = ""
) -> str | None:
    """Atomically reserve processing slot; return existing active report_id if present.

    Uses PostgreSQL RPC when Supabase is configured (multi-worker safe),
    falls back to in-memory dict otherwise.  Always updates the local dict
    so that SSE and task tracking work within this process.
    """
    key = f"{user_id}:{query_hash}" if user_id else query_hash

    if supabase.is_configured():
        existing = await _pg_reserve(key, report_id, user_id)
        if existing is not None:
            return existing
        _processing_dedup_registry.assign(key, report_id)
        return None

    return _processing_dedup_registry.reserve(key, report_id)


async def register_pipeline_task(
    report_id: str, task: asyncio.Task[None], *, user_id: str = ""
) -> None:
    """Atomically register pipeline task."""
    _pipeline_task_registry.register(report_id, task, user_id=user_id)


def active_analysis_count() -> int:
    """How many analyses are running right now, process-wide."""
    return _pipeline_task_registry.active_count()


def active_analysis_count_for_user(user_id: str) -> int:
    return _pipeline_task_registry.active_count_for_user(user_id)


async def remove_pipeline_task(report_id: str) -> asyncio.Task[None] | None:
    """Atomically remove pipeline task."""
    return _pipeline_task_registry.remove(report_id)


async def get_pipeline_task_for_report(report_id: str) -> asyncio.Task[None] | None:
    """Atomically read pipeline task for report."""
    return _pipeline_task_registry.get(report_id)


def get_pipeline_task_owner(report_id: str) -> str:
    """Return owning user_id of an active in-process pipeline task, or empty string."""
    return _pipeline_task_registry.owner_of(report_id)


async def release_processing_report(report_id: str) -> None:
    """Atomically clear all processing entries for report_id.

    Cleans both PG (when configured) and local in-memory state.
    """
    if supabase.is_configured():
        await _pg_release(report_id)

    _processing_dedup_registry.release_report(report_id)


async def is_processing_report(report_id: str) -> bool:
    """Check whether report_id is still present in processing map.

    Checks both local dict and PG (when configured).
    """
    if _processing_dedup_registry.has_report_id(report_id):
        return True

    if supabase.is_configured():
        return await _pg_is_processing(report_id)

    return False


async def shutdown_runtime_state() -> None:
    """Cancel running pipeline tasks and clear in-memory runtime state."""
    tasks = _pipeline_task_registry.snapshot()

    current_loop = asyncio.get_running_loop()
    local_tasks: list[asyncio.Task[None]] = []

    for task in tasks:
        if task.done():
            continue
        task_loop = task.get_loop()
        if task_loop is current_loop:
            task.cancel()
            local_tasks.append(task)
            continue
        if task_loop.is_closed():
            continue
        with contextlib.suppress(RuntimeError):
            task_loop.call_soon_threadsafe(task.cancel)

    if local_tasks:
        await asyncio.gather(*local_tasks, return_exceptions=True)

    _pipeline_task_registry.clear()
    _processing_dedup_registry.clear()
    _report_run_registry.clear()


def is_report_id_processing(report_id: str) -> bool:
    """Check if a specific report_id is in the local processing map (sync)."""
    return _processing_dedup_registry.has_report_id(report_id)
