"""LangGraph-based pipeline engine.

Supports PostgreSQL checkpointer (via Supabase DB) for production and
falls back to SQLite for local dev when no DB URL is configured.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, StateGraph

from ideago.cache.base import ReportRepository
from ideago.models.research import ResearchReport
from ideago.observability.log_config import get_logger
from ideago.pipeline.aggregator import (
    Aggregator,
)
from ideago.pipeline.events import ProgressCallback
from ideago.pipeline.extractor import Extractor
from ideago.pipeline.graph_state import GraphState
from ideago.pipeline.intent_parser import IntentParser
from ideago.pipeline.nodes import PipelineNodes
from ideago.pipeline.query_planning import QueryPlanner
from ideago.sources.base import DataSource
from ideago.sources.registry import SourceRegistry

logger = get_logger(__name__)

_ALLOWED_CHECKPOINT_MSGPACK_MODULES: list[tuple[str, str]] = [
    ("ideago.models.research", "CommercialSignal"),
    ("ideago.models.research", "Competitor"),
    ("ideago.models.research", "ConfidenceMetrics"),
    ("ideago.models.research", "CostBreakdown"),
    ("ideago.models.research", "EvidenceCategory"),
    ("ideago.models.research", "EvidenceItem"),
    ("ideago.models.research", "EvidenceSummary"),
    ("ideago.models.research", "Intent"),
    ("ideago.models.research", "LlmFaultToleranceMeta"),
    ("ideago.models.research", "OpportunityScoreBreakdown"),
    ("ideago.models.research", "PainSignal"),
    ("ideago.models.research", "Platform"),
    ("ideago.models.research", "QueryFamily"),
    ("ideago.models.research", "QueryGroup"),
    ("ideago.models.research", "QueryPlan"),
    ("ideago.models.research", "QueryRewrite"),
    ("ideago.models.research", "RawResult"),
    ("ideago.models.research", "RecommendationType"),
    ("ideago.models.research", "RelevanceKind"),
    ("ideago.models.research", "ReportMeta"),
    ("ideago.models.research", "ResearchReport"),
    ("ideago.models.research", "SearchQuery"),
    ("ideago.models.research", "SourceResult"),
    ("ideago.models.research", "SourceStatus"),
    ("ideago.models.research", "WhitespaceOpportunity"),
    ("ideago.pipeline.aggregator", "AggregationResult"),
]


def _build_checkpoint_serde() -> JsonPlusSerializer:
    return JsonPlusSerializer(
        allowed_msgpack_modules=_ALLOWED_CHECKPOINT_MSGPACK_MODULES,
    )


class LangGraphEngine:
    """Coordinates the full research pipeline via LangGraph.

    When *checkpoint_db_url* (a PostgreSQL connection string) is provided the
    engine uses ``AsyncPostgresSaver`` for durable, multi-worker-safe
    checkpointing.  Otherwise it falls back to ``AsyncSqliteSaver`` using a
    local file at *checkpoint_db_path*.
    """

    def __init__(
        self,
        intent_parser: IntentParser,
        query_planner: QueryPlanner,
        extractor: Extractor,
        aggregator: Aggregator,
        registry: SourceRegistry,
        cache: ReportRepository,
        checkpoint_db_path: str,
        *,
        source_timeout: int,
        extraction_timeout: int,
        aggregation_timeout: int,
        max_results_per_source: int,
        extractor_max_results_per_source: int,
        source_global_concurrency: int,
        max_concurrent_llm: int = 9,
        checkpoint_db_url: str = "",
    ) -> None:
        self._intent_parser = intent_parser
        self._query_planner = query_planner
        self._extractor = extractor
        self._aggregator = aggregator
        self._registry = registry
        self._cache = cache

        self._checkpoint_db_url = checkpoint_db_url.strip()
        checkpoint_path = Path(checkpoint_db_path)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self._checkpoint_db_path = str(checkpoint_path)

        self._source_timeout = source_timeout
        self._extraction_timeout = extraction_timeout
        self._aggregation_timeout = aggregation_timeout
        self._max_results_per_source = max_results_per_source
        self._extractor_max_results_per_source = extractor_max_results_per_source
        self._max_concurrent_llm = max_concurrent_llm
        self._source_global_concurrency = max(1, source_global_concurrency)
        self._saver_cm: Any = None
        self._saver: Any = None
        self._saver_loop: asyncio.AbstractEventLoop | None = None
        self._saver_lock = asyncio.Lock()
        self._saver_lock_loop: asyncio.AbstractEventLoop | None = None

        if self._checkpoint_db_url:
            logger.info("Checkpoint backend: PostgreSQL")
        else:
            logger.info("Checkpoint backend: SQLite ({})", self._checkpoint_db_path)

    def _get_saver_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._saver_lock_loop is not loop:
            self._saver_lock = asyncio.Lock()
            self._saver_lock_loop = loop
        return self._saver_lock

    @staticmethod
    def _is_saver_conn_healthy(saver: Any) -> bool:
        conn = getattr(saver, "conn", None)
        if conn is None:
            return True
        return not (
            bool(getattr(conn, "closed", False)) or bool(getattr(conn, "broken", False))
        )

    async def _ensure_shared_saver(self, *, force_reopen: bool = False) -> Any:
        loop = asyncio.get_running_loop()
        if (
            not force_reopen
            and self._saver is not None
            and self._saver_loop is loop
            and self._is_saver_conn_healthy(self._saver)
        ):
            return self._saver

        async with self._get_saver_lock():
            if (
                not force_reopen
                and self._saver is not None
                and self._saver_loop is loop
                and self._is_saver_conn_healthy(self._saver)
            ):
                return self._saver
            if self._saver_cm is not None:
                with contextlib.suppress(Exception):
                    await self._saver_cm.__aexit__(None, None, None)
                self._saver_cm = None
                self._saver = None
                self._saver_loop = None

            saver_cm, saver = await self._open_checkpoint_saver()
            try:
                serde = _build_checkpoint_serde()
                if hasattr(saver, "serde"):
                    saver.serde = serde
                conn = getattr(saver, "conn", None)
                if (
                    not self._checkpoint_db_url
                    and conn is not None
                    and hasattr(conn, "execute")
                ):
                    await conn.execute("PRAGMA busy_timeout=5000;")
                await saver.setup()
            except BaseException:
                await asyncio.shield(saver_cm.__aexit__(*sys.exc_info()))
                raise

            self._saver_cm = saver_cm
            self._saver = saver
            self._saver_loop = loop
            return saver

    async def close(self) -> None:
        """Close the shared checkpoint connection cleanly on shutdown."""
        if self._saver_cm is None:
            return
        saver_cm = self._saver_cm
        self._saver_cm = None
        self._saver = None
        self._saver_loop = None
        with contextlib.suppress(Exception):
            await asyncio.shield(saver_cm.__aexit__(None, None, None))

    def get_all_sources(self) -> list[DataSource]:
        """Return all registered source plugins."""
        return self._registry.get_all()

    def get_source_availability(self) -> dict[str, bool]:
        """Return source availability map for health checks."""
        return {
            source.platform.value: source.is_available()
            for source in self._registry.get_all()
        }

    async def run(
        self,
        query: str,
        callback: ProgressCallback | None = None,
        report_id: str | None = None,
        user_id: str = "",
        force_refresh: bool = False,
    ) -> ResearchReport:
        """Execute graph and return the final research report."""
        per_run_metrics: dict[str, dict[str, Any]] = {}
        nodes = PipelineNodes(
            intent_parser=self._intent_parser,
            query_planner=self._query_planner,
            extractor=self._extractor,
            aggregator=self._aggregator,
            registry=self._registry,
            cache=self._cache,
            callback=callback,
            source_timeout=self._source_timeout,
            extraction_timeout=self._extraction_timeout,
            aggregation_timeout=self._aggregation_timeout,
            max_results_per_source=self._max_results_per_source,
            extractor_max_results_per_source=self._extractor_max_results_per_source,
            max_concurrent_llm=self._max_concurrent_llm,
            source_global_concurrency=self._source_global_concurrency,
            source_runtime_metrics=per_run_metrics,
        )
        thread_id = report_id or str(uuid4())
        config = {"configurable": {"thread_id": thread_id}}
        saver = await self._ensure_shared_saver()
        graph = self._build_graph(nodes, saver)
        try:
            snapshot = await graph.aget_state(config)
        except Exception as exc:
            if not self._checkpoint_db_url:
                raise
            logger.warning(
                "Postgres checkpoint connection error ({}); reopening saver once",
                type(exc).__name__,
            )
            saver = await self._ensure_shared_saver(force_reopen=True)
            graph = self._build_graph(nodes, saver)
            snapshot = await graph.aget_state(config)
        if snapshot.next:
            result_state = await graph.ainvoke(None, config=config)
        else:
            input_state: GraphState = {"query": query}
            if report_id:
                input_state["report_id"] = report_id
            if user_id:
                input_state["user_id"] = user_id
            if force_refresh:
                input_state["force_refresh"] = True
            result_state = await graph.ainvoke(input_state, config=config)

        report = result_state.get("report")
        if not isinstance(report, ResearchReport):
            raise RuntimeError("Pipeline finished without report")
        return report

    async def _open_checkpoint_saver(self) -> tuple[Any, Any]:
        """Open the appropriate checkpoint saver.

        PostgreSQL when *checkpoint_db_url* is configured, SQLite otherwise.
        Both are opened as async context managers with cancellation safety.
        """
        if self._checkpoint_db_url:
            return await self._open_postgres_saver()
        return await self._open_sqlite_saver()

    async def _open_postgres_saver(self) -> tuple[Any, Any]:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        saver_cm = AsyncPostgresSaver.from_conn_string(self._checkpoint_db_url)
        enter_task = asyncio.create_task(saver_cm.__aenter__())
        try:
            saver = await asyncio.shield(enter_task)
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await enter_task
                await asyncio.shield(saver_cm.__aexit__(None, None, None))
            raise
        return saver_cm, saver

    async def _open_sqlite_saver(self) -> tuple[Any, Any]:
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        saver_cm = AsyncSqliteSaver.from_conn_string(self._checkpoint_db_path)
        enter_task = asyncio.create_task(saver_cm.__aenter__())
        try:
            saver = await asyncio.shield(enter_task)
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await enter_task
                await asyncio.shield(saver_cm.__aexit__(None, None, None))
            raise
        return saver_cm, saver

    def _build_graph(self, nodes: PipelineNodes, saver: Any):
        builder = StateGraph(GraphState)
        builder.add_node("raw_cache_lookup", nodes.raw_cache_lookup_node)
        builder.add_node("parse_intent", nodes.parse_intent_node)
        builder.add_node("cache_lookup", nodes.cache_lookup_node)
        builder.add_node("plan_queries", nodes.plan_queries_node)
        builder.add_node("retrieve_and_extract", nodes.retrieve_and_extract_node)
        builder.add_node("merge", nodes.merge_node)
        builder.add_node("analyze", nodes.analyze_node)
        builder.add_node("assemble_report", nodes.assemble_report_node)
        builder.add_node("persist_report", nodes.persist_report_node)

        builder.set_entry_point("raw_cache_lookup")
        builder.add_conditional_edges(
            "raw_cache_lookup",
            self._route_after_cache,
            {
                "cached": END,
                "fetch": "parse_intent",
            },
        )
        builder.add_edge("parse_intent", "cache_lookup")
        builder.add_conditional_edges(
            "cache_lookup",
            self._route_after_cache,
            {
                "cached": END,
                "fetch": "plan_queries",
            },
        )
        builder.add_edge("plan_queries", "retrieve_and_extract")
        builder.add_edge("retrieve_and_extract", "merge")
        builder.add_edge("merge", "analyze")
        builder.add_edge("analyze", "assemble_report")
        builder.add_edge("assemble_report", "persist_report")
        builder.add_edge("persist_report", END)
        return builder.compile(checkpointer=saver, name="ideago_pipeline")

    @staticmethod
    def _route_after_cache(state: GraphState) -> str:
        return "cached" if state.get("is_cache_hit") else "fetch"
