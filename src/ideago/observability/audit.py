"""Structured audit logging via Supabase.

Records security-relevant events (admin actions, login, account deletion)
into the ``audit_log`` table. Falls back to application logging when
Supabase is not configured.
"""

from __future__ import annotations

from typing import Any

from ideago.http import supabase
from ideago.observability.log_config import get_logger

logger = get_logger(__name__)

# Audit writes sit on user-facing request paths; fail fast and fall back to logs.
_AUDIT_TIMEOUT_SECONDS = 5.0


async def log_audit_event(
    *,
    actor_id: str,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    """Persist an audit event to the ``audit_log`` table.

    Falls back to structured logging when Supabase is unavailable.
    """
    log_payload = {
        "actor_id": actor_id,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "metadata": metadata or {},
        "ip_address": ip_address,
    }

    if not supabase.is_configured():
        logger.info("audit_event (log-only): {}", log_payload)
        return

    row = {
        "actor_id": actor_id,
        "action": action,
        "target_type": target_type or "",
        "target_id": target_id or "",
        "metadata": metadata or {},
        "ip_address": ip_address or "",
    }
    try:
        resp = await supabase.rest(
            "POST",
            "audit_log",
            prefer="return=minimal",
            timeout=_AUDIT_TIMEOUT_SECONDS,
            json=row,
        )
        if resp.status_code not in {200, 201}:
            logger.warning(
                "Failed to insert audit log ({}): {}",
                resp.status_code,
                supabase.safe_error_detail(resp),
            )
    except Exception:
        logger.opt(exception=True).warning("Audit log insert failed")
        logger.info("audit_event (fallback): {}", log_payload)
