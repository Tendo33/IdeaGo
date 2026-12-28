from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from ideago.api.routes import analyze as analyze_route
from ideago.http.errors import DependencyUnavailableError
from ideago.observability.metrics import metrics as app_metrics


@pytest.mark.asyncio
async def test_start_analysis_rolls_back_when_processing_status_cannot_persist() -> (
    None
):
    user = analyze_route.AuthUser(id="user-1", email="user@example.com")
    request = analyze_route.AnalyzeRequest(query="build a useful app")
    quota_ok = type(
        "Quota",
        (),
        {"allowed": True, "plan_limit": 5, "plan": "daily", "usage_count": 1},
    )()
    cache = type("Cache", (), {})()
    cache.put_status = AsyncMock(
        side_effect=DependencyUnavailableError(
            "report_status_persist_failed",
            dependency="supabase_report_status",
        )
    )
    refund = AsyncMock(return_value=True)
    release = AsyncMock(return_value=None)

    app_metrics.reset()
    with (
        patch(
            "ideago.api.routes.analyze.reserve_processing_report",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "ideago.api.routes.analyze.check_and_increment_quota",
            new=AsyncMock(return_value=quota_ok),
        ),
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.refund_quota_charge",
            new=refund,
        ),
        patch(
            "ideago.api.routes.analyze.release_processing_report",
            new=release,
        ),
        pytest.raises(DependencyUnavailableError),
    ):
        await analyze_route.start_analysis(request, user)

    refund.assert_awaited_once_with(user.id)
    release.assert_awaited_once()
    metrics = app_metrics.snapshot()
    assert metrics["event_counts"]["analysis_status_persist_failed"] == 1
    assert metrics["event_reasons"]["analysis_status_persist_failed"] == {
        "supabase_report_status": 1
    }


@pytest.mark.asyncio
async def test_terminal_status_persist_failure_is_observable_but_non_fatal() -> None:
    cache = type("Cache", (), {})()
    cache.put_status = AsyncMock(
        side_effect=DependencyUnavailableError(
            "report_status_persist_failed",
            dependency="supabase_report_status",
        )
    )

    app_metrics.reset()
    with patch("ideago.api.routes.analyze.get_cache", return_value=cache):
        await analyze_route._persist_terminal_status(
            "report-1",
            "failed",
            "query",
            error_code="PIPELINE_FAILURE",
            message="Pipeline failed. Please retry.",
            user_id="user-1",
        )

    metrics = app_metrics.snapshot()
    assert metrics["event_counts"]["analysis_status_persist_failed"] == 1
    assert metrics["event_reasons"]["analysis_status_persist_failed"] == {
        "terminal_failed": 1
    }


