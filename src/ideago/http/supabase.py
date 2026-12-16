"""Supabase service-role access: the one place that talks to PostgREST.

Every backend read/write against Supabase (tables, RPCs, auth admin) goes
through this module. It owns:

- whether Supabase is configured at all (``is_configured``),
- service-role URL layout (``/rest/v1``, ``/rest/v1/rpc``, ``/auth/v1/admin``;
  user-facing Auth URLs such as JWKS and ``/auth/v1/user`` derive in
  ``Settings``),
- service-role authentication headers,
- pool selection (``ideago.http.clients.get_supabase_client``: data vs. control),
- redaction of upstream error bodies before they reach logs
  (``safe_error_detail``),
- escaping user input used in ``ilike`` filters (``escape_ilike``).

Passing ``timeout`` marks a call as latency-critical (rate limiting, health
probes, audit writes, the webhook ledger, admin stats): it runs on the
control-plane pool with that deadline, so it never queues behind report
traffic on the data pool.

Tests patch ``ideago.http.supabase.get_supabase_client`` to intercept every
Supabase call in one place.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx

from ideago.config.settings import get_settings
from ideago.http.clients import get_supabase_client

__all__ = [
    "auth_admin",
    "escape_ilike",
    "is_configured",
    "ping",
    "rest",
    "rpc",
    "safe_error_detail",
]

# PostgREST error bodies routinely echo table names, column names, constraint
# names and — with `Prefer: return=representation` — whole profile rows. Logging
# them verbatim puts PII and schema details into logs and Sentry breadcrumbs.
# Keep only the machine-readable error code.
_SAFE_ERROR_KEYS = ("code", "error", "error_code")


def is_configured() -> bool:
    """True when both the project URL and the service-role key are set."""
    settings = get_settings()
    return bool(settings.supabase_url and settings.supabase_service_role_key)


def safe_error_detail(response: httpx.Response) -> str:
    """Summarize a failed PostgREST response without echoing its body.

    Returns the upstream error code when the payload exposes one, otherwise a
    content-free marker. Never returns caller data.
    """
    try:
        payload = response.json()
    except ValueError:
        return "unparseable_body"
    if not isinstance(payload, dict):
        return "non_object_body"
    for key in _SAFE_ERROR_KEYS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            # PostgREST codes are short SQLSTATE-ish tokens, safe to log.
            return value.strip()[:64]
    return "no_error_code"


def escape_ilike(value: str) -> str:
    """Escape PostgREST ``ilike`` wildcards and filter syntax so input stays literal."""
    return (
        value.replace("\\", r"\\")
        .replace("%", r"\%")
        .replace("_", r"\_")
        .replace("*", r"\*")
        .replace(",", r"\,")
        .replace("(", r"\(")
        .replace(")", r"\)")
    )


def _headers(*, prefer: str | None, accept_json: bool) -> dict[str, str]:
    key = get_settings().supabase_service_role_key
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if accept_json:
        headers["Accept"] = "application/json"
    if prefer:
        headers["Prefer"] = prefer
    return headers


async def _send(
    method: str,
    path: str,
    *,
    params: Mapping[str, str] | None = None,
    json: Any = None,
    prefer: str | None = None,
    accept_json: bool = False,
    timeout: float | None = None,
) -> httpx.Response:
    # Dispatch through the verb methods and pass only what is set, so the
    # request shape stays identical to a hand-written ``client.post(...)``.
    kwargs: dict[str, Any] = {
        "headers": _headers(prefer=prefer, accept_json=accept_json),
    }
    if params is not None:
        kwargs["params"] = params
    if json is not None:
        kwargs["json"] = json
    if timeout is not None:
        kwargs["timeout"] = timeout
    url = f"{get_settings().supabase_url}/{path}"
    pool = get_supabase_client(control=timeout is not None)
    send = getattr(pool, method.lower())
    response: httpx.Response = await send(url, **kwargs)
    return response


async def rest(
    method: str,
    table: str,
    *,
    params: Mapping[str, str] | None = None,
    json: Any = None,
    prefer: str | None = None,
    accept_json: bool = False,
    timeout: float | None = None,
) -> httpx.Response:
    """Call ``/rest/v1/<table>`` with service-role credentials."""
    return await _send(
        method,
        f"rest/v1/{table}",
        params=params,
        json=json,
        prefer=prefer,
        accept_json=accept_json,
        timeout=timeout,
    )


async def rpc(
    function: str,
    payload: Mapping[str, Any] | None = None,
    *,
    accept_json: bool = False,
    timeout: float | None = None,
) -> httpx.Response:
    """Call the Postgres function ``public.<function>`` via ``/rest/v1/rpc``."""
    return await _send(
        "POST",
        f"rest/v1/rpc/{function}",
        json=dict(payload or {}),
        accept_json=accept_json,
        timeout=timeout,
    )


async def auth_admin(
    method: str, path: str, *, timeout: float | None = None
) -> httpx.Response:
    """Call the Supabase auth admin API at ``/auth/v1/admin/<path>``."""
    return await _send(method, f"auth/v1/admin/{path}", timeout=timeout)


async def ping(*, timeout: float | None = None) -> httpx.Response:
    """GET the PostgREST root; used by readiness probes."""
    return await _send("GET", "rest/v1/", timeout=timeout)
