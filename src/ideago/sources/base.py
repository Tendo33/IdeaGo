"""What the pipeline needs from a source, and the shared query fan-out.

``DataSource`` is the contract the pipeline programs against. ``QuerySource``
implements the parts every concrete source shares: per-run concurrency, the
partial-failure diagnostics the pipeline reports, and running many queries
concurrently with per-query failure isolation and result de-duplication.
A source normally only implements ``platform`` and ``_search_single_query``.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Hashable
from typing import Any, Protocol, runtime_checkable

import httpx

from ideago.models.research import Platform, RawResult
from ideago.observability.log_config import get_logger
from ideago.sources.isolation import isolate_query
from ideago.sources.query import ResolvedQuery, resolve_queries

logger = get_logger(__name__)


@runtime_checkable
class DataSource(Protocol):
    """Interface the pipeline uses for every search platform."""

    @property
    def platform(self) -> Platform: ...

    @property
    def max_concurrent_queries(self) -> int: ...

    def is_available(self) -> bool: ...

    async def search(self, queries: list[str], limit: int = 10) -> list[RawResult]: ...

    def set_runtime_max_concurrent_queries(self, value: int | None) -> None: ...

    def consume_last_search_diagnostics(self) -> dict[str, Any]: ...

    async def close(self) -> None: ...


# asyncio.TimeoutError is only an alias of TimeoutError from Python 3.11 on.
_TIMEOUT_ERRORS = (httpx.TimeoutException, TimeoutError, asyncio.TimeoutError)


def _is_timeout(exc: Exception) -> bool:
    return any(isinstance(error, _TIMEOUT_ERRORS) for error in (exc, exc.__cause__))


class QuerySource(ABC):
    """Base for sources that run one upstream request per query."""

    def __init__(self, *, max_concurrent_queries: int) -> None:
        self._max_concurrent_queries = max(1, max_concurrent_queries)
        self._runtime_max_concurrent_queries: int | None = None
        self._last_search_diagnostics = self._new_diagnostics()

    @property
    @abstractmethod
    def platform(self) -> Platform: ...

    @property
    def max_concurrent_queries(self) -> int:
        return self._max_concurrent_queries

    def is_available(self) -> bool:
        return True

    def set_runtime_max_concurrent_queries(self, value: int | None) -> None:
        """Let the pipeline lower concurrency for one run (``None`` restores it)."""
        self._runtime_max_concurrent_queries = max(1, int(value)) if value else None

    def consume_last_search_diagnostics(self) -> dict[str, Any]:
        """Return diagnostics of the last search and reset them."""
        payload = self._last_search_diagnostics
        self._last_search_diagnostics = self._new_diagnostics()
        return payload

    async def close(self) -> None:
        """Release network clients; sources without any keep the default."""
        return None

    async def search(self, queries: list[str], limit: int = 10) -> list[RawResult]:
        resolved = resolve_queries(queries)
        if not resolved:
            return []
        self._reset_diagnostics()
        return await self._search_all(
            resolved,
            lambda query: self._search_single_query(query, limit),
            self._concurrency(),
        )

    async def _search_single_query(
        self, query: ResolvedQuery, limit: int
    ) -> list[RawResult]:
        raise NotImplementedError

    def _dedup_key(self, result: RawResult) -> Hashable | None:
        """Identity used to drop duplicates across queries; ``None`` drops the result."""
        return result.url

    def _new_diagnostics(self) -> dict[str, Any]:
        return {"partial_failure": False, "failed_queries": [], "timed_out_queries": []}

    def _reset_diagnostics(self, **extra: object) -> None:
        self._last_search_diagnostics = {**self._new_diagnostics(), **extra}

    def _concurrency(self) -> int:
        return self._runtime_max_concurrent_queries or self._max_concurrent_queries

    async def _search_all(
        self,
        queries: list[ResolvedQuery],
        search_one: Callable[[ResolvedQuery], Awaitable[list[RawResult]]],
        max_concurrency: int,
    ) -> list[RawResult]:
        """Run ``search_one`` per query, merge de-duplicated results.

        Some queries failing is a partial failure recorded in diagnostics; all
        of them failing raises the first error.
        """
        semaphore = asyncio.Semaphore(max_concurrency)

        async def run(query: ResolvedQuery) -> tuple[str, list[RawResult] | Exception]:
            async with semaphore:
                return await isolate_query(query.text, search_one(query))

        outcomes = await asyncio.gather(*(run(query) for query in queries))
        results: list[RawResult] = []
        seen: set[Hashable] = set()
        failed_queries: list[str] = []
        timed_out_queries: list[str] = []
        first_error: Exception | None = None
        for query_text, outcome in outcomes:
            if isinstance(outcome, Exception):
                failed_queries.append(query_text)
                first_error = first_error or outcome
                if _is_timeout(outcome):
                    timed_out_queries.append(query_text)
                logger.warning(
                    "Source query failure: platform={}, query={}, error_type={}",
                    self.platform.value,
                    query_text,
                    type(outcome).__name__,
                )
                continue
            for result in outcome:
                key = self._dedup_key(result)
                if key is None or key in seen:
                    continue
                seen.add(key)
                results.append(result)
        if failed_queries and results:
            self._last_search_diagnostics.update(
                partial_failure=True,
                failed_queries=failed_queries,
                timed_out_queries=timed_out_queries,
            )
            return results
        if first_error is not None:
            raise first_error
        return results