@pytest.mark.asyncio
async def test_langgraph_engine_ten_concurrent_runs_do_not_lock_sqlite(
    tmp_path,
) -> None:
    """10 concurrent runs against one SQLite checkpointer must all succeed without database locked."""
    import asyncio
    from unittest.mock import MagicMock

    from ideago.cache.file_cache import FileCache
    from ideago.models.research import (
        Competitor,
        Intent,
        Platform,
        QueryPlan,
        RawResult,
    )
    from ideago.pipeline.aggregator import AggregationResult, Aggregator
    from ideago.pipeline.extractor import ExtractionOutput, Extractor
    from ideago.pipeline.intent_parser import IntentParser
    from ideago.pipeline.langgraph_engine import LangGraphEngine
    from ideago.pipeline.query_planning import QueryPlanner
    from ideago.sources.registry import SourceRegistry

    class _FastSource:
        @property
        def platform(self) -> Platform:
            return Platform.GITHUB

        @property
        def max_concurrent_queries(self) -> int:
            return 2

        def is_available(self) -> bool:
            return True

        async def search(self, queries: list[str], limit: int = 10, **kw):
            await asyncio.sleep(0.01)
            return [
                RawResult(
                    title="tool",
                    url="https://github.com/org/tool",
                    platform=Platform.GITHUB,
                )
            ]

        async def close(self) -> None:
            return None

    async def _parse(q: str) -> Intent:
        await asyncio.sleep(0.01)
        return Intent(
            keywords_en=[q, "workflow"],
            app_type="desktop",
            target_scenario="Scenario",
            output_language="en",
            cache_key=f"ck-{q}",
        )

    intent_parser = MagicMock(spec=IntentParser)
    intent_parser.parse = AsyncMock(side_effect=_parse)
    intent_parser.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    planner = MagicMock(spec=QueryPlanner)
    planner.plan = AsyncMock(return_value=QueryPlan())
    planner.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    comp = Competitor(
        name="Tool",
        links=["https://github.com/org/tool"],
        one_liner="Tool desc",
        source_platforms=[Platform.GITHUB],
        source_urls=["https://github.com/org/tool"],
        relevance_score=0.8,
    )
    extractor = MagicMock(spec=Extractor)
    extractor.extract_structured = AsyncMock(
        return_value=ExtractionOutput(competitors=[comp])
    )
    extractor.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    aggregator = MagicMock(spec=Aggregator)
    aggregator.analyze = AsyncMock(
        return_value=AggregationResult(
            competitors=[comp],
            market_summary="Summary",
            go_no_go="Go",
        )
    )
    aggregator.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    reg = SourceRegistry()
    reg.register(_FastSource())
    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)

    engine = LangGraphEngine(
        intent_parser=intent_parser,
        query_planner=planner,
        extractor=extractor,
        aggregator=aggregator,
        registry=reg,
        cache=cache,
        checkpoint_db_path=str(tmp_path / "shared_checkpoints.db"),
        source_timeout=5,
        extraction_timeout=5,
        aggregation_timeout=5,
        max_results_per_source=10,
        extractor_max_results_per_source=10,
        source_global_concurrency=3,
    )
    try:
        reports = await asyncio.gather(
            *[
                engine.run(
                    f"concurrent idea {i}",
                    report_id=f"conc-rep-{i}",
                    user_id="user-1",
                    force_refresh=True,
                )
                for i in range(12)
            ]
        )
        assert len(reports) == 12
        assert {r.id for r in reports} == {f"conc-rep-{i}" for i in range(12)}
    finally:
        if hasattr(engine, "close"):
            await engine.close()


@pytest.mark.asyncio
async def test_orphaned_processing_status_fails_fast_without_180s_hang(
    tmp_path,
) -> None:
    """After a server restart, a report with status='processing' but no active slot must heal immediately instead of hanging SSE for 180s."""
    from ideago.api import dependencies as deps
    from ideago.cache.file_cache import FileCache

    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    await cache.put_status(
        "orphan-rep-1",
        "processing",
        "orphaned idea after restart",
        user_id="user-1",
    )
    deps._report_run_registry.clear()
    deps._processing_dedup_registry.clear()
    deps._pipeline_task_registry.clear()

    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=cache),
        patch("ideago.api.dependencies.get_cache", return_value=cache),
        patch(
            "ideago.api.routes.analyze.is_processing_report",
            new=AsyncMock(return_value=False),
        ),
    ):
        events = []
        async for item in analyze_route._stream_events("orphan-rep-1"):
            events.append(item)

    assert len(events) == 1
    assert events[0]["event"] == "error"
    assert "PIPELINE_PROCESSING_STALE" in events[0]["data"]
    healed_status = await cache.get_status("orphan-rep-1")
    assert healed_status is not None
    assert healed_status["status"] == "failed"
    assert healed_status["error_code"] == "PIPELINE_PROCESSING_STALE"


