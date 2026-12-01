"""Per-query failure isolation shared by every data source."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from loguru import logger

from ideago.sources.errors import SourceSearchError
from ideago.sources.isolation import isolate_query


@pytest.fixture
def error_logs() -> list[str]:
    records: list[str] = []
    sink_id = logger.add(lambda message: records.append(str(message)), level="ERROR")
    yield records
    logger.remove(sink_id)


async def _returns(value: list[str]) -> list[str]:
    return value


async def _raises(exc: BaseException) -> list[str]:
    raise exc


async def test_success_returns_key_and_value() -> None:
    assert await isolate_query("q", _returns(["a"])) == ("q", ["a"])


@pytest.mark.parametrize(
    "exc",
    [
        SourceSearchError("github", "boom", status_code=500),
        httpx.ConnectError("refused"),
        TimeoutError(),
    ],
)
async def test_expected_failure_is_returned_quietly(
    exc: Exception, error_logs: list[str]
) -> None:
    key, result = await isolate_query("q", _raises(exc))
    assert key == "q"
    assert result is exc
    assert error_logs == []


async def test_unexpected_failure_is_returned_with_traceback_logged(
    error_logs: list[str],
) -> None:
    bug = AttributeError("'NoneType' object has no attribute 'get'")
    key, result = await isolate_query("q", _raises(bug))
    assert (key, result) == ("q", bug)
    assert len(error_logs) == 1
    assert "Traceback" in error_logs[0]
    assert "AttributeError" in error_logs[0]


async def test_cancellation_propagates() -> None:
    with pytest.raises(asyncio.CancelledError):
        await isolate_query("q", _raises(asyncio.CancelledError()))
