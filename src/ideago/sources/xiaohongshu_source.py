"""Xiaohongshu (RedNote) data source backed by Agent Reach Cloud."""

from __future__ import annotations

from typing import Any

from ideago.models.research import Platform, RawResult
from ideago.sources.agent_reach_client import AgentReachCloudClient
from ideago.sources.base import QuerySource
from ideago.sources.query import ResolvedQuery, resolve_queries


class XiaohongshuSource(QuerySource):
    """Searches Xiaohongshu notes and buyer feedback via Agent Reach Cloud."""

    def __init__(
        self,
        *,
        client: AgentReachCloudClient,
        enabled: bool = True,
        max_concurrent_queries: int = 2,
    ) -> None:
        super().__init__(max_concurrent_queries=max_concurrent_queries)
        self._client = client
        self._enabled = enabled

    @property
    def platform(self) -> Platform:
        return Platform.XIAOHONGSHU

    def is_available(self) -> bool:
        return self._enabled and self._client.is_configured()

    async def _search_single_query(
        self,
        query: ResolvedQuery,
        limit: int,
        diagnostics: dict[str, Any] | None = None,
    ) -> list[RawResult]:
        if not self.is_available():
            return []
        return await self._client.search_platform(
            platform=self.platform,
            upstream_platform="xiaohongshu",
            resolved_query=query,
            limit=limit,
            diagnostics=diagnostics,
        )

    async def search(
        self,
        queries: list[str],
        limit: int = 10,
        *,
        max_concurrency: int | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> list[RawResult]:
        if not self.is_available():
            return []
        resolved = resolve_queries(queries)
        if not resolved:
            return []
        search_diagnostics = self._start_diagnostics(diagnostics)
        return await self._search_all(
            resolved,
            lambda query: self._search_single_query(query, limit, search_diagnostics),
            self._concurrency(max_concurrency),
            search_diagnostics,
        )

    async def close(self) -> None:
        await self._client.close()