@pytest.mark.asyncio
async def test_l1_raw_query_fast_cache_skips_intent_llm(tmp_path) -> None:
    """Normalized repeat query must hit L1 fast-cache with 0 LLM calls."""
    from unittest.mock import MagicMock

    from ideago.cache.file_cache import FileCache
    from ideago.models.research import Competitor, Intent, Platform, ResearchReport
    from ideago.pipeline.aggregator import Aggregator
    from ideago.pipeline.extractor import Extractor
    from ideago.pipeline.intent_parser import IntentParser
    from ideago.pipeline.langgraph_engine import LangGraphEngine
    from ideago.pipeline.query_planning import QueryPlanner
    from ideago.sources.registry import SourceRegistry

    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    stored = ResearchReport(
        query="Claude Code desktop GUI",
        intent=Intent(
            keywords_en=["claude code gui"],
            app_type="desktop",
            target_scenario="Desktop GUI",
            cache_key="semantic-ck-1",
        ),
        competitors=[
            Competitor(
                name="DeskTool",
                links=["https://github.com/org/desk"],
                one_liner="Desktop GUI",
                source_platforms=[Platform.GITHUB],
                source_urls=["https://github.com/org/desk"],
            )
        ],
    )
    await cache.put(stored, user_id="user-1")

    intent_parser = MagicMock(spec=IntentParser)
    intent_parser.parse = AsyncMock(
        side_effect=AssertionError("Intent LLM must not run on L1 query cache hit")
    )
    engine = LangGraphEngine(
        intent_parser=intent_parser,
        query_planner=MagicMock(spec=QueryPlanner),
        extractor=MagicMock(spec=Extractor),
        aggregator=MagicMock(spec=Aggregator),
        registry=SourceRegistry(),
        cache=cache,
        checkpoint_db_path=str(tmp_path / "ckpt.db"),
        source_timeout=5,
        extraction_timeout=5,
        aggregation_timeout=5,
        max_results_per_source=10,
        extractor_max_results_per_source=10,
        source_global_concurrency=3,
    )
    try:
        hit = await engine.run(
            "  claude code   DESKTOP gui  ",
            report_id="new-req-id",
            user_id="user-1",
            force_refresh=False,
        )
        assert hit.id == "new-req-id"
        assert intent_parser.parse.await_count == 0
    finally:
        await engine.close()


@pytest.mark.asyncio
async def test_single_hop_intent_and_plan_avoids_second_llm_roundtrip(tmp_path) -> None:
    """Real IntentParser + QueryPlanner in LangGraphEngine must plan in 1 LLM call, not 2."""
    from unittest.mock import MagicMock

    from ideago.cache.file_cache import FileCache
    from ideago.llm.chat_model import ChatModelClient
    from ideago.pipeline.aggregator import AggregationResult, Aggregator
    from ideago.pipeline.extractor import Extractor
    from ideago.pipeline.intent_parser import IntentParser
    from ideago.pipeline.langgraph_engine import LangGraphEngine
    from ideago.pipeline.query_planning import QueryPlanner
    from ideago.sources.registry import SourceRegistry

    llm = MagicMock(spec=ChatModelClient)
    llm.invoke_json_with_meta = AsyncMock(
        return_value=(
            {
                "keywords_en": ["claude code gui", "visual ide"],
                "keywords_zh": [],
                "exact_entities": ["Claude Code"],
                "comparison_anchors": ["Cursor"],
                "search_goal": "find_direct_competitors",
                "output_language": "en",
                "app_type": "desktop",
                "target_scenario": "Visual desktop client for Claude Code",
                "query_groups": [
                    {
                        "family": "competitor_discovery",
                        "anchor_terms": ["Claude Code"],
                        "comparison_anchors": ["Cursor"],
                        "rewritten_queries": [
                            {
                                "query": '"Claude Code" desktop gui',
                                "family": "competitor_discovery",
                                "purpose": "Find direct GUI wrappers",
                            }
                        ],
                    }
                ],
            },
            {"llm_calls": 1, "tokens_prompt": 100, "tokens_completion": 80},
        )
    )
    aggregator = MagicMock(spec=Aggregator)
    aggregator.analyze = AsyncMock(
        return_value=AggregationResult(
            competitors=[],
            market_summary="Summary",
            go_no_go="Caution",
        )
    )
    aggregator.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    engine = LangGraphEngine(
        intent_parser=IntentParser(llm),
        query_planner=QueryPlanner(llm),
        extractor=MagicMock(spec=Extractor),
        aggregator=aggregator,
        registry=SourceRegistry(),
        cache=FileCache(str(tmp_path / "cache"), ttl_hours=24),
        checkpoint_db_path=str(tmp_path / "ckpt.db"),
        source_timeout=5,
        extraction_timeout=5,
        aggregation_timeout=5,
        max_results_per_source=10,
        extractor_max_results_per_source=10,
        source_global_concurrency=3,
    )
    try:
        await engine.run(
            "Build a Claude Code desktop client like Cursor",
            force_refresh=True,
        )
        # Only 1 call to llm (IntentParser single-hop; QueryPlanner uses embedded/deterministic plan without 2nd LLM hop)
        assert llm.invoke_json_with_meta.await_count == 1
    finally:
        await engine.close()


