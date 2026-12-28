"""Reddit data source — searches via Reddit OAuth2 API.

通过 Reddit OAuth2 API 搜索社区讨论帖，用于竞品发现和需求验证。
需要在 https://www.reddit.com/prefs/apps 创建 "script" 类型应用获取凭证。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Hashable
from typing import Any

import httpx

from ideago.models.research import Platform, RawResult
from ideago.observability.log_config import get_logger
from ideago.sources.agent_reach_client import AgentReachCloudClient
from ideago.sources.base import QuerySource
from ideago.sources.errors import SourceSearchError, json_body
from ideago.sources.query import ResolvedQuery, resolve_queries
from ideago.utils.coerce import to_int, unix_to_utc_iso
from ideago.utils.text_utils import decode_entities_and_strip_html

logger = get_logger(__name__)

_APP_USER_AGENT = "IdeaGo/0.3 (competitor-research-engine)"
_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
_TOKEN_REFRESH_BUFFER = 60
_INTER_REQUEST_DELAY = 1.0
_PUBLIC_INTER_REQUEST_DELAY = 1.5
_PUBLIC_SEARCH_LIMIT_CAP = 10
_PUBLIC_SEARCH_URL = "https://www.reddit.com/search.json"


def _max_age_days_to_reddit_t(max_age_days: int) -> str:
    """Map a max-age-days value to the closest Reddit ``t`` parameter."""
    if max_age_days <= 0:
        return "all"
    if max_age_days <= 1:
        return "day"
    if max_age_days <= 7:
        return "week"
    if max_age_days <= 31:
        return "month"
    if max_age_days <= 365:
        return "year"
    return "all"


class RedditSource(QuerySource):
    """Searches Reddit posts using the OAuth2 Application-Only flow."""

    _BASE_URL = "https://oauth.reddit.com"

    def __init__(
        self,
        client_id: str = "",
        client_secret: str = "",
        timeout: int = 30,
        max_concurrent_queries: int = 2,
        enable_public_fallback: bool = False,
        public_fallback_limit: int = _PUBLIC_SEARCH_LIMIT_CAP,
        public_fallback_delay_seconds: float = _PUBLIC_INTER_REQUEST_DELAY,
        max_age_days: int = 0,
        agent_reach_client: AgentReachCloudClient | None = None,
        enable_agent_reach_fallback: bool = True,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._enable_public_fallback = enable_public_fallback
        self._agent_reach_client = agent_reach_client
        self._enable_agent_reach_fallback = enable_agent_reach_fallback
        # Reddit closed unauthenticated search.json, so the public fallback now
        # 403s on every call — verified not to be a user-agent problem. The
        # fallback path is serialized (one request at a time behind a lock), so
        # without a breaker each analysis pays N sequential round trips to learn
        # the same thing N times. One is enough.
        self._public_fallback_forbidden = False
        self._reddit_t = _max_age_days_to_reddit_t(max_age_days)
        self._public_fallback_limit = max(1, min(public_fallback_limit, 25))
        self._public_fallback_delay_seconds = max(0.0, public_fallback_delay_seconds)
        self._client = httpx.AsyncClient(
            base_url=self._BASE_URL,
            timeout=timeout,
            headers={"User-Agent": _APP_USER_AGENT},
            follow_redirects=True,
        )
        self._public_client = httpx.AsyncClient(
            timeout=timeout,
            headers={"User-Agent": _APP_USER_AGENT},
            follow_redirects=True,
        )
        self._auth_client = httpx.AsyncClient(
            timeout=15,
            headers={"User-Agent": _APP_USER_AGENT},
        )
        super().__init__(max_concurrent_queries=max_concurrent_queries)
        self._access_token: str | None = None
        self._token_expires_at: float = 0.0
        self._token_lock = asyncio.Lock()

    @property
    def platform(self) -> Platform:
        return Platform.REDDIT

    def _has_oauth_credentials(self) -> bool:
        return bool(self._client_id and self._client_secret)

    def _has_agent_reach_fallback(self) -> bool:
        return bool(
            self._enable_agent_reach_fallback
            and self._agent_reach_client is not None
            and self._agent_reach_client.is_configured()
        )

    def is_available(self) -> bool:
        return bool(
            self._has_oauth_credentials()
            or (
                not self._client_id
                and not self._client_secret
                and (self._has_agent_reach_fallback() or self._enable_public_fallback)
            )
        )

    def _new_diagnostics(self) -> dict[str, Any]:
        return {
            **super()._new_diagnostics(),
            "used_public_fallback": False,
            "used_agent_reach_fallback": False,
            "fallback_reason": "none",
        }

    def _should_use_public_fallback(self) -> tuple[bool, str]:
        if self._has_oauth_credentials():
            return False, "none"
        if self._client_id or self._client_secret:
            return False, "partial_credentials"
        if self._has_agent_reach_fallback():
            return False, "missing_credentials"
        if not self._enable_public_fallback:
            return False, "disabled_by_config"
        return True, "missing_credentials"

    def _build_raw_result_from_post(
        self,
        post: dict[str, object],
        *,
        resolved_query: ResolvedQuery,
        auth_mode: str,
    ) -> RawResult | None:
        post_id = str(post.get("id", "") or "")
        if not post_id:
            return None

        title = str(post.get("title", "") or "")
        selftext = decode_entities_and_strip_html(str(post.get("selftext", "") or ""))
        permalink = str(post.get("permalink", "") or "")
        url = f"https://www.reddit.com{permalink}" if permalink else ""
        score = post.get("score", 0)
        num_comments = post.get("num_comments", 0)
        created_utc = post.get("created_utc", 0)

        return RawResult(
            title=title,
            description=selftext[:500] if selftext else "",
            url=url,
            platform=Platform.REDDIT,
            raw_data={
                "matched_query": resolved_query.text,
                "query_family": resolved_query.family,
                "source_native_score": score,
                "engagement_proxy": to_int(score) + to_int(num_comments),
                "freshness_timestamp": unix_to_utc_iso(created_utc),
                "post_id": post_id,
                "subreddit": str(post.get("subreddit", "") or ""),
                "score": score,
                "num_comments": num_comments,
                "created_utc": created_utc,
                "link_url": str(post.get("url", "") or ""),
                "upvote_ratio": post.get("upvote_ratio", 0),
                "auth_mode": auth_mode,
            },
        )

    async def _ensure_token(self) -> str:
        """Obtain or refresh the OAuth2 application-only access token."""
        async with self._token_lock:
            if (
                self._access_token
                and time.monotonic() < self._token_expires_at - _TOKEN_REFRESH_BUFFER
            ):
                return self._access_token

            try:
                resp = await self._auth_client.post(
                    _TOKEN_URL,
                    auth=(self._client_id, self._client_secret),
                    data={"grant_type": "client_credentials"},
                )
                if resp.status_code != 200:
                    logger.warning(
                        "Reddit token request failed with status {status}",
                        status=resp.status_code,
                    )
                    raise SourceSearchError(
                        self.platform.value,
                        f"OAuth token request failed (status={resp.status_code})",
                        status_code=resp.status_code,
                    )
                body = json_body(resp, self.platform.value)
                self._access_token = body["access_token"]
                expires_in = int(body.get("expires_in", 3600))
                self._token_expires_at = time.monotonic() + expires_in
                logger.debug("Reddit OAuth token acquired, expires in {}s", expires_in)
                return self._access_token
            except httpx.HTTPError as exc:
                logger.warning("Reddit OAuth token request error: {exc}", exc=exc)
                raise SourceSearchError(
                    self.platform.value, f"OAuth token error: {exc}"
                ) from exc

    async def _search_single_query_oauth(
        self,
        resolved_query: ResolvedQuery,
        limit: int,
    ) -> list[RawResult]:
        query = resolved_query.text
        token = await self._ensure_token()
        try:
            resp = await self._client.get(
                "/search",
                params={
                    "q": query,
                    "limit": min(limit, 25),
                    "sort": "relevance",
                    "t": self._reddit_t,
                    "type": "link",
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 401:
                self._access_token = None
                logger.warning(
                    "Reddit token expired mid-request for '{query}', will retry",
                    query=query,
                )
                raise SourceSearchError(
                    self.platform.value,
                    "OAuth token expired",
                    status_code=401,
                )
            if resp.status_code == 429:
                logger.warning("Reddit rate-limited for query '{query}'", query=query)
                raise SourceSearchError(
                    self.platform.value,
                    "Reddit rate limit exceeded",
                    status_code=429,
                )
            if resp.status_code != 200:
                logger.warning(
                    "Reddit API returned {status} for query '{query}'",
                    status=resp.status_code,
                    query=query,
                )
                raise SourceSearchError(
                    self.platform.value,
                    "Reddit API non-200 response",
                    status_code=resp.status_code,
                )

            data = json_body(resp, self.platform.value)
            children = data.get("data", {}).get("children", [])
            result: list[RawResult] = []
            for child in children:
                post = child.get("data", {})
                built = self._build_raw_result_from_post(
                    post,
                    resolved_query=resolved_query,
                    auth_mode="oauth",
                )
                if built is not None:
                    result.append(built)
            return result
        except httpx.HTTPError as exc:
            logger.warning(
                "Reddit search failed for '{query}': {exc}", query=query, exc=exc
            )
            raise SourceSearchError(self.platform.value, str(exc)) from exc

    async def _search_single_query_public(
        self,
        resolved_query: ResolvedQuery,
        limit: int,
    ) -> list[RawResult]:
        query = resolved_query.text
        try:
            resp = await self._public_client.get(
                _PUBLIC_SEARCH_URL,
                params={
                    "q": query,
                    "limit": min(limit, self._public_fallback_limit),
                    "sort": "relevance",
                    "t": self._reddit_t,
                    "type": "link",
                },
            )
            if resp.status_code == 429:
                logger.warning(
                    "Reddit public fallback rate-limited for query '{query}'",
                    query=query,
                )
                raise SourceSearchError(
                    self.platform.value,
                    "Reddit public fallback rate limit exceeded",
                    status_code=429,
                )
            if resp.status_code in (401, 403):
                self._public_fallback_forbidden = True
            if resp.status_code != 200:
                logger.warning(
                    "Reddit public fallback returned {status} for query '{query}'",
                    status=resp.status_code,
                    query=query,
                )
                raise SourceSearchError(
                    self.platform.value,
                    "Reddit public fallback non-200 response",
                    status_code=resp.status_code,
                )

            data = json_body(resp, self.platform.value)
            children = data.get("data", {}).get("children", [])
            result: list[RawResult] = []
            for child in children:
                post = child.get("data", {})
                built = self._build_raw_result_from_post(
                    post,
                    resolved_query=resolved_query,
                    auth_mode="public_fallback",
                )
                if built is not None:
                    result.append(built)
            return result
        except httpx.HTTPError as exc:
            logger.warning(
                "Reddit public fallback failed for '{query}': {exc}",
                query=query,
                exc=exc,
            )
            raise SourceSearchError(self.platform.value, str(exc)) from exc

    async def search(
        self,
        queries: list[str],
        limit: int = 10,
        *,
        max_concurrency: int | None = None,
        diagnostics: dict[str, Any] | None = None,
    ) -> list[RawResult]:
        """Search Reddit posts for each query and return combined, deduplicated results."""
        resolved_queries = resolve_queries(queries)
        if not resolved_queries:
            return []

        use_cloud_primary = (
            not self._has_oauth_credentials()
            and not self._client_id
            and not self._client_secret
            and self._has_agent_reach_fallback()
        )
        use_public_fallback, fallback_reason = self._should_use_public_fallback()
        if (
            not self.is_available()
            and not use_public_fallback
            and not use_cloud_primary
        ):
            self._start_diagnostics(diagnostics, fallback_reason=fallback_reason)
            if fallback_reason == "disabled_by_config":
                logger.info(
                    "Reddit search skipped because OAuth credentials are missing "
                    "and public fallback is disabled"
                )
            elif fallback_reason == "partial_credentials":
                logger.warning(
                    "Reddit search skipped because OAuth credentials are incomplete"
                )
            return []

        search_diagnostics = self._start_diagnostics(
            diagnostics,
            used_public_fallback=use_public_fallback,
            used_agent_reach_fallback=use_cloud_primary,
            fallback_reason="missing_credentials"
            if use_cloud_primary
            else fallback_reason,
        )
        if use_cloud_primary and self._agent_reach_client is not None:
            cloud_client = self._agent_reach_client
            return await self._search_all(
                resolved_queries,
                lambda rq: cloud_client.search_platform(
                    platform=Platform.REDDIT,
                    upstream_platform="reddit",
                    resolved_query=rq,
                    limit=limit,
                    diagnostics=search_diagnostics,
                ),
                self._concurrency(max_concurrency),
                search_diagnostics,
            )

        request_lock = asyncio.Lock()
        inter_request_delay = (
            self._public_fallback_delay_seconds
            if use_public_fallback
            else _INTER_REQUEST_DELAY
        )
        oauth_cloud_fallback_triggered = False

        async def search_one(resolved_query: ResolvedQuery) -> list[RawResult]:
            nonlocal oauth_cloud_fallback_triggered
            if use_public_fallback:
                async with request_lock:
                    if self._public_fallback_forbidden:
                        raise SourceSearchError(
                            self.platform.value,
                            "Reddit public fallback is blocked; "
                            "skipped after the first rejection",
                            status_code=403,
                        )
                    result = await self._search_single_query_public(
                        resolved_query,
                        limit,
                    )
                    await asyncio.sleep(inter_request_delay)
                    return result

            if oauth_cloud_fallback_triggered and self._agent_reach_client is not None:
                return await self._agent_reach_client.search_platform(
                    platform=Platform.REDDIT,
                    upstream_platform="reddit",
                    resolved_query=resolved_query,
                    limit=limit,
                    diagnostics=search_diagnostics,
                )

            fallback_status: int | None = None
            async with request_lock:
                if (
                    oauth_cloud_fallback_triggered
                    and self._agent_reach_client is not None
                ):
                    fallback_status = -1
                else:
                    try:
                        result = await self._search_single_query_oauth(
                            resolved_query,
                            limit,
                        )
                        await asyncio.sleep(inter_request_delay)
                        return result
                    except SourceSearchError as exc:
                        if (
                            exc.status_code in {401, 403, 429}
                            and self._has_agent_reach_fallback()
                            and self._agent_reach_client is not None
                        ):
                            oauth_cloud_fallback_triggered = True
                            fallback_status = exc.status_code
                            search_diagnostics["used_agent_reach_fallback"] = True
                            search_diagnostics["fallback_reason"] = (
                                f"oauth_status_{exc.status_code}"
                            )
                        else:
                            raise

            if fallback_status is not None and self._agent_reach_client is not None:
                if fallback_status > 0:
                    logger.warning(
                        "Reddit OAuth returned {}; falling back to Agent Reach Cloud concurrently",
                        fallback_status,
                    )
                return await self._agent_reach_client.search_platform(
                    platform=Platform.REDDIT,
                    upstream_platform="reddit",
                    resolved_query=resolved_query,
                    limit=limit,
                    diagnostics=search_diagnostics,
                )
            raise SourceSearchError(self.platform.value, "Reddit search aborted")

        return await self._search_all(
            resolved_queries,
            search_one,
            1 if use_public_fallback else self._concurrency(max_concurrency),
            search_diagnostics,
        )

    def _dedup_key(self, result: RawResult) -> Hashable | None:
        return str(result.raw_data.get("post_id", "")) or result.url or None

    async def close(self) -> None:
        await self._client.aclose()
        await self._public_client.aclose()
        await self._auth_client.aclose()
        if self._agent_reach_client is not None:
            await self._agent_reach_client.close()
