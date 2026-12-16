"""Rate-limit helpers and middleware wiring."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import TYPE_CHECKING

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from ideago.api.errors import ErrorCode
from ideago.http import supabase
from ideago.observability.error_catalog import log_error_event

if TYPE_CHECKING:
    from loguru import Logger
    from starlette.middleware.base import RequestResponseEndpoint

    from ideago.config.settings import Settings

_rate_limit_store: dict[str, list[float]] = defaultdict(list)
# The limiter runs on every matching request; a slow database must degrade to
# the in-memory limiter quickly rather than stall the request.
_PG_RATE_LIMIT_TIMEOUT_SECONDS = 3.0


def get_rate_limit_store() -> dict[str, list[float]]:
    return _rate_limit_store


def clear_rate_limit_state() -> None:
    _rate_limit_store.clear()


def evict_stale_rate_limit_keys(settings) -> int:
    """Remove rate-limit keys whose timestamps have all expired."""
    max_window = max(
        settings.rate_limit_analyze_window_seconds,
        settings.rate_limit_reports_window_seconds,
    )
    now = time.monotonic()
    stale_keys = [
        key
        for key, timestamps in _rate_limit_store.items()
        if not timestamps
        or all(now - timestamp >= max_window for timestamp in timestamps)
    ]
    for key in stale_keys:
        _rate_limit_store.pop(key, None)
    return len(stale_keys)


def _resolve_rate_key(request: Request, user_id: str) -> str:
    if user_id:
        return f"user:{user_id}"
    client_ip = request.client.host if request.client else "unknown"
    return client_ip


def _check_rate_limit_memory(
    key: str, *, max_requests: int, window_seconds: int
) -> bool:
    now = time.monotonic()
    timestamps = _rate_limit_store[key]
    timestamps[:] = [
        timestamp for timestamp in timestamps if now - timestamp < window_seconds
    ]
    if not timestamps:
        _rate_limit_store.pop(key, None)
        timestamps = _rate_limit_store[key]
    if len(timestamps) >= max_requests:
        return True
    timestamps.append(now)
    return False


async def _check_rate_limit_pg(
    logger: Logger,
    key: str,
    *,
    max_requests: int,
    window_seconds: int,
) -> bool:
    payload = {
        "p_key": key,
        "p_max_requests": max_requests,
        "p_window_seconds": window_seconds,
    }
    try:
        response = await supabase.rpc(
            "check_rate_limit", payload, timeout=_PG_RATE_LIMIT_TIMEOUT_SECONDS
        )
        if response.status_code == 200:
            return response.json() is True
        log_error_event(
            logger,
            error_code="RATE_LIMIT_PG_RPC_FAILED",
            subsystem="rate_limit",
            details={"status_code": response.status_code},
            message="check_rate_limit RPC returned non-200",
        )
    except httpx.TimeoutException:
        log_error_event(
            logger,
            error_code="RATE_LIMIT_PG_RPC_TIMEOUT",
            subsystem="rate_limit",
            message="check_rate_limit RPC timeout",
        )
    except httpx.HTTPError:
        log_error_event(
            logger,
            error_code="RATE_LIMIT_PG_RPC_HTTP_ERROR",
            subsystem="rate_limit",
            message="check_rate_limit RPC HTTP error",
            include_exception=True,
        )
    except Exception:
        log_error_event(
            logger,
            error_code="RATE_LIMIT_PG_RPC_UNEXPECTED",
            subsystem="rate_limit",
            message="check_rate_limit RPC unexpected error",
            include_exception=True,
        )
    return _check_rate_limit_memory(
        key, max_requests=max_requests, window_seconds=window_seconds
    )


def register_rate_limit_middleware(
    app: FastAPI,
    *,
    settings: Settings,
    logger: Logger,
) -> None:
    """Wire the API rate-limiter middleware onto the app."""
    use_pg_rate_limit = supabase.is_configured()

    async def _check_rate_limit(
        key: str, *, max_requests: int, window_seconds: int
    ) -> bool:
        if use_pg_rate_limit:
            return await _check_rate_limit_pg(
                logger,
                key,
                max_requests=max_requests,
                window_seconds=window_seconds,
            )
        return _check_rate_limit_memory(
            key, max_requests=max_requests, window_seconds=window_seconds
        )

    @app.middleware("http")
    async def rate_limit_middleware(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        path = request.url.path
        limit_max: int | None = None
        limit_window: int | None = None
        prefix = ""

        if request.method == "POST" and path.endswith("/analyze"):
            limit_max = settings.rate_limit_analyze_max
            limit_window = settings.rate_limit_analyze_window_seconds
            prefix = "analyze:"
        elif (
            request.method == "GET"
            and path.startswith("/api/v1/reports")
            and not path.endswith("/status")
            and not path.endswith("/stream")
        ):
            limit_max = settings.rate_limit_reports_max
            limit_window = settings.rate_limit_reports_window_seconds
            prefix = "reports:"

        if limit_max is not None and limit_window is not None:
            from ideago.auth.dependencies import get_optional_user

            user_id = ""
            try:
                user = await get_optional_user(request)
                if user is not None:
                    user_id = user.id
            except Exception:
                log_error_event(
                    logger,
                    error_code="RATE_LIMIT_USER_RESOLVE_FAILED",
                    subsystem="rate_limit",
                    trace_id=getattr(request.state, "trace_id", ""),
                    message="resolve user in rate-limit middleware failed",
                    include_exception=True,
                )

            rate_key = prefix + _resolve_rate_key(request, user_id)
            if await _check_rate_limit(
                rate_key, max_requests=limit_max, window_seconds=limit_window
            ):
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": ErrorCode.RATE_LIMIT_EXCEEDED.value,
                            "message": "Rate limit exceeded. Please try again later.",
                        }
                    },
                )
        return await call_next(request)