@pytest.mark.asyncio
async def test_streaming_source_extraction_starts_before_slow_source_finishes(
    tmp_path,
) -> None:
    """Fast source must complete LLM extraction while slow source is still fetching."""
    import asyncio
    from unittest.mock import MagicMock

    from ideago.cache.file_cache import FileCache
    from ideago.models.research import (
        Competitor,
        Intent,
        Platform,
        QueryPlan,
        RawResult,
    )
    from ideago.pipeline.aggregator import AggregationResult, Aggregator
    from ideago.pipeline.extractor import ExtractionOutput, Extractor
    from ideago.pipeline.intent_parser import IntentParser
    from ideago.pipeline.langgraph_engine import LangGraphEngine
    from ideago.pipeline.query_planning import QueryPlanner
    from ideago.sources.registry import SourceRegistry

    timeline: list[str] = []
    fast_extracted_event = asyncio.Event()

    class _FastGitHubSource:
        @property
        def platform(self) -> Platform:
            return Platform.GITHUB

        @property
        def max_concurrent_queries(self) -> int:
            return 2

        def is_available(self) -> bool:
            return True

        async def search(self, queries: list[str], limit: int = 10, **kw):
            timeline.append("github_fetch_done")
            return [
                RawResult(
                    title="gh-tool",
                    url="https://github.com/org/gh-tool",
                    platform=Platform.GITHUB,
                )
            ]

        async def close(self) -> None:
            return None

    class _SlowHNSource:
        @property
        def platform(self) -> Platform:
            return Platform.HACKERNEWS

        @property
        def max_concurrent_queries(self) -> int:
            return 2

        def is_available(self) -> bool:
            return True

        async def search(self, queries: list[str], limit: int = 10, **kw):
            import contextlib

            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(fast_extracted_event.wait(), timeout=0.15)
            timeline.append("hn_fetch_done")
            return [
                RawResult(
                    title="hn-post",
                    url="https://news.ycombinator.com/item?id=1",
                    platform=Platform.HACKERNEWS,
                )
            ]

        async def close(self) -> None:
            return None

    intent_parser = MagicMock(spec=IntentParser)
    intent_parser.parse = AsyncMock(
        return_value=Intent(
            keywords_en=["claude code gui"],
            app_type="desktop",
            target_scenario="Desktop GUI",
            cache_key="stream-ck",
        )
    )
    intent_parser.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    planner = MagicMock(spec=QueryPlanner)
    planner.plan = AsyncMock(return_value=QueryPlan())
    planner.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    async def _extract(
        raw_results: list[RawResult], intent: Intent
    ) -> ExtractionOutput:
        plat = raw_results[0].platform
        timeline.append(f"{plat.value}_extract_done")
        if plat == Platform.GITHUB:
            fast_extracted_event.set()
        return ExtractionOutput(
            competitors=[
                Competitor(
                    name=f"Comp-{plat.value}",
                    links=[raw_results[0].url],
                    one_liner="Desc",
                    source_platforms=[plat],
                    source_urls=[raw_results[0].url],
                )
            ]
        )

    extractor = MagicMock(spec=Extractor)
    extractor.extract_structured = AsyncMock(side_effect=_extract)
    extractor.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    aggregator = MagicMock(spec=Aggregator)
    aggregator.analyze = AsyncMock(
        return_value=AggregationResult(
            competitors=[],
            market_summary="Summary",
            go_no_go="Go",
        )
    )
    aggregator.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    reg = SourceRegistry()
    reg.register(_FastGitHubSource())
    reg.register(_SlowHNSource())

    engine = LangGraphEngine(
        intent_parser=intent_parser,
        query_planner=planner,
        extractor=extractor,
        aggregator=aggregator,
        registry=reg,
        cache=FileCache(str(tmp_path / "cache"), ttl_hours=24),
        checkpoint_db_path=str(tmp_path / "ckpt.db"),
        source_timeout=5,
        extraction_timeout=5,
        aggregation_timeout=5,
        max_results_per_source=10,
        extractor_max_results_per_source=10,
        source_global_concurrency=3,
    )
    try:
        await engine.run("Claude Code desktop GUI", force_refresh=True)
        assert timeline.index("github_extract_done") < timeline.index("hn_fetch_done")
    finally:
        await engine.close()


