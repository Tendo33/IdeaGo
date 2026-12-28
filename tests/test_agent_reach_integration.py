"""Unit tests for Agent Reach Cloud client, sources, Reddit fallback, and zh gating."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from ideago.api.routes import reports as reports_route
from ideago.config.settings import Settings
from ideago.models.research import (
    Competitor,
    EvidenceCategory,
    EvidenceItem,
    EvidenceSummary,
    Intent,
    PainSignal,
    Platform,
    RawResult,
    ResearchReport,
    SourceResult,
    SourceStatus,
    canonical_url_identity,
    infer_platform_from_url,
)
from ideago.pipeline.merger import merge_competitors
from ideago.pipeline.nodes import PipelineNodes
from ideago.pipeline.nodes_confidence import (
    build_confidence_metrics,
    dedupe_evidence_items,
)
from ideago.pipeline.nodes_orchestration import (
    build_orchestrated_queries,
    is_chinese_intent,
)
from ideago.pipeline.pre_filter import filter_raw_results, quality_score
from ideago.pipeline.query_builder import build_queries
from ideago.pipeline.query_planning import build_query_plan
from ideago.sources.agent_reach_client import (
    AgentReachCloudClient,
    build_idempotency_key,
)
from ideago.sources.bilibili_source import BilibiliSource
from ideago.sources.errors import SourceSearchError
from ideago.sources.query import ResolvedQuery
from ideago.sources.reddit_source import RedditSource
from ideago.sources.registry import SourceRegistry
from ideago.sources.x_source import XSource
from ideago.sources.xiaohongshu_source import XiaohongshuSource


@pytest.mark.asyncio
async def test_agent_reach_client_unconfigured_makes_no_requests() -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(500)

    client = AgentReachCloudClient(
        api_key="",
        transport=httpx.MockTransport(handler),
    )
    results = await client.search_platform(
        platform=Platform.XIAOHONGSHU,
        upstream_platform="xiaohongshu",
        resolved_query=ResolvedQuery(text="笔记 避坑", family="pain_discovery"),
    )
    await client.close()
    assert results == []
    assert called is False


@pytest.mark.asyncio
async def test_agent_reach_client_200_ok_parses_results_and_redacts_secrets() -> None:
    secret = "ar_live_super_secret_token_999"
    seen_Bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/search"
        assert request.headers["Authorization"] == f"Bearer {secret}"
        payload = json.loads(request.content.decode("utf-8"))
        seen_Bodies.append(payload)
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "usage": {"charged_usd": 0.035, "cached": False},
                "results": [
                    {
                        "title": "某笔记 App 真实<b>避坑</b> &amp; 吐槽",
                        "snippet": "同步太慢了，会员还涨价",
                        "url": "https://www.xiaohongshu.com/explore/6afd6416000000002a00ddae",
                        "author": {"name": "效率控", "handle": "xhs_101"},
                        "published_at": "2026-12-20T08:30:00Z",
                        "metrics": {
                            "likes": 420,
                            "comments": 65,
                            "collects": 310,
                        },
                        "ref": "e1",
                    }
                ],
            },
        )

    client = AgentReachCloudClient(
        api_key=secret,
        transport=httpx.MockTransport(handler),
    )
    diagnostics: dict[str, Any] = {}
    results = await client.search_platform(
        platform=Platform.XIAOHONGSHU,
        upstream_platform="xiaohongshu",
        resolved_query=ResolvedQuery(text="笔记软件 避坑", family="pain_discovery"),
        limit=5,
        diagnostics=diagnostics,
    )
    await client.close()
    await client.close()  # idempotent double close

    assert len(seen_Bodies) == 1
    assert seen_Bodies[0]["platforms"] == ["xiaohongshu"]
    assert seen_Bodies[0]["idempotency_key"].startswith("ideago-xiaohongshu-")
    assert len(results) == 1
    first = results[0]
    assert first.platform == Platform.XIAOHONGSHU
    assert first.title == "某笔记 App 真实 避坑 & 吐槽"
    assert first.raw_data["like_count"] == 420
    assert first.raw_data["collect_count"] == 310
    assert first.raw_data["comment_count"] == 65
    assert first.raw_data["freshness_timestamp"] == "2026-12-20T08:30:00Z"
    assert first.raw_data["query_family"] == "pain_discovery"
    assert secret not in json.dumps(first.model_dump(mode="json"))
    assert diagnostics["agent_reach_charged_usd"] == pytest.approx(0.035)


@pytest.mark.asyncio
async def test_agent_reach_client_202_polls_task_without_reposting_search() -> None:
    search_calls = 0
    poll_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal search_calls, poll_calls
        if request.url.path == "/v1/search":
            search_calls += 1
            return httpx.Response(
                202,
                json={
                    "status": "queued",
                    "task_ref": "task:9b2f7c1e-1111-2222-3333-444455556666",
                },
            )
        if request.url.path == "/v1/tasks/9b2f7c1e-1111-2222-3333-444455556666":
            poll_calls += 1
            assert "wait_seconds=" in str(request.url)
            if poll_calls == 1:
                return httpx.Response(
                    202,
                    json={
                        "status": "running",
                        "task_ref": "task:9b2f7c1e-1111-2222-3333-444455556666",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "usage": {"charged_usd": 0.005, "cached": True},
                    "results": [
                        {
                            "title": "2026 笔记工具深度横评",
                            "description": "实测五款双链笔记优缺点",
                            "url": "https://www.bilibili.com/video/BV1xx411c7mD",
                            "play_count": 58000,
                            "like_count": 2100,
                            "comment_count": 340,
                            "pubdate": 1766000000,
                        }
                    ],
                },
            )
        return httpx.Response(404)

    client = AgentReachCloudClient(
        api_key="ar_test_key",
        timeout=10,
        poll_wait_seconds=5,
        transport=httpx.MockTransport(handler),
    )
    diagnostics: dict[str, Any] = {}
    results = await client.search_platform(
        platform=Platform.BILIBILI,
        upstream_platform="bilibili",
        resolved_query=ResolvedQuery(
            text="双链笔记 横评", family="discussion_discovery"
        ),
        diagnostics=diagnostics,
    )
    await client.close()

    assert search_calls == 1
    assert poll_calls == 2
    assert len(results) == 1
    assert results[0].platform == Platform.BILIBILI
    assert results[0].raw_data["view_count"] == 58000
    assert diagnostics["agent_reach_cache_hit"] is True


@pytest.mark.asyncio
async def test_agent_reach_client_empty_and_failed_terminal_statuses() -> None:
    secret = "ar_secret_dont_leak_me"

    def empty_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "empty", "results": []})

    client_empty = AgentReachCloudClient(
        api_key=secret,
        transport=httpx.MockTransport(empty_handler),
    )
    assert (
        await client_empty.search_platform(
            platform=Platform.X,
            upstream_platform="x",
            resolved_query=ResolvedQuery(text="rare query", family="pain_discovery"),
        )
        == []
    )
    await client_empty.close()

    def failed_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "failed",
                "error": {
                    "code": "UPSTREAM_BLOCKED",
                    "message": f"Upstream rejected key {secret}",
                },
            },
        )

    client_failed = AgentReachCloudClient(
        api_key=secret,
        transport=httpx.MockTransport(failed_handler),
    )
    diagnostics: dict[str, Any] = {}
    with pytest.raises(SourceSearchError) as exc_info:
        await client_failed.search_platform(
            platform=Platform.X,
            upstream_platform="x",
            resolved_query=ResolvedQuery(text="broken", family="pain_discovery"),
            diagnostics=diagnostics,
        )
    await client_failed.close()

    assert secret not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)
    assert diagnostics["agent_reach_terminal_status"] == "failed"


@pytest.mark.asyncio
async def test_agent_reach_client_transient_retry_reuses_same_idempotency_key() -> None:
    seen_keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        seen_keys.append(payload["idempotency_key"])
        if len(seen_keys) == 1:
            return httpx.Response(
                503, json={"error": {"message": "temporary overload"}}
            )
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "results": [
                    {
                        "snippet": "Switched away from tool X because sync kept breaking",
                        "url": "https://x.com/builder/status/1899999999",
                        "likes": 88,
                    }
                ],
            },
        )

    client = AgentReachCloudClient(
        api_key="ar_test_retry",
        timeout=10,
        transport=httpx.MockTransport(handler),
    )
    results = await client.search_platform(
        platform=Platform.X,
        upstream_platform="x",
        resolved_query=ResolvedQuery(
            text="switched from tool X", family="alternative_discovery"
        ),
    )
    await client.close()

    assert len(seen_keys) == 2
    assert seen_keys[0] == seen_keys[1]
    assert len(results) == 1
    assert results[0].title.startswith("Switched away from tool X")
    assert build_idempotency_key(
        upstream_platform="x", query="a", limit=10, scope="s1"
    ) != build_idempotency_key(upstream_platform="x", query="b", limit=10, scope="s1")


@pytest.mark.asyncio
async def test_agent_reach_client_poll_timeout_raises_timeout_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/search":
            return httpx.Response(
                202, json={"status": "queued", "task_ref": "task:slow-1"}
            )
        return httpx.Response(
            202, json={"status": "running", "task_ref": "task:slow-1"}
        )

    client = AgentReachCloudClient(
        api_key="ar_timeout",
        timeout=1,
        poll_wait_seconds=1,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(TimeoutError):
        await client.search_platform(
            platform=Platform.X,
            upstream_platform="x",
            resolved_query=ResolvedQuery(text="slow", family="pain_discovery"),
        )
    await client.close()


def test_agent_reach_sources_respect_enabled_platforms_setting() -> None:
    settings = Settings(_env_file=None, agent_reach_enabled_platforms="bilibili, x")
    enabled = settings.get_agent_reach_enabled_platforms()
    assert enabled == {"bilibili", "x"}

    client = AgentReachCloudClient(api_key="ar_key")
    xhs = XiaohongshuSource(client=client, enabled="xiaohongshu" in enabled)
    bili = BilibiliSource(client=client, enabled="bilibili" in enabled)
    x_src = XSource(client=client, enabled="x" in enabled)

    assert xhs.is_available() is False
    assert bili.is_available() is True
    assert x_src.is_available() is True


@pytest.mark.asyncio
async def test_reddit_source_falls_back_to_agent_reach_when_oauth_missing_or_throttled() -> (
    None
):
    def cloud_handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["platforms"] == ["reddit"]
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "results": [
                    {
                        "title": "Why I migrated off Notion to Obsidian",
                        "snippet": "Offline speed mattered most.",
                        "url": "https://www.reddit.com/r/productivity/comments/xyz987/why_i_migrated/",
                        "score": 310,
                        "comments": 94,
                    }
                ],
            },
        )

    cloud_client = AgentReachCloudClient(
        api_key="ar_reddit_key",
        transport=httpx.MockTransport(cloud_handler),
    )

    # Case 1: OAuth credentials missing -> uses Agent Reach Cloud directly
    reddit_no_oauth = RedditSource(
        client_id="",
        client_secret="",
        agent_reach_client=cloud_client,
        enable_agent_reach_fallback=True,
    )
    assert reddit_no_oauth.is_available() is True
    diag_missing: dict[str, Any] = {}
    res_missing = await reddit_no_oauth.search(
        ["notion alternative", "obsidian migration"],
        diagnostics=diag_missing,
    )
    assert len(res_missing) == 1  # deduplicated by extracted post_id "xyz987"
    assert res_missing[0].platform == Platform.REDDIT
    assert res_missing[0].raw_data["post_id"] == "xyz987"
    assert res_missing[0].raw_data["subreddit"] == "productivity"
    assert res_missing[0].raw_data["auth_mode"] == "agent_reach_fallback"
    assert diag_missing["used_agent_reach_fallback"] is True
    assert diag_missing["fallback_reason"] == "missing_credentials"

    # Case 2: OAuth configured, but returns 429 -> falls back seamlessly
    reddit_throttled = RedditSource(
        client_id="cid",
        client_secret="csec",
        agent_reach_client=cloud_client,
        enable_agent_reach_fallback=True,
    )
    reddit_throttled._ensure_token = AsyncMock(return_value="oauth-tok")  # type: ignore[method-assign]
    reddit_throttled._client.get = AsyncMock(  # type: ignore[method-assign]
        return_value=httpx.Response(429, json={"message": "Too Many Requests"})
    )
    diag_429: dict[str, Any] = {}
    res_429 = await reddit_throttled.search(["notion pain"], diagnostics=diag_429)
    assert len(res_429) == 1
    assert diag_429["used_agent_reach_fallback"] is True
    assert diag_429["fallback_reason"] == "oauth_status_429"
    await reddit_no_oauth.close()
    await reddit_throttled.close()


@pytest.mark.asyncio
async def test_language_gating_skips_chinese_sources_for_english_intent() -> None:
    en_intent = Intent(
        keywords_en=["kubernetes", "cost", "analyzer"],
        keywords_zh=[],
        app_type="cli",
        target_scenario="Analyze Kubernetes cluster spend from terminal",
        output_language="en",
    )
    zh_intent = Intent(
        keywords_en=["ai", "meeting", "notes"],
        keywords_zh=["会议纪要", "录音转写"],
        app_type="web",
        target_scenario="自动整理飞书与腾讯会议纪要",
        output_language="zh",
    )
    assert is_chinese_intent(en_intent) is False
    assert is_chinese_intent(zh_intent) is True

    settings = Settings(_env_file=None)
    caps = settings.get_source_query_caps()
    weights = settings.get_query_family_default_weights()
    profiles = settings.get_orchestration_profiles()

    for zh_platform in (Platform.XIAOHONGSHU, Platform.BILIBILI):
        queries_en, meta_en = build_orchestrated_queries(
            platform=zh_platform,
            intent=en_intent,
            query_plan=build_query_plan(en_intent),
            source_query_caps=caps,
            family_default_weights=weights,
            orchestration_profiles=profiles,
        )
        assert queries_en == []
        assert meta_en["skipped_reason"] == "non_zh_intent"

    x_queries_en, x_meta_en = build_orchestrated_queries(
        platform=Platform.X,
        intent=en_intent,
        query_plan=build_query_plan(en_intent),
        source_query_caps=caps,
        family_default_weights=weights,
        orchestration_profiles=profiles,
    )
    assert 1 <= len(x_queries_en) <= 3
    assert "skipped_reason" not in x_meta_en

    xhs_queries_zh, _ = build_orchestrated_queries(
        platform=Platform.XIAOHONGSHU,
        intent=zh_intent,
        query_plan=build_query_plan(zh_intent),
        source_query_caps=caps,
        family_default_weights=weights,
        orchestration_profiles=profiles,
    )
    bili_queries_zh, _ = build_orchestrated_queries(
        platform=Platform.BILIBILI,
        intent=zh_intent,
        query_plan=build_query_plan(zh_intent),
        source_query_caps=caps,
        family_default_weights=weights,
        orchestration_profiles=profiles,
    )
    assert 1 <= len(xhs_queries_zh) <= 2
    assert 1 <= len(bili_queries_zh) <= 3
    assert all(any("\u4e00" <= ch <= "\u9fff" for ch in q) for q in xhs_queries_zh)
    assert all(any("\u4e00" <= ch <= "\u9fff" for ch in q) for q in bili_queries_zh)
    assert build_queries(Platform.X, en_intent)

    # Verify PipelineNodes.retrieve_and_extract_node makes 0 network calls to skipped zh sources
    network_hits: list[str] = []

    def fail_if_zh_called(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        for p in payload.get("platforms", []):
            network_hits.append(p)
        return httpx.Response(200, json={"status": "empty", "results": []})

    cloud_client = AgentReachCloudClient(
        api_key="ar_gate_test",
        transport=httpx.MockTransport(fail_if_zh_called),
    )
    registry = SourceRegistry()
    registry.register(XiaohongshuSource(client=cloud_client))
    registry.register(BilibiliSource(client=cloud_client))
    registry.register(XSource(client=cloud_client))

    nodes = PipelineNodes(
        intent_parser=AsyncMock(),
        query_planner=AsyncMock(),
        extractor=AsyncMock(),
        aggregator=AsyncMock(),
        registry=registry,
        cache=AsyncMock(),
        callback=None,
        source_timeout=10,
        extraction_timeout=10,
        aggregation_timeout=10,
        max_results_per_source=10,
        extractor_max_results_per_source=10,
        max_concurrent_llm=2,
        source_global_concurrency=3,
        source_runtime_metrics={},
    )
    out = await nodes.retrieve_and_extract_node(
        {"intent": en_intent, "query_plan": build_query_plan(en_intent)}  # type: ignore[typeddict-item]
    )
    await cloud_client.close()

    assert "xiaohongshu" not in network_hits
    assert "bilibili" not in network_hits
    assert "x" in network_hits
    assert [sr.platform for sr in out["source_results"]] == [Platform.X]


def test_pre_filter_and_cross_source_url_attribution_prevent_false_multi_source() -> (
    None
):
    assert (
        infer_platform_from_url("https://www.xiaohongshu.com/explore/abc")
        == Platform.XIAOHONGSHU
    )
    assert infer_platform_from_url("https://b23.tv/xyz") == Platform.BILIBILI
    assert infer_platform_from_url("https://twitter.com/alice/status/1") == Platform.X
    assert (
        canonical_url_identity("https://twitter.com/Alice/status/100/")
        == "x.com/alice/status/100"
    )

    high_signal_xhs = RawResult(
        title="某会议纪要工具真实避坑，收费贵还经常转写失败",
        description="对比了三款平替之后果断退订会员",
        url="https://www.xiaohongshu.com/explore/note1",
        platform=Platform.XIAOHONGSHU,
        raw_data={
            "query_family": "pain_discovery",
            "like_count": 680,
            "collect_count": 520,
            "comment_count": 110,
            "freshness_timestamp": "2026-12-25T00:00:00Z",
        },
    )
    low_signal_xhs = RawResult(
        title="日常打卡",
        description="",
        url="https://www.xiaohongshu.com/explore/note2",
        platform=Platform.XIAOHONGSHU,
        raw_data={"like_count": 1, "collect_count": 0, "comment_count": 0},
    )
    assert quality_score(high_signal_xhs) > quality_score(low_signal_xhs)
    ranked = filter_raw_results(
        {"xiaohongshu": [low_signal_xhs, high_signal_xhs]}, max_per_source=1
    )
    assert ranked["xiaohongshu"][0].url == high_signal_xhs.url

    # Same post found via both Tavily (raw_count=1) and X (raw_count=1) must NOT inflate platform count,
    # even when a Tavily PainSignal also points at that duplicate tweet URL.
    ev_tavily = EvidenceItem(
        title="Tweet via Tavily",
        url="https://twitter.com/dev/status/42/",
        platform=Platform.TAVILY,
        snippet="Broken sync",
        category=EvidenceCategory.PAIN,
    )
    ev_native = EvidenceItem(
        title="Tweet via X",
        url="https://x.com/dev/status/42",
        platform=Platform.X,
        snippet="Broken sync",
        category=EvidenceCategory.MIGRATION,
    )
    deduped = dedupe_evidence_items([ev_tavily, ev_native])
    assert len(deduped) == 1
    assert deduped[0].platform == Platform.X

    metrics = build_confidence_metrics(
        all_competitors=[],
        source_results=[
            SourceResult(platform=Platform.TAVILY, status=SourceStatus.OK, raw_count=1),
            SourceResult(platform=Platform.X, status=SourceStatus.OK, raw_count=1),
        ],
        evidence_items=[ev_tavily, ev_native],
        pain_signals=[
            PainSignal(
                theme="Broken sync",
                summary="Same tweet extracted from Tavily",
                intensity=0.8,
                frequency=0.6,
                evidence_urls=["https://twitter.com/dev/status/42/"],
                source_platforms=[Platform.TAVILY],
            )
        ],
    )
    assert metrics.source_diversity == 1

    # Single-source Tavily returning links on Reddit/GitHub/HN/Xiaohongshu must stay source_diversity == 1
    tavily_only_metrics = build_confidence_metrics(
        all_competitors=[],
        source_results=[
            SourceResult(platform=Platform.TAVILY, status=SourceStatus.OK, raw_count=3)
        ],
        evidence_items=[
            EvidenceItem(
                title="R",
                url="https://www.reddit.com/r/saas/comments/1",
                platform=Platform.TAVILY,
                snippet="s",
                category=EvidenceCategory.PAIN,
            ),
            EvidenceItem(
                title="G",
                url="https://github.com/org/repo",
                platform=Platform.TAVILY,
                snippet="s",
                category=EvidenceCategory.COMPETITOR,
            ),
            EvidenceItem(
                title="XHS",
                url="https://www.xiaohongshu.com/explore/abc123",
                platform=Platform.TAVILY,
                snippet="s",
                category=EvidenceCategory.PAIN,
            ),
        ],
        output_language="zh",
    )
    assert tavily_only_metrics.source_diversity == 1
    assert not any("独立来源平台" in r for r in tavily_only_metrics.reasons)

    # Pre-filter also drops Tavily raw URLs that duplicate native source hits
    cross_filtered = filter_raw_results(
        {
            "x": [
                RawResult(
                    title="Native tweet",
                    description="body",
                    url="https://x.com/dev/status/42",
                    platform=Platform.X,
                )
            ],
            "tavily": [
                RawResult(
                    title="Duplicate tweet from web",
                    description="body",
                    url="https://mobile.twitter.com/dev/status/42/",
                    platform=Platform.TAVILY,
                )
            ],
        }
    )
    assert "x" in cross_filtered
    assert "tavily" not in cross_filtered

    # Two distinct Xiaohongshu / mobile Twitter / new.reddit posts must NOT merge onto bare host,
    # while identical Xiaohongshu URL from Tavily + Xiaohongshu keeps single platform.
    comp_a_xhs = Competitor(
        name="AlphaNote",
        links=["https://m.xiaohongshu.com/explore/aaa111"],
        one_liner="Note app A",
        source_platforms=[Platform.XIAOHONGSHU],
        source_urls=["https://m.xiaohongshu.com/explore/aaa111"],
    )
    comp_a_tavily = Competitor(
        name="AlphaNote",
        links=["https://www.xiaohongshu.com/explore/aaa111"],
        one_liner="Note app A from web search",
        source_platforms=[Platform.TAVILY],
        source_urls=["https://www.xiaohongshu.com/explore/aaa111"],
    )
    comp_b_xhs = Competitor(
        name="BetaClip",
        links=["https://m.xiaohongshu.com/explore/bbb222"],
        one_liner="Clipper app B",
        source_platforms=[Platform.XIAOHONGSHU],
        source_urls=["https://m.xiaohongshu.com/explore/bbb222"],
    )
    merged = merge_competitors([comp_a_tavily, comp_a_xhs, comp_b_xhs])
    assert len(merged) == 2
    alpha = next(c for c in merged if "AlphaNote" in c.name)
    assert alpha.source_platforms == [Platform.XIAOHONGSHU]

    mobile_tw_merged = merge_competitors(
        [
            Competitor(
                name="ToolOne",
                links=["https://mobile.twitter.com/alice/status/111"],
                one_liner="First tool",
                source_platforms=[Platform.X],
                source_urls=["https://mobile.twitter.com/alice/status/111"],
            ),
            Competitor(
                name="ToolTwo",
                links=["https://mobile.twitter.com/bob/status/222"],
                one_liner="Second tool",
                source_platforms=[Platform.X],
                source_urls=["https://mobile.twitter.com/bob/status/222"],
            ),
        ]
    )
    assert [c.name for c in mobile_tw_merged] == ["ToolOne", "ToolTwo"]


@pytest.mark.asyncio
async def test_native_sources_propagate_diagnostics_and_reddit_429_runs_concurrently() -> (
    None
):
    def cloud_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "results": [
                    {
                        "id": f"id-{request.content.decode('utf-8')[:24]}",
                        "title": "Post",
                        "text": "Body",
                        "url": f"https://www.xiaohongshu.com/explore/{abs(hash(request.content))}",
                    }
                ],
                "usage": {"charged_usd": 0.002, "cached": True},
            },
        )

    client = AgentReachCloudClient(
        api_key="ar_live_secret_diag",
        base_url="https://agent-reach.ai",
        timeout=10,
        poll_wait_seconds=10,
        transport=httpx.MockTransport(cloud_handler),
    )
    # Socket timeout 10s reserves >=1.5s network margin (wait_seconds == 8)
    assert client._compute_server_wait_seconds(10.0) == 8
    assert client._compute_server_wait_seconds(1.2) == 0

    xhs = XiaohongshuSource(client=client, enabled=True)
    xhs_diag: dict[str, Any] = {}
    await xhs.search(["笔记 避坑", "笔记 平替"], limit=3, diagnostics=xhs_diag)
    assert xhs_diag["agent_reach_charged_usd"] == 0.004
    assert xhs_diag["agent_reach_cache_hit"] is True

    # Reddit OAuth 429 must release serial request_lock and execute cloud fallback concurrently
    async def slow_cloud_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.25)
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "results": [
                    {
                        "id": f"r-{abs(hash(request.content))}",
                        "title": "Thread",
                        "text": "Discussion",
                        "url": f"https://www.reddit.com/r/saas/comments/{abs(hash(request.content))}/t/",
                    }
                ],
                "usage": {"charged_usd": 0.001, "cached": False},
            },
        )

    def oauth_429_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.reddit.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(429, json={"message": "Too Many Requests"})

    slow_cloud = AgentReachCloudClient(
        api_key="ar_live_secret_concurrent",
        base_url="https://agent-reach.ai",
        transport=httpx.MockTransport(slow_cloud_handler),
    )
    reddit = RedditSource(
        client_id="cid",
        client_secret="csec",
        enable_agent_reach_fallback=True,
        agent_reach_client=slow_cloud,
        max_concurrent_queries=3,
    )
    await reddit._auth_client.aclose()
    await reddit._client.aclose()
    reddit._auth_client = httpx.AsyncClient(
        transport=httpx.MockTransport(oauth_429_handler)
    )
    reddit._client = httpx.AsyncClient(
        base_url="https://oauth.reddit.com",
        transport=httpx.MockTransport(oauth_429_handler),
    )

    results = await asyncio.wait_for(
        reddit.search(["q1", "q2", "q3"], limit=3, max_concurrency=3),
        timeout=0.65,
    )
    assert len(results) == 3
    await reddit.close()
    await client.close()


def test_markdown_export_formats_localized_platform_names() -> None:
    report = ResearchReport(
        id="md-9-source",
        query="测试导出平台名本地化",
        intent=Intent(
            keywords_en=["notes"],
            keywords_zh=["笔记"],
            app_type="web",
            target_scenario="notes",
            output_language="zh",
            cache_key="md-cache",
        ),
        evidence_summary=EvidenceSummary(
            source_platforms=[
                Platform.XIAOHONGSHU,
                Platform.BILIBILI,
                Platform.PRODUCT_HUNT,
            ],
            evidence_items=[
                EvidenceItem(
                    title="避坑笔记",
                    url="https://www.xiaohongshu.com/explore/123",
                    platform=Platform.XIAOHONGSHU,
                    snippet="真实反馈",
                    category=EvidenceCategory.PAIN,
                )
            ],
        ),
        source_results=[
            SourceResult(
                platform=Platform.XIAOHONGSHU,
                status=SourceStatus.OK,
                raw_count=4,
                duration_ms=320,
            ),
            SourceResult(
                platform=Platform.HACKERNEWS,
                status=SourceStatus.OK,
                raw_count=2,
                duration_ms=180,
            ),
            SourceResult(
                platform=Platform.APPSTORE,
                status=SourceStatus.OK,
                raw_count=1,
                duration_ms=210,
            ),
        ],
    )
    md_zh = reports_route._report_to_markdown(report)
    assert "- Evidence Platforms: 小红书, B站, Product Hunt" in md_zh
    assert "**小红书**: ok" in md_zh
    assert "**Hacker News**: ok" in md_zh
    assert "**App Store**: ok" in md_zh
    assert "**xiaohongshu**" not in md_zh
    assert "**hackernews**" not in md_zh
    assert "**appstore**" not in md_zh
