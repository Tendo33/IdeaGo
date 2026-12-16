"""Tests for data source plugins and registry."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from ideago.models.research import Platform, RawResult
from ideago.sources.appstore_source import AppStoreSource
from ideago.sources.errors import SourceSearchError
from ideago.sources.github_source import GitHubSource
from ideago.sources.hackernews_source import HackerNewsSource
from ideago.sources.producthunt_source import ProductHuntSource
from ideago.sources.query import infer_query_family
from ideago.sources.reddit_source import RedditSource
from ideago.sources.registry import SourceRegistry
from ideago.sources.tavily_source import TavilySource

# ---------- SourceRegistry ----------

MOCK_GITHUB_RESPONSE = {
    "total_count": 2,
    "items": [
        {
            "full_name": "user/markdown-clipper",
            "description": "Clip web pages as Markdown",
            "html_url": "https://github.com/user/markdown-clipper",
            "stargazers_count": 1200,
            "language": "TypeScript",
            "topics": ["markdown", "browser-extension"],
            "forks_count": 50,
            "size": 1024,
            "pushed_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        },
        {
            "full_name": "user2/web-to-md",
            "description": "Convert web to markdown",
            "html_url": "https://github.com/user2/web-to-md",
            "stargazers_count": 300,
            "language": "JavaScript",
            "topics": [],
            "forks_count": 10,
            "size": 512,
            "pushed_at": "2025-12-01T00:00:00Z",
            "updated_at": "2025-12-01T00:00:00Z",
        },
    ],
}

MOCK_HN_RESPONSE = {
    "hits": [
        {
            "title": "Show HN: I built a Markdown web clipper",
            "url": "https://example.com/clipper",
            "objectID": "12345",
            "points": 150,
            "num_comments": 42,
            "created_at_i": 1706745600,
            "story_text": "",
            "author": "user1",
        },
        {
            "title": "Ask HN: Best tools for web clipping?",
            "url": "",
            "objectID": "67890",
            "points": 80,
            "num_comments": 65,
            "created_at_i": 1706832000,
            "story_text": "Looking for recommendations...",
            "author": "user2",
        },
    ]
}

MOCK_APPSTORE_RESPONSE = {
    "resultCount": 2,
    "results": [
        {
            "trackId": 1001,
            "trackName": "Focus Notes",
            "description": "Capture quick notes",
            "trackViewUrl": "https://apps.apple.com/us/app/focus-notes/id1001?uo=4",
            "bundleId": "com.example.focusnotes",
            "sellerName": "Example Inc",
            "primaryGenreName": "Productivity",
            "averageUserRating": 4.8,
            "userRatingCount": 9021,
            "price": 0.0,
            "formattedPrice": "Free",
            "currency": "USD",
            "version": "2.3.1",
            "releaseDate": "2025-12-01T00:00:00Z",
        },
        {
            "trackId": 1002,
            "trackName": "Idea Scanner",
            "description": "",
            "trackViewUrl": "https://apps.apple.com/us/app/idea-scanner/id1002",
            "bundleId": "com.example.ideascanner",
            "sellerName": "Example Labs",
            "primaryGenreName": "Business",
            "averageUserRating": 4.4,
            "userRatingCount": 1200,
            "price": 2.99,
            "formattedPrice": "$2.99",
            "currency": "USD",
            "version": "1.8.0",
            "releaseDate": "2025-10-15T00:00:00Z",
        },
    ],
}

MOCK_PRODUCTHUNT_TOPICS_RESPONSE = {
    "data": {
        "topics": {
            "nodes": [
                {
                    "name": "Developer Tools",
                    "slug": "developer-tools",
                    "postsCount": 100,
                    "url": "https://www.producthunt.com/topics/developer-tools",
                },
                {
                    "name": "Productivity",
                    "slug": "productivity",
                    "postsCount": 100,
                    "url": "https://www.producthunt.com/topics/productivity",
                },
            ]
        }
    }
}

MOCK_PRODUCTHUNT_POSTS_RESPONSE = {
    "data": {
        "posts": {
            "nodes": [
                {
                    "id": "post-1",
                    "name": "Markdown Rocket",
                    "tagline": "Convert html to markdown in seconds",
                    "votesCount": 320,
                    "createdAt": "2026-01-10T00:00:00Z",
                    "url": "https://www.producthunt.com/posts/markdown-rocket",
                    "website": "https://markdown-rocket.example.com",
                },
                {
                    "id": "post-2",
                    "name": "Writer Helper",
                    "tagline": "AI writing helper for docs",
                    "votesCount": 120,
                    "createdAt": "2025-10-10T00:00:00Z",
                    "url": "https://www.producthunt.com/posts/writer-helper",
                    "website": "https://writer-helper.example.com",
                },
            ],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        }
    }
}


class FakeSource:
    platform = Platform.GITHUB

    def is_available(self) -> bool:
        return True

    async def search(self, queries: list[str], limit: int = 10) -> list[RawResult]:
        return []


class UnavailableSource:
    platform = Platform.TAVILY

    def is_available(self) -> bool:
        return False

    async def search(self, queries: list[str], limit: int = 10) -> list[RawResult]:
        return []


def test_register_and_get_source() -> None:
    reg = SourceRegistry()
    src = FakeSource()
    reg.register(src)
    assert reg.get(Platform.GITHUB) is src


def test_get_available_sources_filters_unavailable() -> None:
    reg = SourceRegistry()
    reg.register(FakeSource())
    reg.register(UnavailableSource())
    available = reg.get_available()
    assert len(available) == 1
    assert available[0].platform == Platform.GITHUB


def test_register_duplicate_raises() -> None:
    reg = SourceRegistry()
    reg.register(FakeSource())
    with pytest.raises(ValueError, match="already registered"):
        reg.register(FakeSource())


def test_get_nonexistent_returns_none() -> None:
    reg = SourceRegistry()
    assert reg.get(Platform.HACKERNEWS) is None


def test_get_all_returns_everything() -> None:
    reg = SourceRegistry()
    reg.register(FakeSource())
    reg.register(UnavailableSource())
    assert len(reg.get_all()) == 2


# ---------- GitHubSource ----------


def test_github_source_platform() -> None:
    src = GitHubSource(token="")
    assert src.platform == Platform.GITHUB


def test_github_is_always_available() -> None:
    src = GitHubSource(token="")
    assert src.is_available() is True


@pytest.mark.asyncio
async def test_github_search_returns_raw_results() -> None:
    src = GitHubSource(token="test-token")
    mock_response = httpx.Response(200, json=MOCK_GITHUB_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["markdown notes extension"], limit=10)
    assert len(results) == 2
    first = results[0]
    assert first.platform == Platform.GITHUB
    assert "github.com" in first.url
    assert first.raw_data["matched_query"] == "markdown notes extension"
    assert first.raw_data["query_family"] == infer_query_family(
        "markdown notes extension"
    )
    assert first.raw_data["source_native_score"] == 1200
    assert first.raw_data["engagement_proxy"] == 1250
    assert first.raw_data["freshness_timestamp"] == "2026-01-01T00:00:00Z"
    assert first.raw_data["stargazers_count"] == 1200


@pytest.mark.asyncio
async def test_github_search_prefers_carried_query_family_metadata() -> None:
    src = GitHubSource(token="test-token")
    mock_response = httpx.Response(200, json=MOCK_GITHUB_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(
            [
                {
                    "query": "markdown notes extension",
                    "query_family": "migration_discovery",
                }
            ],
            limit=10,
        )

    assert results[0].raw_data["matched_query"] == "markdown notes extension"
    assert results[0].raw_data["query_family"] == "migration_discovery"


@pytest.mark.asyncio
async def test_github_search_filters_repositories_below_min_stars() -> None:
    src = GitHubSource(token="", min_stars=500)
    mock_response = httpx.Response(200, json=MOCK_GITHUB_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["markdown notes extension"], limit=10)

    assert len(results) == 1
    assert results[0].title == "user/markdown-clipper"


@pytest.mark.asyncio
async def test_github_search_filters_empty_repositories() -> None:
    src = GitHubSource(token="", min_stars=50)
    mock_response = httpx.Response(
        200,
        json={
            "items": [
                {
                    "full_name": "user/active-repo",
                    "description": "Has real content",
                    "html_url": "https://github.com/user/active-repo",
                    "stargazers_count": 500,
                    "language": "Python",
                    "topics": [],
                    "forks_count": 20,
                    "size": 256,
                    "pushed_at": "2026-02-01T00:00:00Z",
                    "updated_at": "2026-02-01T00:00:00Z",
                },
                {
                    "full_name": "user/empty-repo",
                    "description": "Empty shell repo",
                    "html_url": "https://github.com/user/empty-repo",
                    "stargazers_count": 500,
                    "language": None,
                    "topics": [],
                    "forks_count": 0,
                    "size": 0,
                    "pushed_at": None,
                    "updated_at": "2026-02-01T00:00:00Z",
                },
            ]
        },
    )
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["markdown notes extension"], limit=10)

    assert len(results) == 1
    assert results[0].title == "user/active-repo"


@pytest.mark.asyncio
async def test_github_search_handles_api_error() -> None:
    src = GitHubSource(token="")
    mock_response = httpx.Response(403, json={"message": "rate limit"})
    with (
        patch.object(
            src._client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
        pytest.raises(SourceSearchError),
    ):
        await src.search(["test"], limit=5)


@pytest.mark.asyncio
async def test_github_search_deduplicates_across_queries() -> None:
    src = GitHubSource(token="")
    mock_response = httpx.Response(200, json=MOCK_GITHUB_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["query1", "query2"], limit=10)
    assert len(results) == 2


@pytest.mark.asyncio
async def test_github_search_strips_ranking_qualifiers_but_keeps_topic() -> None:
    src = GitHubSource(token="")
    mock_response = httpx.Response(200, json={"items": []})
    with patch.object(src._client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_response
        await src.search(
            ["real-time api monitoring stars:>50 language:python"], limit=5
        )

    called_params = mock_get.await_args.kwargs["params"]
    assert called_params["q"] == "real-time api monitoring"


@pytest.mark.asyncio
async def test_github_search_preserves_topic_qualifier() -> None:
    src = GitHubSource(token="")
    mock_response = httpx.Response(200, json={"items": []})
    with patch.object(src._client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_response
        await src.search(["topic:markdown topic:notes"], limit=5)

    called_params = mock_get.await_args.kwargs["params"]
    assert "topic:markdown" in called_params["q"]
    assert "topic:notes" in called_params["q"]


@pytest.mark.asyncio
async def test_github_search_respects_query_concurrency_limit() -> None:
    src = GitHubSource(token="", max_concurrent_queries=2)
    in_flight = 0
    max_in_flight = 0
    lock = asyncio.Lock()

    async def fake_get(*_args, **_kwargs):
        nonlocal in_flight, max_in_flight
        async with lock:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.02)
        async with lock:
            in_flight -= 1
        return httpx.Response(200, json={"items": []})

    with patch.object(src._client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.side_effect = fake_get
        await src.search(["q1", "q2", "q3", "q4"], limit=5)

    assert max_in_flight == 2


@pytest.mark.asyncio
async def test_github_search_partial_failure_returns_partial_results() -> None:
    src = GitHubSource(token="")

    async def fake_get(*_args, **kwargs):
        query = kwargs["params"]["q"]
        if query == "bad":
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "full_name": f"user/{query}",
                        "description": "ok",
                        "html_url": f"https://github.com/user/{query}",
                        "stargazers_count": 100,
                        "language": "Python",
                        "topics": [],
                        "forks_count": 0,
                        "size": 64,
                        "pushed_at": "2026-01-01T00:00:00Z",
                        "updated_at": "2026-01-01T00:00:00Z",
                    }
                ]
            },
        )

    diagnostics: dict[str, Any] = {}
    with patch.object(src._client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.side_effect = fake_get
        results = await src.search(["good", "bad"], limit=5, diagnostics=diagnostics)

    assert len(results) == 1

    assert diagnostics["partial_failure"] is True
    assert diagnostics["failed_queries"] == ["bad"]


@pytest.mark.asyncio
async def test_github_search_prefers_exact_anchor_hit_over_generic_match() -> None:
    src = GitHubSource(token="", min_stars=0)
    anchor_response = {
        "items": [
            {
                "full_name": "user/generic-editor",
                "description": "A visual editor for AI workflows",
                "html_url": "https://github.com/user/generic-editor",
                "stargazers_count": 200,
                "language": "TypeScript",
                "topics": ["editor", "workflow"],
                "forks_count": 10,
                "size": 400,
                "pushed_at": "2026-02-01T00:00:00Z",
                "updated_at": "2026-02-01T00:00:00Z",
            },
            {
                "full_name": "user/claude-code-gui",
                "description": "GUI for Claude Code CLI",
                "html_url": "https://github.com/user/claude-code-gui",
                "stargazers_count": 80,
                "language": "TypeScript",
                "topics": ["claude-code", "gui"],
                "forks_count": 4,
                "size": 240,
                "pushed_at": "2026-02-01T00:00:00Z",
                "updated_at": "2026-02-01T00:00:00Z",
            },
        ]
    }
    with patch.object(
        src._client,
        "get",
        new_callable=AsyncMock,
        return_value=httpx.Response(200, json=anchor_response),
    ):
        results = await src.search(['"Claude Code" gui'], limit=10)

    assert results[0].title == "user/claude-code-gui"


@pytest.mark.asyncio
async def test_github_search_relaxes_min_stars_for_direct_competitor_family() -> None:
    src = GitHubSource(token="", min_stars=500)
    response = {
        "items": [
            {
                "full_name": "user/claude-code-gui",
                "description": "GUI for Claude Code CLI",
                "html_url": "https://github.com/user/claude-code-gui",
                "stargazers_count": 80,
                "language": "TypeScript",
                "topics": ["claude-code", "gui"],
                "forks_count": 4,
                "size": 240,
                "pushed_at": "2026-02-01T00:00:00Z",
                "updated_at": "2026-02-01T00:00:00Z",
            }
        ]
    }
    with patch.object(
        src._client,
        "get",
        new_callable=AsyncMock,
        return_value=httpx.Response(200, json=response),
    ):
        results = await src.search(
            [{"query": '"Claude Code" gui', "query_family": "competitor_discovery"}],
            limit=10,
        )

    assert len(results) == 1


# ---------- TavilySource ----------


def test_tavily_not_available_without_key() -> None:
    src = TavilySource(api_key="")
    assert src.is_available() is False


def test_tavily_available_with_key() -> None:
    src = TavilySource(api_key="tvly-test")
    assert src.is_available() is True


def test_tavily_platform() -> None:
    src = TavilySource(api_key="test")
    assert src.platform == Platform.TAVILY


def test_tavily_client_receives_base_url() -> None:
    with patch("ideago.sources.tavily_source.AsyncTavilyClient") as mock_client:
        TavilySource(api_key="tvly-test", base_url="https://tavily.local")
    mock_client.assert_called_once_with(
        api_key="tvly-test", api_base_url="https://tavily.local"
    )


def test_tavily_client_uses_default_when_base_url_empty() -> None:
    with patch("ideago.sources.tavily_source.AsyncTavilyClient") as mock_client:
        TavilySource(api_key="tvly-test", base_url="")
    mock_client.assert_called_once_with(api_key="tvly-test")


@pytest.mark.asyncio
async def test_tavily_search_without_key_returns_empty() -> None:
    src = TavilySource(api_key="")
    results = await src.search(["test"])
    assert results == []


@pytest.mark.asyncio
async def test_tavily_search_returns_raw_results() -> None:
    src = TavilySource(api_key="tvly-test")
    mock_tavily_response = {
        "results": [
            {
                "title": "Markdownify - Chrome Extension",
                "url": "https://chromewebstore.google.com/detail/markdownify",
                "content": "Convert any webpage to markdown with one click...",
                "score": 0.95,
            },
            {
                "title": "Web Clipper for Notion",
                "url": "https://notion.so/web-clipper",
                "content": "Save web pages directly to Notion...",
                "score": 0.82,
            },
        ]
    }
    with patch.object(
        src._client, "search", new_callable=AsyncMock, return_value=mock_tavily_response
    ):
        results = await src.search(["markdown browser extension"], limit=10)
    assert len(results) == 2
    first = results[0]
    assert first.platform == Platform.TAVILY
    assert "chromewebstore" in first.url
    assert first.raw_data["matched_query"] == "markdown browser extension"
    assert first.raw_data["query_family"] == infer_query_family(
        "markdown browser extension"
    )
    assert first.raw_data["source_native_score"] == pytest.approx(0.95)
    assert first.raw_data["engagement_proxy"] == pytest.approx(0.95)
    assert first.raw_data["freshness_timestamp"] is None


@pytest.mark.asyncio
async def test_tavily_search_prefers_carried_query_family_metadata() -> None:
    src = TavilySource(api_key="tvly-test")
    mock_tavily_response = {
        "results": [
            {
                "title": "Markdownify - Chrome Extension",
                "url": "https://chromewebstore.google.com/detail/markdownify",
                "content": "Convert any webpage to markdown with one click...",
                "score": 0.95,
            }
        ]
    }
    with patch.object(
        src._client, "search", new_callable=AsyncMock, return_value=mock_tavily_response
    ):
        results = await src.search(
            [
                {
                    "query": "markdown browser extension",
                    "query_family": "commercial_discovery",
                }
            ],
            limit=10,
        )

    assert results[0].raw_data["matched_query"] == "markdown browser extension"
    assert results[0].raw_data["query_family"] == "commercial_discovery"


@pytest.mark.asyncio
async def test_tavily_search_times_out_slow_queries() -> None:
    src = TavilySource(api_key="tvly-test", timeout=0.05)

    async def slow_search(**_kwargs):
        await asyncio.sleep(1)
        return {"results": []}

    with patch.object(src._client, "search", new_callable=AsyncMock) as mock_search:
        mock_search.side_effect = slow_search
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(
                src.search(["slow tavily query"], limit=5),
                timeout=0.2,
            )


@pytest.mark.asyncio
async def test_tavily_search_prefers_product_pages_over_blog_articles() -> None:
    src = TavilySource(api_key="tvly-test")
    mock_tavily_response = {
        "results": [
            {
                "title": "Why Claude Code changed my mind",
                "url": "https://blog.example.com/claude-code-editor-review",
                "content": "Long-form blog review of editor experiences.",
                "score": 0.95,
            },
            {
                "title": "Claude Code GUI",
                "url": "https://claudecodegui.example.com",
                "content": "A visual interface for Claude Code.",
                "score": 0.82,
            },
        ]
    }
    with patch.object(
        src._client, "search", new_callable=AsyncMock, return_value=mock_tavily_response
    ):
        results = await src.search(['"Claude Code" gui'], limit=10)

    assert results[0].title == "Claude Code GUI"


@pytest.mark.asyncio
async def test_tavily_search_respects_query_concurrency_limit() -> None:
    src = TavilySource(api_key="tvly-test", max_concurrent_queries=2)
    in_flight = 0
    max_in_flight = 0
    lock = asyncio.Lock()

    async def fake_search(**_kwargs):
        nonlocal in_flight, max_in_flight
        async with lock:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.02)
        async with lock:
            in_flight -= 1
        return {"results": []}

    with patch.object(src._client, "search", new_callable=AsyncMock) as mock_search:
        mock_search.side_effect = fake_search
        await src.search(["q1", "q2", "q3", "q4"], limit=5)

    assert max_in_flight == 2


@pytest.mark.asyncio
async def test_tavily_search_partial_failure_returns_partial_results() -> None:
    src = TavilySource(api_key="tvly-test")

    async def fake_search(**kwargs):
        query = kwargs["query"]
        if query == "bad":
            raise RuntimeError("query failed")
        return {
            "results": [
                {
                    "title": f"title-{query}",
                    "url": f"https://example.com/{query}",
                    "content": "ok",
                    "score": 0.9,
                }
            ]
        }

    diagnostics: dict[str, Any] = {}
    with patch.object(src._client, "search", new_callable=AsyncMock) as mock_search:
        mock_search.side_effect = fake_search
        results = await src.search(["good", "bad"], limit=5, diagnostics=diagnostics)

    assert len(results) == 1

    assert diagnostics["partial_failure"] is True
    assert diagnostics["failed_queries"] == ["bad"]


# ---------- HackerNewsSource ----------


def test_hn_platform() -> None:
    src = HackerNewsSource()
    assert src.platform == Platform.HACKERNEWS


def test_hn_always_available() -> None:
    src = HackerNewsSource()
    assert src.is_available() is True


@pytest.mark.asyncio
async def test_hn_search_returns_raw_results() -> None:
    src = HackerNewsSource()
    mock_response = httpx.Response(200, json=MOCK_HN_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["markdown web clipper"], limit=10)
    assert len(results) == 2
    first = results[0]
    assert first.platform == Platform.HACKERNEWS
    assert "example.com" in first.url
    assert first.raw_data["matched_query"] == "markdown web clipper"
    assert first.raw_data["query_family"] == infer_query_family("markdown web clipper")
    assert first.raw_data["source_native_score"] == 150
    assert first.raw_data["engagement_proxy"] == 192
    assert first.raw_data["freshness_timestamp"] == "2024-02-01T00:00:00Z"
    # HN posts without URL get the HN discussion URL
    assert "ycombinator" in results[1].url


@pytest.mark.asyncio
async def test_hn_search_prefers_carried_query_family_metadata() -> None:
    src = HackerNewsSource()
    mock_response = httpx.Response(200, json=MOCK_HN_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(
            [
                {
                    "query": "markdown web clipper",
                    "query_family": "positioning_discovery",
                }
            ],
            limit=10,
        )

    assert results[0].raw_data["matched_query"] == "markdown web clipper"
    assert results[0].raw_data["query_family"] == "positioning_discovery"


@pytest.mark.asyncio
async def test_hn_search_sanitizes_story_text_html_and_entities() -> None:
    src = HackerNewsSource()
    mock_response = httpx.Response(
        200,
        json={
            "hits": [
                {
                    "title": "Show HN: API monitor",
                    "url": "https://apitally.io",
                    "objectID": "abc123",
                    "points": 88,
                    "num_comments": 12,
                    "story_text": (
                        "Hi HN, I&#x27;m Simon. <p>I built "
                        '<a href="https://apitally.io">Apitally</a></p>'
                    ),
                    "author": "simon",
                }
            ]
        },
    )
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["api monitor"], limit=10)

    assert len(results) == 1
    assert results[0].description == "Hi HN, I'm Simon. I built Apitally"
    assert "<" not in results[0].description
    assert "&#x27;" not in results[0].description


@pytest.mark.asyncio
async def test_hn_search_handles_api_error() -> None:
    src = HackerNewsSource()
    mock_response = httpx.Response(500, json={})
    with (
        patch.object(
            src._client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
        pytest.raises(SourceSearchError),
    ):
        await src.search(["test"], limit=5)


@pytest.mark.asyncio
async def test_hn_search_respects_query_concurrency_limit() -> None:
    src = HackerNewsSource(max_concurrent_queries=2)
    in_flight = 0
    max_in_flight = 0
    lock = asyncio.Lock()

    async def fake_get(*_args, **_kwargs):
        nonlocal in_flight, max_in_flight
        async with lock:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.02)
        async with lock:
            in_flight -= 1
        return httpx.Response(200, json={"hits": []})

    with patch.object(src._client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.side_effect = fake_get
        await src.search(["q1", "q2", "q3", "q4"], limit=5)

    assert max_in_flight == 2


# ---------- AppStoreSource ----------


def test_appstore_source_platform() -> None:
    src = AppStoreSource()
    assert src.platform == Platform.APPSTORE


def test_appstore_source_is_available_without_api_key() -> None:
    src = AppStoreSource()
    assert src.is_available() is True


@pytest.mark.asyncio
async def test_appstore_search_returns_raw_results() -> None:
    src = AppStoreSource(country="us")
    mock_response = httpx.Response(200, json=MOCK_APPSTORE_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["focus notes"], limit=10)

    assert len(results) == 2
    first = results[0]
    assert first.platform == Platform.APPSTORE
    assert "apps.apple.com" in first.url
    assert first.raw_data["matched_query"] == "focus notes"
    assert first.raw_data["query_family"] == infer_query_family("focus notes")
    assert first.raw_data["source_native_score"] == pytest.approx(4.8)
    assert first.raw_data["engagement_proxy"] == 9021
    assert first.raw_data["freshness_timestamp"] == "2025-12-01T00:00:00Z"
    assert first.raw_data["track_id"] == 1001
    assert first.description == "Capture quick notes"


@pytest.mark.asyncio
async def test_appstore_search_prefers_carried_query_family_metadata() -> None:
    src = AppStoreSource(country="us")
    mock_response = httpx.Response(200, json=MOCK_APPSTORE_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(
            [{"query": "focus notes", "query_family": "workflow_discovery"}],
            limit=10,
        )

    assert results[0].raw_data["matched_query"] == "focus notes"
    assert results[0].raw_data["query_family"] == "workflow_discovery"


@pytest.mark.asyncio
async def test_appstore_search_populates_structured_meta_fields() -> None:
    src = AppStoreSource(country="us")
    mock_response = httpx.Response(200, json=MOCK_APPSTORE_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["focus notes"], limit=10)

    assert len(results) == 2
    first = results[0]
    assert (
        first.raw_data["canonical_track_url"]
        == "https://apps.apple.com/us/app/focus-notes/id1001"
    )
    assert first.raw_data["rating"] == pytest.approx(4.8)
    assert first.raw_data["rating_count"] == 9021
    assert first.raw_data["price_numeric"] == pytest.approx(0.0)
    assert first.raw_data["price_label"] == "Free"
    assert first.raw_data["release_date_iso"] == "2025-12-01"


@pytest.mark.asyncio
async def test_appstore_search_deduplicates_by_track_id() -> None:
    src = AppStoreSource(country="us")
    mock_response = httpx.Response(200, json=MOCK_APPSTORE_RESPONSE)
    with patch.object(
        src._client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        results = await src.search(["query1", "query2"], limit=10)

    assert len(results) == 2


@pytest.mark.asyncio
async def test_appstore_search_handles_non_200() -> None:
    src = AppStoreSource(country="us")
    mock_response = httpx.Response(503, json={"errorMessage": "service unavailable"})
    with (
        patch.object(
            src._client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
        pytest.raises(SourceSearchError),
    ):
        await src.search(["test"], limit=5)


@pytest.mark.asyncio
async def test_appstore_search_respects_query_concurrency_limit() -> None:
    src = AppStoreSource(country="us", max_concurrent_queries=2)
    in_flight = 0
    max_in_flight = 0
    lock = asyncio.Lock()

    async def fake_get(*_args, **_kwargs):
        nonlocal in_flight, max_in_flight
        async with lock:
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.02)
        async with lock:
            in_flight -= 1
        return httpx.Response(200, json={"resultCount": 0, "results": []})

    with patch.object(src._client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.side_effect = fake_get
        await src.search(["q1", "q2", "q3", "q4"], limit=5)

    assert max_in_flight == 2


# ---------- ProductHuntSource ----------


def test_producthunt_source_platform() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    assert src.platform == Platform.PRODUCT_HUNT


def test_producthunt_not_available_without_token() -> None:
    src = ProductHuntSource(dev_token="")
    assert src.is_available() is False


def test_producthunt_available_with_token() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    assert src.is_available() is True


@pytest.mark.asyncio
async def test_producthunt_search_returns_raw_results() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    with patch.object(src._client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = [
            httpx.Response(200, json=MOCK_PRODUCTHUNT_TOPICS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
        ]
        results = await src.search(["html to markdown"], limit=10)

    assert len(results) == 1
    first = results[0]
    assert first.title == "Markdown Rocket"
    assert first.description == "Convert html to markdown in seconds"
    assert first.url == "https://www.producthunt.com/posts/markdown-rocket"
    assert first.platform == Platform.PRODUCT_HUNT
    assert first.raw_data["matched_query"] == "html to markdown"
    assert first.raw_data["query_family"] == infer_query_family("html to markdown")
    assert first.raw_data["source_native_score"] == 320
    assert first.raw_data["engagement_proxy"] == 320
    assert first.raw_data["freshness_timestamp"] == "2026-01-10T00:00:00Z"
    assert first.raw_data["post_id"] == "post-1"
    assert first.raw_data["votes_count"] == 320
    assert first.raw_data["created_at"] == "2026-01-10T00:00:00Z"
    assert first.raw_data["website"] == "https://markdown-rocket.example.com"
    assert first.raw_data["topic_slug"] in {"developer-tools", "productivity"}


@pytest.mark.asyncio
async def test_producthunt_search_prefers_carried_query_family_metadata() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    with patch.object(src._client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = [
            httpx.Response(200, json=MOCK_PRODUCTHUNT_TOPICS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
        ]
        results = await src.search(
            [{"query": "html to markdown", "query_family": "launch_discovery"}],
            limit=10,
        )

    assert results[0].raw_data["matched_query"] == "html to markdown"
    assert results[0].raw_data["query_family"] == "launch_discovery"


@pytest.mark.asyncio
async def test_producthunt_search_without_token_returns_empty() -> None:
    src = ProductHuntSource(dev_token="")
    results = await src.search(["markdown"], limit=10)
    assert results == []


@pytest.mark.asyncio
async def test_producthunt_search_handles_non_200() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    with (
        patch.object(
            src._client,
            "post",
            new_callable=AsyncMock,
            return_value=httpx.Response(503, json={}),
        ),
        pytest.raises(SourceSearchError),
    ):
        await src.search(["markdown"], limit=10)


@pytest.mark.asyncio
async def test_producthunt_search_handles_graphql_errors() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    graphql_error_payload = {
        "errors": [{"message": "topic query denied"}],
        "data": {"topics": {"nodes": []}},
    }
    with (
        patch.object(
            src._client,
            "post",
            new_callable=AsyncMock,
            return_value=httpx.Response(200, json=graphql_error_payload),
        ),
        pytest.raises(SourceSearchError),
    ):
        await src.search(["markdown"], limit=10)


@pytest.mark.asyncio
async def test_producthunt_search_deduplicates_posts_across_topics() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    posts_payload = {
        "data": {
            "posts": {
                "nodes": [
                    {
                        "id": "post-1",
                        "name": "Markdown Rocket",
                        "tagline": "html markdown converter",
                        "votesCount": 200,
                        "createdAt": "2026-01-09T00:00:00Z",
                        "url": "https://www.producthunt.com/posts/markdown-rocket",
                        "website": "https://markdown-rocket.example.com",
                    }
                ],
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
        }
    }
    with patch.object(src._client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = [
            httpx.Response(200, json=MOCK_PRODUCTHUNT_TOPICS_RESPONSE),
            httpx.Response(200, json=posts_payload),
            httpx.Response(200, json=posts_payload),
        ]
        results = await src.search(["markdown"], limit=10)

    assert len(results) == 1
    assert results[0].raw_data["post_id"] == "post-1"


@pytest.mark.asyncio
async def test_producthunt_search_preserves_provenance_for_shared_topics() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    shared_topic_response = {
        "data": {
            "topics": {
                "nodes": [
                    {
                        "name": "Developer Tools",
                        "slug": "developer-tools",
                        "postsCount": 100,
                        "url": "https://www.producthunt.com/topics/developer-tools",
                    }
                ]
            }
        }
    }
    shared_posts_response = {
        "data": {
            "posts": {
                "nodes": [
                    {
                        "id": "post-writer",
                        "name": "Writer Helper",
                        "tagline": "AI writing helper for docs",
                        "votesCount": 180,
                        "createdAt": "2026-01-11T00:00:00Z",
                        "url": "https://www.producthunt.com/posts/writer-helper",
                        "website": "https://writer-helper.example.com",
                    }
                ],
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
        }
    }
    queries = [
        {"query": "markdown", "query_family": "competitor_discovery"},
        {"query": "writer helper", "query_family": "commercial_discovery"},
    ]
    with patch.object(src._client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = [
            httpx.Response(200, json=shared_topic_response),
            httpx.Response(200, json=shared_topic_response),
            httpx.Response(200, json=shared_posts_response),
        ]
        results = await src.search(queries, limit=10)

    assert len(results) == 1
    assert results[0].raw_data["matched_query"] == "writer helper"
    assert results[0].raw_data["query_family"] == "commercial_discovery"


@pytest.mark.asyncio
async def test_producthunt_search_preserves_provenance_for_fallback_topics() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    empty_topics = {"data": {"topics": {"nodes": []}}}
    matching_posts_response = {
        "data": {
            "posts": {
                "nodes": [
                    {
                        "id": "post-focus",
                        "name": "Focus Notes",
                        "tagline": "Focus notes app for makers",
                        "votesCount": 220,
                        "createdAt": "2026-01-12T00:00:00Z",
                        "url": "https://www.producthunt.com/posts/focus-notes",
                        "website": "https://focus-notes.example.com",
                    }
                ],
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
        }
    }
    empty_posts_response = {
        "data": {
            "posts": {
                "nodes": [],
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
        }
    }
    queries = [
        {"query": "markdown", "query_family": "competitor_discovery"},
        {"query": "focus notes", "query_family": "workflow_discovery"},
    ]
    with patch.object(src._client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = [
            httpx.Response(200, json=empty_topics),
            httpx.Response(200, json=empty_topics),
            httpx.Response(200, json=matching_posts_response),
            httpx.Response(200, json=empty_posts_response),
            httpx.Response(200, json=empty_posts_response),
            httpx.Response(200, json=empty_posts_response),
        ]
        results = await src.search(queries, limit=10)

    assert len(results) == 1
    assert results[0].raw_data["matched_query"] == "focus notes"
    assert results[0].raw_data["query_family"] == "workflow_discovery"


@pytest.mark.asyncio
async def test_producthunt_search_handles_chinese_queries_without_zeroing() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    with patch.object(src._client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = [
            httpx.Response(200, json=MOCK_PRODUCTHUNT_TOPICS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
        ]
        results = await src.search(["实时接口监控告警看板"], limit=10)

    assert len(results) >= 1


@pytest.mark.asyncio
async def test_producthunt_search_falls_back_when_topics_empty() -> None:
    src = ProductHuntSource(dev_token="ph-token")
    empty_topics = {"data": {"topics": {"nodes": []}}}
    with patch.object(src._client, "post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = [
            httpx.Response(200, json=empty_topics),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
            httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
        ]
        results = await src.search(["markdown"], limit=10)

    assert len(results) >= 1


# ---------- RedditSource ----------

MOCK_REDDIT_RESPONSE = {
    "data": {
        "children": [
            {
                "kind": "t3",
                "data": {
                    "id": "abc123",
                    "title": "Best markdown editor alternatives?",
                    "selftext": "I'm looking for a good markdown editor. Any recommendations?",
                    "url": "https://www.reddit.com/r/software/comments/abc123/best_markdown_editor_alternatives/",
                    "permalink": "/r/software/comments/abc123/best_markdown_editor_alternatives/",
                    "subreddit": "software",
                    "score": 245,
                    "num_comments": 87,
                    "created_utc": 1706745600,
                    "upvote_ratio": 0.95,
                },
            },
            {
                "kind": "t3",
                "data": {
                    "id": "def456",
                    "title": "Recommend me a note-taking app",
                    "selftext": "",
                    "url": "https://www.reddit.com/r/productivity/comments/def456/recommend_me_a_notetaking_app/",
                    "permalink": "/r/productivity/comments/def456/recommend_me_a_notetaking_app/",
                    "subreddit": "productivity",
                    "score": 120,
                    "num_comments": 45,
                    "created_utc": 1706832000,
                    "upvote_ratio": 0.88,
                },
            },
        ]
    }
}

MOCK_TOKEN_RESPONSE = {
    "access_token": "fake-token-abc",
    "token_type": "bearer",
    "expires_in": 86400,
    "scope": "*",
}


def _make_reddit(client_id: str = "test-id", client_secret: str = "test-secret", **kw):
    return RedditSource(client_id=client_id, client_secret=client_secret, **kw)


def _patch_token(src: RedditSource):
    """Patch _ensure_token to skip real OAuth and return a fake token."""
    return patch.object(
        src, "_ensure_token", new_callable=AsyncMock, return_value="fake-token"
    )


def test_reddit_platform() -> None:
    src = _make_reddit()
    assert src.platform == Platform.REDDIT


def test_reddit_available_with_credentials() -> None:
    src = _make_reddit()
    assert src.is_available() is True


def test_reddit_not_available_without_credentials_by_default() -> None:
    src = RedditSource()
    assert src.is_available() is False


def test_reddit_not_available_without_credentials() -> None:
    src = RedditSource(enable_public_fallback=False)
    assert src.is_available() is False
    src2 = RedditSource(client_id="id-only")
    assert src2.is_available() is False


@pytest.mark.asyncio
async def test_reddit_search_without_credentials_returns_empty_by_default() -> None:
    src = RedditSource()
    diagnostics: dict[str, Any] = {}
    results = await src.search(["test"], diagnostics=diagnostics)

    assert results == []

    assert diagnostics["used_public_fallback"] is False
    assert diagnostics["fallback_reason"] == "disabled_by_config"


@pytest.mark.asyncio
async def test_reddit_search_without_credentials_returns_empty_when_fallback_disabled() -> (
    None
):
    src = RedditSource(enable_public_fallback=False)
    diagnostics: dict[str, Any] = {}
    results = await src.search(["test"], diagnostics=diagnostics)
    assert results == []

    assert diagnostics["used_public_fallback"] is False
    assert diagnostics["fallback_reason"] == "disabled_by_config"


@pytest.mark.asyncio
async def test_reddit_search_returns_raw_results() -> None:
    src = _make_reddit()
    mock_response = httpx.Response(200, json=MOCK_REDDIT_RESPONSE)
    with (
        _patch_token(src),
        patch.object(
            src._client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
    ):
        results = await src.search(["markdown editor"], limit=10)
    assert len(results) == 2
    first = results[0]
    assert first.platform == Platform.REDDIT
    assert "reddit.com" in first.url
    assert first.raw_data["matched_query"] == "markdown editor"
    assert first.raw_data["query_family"] == infer_query_family("markdown editor")
    assert first.raw_data["source_native_score"] == 245
    assert first.raw_data["engagement_proxy"] == 332
    assert first.raw_data["freshness_timestamp"] == "2024-02-01T00:00:00Z"
    assert first.raw_data["score"] == 245
    assert first.raw_data["num_comments"] == 87
    assert first.raw_data["subreddit"] == "software"
    assert first.raw_data["auth_mode"] == "oauth"


@pytest.mark.asyncio
async def test_reddit_search_prefers_carried_query_family_metadata() -> None:
    src = _make_reddit()
    mock_response = httpx.Response(200, json=MOCK_REDDIT_RESPONSE)
    with (
        _patch_token(src),
        patch.object(
            src._client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
    ):
        results = await src.search(
            [{"query": "markdown editor", "query_family": "alternative_discovery"}],
            limit=10,
        )

    assert results[0].raw_data["matched_query"] == "markdown editor"
    assert results[0].raw_data["query_family"] == "alternative_discovery"


@pytest.mark.asyncio
async def test_reddit_search_deduplicates_across_queries() -> None:
    src = _make_reddit()
    mock_response = httpx.Response(200, json=MOCK_REDDIT_RESPONSE)
    with (
        _patch_token(src),
        patch.object(
            src._client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
    ):
        results = await src.search(["query1", "query2"], limit=10)
    assert len(results) == 2


@pytest.mark.asyncio
async def test_reddit_search_handles_rate_limit() -> None:
    src = _make_reddit()
    mock_response = httpx.Response(429, json={"message": "Too Many Requests"})
    with (
        _patch_token(src),
        patch.object(
            src._client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
        pytest.raises(SourceSearchError),
    ):
        await src.search(["test"], limit=5)


@pytest.mark.asyncio
async def test_reddit_search_handles_timeout() -> None:
    src = _make_reddit(timeout=1)

    async def slow_get(*_args, **_kwargs):
        raise httpx.ReadTimeout("timeout")

    with (
        _patch_token(src),
        patch.object(src._client, "get", new_callable=AsyncMock) as mock_get,
        pytest.raises(SourceSearchError),
    ):
        mock_get.side_effect = slow_get
        await src.search(["test"], limit=5)


@pytest.mark.asyncio
async def test_reddit_search_partial_failure_returns_partial_results() -> None:
    src = _make_reddit()

    async def fake_get(*_args, **kwargs):
        query = kwargs["params"]["q"]
        if query == "bad":
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(
            200,
            json={
                "data": {
                    "children": [
                        {
                            "kind": "t3",
                            "data": {
                                "id": f"id-{query}",
                                "title": f"Post about {query}",
                                "selftext": "content",
                                "url": f"https://reddit.com/r/test/{query}",
                                "permalink": f"/r/test/{query}",
                                "subreddit": "test",
                                "score": 10,
                                "num_comments": 5,
                                "created_utc": 1706745600,
                                "upvote_ratio": 0.9,
                            },
                        }
                    ]
                }
            },
        )

    diagnostics: dict[str, Any] = {}
    with (
        _patch_token(src),
        patch.object(src._client, "get", new_callable=AsyncMock) as mock_get,
    ):
        mock_get.side_effect = fake_get
        results = await src.search(["good", "bad"], limit=5, diagnostics=diagnostics)

    assert len(results) == 1

    assert diagnostics["partial_failure"] is True
    assert diagnostics["failed_queries"] == ["bad"]
    assert diagnostics["timed_out_queries"] == ["bad"]
    assert diagnostics["used_public_fallback"] is False
    assert diagnostics["fallback_reason"] == "none"


@pytest.mark.asyncio
async def test_reddit_public_fallback_partial_failure_marks_diagnostics() -> None:
    src = RedditSource(enable_public_fallback=True)

    async def fake_get(*_args, **kwargs):
        query = kwargs["params"]["q"]
        if query == "bad":
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, json=MOCK_REDDIT_RESPONSE)

    diagnostics: dict[str, Any] = {}
    with patch.object(src._public_client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.side_effect = fake_get
        results = await src.search(["good", "bad"], limit=5, diagnostics=diagnostics)

    assert len(results) == 2

    assert diagnostics["partial_failure"] is True
    assert diagnostics["used_public_fallback"] is True
    assert diagnostics["fallback_reason"] == "missing_credentials"


@pytest.mark.asyncio
async def test_reddit_search_sanitizes_selftext_html() -> None:
    src = _make_reddit()
    html_response = {
        "data": {
            "children": [
                {
                    "kind": "t3",
                    "data": {
                        "id": "html1",
                        "title": "Test post",
                        "selftext": 'Check out <a href="https://example.com">this &amp; that</a>',
                        "url": "https://www.reddit.com/r/test/comments/html1/test/",
                        "permalink": "/r/test/comments/html1/test/",
                        "subreddit": "test",
                        "score": 10,
                        "num_comments": 2,
                        "created_utc": 1706745600,
                        "upvote_ratio": 0.9,
                    },
                }
            ]
        }
    }
    mock_response = httpx.Response(200, json=html_response)
    with (
        _patch_token(src),
        patch.object(
            src._client, "get", new_callable=AsyncMock, return_value=mock_response
        ),
    ):
        results = await src.search(["test"], limit=10)

    assert len(results) == 1
    assert "<" not in results[0].description
    assert "&amp;" not in results[0].description
    assert "this & that" in results[0].description


@pytest.mark.asyncio
async def test_reddit_token_acquisition() -> None:
    src = _make_reddit()
    mock_token_resp = httpx.Response(200, json=MOCK_TOKEN_RESPONSE)
    with patch.object(
        src._auth_client, "post", new_callable=AsyncMock, return_value=mock_token_resp
    ):
        token = await src._ensure_token()
    assert token == "fake-token-abc"
    assert src._access_token == "fake-token-abc"


@pytest.mark.asyncio
async def test_reddit_token_reuses_valid_token() -> None:
    src = _make_reddit()
    mock_token_resp = httpx.Response(200, json=MOCK_TOKEN_RESPONSE)
    with patch.object(
        src._auth_client, "post", new_callable=AsyncMock, return_value=mock_token_resp
    ) as mock_post:
        await src._ensure_token()
        await src._ensure_token()
    mock_post.assert_awaited_once()


@pytest.mark.asyncio
async def test_reddit_token_failure_raises() -> None:
    src = _make_reddit()
    mock_token_resp = httpx.Response(401, json={"error": "invalid_grant"})
    with (
        patch.object(
            src._auth_client,
            "post",
            new_callable=AsyncMock,
            return_value=mock_token_resp,
        ),
        pytest.raises(SourceSearchError, match="OAuth token request failed"),
    ):
        await src._ensure_token()


class TestProductHuntRateLimitBackoff:
    """Every non-200 used to be treated alike, so one 429 zeroed the source.

    Measured in 1 of 8 eval cases. A single backoff recovers it — but the caller
    allows the source only ~30s in total, so an unbounded wait would blow that
    budget and lose the source anyway.
    """

    @pytest.mark.asyncio
    async def test_retries_once_after_a_429(self) -> None:
        src = ProductHuntSource(dev_token="ph-token")
        with (
            patch.object(src._client, "post", new_callable=AsyncMock) as mock_post,
            patch("ideago.sources.producthunt_source.asyncio.sleep", new=AsyncMock()),
        ):
            mock_post.side_effect = [
                httpx.Response(429, headers={"Retry-After": "1"}, json={}),
                httpx.Response(200, json=MOCK_PRODUCTHUNT_TOPICS_RESPONSE),
                httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
                httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
            ]
            results = await src.search(["html to markdown"], limit=10)

        assert results, "a retried 429 should still yield results"

    @pytest.mark.asyncio
    async def test_waits_for_the_duration_the_server_asked_for(self) -> None:
        src = ProductHuntSource(dev_token="ph-token")
        with (
            patch.object(src._client, "post", new_callable=AsyncMock) as mock_post,
            patch(
                "ideago.sources.producthunt_source.asyncio.sleep",
                new_callable=AsyncMock,
            ) as mock_sleep,
        ):
            mock_post.side_effect = [
                httpx.Response(429, headers={"Retry-After": "3"}, json={}),
                httpx.Response(200, json=MOCK_PRODUCTHUNT_TOPICS_RESPONSE),
                httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
                httpx.Response(200, json=MOCK_PRODUCTHUNT_POSTS_RESPONSE),
            ]
            await src.search(["html to markdown"], limit=10)

        mock_sleep.assert_awaited_once_with(3.0)

    @pytest.mark.asyncio
    async def test_gives_up_when_the_wait_exceeds_the_source_budget(self) -> None:
        """Waiting 120s inside a ~30s budget loses the source either way."""
        src = ProductHuntSource(dev_token="ph-token")
        with (
            patch.object(src._client, "post", new_callable=AsyncMock) as mock_post,
            patch(
                "ideago.sources.producthunt_source.asyncio.sleep",
                new_callable=AsyncMock,
            ) as mock_sleep,
        ):
            mock_post.return_value = httpx.Response(
                429, headers={"Retry-After": "120"}, json={}
            )
            with pytest.raises(SourceSearchError):
                await src._graphql("query {}", {})

        mock_sleep.assert_not_awaited()
        assert mock_post.await_count == 1

    @pytest.mark.asyncio
    async def test_uses_a_default_when_no_retry_after_header(self) -> None:
        src = ProductHuntSource(dev_token="ph-token")
        with (
            patch.object(src._client, "post", new_callable=AsyncMock) as mock_post,
            patch(
                "ideago.sources.producthunt_source.asyncio.sleep",
                new_callable=AsyncMock,
            ) as mock_sleep,
        ):
            mock_post.side_effect = [
                httpx.Response(429, json={}),
                httpx.Response(200, json={"data": {}}),
            ]
            await src._graphql("query {}", {})

        mock_sleep.assert_awaited_once_with(2.0)

    @pytest.mark.asyncio
    async def test_unparseable_retry_after_is_not_guessed_at(self) -> None:
        src = ProductHuntSource(dev_token="ph-token")
        with (
            patch.object(src._client, "post", new_callable=AsyncMock) as mock_post,
            patch(
                "ideago.sources.producthunt_source.asyncio.sleep",
                new_callable=AsyncMock,
            ) as mock_sleep,
        ):
            mock_post.return_value = httpx.Response(
                429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, json={}
            )
            with pytest.raises(SourceSearchError):
                await src._graphql("query {}", {})

        mock_sleep.assert_not_awaited()


class TestRedditPublicFallbackBreaker:
    """Reddit closed unauthenticated search.json, so the fallback 403s always.

    The fallback path is serialized behind a lock, so without a breaker each
    analysis pays one sequential round trip per query to learn the same thing
    every time.
    """

    @pytest.mark.asyncio
    async def test_stops_after_the_first_rejection(self) -> None:
        src = RedditSource(client_id="", client_secret="", enable_public_fallback=True)
        with patch.object(src._public_client, "get", new_callable=AsyncMock) as get:
            get.return_value = httpx.Response(403, text="forbidden")
            with pytest.raises(SourceSearchError):
                await src.search(["a", "b", "c", "d", "e"])

        assert get.await_count == 1, "should not retry a structurally closed endpoint"

    @pytest.mark.asyncio
    async def test_a_401_also_trips_the_breaker(self) -> None:
        src = RedditSource(client_id="", client_secret="", enable_public_fallback=True)
        with patch.object(src._public_client, "get", new_callable=AsyncMock) as get:
            get.return_value = httpx.Response(401, text="unauthorized")
            with pytest.raises(SourceSearchError):
                await src.search(["a", "b", "c"])

        assert get.await_count == 1

    @pytest.mark.asyncio
    async def test_a_429_does_not_trip_it(self) -> None:
        """Rate limiting is transient; being locked out is not."""
        src = RedditSource(client_id="", client_secret="", enable_public_fallback=True)
        with patch.object(src._public_client, "get", new_callable=AsyncMock) as get:
            get.return_value = httpx.Response(429, text="slow down")
            with pytest.raises(SourceSearchError):
                await src.search(["a", "b", "c"])

        assert get.await_count == 3


@pytest.mark.asyncio
async def test_concurrent_searches_on_one_source_keep_their_own_state() -> None:
    """Shared source, two runs: neither run's concurrency or diagnostics leak."""
    from ideago.sources.base import QuerySource
    from ideago.sources.query import ResolvedQuery

    class SharedSource(QuerySource):
        def __init__(self) -> None:
            super().__init__(max_concurrent_queries=4)
            self.in_flight: dict[str, int] = {"a": 0, "b": 0}
            self.peak: dict[str, int] = {"a": 0, "b": 0}

        @property
        def platform(self) -> Platform:
            return Platform.GITHUB

        def _new_diagnostics(self) -> dict[str, Any]:
            return {**super()._new_diagnostics(), "source_extra": "kept"}

        async def _search_single_query(
            self, query: ResolvedQuery, limit: int
        ) -> list[RawResult]:
            run = query.text[0]
            self.in_flight[run] += 1
            self.peak[run] = max(self.peak[run], self.in_flight[run])
            await asyncio.sleep(0.01)
            self.in_flight[run] -= 1
            if query.text == "a-bad":
                raise SourceSearchError("github", "boom")
            return [
                RawResult(
                    title=query.text,
                    url=f"https://example.com/{query.text}",
                    platform=Platform.GITHUB,
                )
            ]

    source = SharedSource()
    run_a: dict[str, Any] = {}
    run_b: dict[str, Any] = {}
    await asyncio.gather(
        source.search(["a-1", "a-bad", "a-3"], diagnostics=run_a, max_concurrency=1),
        source.search(["b-1", "b-2", "b-3", "b-4"], diagnostics=run_b),
    )

    assert source.peak == {"a": 1, "b": 4}
    assert run_a["partial_failure"] is True
    assert run_a["failed_queries"] == ["a-bad"]
    assert run_b["partial_failure"] is False
    assert run_b["failed_queries"] == []
    assert run_a["source_extra"] == run_b["source_extra"] == "kept"


def test_json_body_turns_malformed_upstream_json_into_source_error() -> None:
    from ideago.sources.errors import json_body

    assert json_body(httpx.Response(200, json={"ok": 1}), "github") == {"ok": 1}
    with pytest.raises(SourceSearchError, match="Invalid JSON response"):
        json_body(httpx.Response(200, text="<html>rate limited</html>"), "github")