@pytest.mark.asyncio
async def test_get_report_and_export_use_single_reports_table_roundtrip(
    tmp_path,
) -> None:
    """GET /reports/{id} and /export must authorize + fetch in 1 get_by_id query, preserving fail-close."""
    from ideago.api.errors import AppError
    from ideago.api.routes import reports as reports_route
    from ideago.auth.models import AuthUser
    from ideago.cache.file_cache import FileCache
    from ideago.models.research import Competitor, Intent, Platform, ResearchReport

    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report = ResearchReport(
        query="Single roundtrip test",
        intent=Intent(
            keywords_en=["test"],
            app_type="web",
            target_scenario="Test",
            cache_key="sr-ck",
        ),
        competitors=[
            Competitor(
                name="CompA",
                links=["https://example.com/a"],
                one_liner="One liner",
                source_platforms=[Platform.GITHUB],
                source_urls=["https://example.com/a"],
            )
        ],
    )
    await cache.put(report, user_id="owner-1")

    owner_user = AuthUser(id="owner-1", email="owner@example.com")
    intruder_user = AuthUser(id="intruder-2", email="intruder@example.com")
    empty_user = AuthUser(id="", email="")

    with (
        patch("ideago.api.routes.reports.get_cache", return_value=cache),
        patch.object(
            cache,
            "get_report_user_id",
            side_effect=AssertionError(
                "Separate get_report_user_id roundtrip must not be called on completed report read/export"
            ),
        ),
    ):
        detail = await reports_route.get_report(report.id, user=owner_user)
        assert detail.id == report.id  # type: ignore[union-attr]
        exported = await reports_route.export_report(report.id, user=owner_user)
        assert exported.status_code == 200

        with pytest.raises(AppError) as exc_intruder:
            await reports_route.get_report(report.id, user=intruder_user)
        assert exc_intruder.value.status_code == 404

        with pytest.raises(AppError) as exc_empty:
            await reports_route.get_report(report.id, user=empty_user)
        assert exc_empty.value.status_code == 404


@pytest.mark.asyncio
async def test_file_cache_in_memory_index_avoids_disk_reparse_on_hot_reads(
    tmp_path,
) -> None:
    """FileCache must serve repeated index lookups from mtime-validated memory cache without re-parsing _index.json."""
    import json

    from ideago.cache.file_cache import FileCache
    from ideago.models.research import Intent, ResearchReport

    cache = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    report = ResearchReport(
        query="Memory index test",
        intent=Intent(
            keywords_en=["mem"],
            app_type="web",
            target_scenario="Test",
            cache_key="mem-ck",
        ),
    )
    await cache.put(report, user_id="user-1")

    # Warm the index once, then verify subsequent list_reports / get_report_user_id do not call json.loads on _index.json
    await cache.list_reports(user_id="user-1")
    real_loads = json.loads
    loads_calls = 0

    def counting_loads(s, *a, **kw):
        nonlocal loads_calls
        loads_calls += 1
        return real_loads(s, *a, **kw)

    with patch("ideago.cache.file_cache.json.loads", side_effect=counting_loads):
        items, _, total = await cache.list_reports(user_id="user-1")
        owner = await cache.get_report_user_id(report.id)
        assert total == 1
        assert len(items) == 1
        assert owner == "user-1"
        assert loads_calls == 0


