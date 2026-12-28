"""Tavily data source — web search via Tavily API.

通过 Tavily API 进行网页搜索。
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal, TypedDict
from urllib.parse import urlsplit

from tavily import AsyncTavilyClient

from ideago.models.research import Platform, RawResult, infer_platform_from_url
from ideago.observability.log_config import get_logger
from ideago.sources.base import QuerySource
from ideago.sources.errors import SourceSearchError
from ideago.sources.query import ResolvedQuery

logger = get_logger(__name__)


class _TavilySearchKwargs(TypedDict, total=False):
    query: str
    max_results: int
    search_depth: Literal["basic", "advanced"]
    days: int


class TavilySource(QuerySource):
    """Searches the web using Tavily's search API."""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "",
        timeout: int = 30,
        max_concurrent_queries: int = 2,
        max_age_days: int = 0,
    ) -> None:
        self._api_key = api_key
        self._timeout = timeout
        super().__init__(max_concurrent_queries=max_concurrent_queries)
        self._max_age_days = max(0, max_age_days)
        if api_key:
            if base_url:
                self._client = AsyncTavilyClient(api_key=api_key, api_base_url=base_url)
            else:
                self._client = AsyncTavilyClient(api_key=api_key)
        else:
            self._client = None

    @property
    def platform(self) -> Platform:
        return Platform.TAVILY

    def is_available(self) -> bool:
        return bool(self._api_key)

    async def _search_single_query(
        self,
        resolved_query: ResolvedQuery,
        limit: int,
    ) -> list[RawResult]:
        if not self._client:
            return []
        query = resolved_query.text
        try:
            search_kwargs: _TavilySearchKwargs = {
                "query": query,
                "max_results": limit,
                "search_depth": "basic",
            }
            if self._max_age_days > 0:
                search_kwargs["days"] = self._max_age_days
            response = await asyncio.wait_for(
                self._client.search(**search_kwargs),
                timeout=self._timeout,
            )
            ranked_items = sorted(
                response.get("results", []),
                key=_tavily_result_rank,
                reverse=True,
            )
            return [
                RawResult(
                    title=item.get("title", ""),
                    description=item.get("content", ""),
                    url=item_url,
                    platform=Platform.TAVILY,
                    raw_data={
                        "matched_query": query,
                        "query_family": resolved_query.family,
                        "source_native_score": item.get("score"),
                        "engagement_proxy": item.get("score"),
                        "freshness_timestamp": None,
                        "score": item.get("score"),
                        "raw_content": item.get("raw_content"),
                        "inferred_host_platform": (
                            inferred.value
                            if (inferred := infer_platform_from_url(item_url))
                            is not None
                            else None
                        ),
                    },
                )
                for item in ranked_items
                if (item_url := str(item.get("url", "") or ""))
            ]
        except TimeoutError:
            logger.warning("Tavily search timed out for '{query}'", query=query)
            raise
        except Exception as exc:
            logger.warning(
                "Tavily search failed for '{query}': {exc}", query=query, exc=exc
            )
            raise SourceSearchError(self.platform.value, str(exc)) from exc

    async def search(
        self,
        queries: list[str],
        limit: int = 10,
        *,
        max_concurrency: int | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> list[RawResult]:
        if self._client is None:
            return []
        return await super().search(
            queries, limit, max_concurrency=max_concurrency, diagnostics=diagnostics
        )


def _tavily_result_rank(item: dict[str, object]) -> tuple[int, float]:
    url = str(item.get("url", "") or "")
    title = str(item.get("title", "") or "")
    content = str(item.get("content", "") or "")
    product_bias = _product_page_bias(url=url, title=title, content=content)
    raw_score = item.get("score")
    native_score = float(raw_score) if isinstance(raw_score, int | float) else 0.0
    return (product_bias, native_score)


def _product_page_bias(*, url: str, title: str, content: str) -> int:
    parsed = urlsplit(url)
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    combined = f"{title} {content}".lower()

    score = 0
    if (
        host.startswith("github.com")
        or "producthunt.com" in host
        or "apps.apple.com" in host
    ):
        score += 6
    if any(
        token in path
        for token in (
            "/product",
            "/products",
            "/app",
            "/apps",
            "/download",
            "/pricing",
            "/docs",
        )
    ):
        score += 4
    if any(
        token in combined
        for token in ("official", "pricing", "product", "download", "docs")
    ):
        score += 2
    if any(
        token in host for token in ("blog.", "medium.com", "substack.com", "dev.to")
    ):
        score -= 6
    if infer_platform_from_url(url) in {
        Platform.XIAOHONGSHU,
        Platform.BILIBILI,
        Platform.X,
        Platform.REDDIT,
        Platform.HACKERNEWS,
    }:
        score -= 5
    if any(
        token in path
        for token in ("/blog", "/news", "/article", "/tutorial", "/review")
    ):
        score -= 5
    if any(
        token in combined
        for token in ("review", "tutorial", "changed my mind", "case study")
    ):
        score -= 3
    return score
