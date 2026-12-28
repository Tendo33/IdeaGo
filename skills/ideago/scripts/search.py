#!/usr/bin/env python3
"""Search public idea-validation sources and print normalized JSON.

Stdlib only (Python 3.9+). Each source returns a list of items with the shape:
  {platform, title, url, snippet, date, metrics}

Usage:
  search.py hn "claude code gui" "claude code desktop"
  search.py appstore "habit tracker" --country cn
  search.py github "claude code gui" --max-age-days 365
  search.py xiaohongshu "会议纪要 避坑" "录音转文字 不好用"
  search.py bilibili "AI 会议纪要 测评"
  search.py x "claude code gui"
  search.py reddit "claude code gui"
  search.py all "claude code gui"   # hn + github (+ appstore with --with-appstore,
                                    # + optional Agent Reach Cloud social sources)

Optional environment variables:
  GITHUB_TOKEN / GH_TOKEN           Higher GitHub search rate limits (or `gh` CLI login)
  AGENT_REACH_API_KEY               Enables xiaohongshu, bilibili, x, and reddit via
                                    https://agent-reach.ai/v1 (never echoed in output)
  AGENT_REACH_BASE_URL              Override Agent Reach endpoint (default: https://agent-reach.ai)
  AGENT_REACH_ENABLED_PLATFORMS     Comma-separated subset (default: xiaohongshu,bilibili,x,reddit)
  AGENT_REACH_WAIT_SECONDS          Long-poll hold per request in seconds (default: 12)

Chinese-language gating: xiaohongshu and bilibili require CJK characters in the
query by default; pure-English queries are recorded under "skipped" with zero
HTTP requests and zero credit usage.

Failures are reported per query under "errors" instead of aborting, so the
caller can note degraded sources in the confidence section.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

USER_AGENT = "ideago-skill/1.1 (idea validation research)"
TIMEOUT = 20
AGENT_REACH_DEADLINE_SECONDS = 30
AGENT_REACH_DEFAULT_BASE_URL = "https://agent-reach.ai"
AGENT_REACH_DEFAULT_PLATFORMS = ("xiaohongshu", "bilibili", "x", "reddit")
ZH_ONLY_SOURCES = frozenset({"xiaohongshu", "bilibili"})
UTC = timezone.utc  # datetime.UTC needs Python 3.11

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_REDDIT_SUBREDDIT_RE = re.compile(r"/r/([A-Za-z0-9_]+)")
_NON_TERMINAL_STATUSES = frozenset(
    {"queued", "pending", "running", "accepted", "processing", "in_progress"}
)
_FAILURE_STATUSES = frozenset(
    {"failed", "unknown", "error", "cancelled", "canceled"}
)
_TRANSIENT_HTTP_CODES = frozenset({502, 503, 504})
_STRIP_QUERY_KEYS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "spm_id_from",
        "vd_source",
        "xhsshare",
        "xsec_token",
        "xsec_source",
        "s",
        "t",
    }
)


def _has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text or ""))


def _redact_secret(text: str, secret: str) -> str:
    if not text:
        return ""
    if secret:
        return text.replace(secret, "[REDACTED]")
    return text


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    raw = str(value).strip()
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    without_tags = _HTML_TAG_RE.sub(" ", unescaped)
    return " ".join(without_tags.split())


def _clip(text: Any, limit: int = 400) -> str:
    cleaned = _clean_text(text)
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def _iso_from_ts(ts: Any) -> str:
    if ts in (None, "", 0, "0"):
        return ""
    try:
        numeric = float(ts)
    except (TypeError, ValueError):
        return ""
    if numeric <= 0:
        return ""
    if numeric > 1e12:
        numeric /= 1000.0
    try:
        return datetime.fromtimestamp(numeric, tz=UTC).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def _normalize_date(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return _iso_from_ts(value)
    raw = str(value).strip()
    if not raw:
        return ""
    if raw.isdigit():
        return _iso_from_ts(int(raw))
    if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
        return raw[:10]
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed.date().isoformat()
    except ValueError:
        return ""


def _non_negative_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(float(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _canonical_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw
    host = (parts.hostname or "").lower()
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    if host == "twitter.com":
        host = "x.com"
    elif host in {"old.reddit.com", "new.reddit.com", "np.reddit.com", "sh.reddit.com"}:
        host = "reddit.com"
    path = parts.path.rstrip("/") or "/"
    kept_params = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in _STRIP_QUERY_KEYS
    ]
    kept_params.sort()
    query_str = urllib.parse.urlencode(kept_params)
    scheme = "https" if parts.scheme in {"http", "https", ""} else parts.scheme.lower()
    return urllib.parse.urlunsplit((scheme, host, path, query_str, ""))


def _get_json(
    url: str, params: dict[str, Any], headers: dict[str, str] | None = None
) -> dict[str, Any]:
    full_url = f"{url}?{urllib.parse.urlencode(params)}" if params else url
    request = urllib.request.Request(
        full_url, headers={"User-Agent": USER_AGENT, **(headers or {})}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def search_hn(
    query: str, limit: int, max_age_days: int, **_: object
) -> list[dict[str, Any]]:
    params: dict[str, object] = {"query": query, "tags": "story", "hitsPerPage": limit}
    if max_age_days > 0:
        cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
        params["numericFilters"] = f"created_at_i>{int(cutoff.timestamp())}"
    data = _get_json("https://hn.algolia.com/api/v1/search", params)
    items = []
    for hit in data.get("hits", []):
        object_id = hit.get("objectID")
        if not object_id:
            continue
        discussion = f"https://news.ycombinator.com/item?id={object_id}"
        items.append(
            {
                "platform": "hackernews",
                "title": _clean_text(hit.get("title")),
                "url": hit.get("url") or discussion,
                "discussion_url": discussion,
                "snippet": _clip(hit.get("story_text")),
                "date": _iso_from_ts(hit.get("created_at_i")),
                "metrics": {
                    "points": hit.get("points") or 0,
                    "comments": hit.get("num_comments") or 0,
                },
            }
        )
    return items


def search_appstore(
    query: str, limit: int, country: str, **_: object
) -> list[dict[str, Any]]:
    data = _get_json(
        "https://itunes.apple.com/search",
        {"term": query, "entity": "software", "country": country, "limit": limit},
    )
    items = []
    for app in data.get("results", []):
        url = app.get("trackViewUrl")
        if not url:
            continue
        items.append(
            {
                "platform": "appstore",
                "title": _clean_text(app.get("trackName")),
                "url": url.split("?")[0],
                "snippet": _clip(app.get("description"), 300),
                "date": (app.get("currentVersionReleaseDate") or "")[:10],
                "metrics": {
                    "rating": round(app.get("averageUserRating") or 0, 2),
                    "rating_count": app.get("userRatingCount") or 0,
                    "price": app.get("formattedPrice") or "",
                    "genre": app.get("primaryGenreName") or "",
                    "seller": app.get("sellerName") or "",
                },
            }
        )
    return items


def _gh_token() -> str:
    """Reuse the gh CLI login so anonymous search rate limits don't bite."""
    try:
        result = subprocess.run(
            ["gh", "auth", "token"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def search_github(
    query: str, limit: int, max_age_days: int, **_: object
) -> list[dict[str, Any]]:
    q = query
    if max_age_days > 0:
        cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
        q = f"{q} pushed:>{cutoff.date().isoformat()}"
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or _gh_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = _get_json(
        "https://api.github.com/search/repositories",
        {"q": q, "per_page": limit},
        headers,
    )
    items = []
    for repo in data.get("items", []):
        url = repo.get("html_url") or ""
        if not url:
            continue
        items.append(
            {
                "platform": "github",
                "title": _clean_text(repo.get("full_name")),
                "url": url,
                "snippet": _clip(repo.get("description"), 300),
                "date": (repo.get("pushed_at") or "")[:10],
                "metrics": {
                    "stars": repo.get("stargazers_count") or 0,
                    "forks": repo.get("forks_count") or 0,
                    "open_issues": repo.get("open_issues_count") or 0,
                    "language": repo.get("language") or "",
                },
            }
        )
    return items


def _agent_reach_enabled_platforms() -> set[str]:
    raw = os.environ.get("AGENT_REACH_ENABLED_PLATFORMS", "")
    if not raw.strip():
        return set(AGENT_REACH_DEFAULT_PLATFORMS)
    return {
        part.strip().lower()
        for part in raw.split(",")
        if part.strip().lower() in AGENT_REACH_DEFAULT_PLATFORMS
    }


def _build_idempotency_key(
    platform: str, query: str, limit: int, scope: str
) -> str:
    material = f"{platform.strip().lower()}:{limit}:{scope}:{query.strip()}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]
    return f"ideago-skill-{platform.strip().lower()}-{digest}"


def _extract_agent_reach_error(payload: Any, api_key: str) -> str:
    if not isinstance(payload, dict):
        return ""
    err = payload.get("error")
    if isinstance(err, dict):
        code = str(err.get("code") or "").strip()
        msg = str(err.get("message") or err.get("detail") or "").strip()
        combined = f"{code}: {msg}" if code and msg else (msg or code)
        return _redact_secret(combined, api_key)
    if isinstance(err, str) and err.strip():
        return _redact_secret(err.strip(), api_key)
    msg = str(payload.get("message") or payload.get("detail") or "").strip()
    return _redact_secret(msg, api_key)


def _extract_task_uuid(payload: dict[str, Any]) -> str:
    raw_ref = str(payload.get("task_ref") or payload.get("task_id") or "").strip()
    if not raw_ref:
        return ""
    if raw_ref.lower().startswith("task:"):
        raw_ref = raw_ref[5:].strip()
    return raw_ref.strip("/")


def _extract_agent_reach_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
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


def _extract_author(item: dict[str, Any]) -> str:
    author = item.get("author")
    if isinstance(author, dict):
        return _clean_text(
            author.get("name")
            or author.get("nickname")
            or author.get("display_name")
            or author.get("handle")
            or author.get("username")
        )
    if isinstance(author, str) and author.strip():
        return _clean_text(author)
    return _clean_text(
        item.get("author_name")
        or item.get("nickname")
        or item.get("author_handle")
        or item.get("username")
    )


def _normalize_agent_reach_item(
    item: dict[str, Any], platform: str
) -> dict[str, Any] | None:
    url = str(item.get("url") or item.get("post_url") or item.get("link") or "").strip()
    if not url.startswith(("http://", "https://")):
        return None

    title = _clean_text(item.get("title") or item.get("headline"))
    snippet = _clip(
        item.get("snippet")
        or item.get("description")
        or item.get("content")
        or item.get("text"),
        400,
    )
    if not title:
        title = _clip(snippet, 80) if snippet else url

    date_str = ""
    for key in (
        "published_at",
        "created_at",
        "reviewed_on",
        "date",
        "timestamp_iso",
        "created_utc",
        "pubdate",
        "timestamp",
    ):
        date_str = _normalize_date(item.get(key))
        if date_str:
            break

    nested_raw = item.get("metrics")
    if not isinstance(nested_raw, dict):
        nested_raw = item.get("engagement") if isinstance(item.get("engagement"), dict) else {}

    def _pick(*keys: str) -> int:
        for k in keys:
            top = _non_negative_int(item.get(k))
            if top is not None:
                return top
            sub = _non_negative_int(nested_raw.get(k))
            if sub is not None:
                return sub
        return 0

    metrics: dict[str, Any] = {
        "author": _extract_author(item),
        "likes": _pick("like_count", "likes", "upvotes", "score", "digg_count"),
        "comments": _pick("comment_count", "comments", "num_comments", "reply_count"),
        "collects": _pick(
            "collect_count", "collects", "favorite_count", "favorites", "bookmarks"
        ),
        "shares": _pick("share_count", "shares", "reposts", "retweet_count"),
        "views": _pick("view_count", "views", "play_count", "plays"),
    }
    if platform == "reddit":
        subreddit = _clean_text(item.get("subreddit"))
        if not subreddit:
            sub_match = _REDDIT_SUBREDDIT_RE.search(url)
            subreddit = sub_match.group(1) if sub_match else ""
        if subreddit:
            metrics["subreddit"] = subreddit

    return {
        "platform": platform,
        "title": title,
        "url": url,
        "snippet": snippet,
        "date": date_str,
        "metrics": metrics,
    }


def _agent_reach_request(
    *,
    method: str,
    url: str,
    api_key: str,
    timeout_s: float,
    json_payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    body_bytes: bytes | None = None
    if json_payload is not None:
        headers["Content-Type"] = "application/json"
        body_bytes = json.dumps(json_payload).encode("utf-8")

    req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            status_code = int(getattr(resp, "status", None) or resp.getcode() or 200)
            raw_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        err_code = int(exc.code)
        detail = f"HTTP {err_code}"
        try:
            err_raw = exc.read()
            if err_raw:
                parsed_err = json.loads(err_raw.decode("utf-8", errors="replace"))
                extracted = _extract_agent_reach_error(parsed_err, api_key)
                if extracted:
                    detail = f"HTTP {err_code}: {extracted}"
        except (OSError, ValueError):
            pass
        raise _AgentReachHTTPError(err_code, _redact_secret(detail, api_key)) from None
    except urllib.error.URLError as exc:
        reason = _redact_secret(str(exc.reason or type(exc).__name__), api_key)
        raise OSError(f"Agent Reach transport error: {reason}") from None

    try:
        decoded = json.loads(raw_bytes.decode("utf-8"))
    except ValueError as exc:
        raise ValueError("Agent Reach returned invalid JSON") from exc
    if not isinstance(decoded, dict):
        raise ValueError("Agent Reach returned non-object JSON")
    return status_code, decoded


class _AgentReachHTTPError(ValueError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def _compute_wait_seconds(socket_timeout: float, configured_wait: int) -> int:
    safe_hold = int(socket_timeout - 2.0)
    if safe_hold <= 0:
        return 0
    return max(0, min(configured_wait, safe_hold))


def search_agent_reach(
    platform: str,
    query: str,
    limit: int,
    agent_reach_country: str = "",
    idempotency_scope: str = "",
    **_: object,
) -> list[dict[str, Any]]:
    api_key = os.environ.get("AGENT_REACH_API_KEY", "").strip()
    if not api_key:
        raise ValueError("AGENT_REACH_API_KEY is not set")

    base_url = (
        os.environ.get("AGENT_REACH_BASE_URL", AGENT_REACH_DEFAULT_BASE_URL)
        .strip()
        .rstrip("/")
        or AGENT_REACH_DEFAULT_BASE_URL
    )
    try:
        configured_wait = max(
            1, min(int(os.environ.get("AGENT_REACH_WAIT_SECONDS", "12")), 60)
        )
    except ValueError:
        configured_wait = 12

    capped_limit = max(1, min(int(limit), 50))
    scope = idempotency_scope or uuid.uuid4().hex[:16]
    idem_key = _build_idempotency_key(platform, query, capped_limit, scope)
    deadline = time.monotonic() + AGENT_REACH_DEADLINE_SECONDS

    base_payload: dict[str, Any] = {
        "query": query.strip(),
        "platforms": [platform],
        "limit": capped_limit,
        "idempotency_key": idem_key,
    }
    if agent_reach_country.strip():
        base_payload["country"] = agent_reach_country.strip().lower()

    status_code = 0
    body: dict[str, Any] = {}
    for attempt in range(2):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"{platform} Agent Reach search timed out")
        req_timeout = min(float(TIMEOUT), max(1.0, remaining))
        payload = {
            **base_payload,
            "wait_seconds": _compute_wait_seconds(req_timeout, configured_wait),
        }
        try:
            status_code, body = _agent_reach_request(
                method="POST",
                url=f"{base_url}/v1/search",
                api_key=api_key,
                timeout_s=req_timeout,
                json_payload=payload,
            )
            break
        except _AgentReachHTTPError as exc:
            if (
                exc.status_code in _TRANSIENT_HTTP_CODES
                and attempt == 0
                and (deadline - time.monotonic()) > 1.0
            ):
                time.sleep(0.25)
                continue
            raise ValueError(_redact_secret(str(exc), api_key)) from None
        except OSError as exc:
            if attempt == 0 and (deadline - time.monotonic()) > 1.0:
                time.sleep(0.25)
                continue
            raise OSError(_redact_secret(str(exc), api_key)) from None

    initial_status = str(body.get("status") or "").strip().lower()
    task_uuid = _extract_task_uuid(body)
    needs_poll = status_code == 202 or (
        initial_status in _NON_TERMINAL_STATUSES and bool(task_uuid)
    )
    if needs_poll:
        if not task_uuid:
            raise ValueError("Agent Reach queued response missing task_ref")
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"{platform} Agent Reach task {task_uuid} timed out"
                )
            req_timeout = min(float(TIMEOUT), max(1.0, remaining))
            wait_s = _compute_wait_seconds(req_timeout, configured_wait)
            poll_started = time.monotonic()
            poll_url = (
                f"{base_url}/v1/tasks/{urllib.parse.quote(task_uuid, safe='')}"
                f"?{urllib.parse.urlencode({'wait_seconds': wait_s})}"
            )
            poll_code, body = _agent_reach_request(
                method="GET",
                url=poll_url,
                api_key=api_key,
                timeout_s=req_timeout,
            )
            current_status = str(body.get("status") or "").strip().lower()
            if poll_code == 200 and current_status not in _NON_TERMINAL_STATUSES:
                break
            elapsed = time.monotonic() - poll_started
            remaining_after = deadline - time.monotonic()
            if remaining_after <= 0:
                raise TimeoutError(
                    f"{platform} Agent Reach task {task_uuid} timed out"
                )
            if elapsed < 0.25:
                time.sleep(min(0.25, remaining_after))

    terminal_status = str(body.get("status") or "").strip().lower()
    if terminal_status == "empty":
        return []
    if terminal_status in _FAILURE_STATUSES:
        detail = (
            _extract_agent_reach_error(body, api_key)
            or f"terminal status={terminal_status}"
        )
        raise ValueError(detail)

    normalized: list[dict[str, Any]] = []
    for raw_item in _extract_agent_reach_items(body):
        built = _normalize_agent_reach_item(raw_item, platform)
        if built is not None:
            normalized.append(built)
            if len(normalized) >= capped_limit:
                break
    return normalized


def search_xiaohongshu(query: str, limit: int, **kwargs: object) -> list[dict[str, Any]]:
    return search_agent_reach("xiaohongshu", query, limit, **kwargs)  # type: ignore[arg-type]


def search_bilibili(query: str, limit: int, **kwargs: object) -> list[dict[str, Any]]:
    return search_agent_reach("bilibili", query, limit, **kwargs)  # type: ignore[arg-type]


def search_x(query: str, limit: int, **kwargs: object) -> list[dict[str, Any]]:
    return search_agent_reach("x", query, limit, **kwargs)  # type: ignore[arg-type]


def search_reddit(query: str, limit: int, **kwargs: object) -> list[dict[str, Any]]:
    return search_agent_reach("reddit", query, limit, **kwargs)  # type: ignore[arg-type]


SOURCES = {
    "hn": search_hn,
    "appstore": search_appstore,
    "github": search_github,
    "xiaohongshu": search_xiaohongshu,
    "bilibili": search_bilibili,
    "x": search_x,
    "reddit": search_reddit,
}


def run(
    source_names: list[str],
    queries: list[str],
    options: dict[str, Any],
    *,
    pre_skipped: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = list(pre_skipped or [])
    seen: set[str] = set()
    api_key = os.environ.get("AGENT_REACH_API_KEY", "").strip()
    allow_non_zh = bool(options.get("allow_non_zh", False))

    for name in source_names:
        for query in queries:
            if name in ZH_ONLY_SOURCES and not allow_non_zh and not _has_cjk(query):
                skipped.append(
                    {"source": name, "query": query, "reason": "non_zh_query"}
                )
                continue
            try:
                items = SOURCES[name](query, **options)
            except (OSError, ValueError, TimeoutError, http.client.HTTPException) as exc:
                errors.append(
                    {
                        "source": name,
                        "query": query,
                        "error": _redact_secret(str(exc), api_key),
                    }
                )
                continue
            for item in items:
                dedup_key = _canonical_url(item.get("url", ""))
                if not dedup_key or dedup_key in seen:
                    continue
                seen.add(dedup_key)
                item["matched_query"] = query
                results.append(item)
    payload: dict[str, Any] = {"results": results, "errors": errors}
    if skipped:
        payload["skipped"] = skipped
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", choices=[*SOURCES, "all"])
    parser.add_argument("queries", nargs="+")
    parser.add_argument("--limit", type=int, default=8, help="results per query")
    parser.add_argument("--max-age-days", type=int, default=730)
    parser.add_argument("--country", default="us", help="App Store storefront")
    parser.add_argument(
        "--agent-reach-country",
        default="",
        help="Optional country hint for Agent Reach Cloud searches",
    )
    parser.add_argument("--with-appstore", action="store_true")
    parser.add_argument(
        "--no-social",
        action="store_true",
        help="Skip Agent Reach Cloud social sources in 'all' mode",
    )
    parser.add_argument(
        "--allow-non-zh",
        action="store_true",
        help="Bypass CJK language gating for xiaohongshu and bilibili",
    )
    args = parser.parse_args()

    pre_skipped: list[dict[str, str]] = []
    if args.source == "all":
        names = ["hn", "github"] + (["appstore"] if args.with_appstore else [])
        if not args.no_social:
            enabled = _agent_reach_enabled_platforms()
            social_candidates = [
                p for p in AGENT_REACH_DEFAULT_PLATFORMS if p in enabled
            ]
            if os.environ.get("AGENT_REACH_API_KEY", "").strip():
                names.extend(social_candidates)
            else:
                for p in social_candidates:
                    pre_skipped.append(
                        {"source": p, "reason": "missing_agent_reach_api_key"}
                    )
    else:
        names = [args.source]

    options = {
        "limit": args.limit,
        "max_age_days": args.max_age_days,
        "country": args.country,
        "agent_reach_country": args.agent_reach_country,
        "allow_non_zh": args.allow_non_zh,
    }
    json.dump(
        run(names, args.queries, options, pre_skipped=pre_skipped),
        sys.stdout,
        ensure_ascii=False,
        indent=2,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