@pytest.mark.asyncio
async def test_single_hop_intent_defers_to_query_planner_llm_when_query_groups_omitted(
    tmp_path,
) -> None:
    """If IntentParser LLM omits query_groups, QueryPlanner LLM must still run instead of silently degrading to static templates."""
    from unittest.mock import MagicMock

    from ideago.cache.file_cache import FileCache
    from ideago.llm.chat_model import ChatModelClient
    from ideago.pipeline.aggregator import AggregationResult, Aggregator
    from ideago.pipeline.extractor import Extractor
    from ideago.pipeline.intent_parser import IntentParser
    from ideago.pipeline.langgraph_engine import LangGraphEngine
    from ideago.pipeline.query_planning import QueryPlanner
    from ideago.sources.registry import SourceRegistry

    llm = MagicMock(spec=ChatModelClient)
    llm.invoke_json_with_meta = AsyncMock(
        side_effect=[
            (
                {
                    "keywords_en": ["claude code gui"],
                    "keywords_zh": [],
                    "exact_entities": ["Claude Code"],
                    "comparison_anchors": [],
                    "search_goal": "find_direct_competitors",
                    "output_language": "en",
                    "app_type": "desktop",
                    "target_scenario": "Desktop client for Claude Code",
                },
                {"llm_calls": 1, "tokens_prompt": 80, "tokens_completion": 40},
            ),
            (
                {
                    "query_groups": [
                        {
                            "family": "competitor_discovery",
                            "anchor_terms": ["Claude Code"],
                            "comparison_anchors": [],
                            "rewritten_queries": [
                                {
                                    "query": '"Claude Code" gui client',
                                    "family": "competitor_discovery",
                                    "purpose": "Second-hop planner rewrite",
                                }
                            ],
                        }
                    ]
                },
                {"llm_calls": 1, "tokens_prompt": 90, "tokens_completion": 50},
            ),
        ]
    )
    aggregator = MagicMock(spec=Aggregator)
    aggregator.analyze = AsyncMock(
        return_value=AggregationResult(
            competitors=[],
            market_summary="Summary",
            go_no_go="Caution",
        )
    )
    aggregator.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    engine = LangGraphEngine(
        intent_parser=IntentParser(llm),
        query_planner=QueryPlanner(llm),
        extractor=MagicMock(spec=Extractor),
        aggregator=aggregator,
        registry=SourceRegistry(),
        cache=FileCache(str(tmp_path / "cache"), ttl_hours=24),
        checkpoint_db_path=str(tmp_path / "ckpt.db"),
        source_timeout=5,
        extraction_timeout=5,
        aggregation_timeout=5,
        max_results_per_source=10,
        extractor_max_results_per_source=10,
        source_global_concurrency=3,
    )
    try:
        report = await engine.run("Claude Code desktop client", force_refresh=True)
        assert llm.invoke_json_with_meta.await_count == 2
        assert report.cost_breakdown.llm_calls == 2
    finally:
        await engine.close()


@pytest.mark.asyncio
async def test_supabase_get_by_query_casefold_whitespace_adr007_and_tenant_expiry() -> (
    None
):
    """Supabase get_by_query must match case/whitespace variations, isolate empty user_id, filter expires_at, and raise DependencyUnavailableError on non-200."""
    import httpx

    from ideago.cache.supabase_cache import SupabaseReportRepository
    from ideago.http.errors import DependencyUnavailableError
    from ideago.models.research import Intent, ResearchReport

    repo = SupabaseReportRepository()
    stored_report = ResearchReport(
        id="supa-rep-1",
        query="Claude Code   desktop GUI",
        intent=Intent(
            keywords_en=["claude code"],
            app_type="desktop",
            target_scenario="Desktop GUI",
            cache_key="supa-ck-1",
        ),
    )

    captured_params: list[dict[str, str]] = []

    async def fake_rest_ok(method: str, table: str, **kwargs):
        captured_params.append(dict(kwargs.get("params") or {}))
        return httpx.Response(
            200,
            json=[
                {
                    "query": "Claude Code desktop GUI extra words",
                    "report_data": stored_report.model_dump(mode="json"),
                },
                {
                    "query": "Claude Code   desktop GUI",
                    "report_data": stored_report.model_dump(mode="json"),
                },
            ],
        )

    with patch("ideago.cache.supabase_cache.supabase.rest", side_effect=fake_rest_ok):
        hit = await repo.get_by_query("  claude code   DESKTOP gui  ", user_id="u-1")
        assert hit is not None
        assert hit.id == "supa-rep-1"
        assert captured_params[0]["user_id"] == "eq.u-1"
        assert captured_params[0]["query"] == "ilike.*claude*code*desktop*gui*"
        assert captured_params[0]["or"].startswith("(expires_at.is.null,expires_at.gt.")

        await repo.get_by_query("Claude Code (desktop, *gui*)", user_id="")
        assert captured_params[1]["user_id"] == "is.null"
        assert (
            captured_params[1]["query"] == r"ilike.*claude*code*\(desktop\,*\*gui\*\)*"
        )

    with (
        patch(
            "ideago.cache.supabase_cache.supabase.rest",
            return_value=httpx.Response(503),
        ),
        pytest.raises(DependencyUnavailableError),
    ):
        await repo.get_by_query("Claude Code desktop GUI", user_id="u-1")


