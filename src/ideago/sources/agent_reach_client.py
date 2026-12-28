"""Shared HTTP /v1 client for Agent Reach Cloud social search sources.

All requests to ``agent-reach.ai/v1/*`` go through ``AgentReachCloudClient``
(ADR-008): it owns the ``Authorization`` header, deterministic per-query
``idempotency_key`` generation, ``HTTP 202`` queued ``task_ref`` polling and
key redaction. It deliberately stays free of ``auth``, ``billing`` and
``http.supabase`` imports.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from typing import Any
from uuid import uuid4

import httpx

from ideago.models.research import Platform, RawResult
from ideago.observability.log_config import get_logger
from ideago.sources.errors import SourceSearchError, json_body
from ideago.sources.query import ResolvedQuery
from ideago.utils.coerce import (
    non_negative_float,
    non_negative_int,
    to_float,
    to_int,
    to_str,
    to_utc_iso,
    unix_to_utc_iso,
)
from ideago.utils.text_utils import decode_entities_and_strip_html

logger = get_logger(__name__)

_DEFAULT_BASE_URL = "https://agent-reach.ai"
_USER_AGENT = "IdeaGo/0.4 (competitor-research-engine)"
_SEARCH_PATH = "/v1/search"
_TASKS_PREFIX = "/v1/tasks/"
_NON_TERMINAL_STATUSES = frozenset(
    {"queued", "pending", "running", "accepted", "processing", "in_progress"}
)
_FAILURE_STATUSES = frozenset({"failed", "unknown", "error", "cancelled", "canceled"})
_TRANSIENT_HTTP_STATUSES = frozenset({502, 503, 504})
_MIN_POLL_SLEEP_SECONDS = 0.25
_REDDIT_COMMENTS_RE = re.compile(r"/comments/([a-z0-9]+)", re.IGNORECASE)
_REDDIT_SUBREDDIT_RE = re.compile(r"/r/([A-Za-z0-9_]+)")


def build_idempotency_key(
    *,
    upstream_platform: str,
    query: str,
    limit: int,
    scope: str,
) -> str:
    """Build a deterministic idempotency key for one logical search action.

    Retrying the same action reuses the same ``scope`` and parameters, keeping
    the key stable so Agent Reach Cloud never double-charges or raises 409.
    """
    material = f"{upstream_platform.strip().lower()}:{limit}:{scope}:{query.strip()}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]
    return f"ideago-{upstream_platform.strip().lower()}-{digest}"


class AgentReachCloudClient:
    """Async client for Agent Reach Cloud ``/v1/search`` and ``/v1/tasks``."""

    def __init__(
        self,
        *,
        api_key: str = "",
        base_url: str = _DEFAULT_BASE_URL,
        timeout: int = 30,
        poll_wait_seconds: int = 15,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._base_url = base_url.strip().rstrip("/") or _DEFAULT_BASE_URL
        self._timeout = max(1, int(timeout))
        self._poll_wait_seconds = max(1, min(int(poll_wait_seconds), 60))
        self._closed = False
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout,
            headers={
                "User-Agent": _USER_AGENT,
                "Accept": "application/json",
            },
            follow_redirects=True,
            transport=transport,
        )

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    def _redact(self, message: str) -> str:
        if not message:
            return ""
        redacted = message
        if self._api_key:
            redacted = redacted.replace(self._api_key, "[REDACTED]")
        return redacted

    async def search_platform(
        self,
        *,
        platform: Platform,
        upstream_platform: str,
        resolved_query: ResolvedQuery,
        limit: int = 10,
        country: str = "",
        idempotency_scope: str | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> list[RawResult]:
        """Run one platform search, polling ``/v1/tasks`` if queued (HTTP 202)."""
        if not self.is_configured():
            return []
        query_text = resolved_query.text.strip()
        if not query_text:
            return []

        capped_limit = max(1, min(int(limit), 50))
        scope = idempotency_scope if idempotency_scope is not None else uuid4().hex[:16]
        idem_key = build_idempotency_key(
            upstream_platform=upstream_platform,
            query=query_text,
            limit=capped_limit,
            scope=scope,
        )
        deadline = time.monotonic() + self._timeout
        wait_budget = self._compute_server_wait_seconds(float(self._timeout))
        payload: dict[str, Any] = {
            "query": query_text,
            "platforms": [upstream_platform],
            "limit": capped_limit,
            "idempotency_key": idem_key,
            "wait_seconds": wait_budget,
        }
        if country.strip():
            payload["country"] = country.strip().lower()

        resp = await self._post_search_with_single_retry(
            platform_label=platform.value,
            payload=payload,
            deadline=deadline,
        )
        body = self._decode_response(
            resp=resp,
            platform_label=platform.value,
        )
        terminal_body = await self._resolve_terminal_body(
            initial_status_code=resp.status_code,
            initial_body=body,
            platform_label=platform.value,
            deadline=deadline,
        )
        self._record_usage_diagnostics(terminal_body, diagnostics)

        status = to_str(terminal_body.get("status")).lower()
        if status == "empty":
            return []
        if status in _FAILURE_STATUSES:
            err_msg = (
                self._extract_error_detail(terminal_body) or f"terminal status={status}"
            )
            if diagnostics is not None:
                diagnostics["agent_reach_terminal_status"] = status
            raise SourceSearchError(platform.value, err_msg)

        items = _extract_items(terminal_body)
        results: list[RawResult] = []
        for item in items:
            built = _build_raw_result(
                item,
                platform=platform,
                resolved_query=resolved_query,
            )
            if built is not None:
                results.append(built)
                if len(results) >= capped_limit:
                    break
        return results

    async def _post_search_with_single_retry(
        self,
        *,
        platform_label: str,
        payload: dict[str, Any],
        deadline: float,
    ) -> httpx.Response:
        """POST ``/v1/search``; retry once with the SAME idempotency_key on transient failure."""
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{platform_label} Agent Reach search timed out")
            req_timeout = min(float(self._timeout), max(0.5, remaining))
            attempt_payload = {
                **payload,
                "wait_seconds": self._compute_server_wait_seconds(req_timeout),
            }
            try:
                resp = await self._client.post(
                    _SEARCH_PATH,
                    json=attempt_payload,
                    headers=self._auth_headers(),
                    timeout=req_timeout,
                )
            except httpx.TimeoutException:
                raise
            except httpx.HTTPError as exc:
                if attempt == 0 and (deadline - time.monotonic()) > 1.0:
                    await asyncio.sleep(0.25)
                    continue
                raise SourceSearchError(
                    platform_label,
                    self._redact(f"HTTP transport error: {type(exc).__name__}"),
                ) from exc

            if (
                resp.status_code in _TRANSIENT_HTTP_STATUSES
                and attempt == 0
                and (deadline - time.monotonic()) > 1.0
            ):
                await asyncio.sleep(0.25)
                continue
            return resp

        raise SourceSearchError(platform_label, "Search retry budget exhausted")

    def _decode_response(
        self,
        *,
        resp: httpx.Response,
        platform_label: str,
    ) -> dict[str, Any]:
        if resp.status_code in (200, 202):
            raw = json_body(resp, platform_label)
            if not isinstance(raw, dict):
                raise SourceSearchError(
                    platform_label,
                    "Unexpected non-object JSON response",
                    status_code=resp.status_code,
                )
            return raw

        detail = f"HTTP {resp.status_code}"
        try:
            err_payload = resp.json()
            if isinstance(err_payload, dict):
                extracted = self._extract_error_detail(err_payload)
                if extracted:
                    detail = extracted
        except ValueError:
            pass
        raise SourceSearchError(
            platform_label,
            detail,
            status_code=resp.status_code,
        )

    async def _resolve_terminal_body(
        self,
        *,
        initial_status_code: int,
        initial_body: dict[str, Any],
        platform_label: str,
        deadline: float,
    ) -> dict[str, Any]:
        status = to_str(initial_body.get("status")).lower()
        needs_poll = initial_status_code == 202 or (
            status in _NON_TERMINAL_STATUSES and bool(_extract_task_uuid(initial_body))
        )
        if not needs_poll:
            return initial_body

        task_uuid = _extract_task_uuid(initial_body)
        if not task_uuid:
            raise SourceSearchError(
                platform_label,
                "Queued response missing task_ref",
                status_code=initial_status_code,
            )

        current = initial_body
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"{platform_label} Agent Reach task {task_uuid} timed out"
                )
            req_timeout = min(float(self._timeout), max(0.5, remaining))
            wait_param = self._compute_server_wait_seconds(req_timeout)
            poll_started = time.monotonic()
            try:
                resp = await self._client.get(
                    f"{_TASKS_PREFIX}{task_uuid}",
                    params={"wait_seconds": wait_param},
                    headers=self._auth_headers(),
                    timeout=req_timeout,
                )
            except httpx.TimeoutException:
                raise
            except httpx.HTTPError as exc:
                raise SourceSearchError(
                    platform_label,
                    self._redact(f"Task poll transport error: {type(exc).__name__}"),
                ) from exc

            current = self._decode_response(resp=resp, platform_label=platform_label)
            current_status = to_str(current.get("status")).lower()
            if resp.status_code == 200 and current_status not in _NON_TERMINAL_STATUSES:
                return current

            elapsed = time.monotonic() - poll_started
            remaining_after = deadline - time.monotonic()
            if remaining_after <= 0:
                raise TimeoutError(
                    f"{platform_label} Agent Reach task {task_uuid} timed out"
                )
            if elapsed < _MIN_POLL_SLEEP_SECONDS:
                await asyncio.sleep(min(_MIN_POLL_SLEEP_SECONDS, remaining_after))

    def _compute_server_wait_seconds(self, socket_timeout: float) -> int:
        """Reserve network RTT margin so server hold ends before httpx socket timeout."""
        safe_hold = int(socket_timeout - 1.5)
        if safe_hold <= 0:
            return 0
        return min(self._poll_wait_seconds, safe_hold)

    def _extract_error_detail(self, payload: dict[str, Any]) -> str:
        err = payload.get("error")
        if isinstance(err, dict):
            code = to_str(err.get("code"))
            msg = to_str(err.get("message") or err.get("detail"))
            combined = f"{code}: {msg}" if code and msg else (msg or code)
            return self._redact(combined)
        if isinstance(err, str) and err.strip():
            return self._redact(err.strip())
        msg = to_str(payload.get("message") or payload.get("detail"))
        return self._redact(msg)

    @staticmethod
    def _record_usage_diagnostics(
        payload: dict[str, Any],
        diagnostics: dict[str, Any] | None,
    ) -> None:
        if diagnostics is None:
            return
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return
        charged = non_negative_float(
            usage.get("charged_usd") if "charged_usd" in usage else usage.get("charged")
        )
        if charged is not None:
            prev = to_float(diagnostics.get("agent_reach_charged_usd", 0.0))
            diagnostics["agent_reach_charged_usd"] = round(prev + charged, 6)
        if usage.get("cached") is True:
            diagnostics["agent_reach_cache_hit"] = True

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self._client.aclose()


def _extract_task_uuid(payload: dict[str, Any]) -> str:
    raw_ref = to_str(payload.get("task_ref") or payload.get("task_id"))
    if not raw_ref:
        return ""
    if raw_ref.lower().startswith("task:"):
        raw_ref = raw_ref[5:].strip()
    return raw_ref.strip("/")


def _extract_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("results", "items"):
        candidate = payload.get(key)
        if isinstance(candidate, list):
            return [entry for entry in candidate if isinstance(entry, dict)]
    nested = payload.get("data")
    if isinstance(nested, dict):
        for key in ("results", "items"):
            candidate = nested.get(key)
            if isinstance(candidate, list):
                return [entry for entry in candidate if isinstance(entry, dict)]
    return []


def _extract_author(item: dict[str, Any]) -> tuple[str, str]:
    author = item.get("author")
    if isinstance(author, dict):
        name = to_str(
            author.get("name") or author.get("nickname") or author.get("display_name")
        )
        handle = to_str(
            author.get("handle") or author.get("username") or author.get("id")
        )
        return name, handle
    if isinstance(author, str):
        return author.strip(), ""
    return (
        to_str(item.get("author_name") or item.get("nickname")),
        to_str(item.get("author_handle") or item.get("username")),
    )


def _extract_engagement(item: dict[str, Any]) -> dict[str, int]:
    raw_metrics = item.get("metrics")
    raw_engagement = item.get("engagement")
    nested: dict[str, Any] = (
        raw_metrics
        if isinstance(raw_metrics, dict)
        else (raw_engagement if isinstance(raw_engagement, dict) else {})
    )

    def _pick(*keys: str) -> int:
        for key in keys:
            val = non_negative_int(item.get(key))
            if val is not None:
                return val
            nested_val = non_negative_int(nested.get(key))
            if nested_val is not None:
                return nested_val
        return 0

    likes = _pick("like_count", "likes", "upvotes", "score", "digg_count")
    comments = _pick("comment_count", "comments", "num_comments", "reply_count")
    collects = _pick(
        "collect_count", "collects", "favorite_count", "favorites", "bookmarks"
    )
    shares = _pick("share_count", "shares", "reposts", "retweet_count")
    views = _pick("view_count", "views", "play_count", "plays")
    return {
        "like_count": likes,
        "comment_count": comments,
        "collect_count": collects,
        "share_count": shares,
        "view_count": views,
    }


def _extract_freshness(item: dict[str, Any]) -> str | None:
    for str_key in (
        "published_at",
        "created_at",
        "reviewed_on",
        "date",
        "timestamp_iso",
    ):
        iso = to_utc_iso(item.get(str_key))
        if iso:
            return iso
    for unix_key in ("created_utc", "pubdate", "timestamp"):
        iso = unix_to_utc_iso(item.get(unix_key))
        if iso:
            return iso
    return None


def _build_raw_result(
    item: dict[str, Any],
    *,
    platform: Platform,
    resolved_query: ResolvedQuery,
) -> RawResult | None:
    url = to_str(item.get("url") or item.get("post_url") or item.get("link"))
    if not url or not url.startswith(("http://", "https://")):
        return None

    raw_title = decode_entities_and_strip_html(
        to_str(item.get("title") or item.get("headline"))
    )
    raw_snippet = decode_entities_and_strip_html(
        to_str(
            item.get("snippet")
            or item.get("description")
            or item.get("content")
            or item.get("text")
        )
    )
    title = raw_title or (raw_snippet[:80] if raw_snippet else url)
    description = raw_snippet[:500] if raw_snippet else ""

    author_name, author_handle = _extract_author(item)
    counts = _extract_engagement(item)
    freshness = _extract_freshness(item)
    engagement_proxy = (
        counts["like_count"]
        + counts["comment_count"] * 2
        + counts["collect_count"] * 2
        + counts["share_count"] * 2
        + min(500, counts["view_count"] // 200)
    )
    native_score = non_negative_float(item.get("score"))
    if native_score is None:
        native_score = float(counts["like_count"] + counts["collect_count"])

    raw_data: dict[str, Any] = {
        "matched_query": resolved_query.text,
        "query_family": resolved_query.family,
        "source_native_score": native_score,
        "engagement_proxy": engagement_proxy,
        "freshness_timestamp": freshness,
        "snippet": description,
        "author_name": author_name,
        "author_handle": author_handle,
        "like_count": counts["like_count"],
        "comment_count": counts["comment_count"],
        "num_comments": counts["comment_count"],
        "collect_count": counts["collect_count"],
        "share_count": counts["share_count"],
        "view_count": counts["view_count"],
        "evidence_ref": to_str(item.get("ref") or item.get("id")),
    }

    if platform == Platform.REDDIT:
        post_id = to_str(item.get("post_id") or item.get("id"))
        if not post_id:
            match = _REDDIT_COMMENTS_RE.search(url)
            post_id = match.group(1) if match else ""
        subreddit = to_str(item.get("subreddit"))
        if not subreddit:
            sub_match = _REDDIT_SUBREDDIT_RE.search(url)
            subreddit = sub_match.group(1) if sub_match else ""
        score_val = to_int(item.get("score")) or counts["like_count"]
        raw_data.update(
            {
                "post_id": post_id,
                "subreddit": subreddit,
                "score": score_val,
                "num_comments": counts["comment_count"],
                "engagement_proxy": score_val + counts["comment_count"],
                "auth_mode": "agent_reach_fallback",
            }
        )

    return RawResult(
        title=title,
        description=description,
        url=url,
        platform=platform,
        raw_data=raw_data,
    )
