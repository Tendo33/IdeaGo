"""The one place a single source query may fail without failing its siblings."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar

import httpx

from ideago.observability.log_config import get_logger
from ideago.sources.errors import SourceSearchError

logger = get_logger(__name__)

K = TypeVar("K")
T = TypeVar("T")

# Failures an external API is expected to produce. Anything else is most likely
# a bug in our own parsing code, so it is logged with its traceback.
_EXPECTED_FAILURES = (
    SourceSearchError,
    httpx.HTTPError,
    asyncio.TimeoutError,
    TimeoutError,
    OSError,
)


async def isolate_query(key: K, work: Awaitable[T]) -> tuple[K, T | Exception]:
    """Await ``work`` and return its failure as a value instead of raising it.

    A source runs many queries concurrently; one bad query must not cancel the
    others, so the caller gets ``(key, exception)`` and decides how to report it.
    Cancellation (``BaseException``) still propagates.
    """
    try:
        return key, await work
    except Exception as exc:  # noqa: BLE001 # Sole isolation boundary for per-query failures.
        if not isinstance(exc, _EXPECTED_FAILURES):
            logger.opt(exception=exc).error(
                "Unexpected error in source query {}: {}", key, type(exc).__name__
            )
        return key, exc
