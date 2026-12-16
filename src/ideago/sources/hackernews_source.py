"""Hacker News data source — searches via Algolia HN API.

通过 Algolia HN API 搜索 Hacker News 讨论帖。
"""

from __future__ import annotations

from collections.abc import Hashable
from datetime import datetime, timedelta, timezone

import httpx

from ideago.models.research import Platform, RawResult
from ideago.observability.log_config import get_logger
from ideago.sources.base import QuerySource
from ideago.sources.errors import SourceSearchError
from ideago.sources.query import ResolvedQuery
from ideago.utils.text_utils import decode_entities_and_strip_html

logger = get_logger(__name__)


class HackerNewsSource(QuerySource):
    """Searches Hacker News stories using the free Algolia HN API."""

    _BASE_URL = "https://hn.algolia.com/api/v1"

    def __init__(
        self,
        timeout: int = 30,
        max_concurrent_queries: int = 2,
        max_age_days: int = 0,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=self._BASE_URL,
            timeout=timeout,
        )
        super().__init__(max_concurrent_queries=max_concurrent_queries)
        self._max_age_days = max(0, max_age_days)

    @property
    def platform(self) -> Platform:
        return Platform.HACKERNEWS

    async def _search_single_query(
        self,
        resolved_query: ResolvedQuery,
        limit: int,
    ) -> list[RawResult]:
        query = resolved_query.text
        try:
            params: dict[str, str | int] = {
                "query": query,
                "tags": "story",
                "hitsPerPage": limit,
            }
            if self._max_age_days > 0:
                cutoff_ts = int(
                    (
                        datetime.now(timezone.utc) - timedelta(days=self._max_age_days)
                    ).timestamp()
                )
                params["numericFilters"] = f"created_at_i>{cutoff_ts}"
            resp = await self._client.get("/search", params=params)
            if resp.status_code != 200:
                logger.warning(
                    "HN API returned {status} for query '{query}'",
                    status=resp.status_code,
                    query=query,
                )
                raise SourceSearchError(
                    self.platform.value,
                    "HN API non-200 response",
                    status_code=resp.status_code,
                )

            data = resp.json()
            result: list[RawResult] = []
            for hit in data.get("hits", []):
                object_id = hit.get("objectID", "")
                if not object_id:
                    continue
                url = (
                    hit.get("url")
                    or f"https://news.ycombinator.com/item?id={object_id}"
                )
                result.append(
                    RawResult(
                        title=hit.get("title", ""),
                        description=decode_entities_and_strip_html(
                            hit.get("story_text") or ""
                        ),
                        url=url,
                        platform=Platform.HACKERNEWS,
                        raw_data={
                            "matched_query": query,
                            "query_family": resolved_query.family,
                            "source_native_score": hit.get("points", 0),
                            "engagement_proxy": int(hit.get("points", 0) or 0)
                            + int(hit.get("num_comments", 0) or 0),
                            "freshness_timestamp": _to_iso8601(hit.get("created_at_i")),
                            "object_id": object_id,
                            "points": hit.get("points", 0),
                            "num_comments": hit.get("num_comments", 0),
                            "author": hit.get("author"),
                        },
                    )
                )
            return result
        except httpx.HTTPError as exc:
            logger.warning(
                "HN search failed for '{query}': {exc}", query=query, exc=exc
            )
            raise SourceSearchError(self.platform.value, str(exc)) from exc

    def _dedup_key(self, result: RawResult) -> Hashable | None:
        return str(result.raw_data.get("object_id", "")) or None

    async def close(self) -> None:
        await self._client.aclose()


def _to_iso8601(value: object) -> str | None:
    if isinstance(value, int | float):
        return datetime.fromtimestamp(float(value), tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    return None
