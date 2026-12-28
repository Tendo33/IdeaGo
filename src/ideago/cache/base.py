"""Abstract report repository interface.

所有报告存储后端（文件系统、Supabase PostgreSQL）都实现此协议。
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from pydantic import Field

from ideago.models.base import BaseModel
from ideago.models.research import ResearchReport


class ReportIndex(BaseModel):
    """Summary entry used for report listing across all backends."""

    report_id: str
    query: str
    cache_key: str
    created_at: datetime
    competitor_count: int = Field(default=0)
    user_id: str = Field(default="")


def canonical_raw_query(query: str) -> str:
    """Collapse whitespace and casefold a raw query for L1 fast-cache matching."""
    return " ".join(query.strip().split()).casefold()


class ReportRepository(Protocol):
    """Storage backend for research reports and pipeline status."""

    # ── Report CRUD ──────────────────────────────────────────────

    async def get(self, cache_key: str, *, user_id: str = "") -> ResearchReport | None:
        """Retrieve a cached report by its content-hash cache key.

        When *user_id* is provided, only reports belonging to that user are
        returned (tenant isolation).
        """
        ...

    async def get_by_query(
        self, query: str, *, user_id: str = ""
    ) -> ResearchReport | None:
        """Retrieve a cached report by normalized raw query text (L1 fast-cache)."""
        ...

    async def get_by_id(
        self, report_id: str, *, user_id: str = ""
    ) -> ResearchReport | None:
        """Retrieve a report by its unique ID.

        When *user_id* is provided, only the report belonging to that user is
        returned (tenant isolation at the repository level).
        """
        ...

    async def put(self, report: ResearchReport, *, user_id: str = "") -> None:
        """Store (upsert) a report, optionally associating it with a user."""
        ...

    async def delete(self, report_id: str, *, user_id: str = "") -> bool:
        """Delete a report. Returns True if it existed.

        When *user_id* is provided, only the report belonging to that user
        is deleted (tenant isolation at the repository level).
        """
        ...

    async def list_reports(
        self,
        *,
        limit: int | None = None,
        offset: int = 0,
        user_id: str = "",
        q: str = "",
    ) -> tuple[list[ReportIndex], bool, int]:
        """List reports, optionally filtered by user, sorted newest-first.

        Returns:
            Tuple of (entries, has_next_page, total_count).
        """
        ...

    # ── User ownership ───────────────────────────────────────────

    async def get_report_user_id(self, report_id: str) -> str:
        """Return the owning user_id for a report, or empty string."""
        ...

    # ── Pipeline status ──────────────────────────────────────────

    async def put_status(
        self,
        report_id: str,
        status: str,
        query: str = "",
        *,
        error_code: str | None = None,
        message: str | None = None,
        user_id: str = "",
    ) -> None:
        """Write a pipeline run status record."""
        ...

    async def get_status(self, report_id: str) -> dict | None:
        """Read a pipeline run status. Returns None if not found."""
        ...

    async def remove_status(self, report_id: str) -> None:
        """Remove a pipeline run status record."""
        ...

    # ── Maintenance ──────────────────────────────────────────────

    async def cleanup_expired(self) -> int:
        """Remove expired entries. Returns count of removed reports."""
        ...
