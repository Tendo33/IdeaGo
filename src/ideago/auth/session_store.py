"""Backend-managed custom auth session storage."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from ideago.auth import session_cache
from ideago.http import supabase
from ideago.observability.log_config import get_logger

logger = get_logger(__name__)

_TABLE = "auth_sessions"
# Dev-only store used when Supabase is not configured.
_memory_sessions: dict[str, dict[str, str | None]] = {}


def clear_memory_sessions() -> None:
    """Drop the dev-only in-memory sessions (application shutdown, tests)."""
    _memory_sessions.clear()


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def create_auth_session(user_id: str, *, provider: str = "linuxdo") -> str:
    session_id = uuid.uuid4().hex
    if not supabase.is_configured():
        _memory_sessions[session_id] = {
            "session_id": session_id,
            "user_id": user_id,
            "provider": provider,
            "created_at": _utcnow_iso(),
            "revoked_at": None,
        }
        return session_id

    resp = await supabase.rest(
        "POST",
        _TABLE,
        prefer="return=minimal",
        json={
            "session_id": session_id,
            "user_id": user_id,
            "provider": provider,
        },
    )
    if resp.status_code not in {200, 201, 204}:
        logger.warning(
            "create_auth_session failed: {} {}",
            resp.status_code,
            supabase.safe_error_detail(resp),
        )
        raise RuntimeError("create_auth_session_failed")
    return session_id


async def get_auth_session(session_id: str) -> dict[str, str | None] | None:
    if not session_id:
        return None
    if not supabase.is_configured():
        return _memory_sessions.get(session_id)

    try:
        resp = await supabase.rest(
            "GET",
            _TABLE,
            accept_json=True,
            params={
                "session_id": f"eq.{session_id}",
                "select": "session_id,user_id,provider,created_at,revoked_at",
                "limit": "1",
            },
        )
        if resp.status_code != 200:
            logger.warning(
                "get_auth_session failed: {} {}",
                resp.status_code,
                supabase.safe_error_detail(resp),
            )
            return None
        rows = resp.json()
        if isinstance(rows, list) and rows:
            row = rows[0]
            if isinstance(row, dict):
                return {
                    "session_id": str(row.get("session_id") or ""),
                    "user_id": str(row.get("user_id") or ""),
                    "provider": str(row.get("provider") or ""),
                    "created_at": str(row.get("created_at") or ""),
                    "revoked_at": (
                        str(row.get("revoked_at")) if row.get("revoked_at") else None
                    ),
                }
    except Exception:
        logger.opt(exception=True).warning("get_auth_session error")
    return None


async def is_auth_session_active(session_id: str, *, user_id: str = "") -> bool:
    session = await get_auth_session(session_id)
    if session is None:
        return False
    if user_id and str(session.get("user_id") or "") != user_id:
        return False
    return not bool(session.get("revoked_at"))


async def revoke_auth_session(session_id: str) -> bool:
    if not session_id:
        return False
    # Drop the cached liveness first so the revocation is visible on the very
    # next request rather than after the cache TTL.
    session_cache.invalidate(session_id)
    if not supabase.is_configured():
        session = _memory_sessions.get(session_id)
        if session is None:
            return False
        session["revoked_at"] = _utcnow_iso()
        return True

    try:
        resp = await supabase.rest(
            "PATCH",
            _TABLE,
            prefer="return=minimal",
            params={"session_id": f"eq.{session_id}", "revoked_at": "is.null"},
            json={"revoked_at": _utcnow_iso()},
        )
        return resp.status_code in {200, 204}
    except Exception:
        logger.opt(exception=True).warning("revoke_auth_session error")
        return False
