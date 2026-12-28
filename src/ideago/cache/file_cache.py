"""Local JSON file cache for research reports.

本地 JSON 文件缓存，用于存储和检索调研报告。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ideago.cache.base import ReportIndex, canonical_raw_query
from ideago.models.research import ResearchReport
from ideago.observability.log_config import get_logger

logger = get_logger(__name__)


class FileCache:
    """File-based cache that stores reports as JSON files with a central index.

    **Development only** — not suitable for production deployments because it
    lacks cross-process safety, RLS, and does not guarantee tenant isolation.
    Use ``SupabaseReportRepository`` in production.
    """

    def __init__(
        self, cache_dir: str, ttl_hours: int = 24, *, max_entries: int = 500
    ) -> None:
        self._dir = Path(cache_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._ttl_hours = ttl_hours
        self._max_entries = max_entries
        self._index_path = self._dir / "_index.json"
        self._index_lock = threading.Lock()
        self._cached_index: list[ReportIndex] | None = None
        self._cached_index_sig: tuple[int, int] | None = None
        self._cached_by_id: dict[str, ReportIndex] = {}

    def _is_expired(self, created_at: datetime, *, has_owner: bool = False) -> bool:
        if has_owner:
            return False
        age = datetime.now(UTC) - created_at
        return age.total_seconds() > self._ttl_hours * 3600

    def _index_stat_sig(self) -> tuple[int, int] | None:
        try:
            st = self._index_path.stat()
            return (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return None

    def _set_cached_index(
        self, entries: list[ReportIndex], sig: tuple[int, int] | None
    ) -> None:
        self._cached_index = list(entries)
        self._cached_index_sig = sig
        self._cached_by_id = {entry.report_id: entry for entry in entries}

    def _read_index(self) -> list[ReportIndex]:
        sig = self._index_stat_sig()
        if sig is None:
            self._set_cached_index([], None)
            return []
        if self._cached_index is not None and self._cached_index_sig == sig:
            return list(self._cached_index)
        try:
            data = json.loads(self._index_path.read_text(encoding="utf-8"))
            parsed = [ReportIndex.model_validate(entry) for entry in data]
            self._set_cached_index(parsed, sig)
            return list(parsed)
        except Exception:
            logger.warning("Failed to read cache index, starting fresh")
            self._set_cached_index([], None)
            return []

    def _lookup_entry_by_id(self, report_id: str) -> ReportIndex | None:
        self._read_index()
        return self._cached_by_id.get(report_id)

    def _write_index(self, entries: list[ReportIndex]) -> None:
        data = [e.model_dump(mode="json") for e in entries]
        temp_path = self._dir / f".{self._index_path.name}.{uuid4().hex}.tmp"
        temp_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp_path.replace(self._index_path)
        self._set_cached_index(entries, self._index_stat_sig())

    async def get(self, cache_key: str, *, user_id: str = "") -> ResearchReport | None:
        """Retrieve a cached report by cache key. Returns None if missing or expired.

        When *user_id* is provided, only reports belonging to that user are
        returned (tenant isolation).
        """
        return await asyncio.to_thread(self._get_sync, cache_key, user_id)

    def _get_sync(self, cache_key: str, user_id: str = "") -> ResearchReport | None:
        with self._index_lock:
            index = self._read_index()
        for entry in index:
            if entry.cache_key == cache_key:
                if entry.user_id != user_id:
                    continue
                if self._is_expired(entry.created_at, has_owner=bool(entry.user_id)):
                    return None
                report_path = self._dir / f"{entry.report_id}.json"
                if not report_path.exists():
                    return None
                try:
                    data = json.loads(report_path.read_text(encoding="utf-8"))
                    return ResearchReport.model_validate(data)
                except Exception:
                    logger.warning("Failed to read cached report {}", entry.report_id)
                    return None
        return None

    async def get_by_query(
        self, query: str, *, user_id: str = ""
    ) -> ResearchReport | None:
        """Retrieve a cached report by normalized raw query string (0-LLM L1 cache)."""
        return await asyncio.to_thread(self._get_by_query_sync, query, user_id)

    def _get_by_query_sync(
        self, query: str, user_id: str = ""
    ) -> ResearchReport | None:
        normalized = canonical_raw_query(query)
        if not normalized:
            return None
        with self._index_lock:
            index = self._read_index()
        candidates = sorted(index, key=lambda e: e.created_at, reverse=True)
        for entry in candidates:
            if canonical_raw_query(entry.query) != normalized:
                continue
            if entry.user_id != user_id:
                continue
            if self._is_expired(entry.created_at, has_owner=bool(entry.user_id)):
                continue
            report_path = self._dir / f"{entry.report_id}.json"
            if not report_path.exists():
                continue
            try:
                data = json.loads(report_path.read_text(encoding="utf-8"))
                return ResearchReport.model_validate(data)
            except Exception:
                logger.warning("Failed to read cached report {}", entry.report_id)
                return None
        return None

    async def get_by_id(
        self, report_id: str, *, user_id: str = ""
    ) -> ResearchReport | None:
        """Retrieve a cached report by its ID.

        When *user_id* is provided, cross-checks the index to ensure the
        report belongs to that user (tenant isolation).
        """
        return await asyncio.to_thread(self._get_by_id_sync, report_id, user_id)

    def _get_by_id_sync(
        self, report_id: str, user_id: str = ""
    ) -> ResearchReport | None:
        if user_id:
            with self._index_lock:
                entry = self._lookup_entry_by_id(report_id)
            if entry is None:
                return None
            if entry.user_id != user_id:
                return None
        report_path = self._dir / f"{report_id}.json"
        if not report_path.exists():
            return None
        try:
            data = json.loads(report_path.read_text(encoding="utf-8"))
            report = ResearchReport.model_validate(data)
            has_owner = bool(user_id)
            if not has_owner:
                with self._index_lock:
                    owner_entry = self._lookup_entry_by_id(report_id)
                has_owner = bool(owner_entry and owner_entry.user_id)
            if self._is_expired(report.created_at, has_owner=has_owner):
                return None
            return report
        except Exception:
            logger.warning("Failed to read cached report {}", report_id)
            return None

    async def put(self, report: ResearchReport, *, user_id: str = "") -> None:
        """Store a report in the cache, associating it with *user_id*."""
        await asyncio.to_thread(self._put_sync, report, user_id)

    def _put_sync(self, report: ResearchReport, user_id: str = "") -> None:
        report_path = self._dir / f"{report.id}.json"
        report_path.write_text(
            report.model_dump_json(indent=2),
            encoding="utf-8",
        )

        with self._index_lock:
            index = self._read_index()
            if user_id:
                replaced_ids: list[str] = []
                index = [e for e in index if e.report_id != report.id]
            else:
                replaced_ids = [
                    e.report_id
                    for e in index
                    if not e.user_id
                    and e.cache_key == report.intent.cache_key
                    and e.report_id != report.id
                ]
                index = [
                    e
                    for e in index
                    if not (
                        e.report_id == report.id
                        or (not e.user_id and e.cache_key == report.intent.cache_key)
                    )
                ]
            for stale_id in replaced_ids:
                stale_file = self._dir / f"{stale_id}.json"
                if stale_file.exists():
                    stale_file.unlink()
            index.append(
                ReportIndex(
                    report_id=report.id,
                    query=report.query,
                    cache_key=report.intent.cache_key,
                    created_at=report.created_at,
                    competitor_count=len(report.competitors),
                    user_id=user_id,
                )
            )
            if len(index) > self._max_entries:
                owned = [e for e in index if e.user_id]
                anonymous = [e for e in index if not e.user_id]
                anonymous.sort(key=lambda e: e.created_at, reverse=True)
                keep_anonymous = max(0, self._max_entries - len(owned))
                evicted = anonymous[keep_anonymous:]
                index = owned + anonymous[:keep_anonymous]
                index.sort(key=lambda e: e.created_at, reverse=True)
                for entry in evicted:
                    victim = self._dir / f"{entry.report_id}.json"
                    if victim.exists():
                        victim.unlink()
                    logger.debug("Evicted cache entry {}", entry.report_id)
            self._write_index(index)

    async def list_reports(
        self,
        *,
        limit: int | None = None,
        offset: int = 0,
        user_id: str = "",
        q: str = "",
    ) -> tuple[list[ReportIndex], bool, int]:
        """List cached reports, excluding expired entries.

        When *user_id* is provided, only reports belonging to that user are
        returned.

        Returns:
            Tuple of (entries, has_next_page, total_count) where total_count is
            the full count before pagination.
        """
        return await asyncio.to_thread(
            self._list_reports_sync, limit, offset, user_id, q
        )

    def _list_reports_sync(
        self,
        limit: int | None = None,
        offset: int = 0,
        user_id: str = "",
        q: str = "",
    ) -> tuple[list[ReportIndex], bool, int]:
        with self._index_lock:
            index = self._read_index()
        reports = [
            e
            for e in index
            if not self._is_expired(e.created_at, has_owner=bool(e.user_id))
        ]
        if user_id:
            reports = [e for e in reports if e.user_id == user_id]
        normalized_q = q.strip().lower()
        if normalized_q:
            reports = [e for e in reports if normalized_q in e.query.lower()]
        reports.sort(key=lambda entry: entry.created_at, reverse=True)
        total = len(reports)
        has_next = False
        if offset > 0:
            reports = reports[offset:]
        if limit is not None:
            has_next = len(reports) > limit
            reports = reports[:limit]
        return reports, has_next, total

    def _get_report_user_id_sync(self, report_id: str) -> str:
        """Return the user_id for a report, or empty string."""
        with self._index_lock:
            entry = self._lookup_entry_by_id(report_id)
        return entry.user_id if entry is not None else ""

    async def get_report_user_id(self, report_id: str) -> str:
        """Return the user_id for a report, or empty string (async)."""
        return await asyncio.to_thread(self._get_report_user_id_sync, report_id)

    async def delete(self, report_id: str, *, user_id: str = "") -> bool:
        """Delete a cached report by ID.

        When *user_id* is provided, only deletes if the report belongs
        to that user (tenant isolation).
        """
        return await asyncio.to_thread(self._delete_sync, report_id, user_id)

    def _delete_sync(self, report_id: str, user_id: str = "") -> bool:
        with self._index_lock:
            index = self._read_index()
            if user_id:
                entry = next((e for e in index if e.report_id == report_id), None)
                if entry is None:
                    return False
                if entry.user_id != user_id:
                    return False
            new_index = [e for e in index if e.report_id != report_id]
            if len(new_index) >= len(index):
                return False
            self._write_index(new_index)

        report_path = self._dir / f"{report_id}.json"
        if report_path.exists():
            report_path.unlink()
        status_path = self._dir / f"{report_id}.status.json"
        if status_path.exists():
            status_path.unlink()
        return True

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
        """Write a lightweight status file for a pipeline run."""
        await asyncio.to_thread(
            self._put_status_sync,
            report_id,
            status,
            query,
            error_code,
            message,
            user_id,
        )

    def _put_status_sync(
        self,
        report_id: str,
        status: str,
        query: str,
        error_code: str | None,
        message: str | None,
        user_id: str = "",
    ) -> None:
        status_path = self._dir / f"{report_id}.status.json"
        data: dict[str, str] = {
            "report_id": report_id,
            "status": status,
            "query": query,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        if error_code:
            data["error_code"] = error_code
        if message:
            data["message"] = message
        if user_id:
            data["user_id"] = user_id
        status_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    async def get_status(self, report_id: str) -> dict | None:
        """Read a pipeline status file. Returns None if not found."""
        return await asyncio.to_thread(self._get_status_sync, report_id)

    def _get_status_sync(self, report_id: str) -> dict | None:
        status_path = self._dir / f"{report_id}.status.json"
        if not status_path.exists():
            return None
        try:
            return json.loads(status_path.read_text(encoding="utf-8"))
        except Exception:
            return None

    async def remove_status(self, report_id: str) -> None:
        """Remove a pipeline status file."""
        await asyncio.to_thread(self._remove_status_sync, report_id)

    def _remove_status_sync(self, report_id: str) -> None:
        status_path = self._dir / f"{report_id}.status.json"
        if status_path.exists():
            status_path.unlink()

    async def cleanup_expired(self) -> int:
        """Remove all expired cache entries. Returns count of removed entries."""
        return await asyncio.to_thread(self._cleanup_expired_sync)

    def _cleanup_expired_sync(self) -> int:
        with self._index_lock:
            index = self._read_index()
            kept: list[ReportIndex] = []
            removed = 0
            for entry in index:
                if self._is_expired(entry.created_at, has_owner=bool(entry.user_id)):
                    report_path = self._dir / f"{entry.report_id}.json"
                    if report_path.exists():
                        report_path.unlink()
                    removed += 1
                else:
                    kept.append(entry)
            self._write_index(kept)

        kept_report_ids = {entry.report_id for entry in kept}
        for status_path in self._dir.glob("*.status.json"):
            report_id = status_path.name.removesuffix(".status.json")
            if report_id in kept_report_ids:
                continue
            report_path = self._dir / f"{report_id}.json"
            if report_path.exists():
                continue
            if _is_stale_status_file(status_path, self._ttl_hours):
                with contextlib.suppress(OSError):
                    status_path.unlink()

        return removed


def _is_stale_status_file(status_path: Path, ttl_hours: int) -> bool:
    """Return whether a status file is stale enough to be cleaned up."""
    try:
        payload = json.loads(status_path.read_text(encoding="utf-8"))
    except Exception:
        return True

    raw_updated_at = payload.get("updated_at")
    if not isinstance(raw_updated_at, str):
        return True
    try:
        updated_at = datetime.fromisoformat(raw_updated_at)
    except ValueError:
        return True

    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    age_seconds = (datetime.now(UTC) - updated_at).total_seconds()
    return age_seconds > ttl_hours * 3600