@pytest.mark.asyncio
async def test_file_cache_preserves_owned_bookmarks_and_isolates_anonymous_lookups(
    tmp_path,
) -> None:
    """Owned report bookmarks must not 404 after another report with same cache_key is saved, and user_id='' must not leak owned reports."""
    from ideago.api.routes import analyze as analyze_route
    from ideago.api.schemas import AnalyzeRequest
    from ideago.auth.models import AuthUser
    from ideago.cache.file_cache import FileCache
    from ideago.models.research import Intent, ResearchReport

    fc = FileCache(str(tmp_path / "cache"), ttl_hours=24)
    r1 = ResearchReport(
        id="orig-1",
        query="My SaaS Idea",
        intent=Intent(
            keywords_en=["saas"],
            app_type="web",
            target_scenario="s",
            cache_key="ck1",
        ),
    )
    await fc.put(r1, user_id="u1")

    # Anonymous caller (user_id="") must NOT read u1's private report
    assert await fc.get("ck1", user_id="") is None
    assert await fc.get_by_query("My SaaS Idea", user_id="") is None

    # Saving a second report id with same cache_key for u1 must NOT break orig-1 bookmark
    r2 = r1.model_copy(update={"id": "new-2"})
    await fc.put(r2, user_id="u1")
    assert await fc.get_by_id("orig-1", user_id="u1") is not None
    assert await fc.get_by_id("new-2", user_id="u1") is not None

    # POST /analyze on a repeat query fast-returns the existing cached report id without charging quota or duplicating rows
    with (
        patch("ideago.api.routes.analyze.get_cache", return_value=fc),
        patch(
            "ideago.api.routes.analyze.check_and_increment_quota",
            side_effect=AssertionError("Quota must not be charged on L1 fast hit"),
        ),
    ):
        resp = await analyze_route.start_analysis(
            AnalyzeRequest(query="  my   SAAS idea "),
            user=AuthUser(id="u1", email="u1@example.com"),
        )
        assert resp.report_id in {"orig-1", "new-2"}


@pytest.mark.asyncio
async def test_postgres_saver_reopens_once_when_cached_connection_breaks(
    tmp_path,
) -> None:
    """If a cached Postgres checkpoint connection drops while idle, LangGraphEngine must reopen it transparently."""
    from unittest.mock import MagicMock

    from ideago.cache.file_cache import FileCache
    from ideago.models.research import Intent
    from ideago.pipeline.aggregator import AggregationResult, Aggregator
    from ideago.pipeline.extractor import Extractor
    from ideago.pipeline.intent_parser import IntentParser
    from ideago.pipeline.langgraph_engine import LangGraphEngine
    from ideago.pipeline.query_planning import QueryPlanner, build_query_plan
    from ideago.sources.registry import SourceRegistry

    intent = Intent(
        keywords_en=["pg"],
        app_type="web",
        target_scenario="pg test",
        cache_key="pg-ck",
    )
    ip = MagicMock(spec=IntentParser)
    ip.parse = AsyncMock(return_value=intent)
    ip.pop_llm_metrics_for_current_task = MagicMock(return_value={})
    ip.pop_query_plan_for_current_task = MagicMock(
        return_value=build_query_plan(intent)
    )
    agg = MagicMock(spec=Aggregator)
    agg.analyze = AsyncMock(
        return_value=AggregationResult(
            competitors=[], market_summary="ok", go_no_go="go"
        )
    )
    agg.pop_llm_metrics_for_current_task = MagicMock(return_value={})

    engine = LangGraphEngine(
        intent_parser=ip,
        query_planner=MagicMock(spec=QueryPlanner),
        extractor=MagicMock(spec=Extractor),
        aggregator=agg,
        registry=SourceRegistry(),
        cache=FileCache(str(tmp_path / "cache"), ttl_hours=24),
        checkpoint_db_path=str(tmp_path / "ckpt.db"),
        checkpoint_db_url="postgresql://fake/db",
        source_timeout=5,
        extraction_timeout=5,
        aggregation_timeout=5,
        max_results_per_source=10,
        extractor_max_results_per_source=10,
        source_global_concurrency=3,
    )
    open_calls = 0

    async def fake_open_pg():
        nonlocal open_calls
        open_calls += 1
        return await engine._open_sqlite_saver()

    with patch.object(engine, "_open_postgres_saver", side_effect=fake_open_pg):
        try:
            first_saver = await engine._ensure_shared_saver()
            assert open_calls == 1
            # Simulate idle Postgres connection closing after initial setup
            first_saver.conn = type(
                "BrokenConn", (), {"closed": True, "broken": False}
            )()
            await engine._ensure_shared_saver()
            assert open_calls == 2
        finally:
            await engine.close()
