"""Who may see a report: the one ownership rule shared by every report route."""

from __future__ import annotations

from ideago.api.dependencies import get_pipeline_task_owner
from ideago.api.errors import AppError, ErrorCode
from ideago.cache.base import ReportRepository


async def resolve_report_owner(cache: ReportRepository, report_id: str) -> str:
    """Owner of the active local task, finished report, else runtime status, else ``""``."""
    active_owner = get_pipeline_task_owner(report_id)
    if active_owner:
        return active_owner
    owner_id = await cache.get_report_user_id(report_id)
    if owner_id:
        return owner_id
    status = await cache.get_status(report_id)
    if status:
        return status.get("user_id", "") or ""
    return ""


async def owns_report(cache: ReportRepository, report_id: str, user_id: str) -> bool:
    """True only when an owner resolves and it is ``user_id`` (fail-close)."""
    owner_id = await resolve_report_owner(cache, report_id)
    return bool(owner_id) and owner_id == user_id


async def assert_report_owner(
    cache: ReportRepository, report_id: str, user_id: str
) -> None:
    """Raise 404 unless ``user_id`` owns the report.

    Fail-close: a report with no resolvable owner is treated as not found, and
    another user's report is indistinguishable from a missing one.
    """
    if not await owns_report(cache, report_id, user_id):
        raise AppError(404, ErrorCode.REPORT_NOT_FOUND, "Report not found")
