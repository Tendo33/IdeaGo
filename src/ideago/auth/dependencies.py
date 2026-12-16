"""FastAPI dependencies for authentication.

FastAPI 认证依赖注入：优先使用后端自签 JWT，
随后使用 Supabase JWKS 做本地验签，
最后在基础设施异常时回退到 Supabase HTTP 远程验证。
"""

from __future__ import annotations

import contextlib
import enum
import time
from typing import Any, Literal, NamedTuple

import httpx
import jwt
from fastapi import Depends, HTTPException, Request

from ideago.auth import session_cache, supabase_admin
from ideago.auth.models import AuthUser
from ideago.auth.session import decode_session_token, session_tokens_from_request
from ideago.auth.session_store import is_auth_session_active
from ideago.config.settings import get_settings
from ideago.http import supabase
from ideago.http.clients import get_supabase_client
from ideago.http.errors import DependencyUnavailableError
from ideago.observability.log_config import get_logger

logger = get_logger(__name__)


class _Unresolved(enum.Enum):
    """Marks a request whose user is not resolved yet, as opposed to ``None``."""

    TOKEN = enum.auto()


_UNRESOLVED = _Unresolved.TOKEN

# Remote verification sits on the request path; fail fast.
_AUTH_HTTP_TIMEOUT_SECONDS = 5.0
_jwks_cache: dict[str, Any] | None = None
_jwks_cache_expires_at = 0.0
_TRUSTED_SUPABASE_ALGORITHMS = frozenset(
    {"RS256", "RS384", "RS512", "ES256", "ES384", "ES512"}
)


class _SupabaseJwtVerificationResult(NamedTuple):
    payload: dict[str, Any] | None
    should_fallback_remote: bool


class _UnsupportedLocalAlgorithmError(ValueError):
    """Raised when a Supabase token cannot be verified against JWKS locally.

    Distinguishes "this project uses symmetric signing keys, so local
    verification is impossible" from "this token is bogus". The former must
    fall back to remote verification; the latter must be rejected.
    """


def _clear_jwks_cache() -> None:
    """Clear the in-memory JWKS cache."""
    global _jwks_cache, _jwks_cache_expires_at
    _jwks_cache = None
    _jwks_cache_expires_at = 0.0


def reset_auth_state() -> None:
    """Forget cached JWKS (application shutdown, tests)."""
    _clear_jwks_cache()


def _verify_ideago_jwt(token: str, jwt_secret: str) -> dict[str, Any] | None:
    """Verify and decode a backend-issued JWT for custom OAuth sessions."""
    try:
        return decode_session_token(token, jwt_secret)
    except jwt.ExpiredSignatureError:
        logger.debug("IdeaGo JWT expired")
    except jwt.InvalidTokenError as exc:
        logger.debug("IdeaGo JWT validation failed: {}", exc)
    return None


def _should_try_ideago_jwt(token: str) -> bool:
    """Quickly identify whether a token looks like an IdeaGo-issued HS256 JWT."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError:
        return True

    alg = header.get("alg")
    return isinstance(alg, str) and alg == "HS256"


async def _fetch_jwks() -> dict[str, Any]:
    """Fetch the current Supabase JWKS document."""
    settings = get_settings()
    jwks_url = settings.get_supabase_jwks_url()
    if not jwks_url:
        raise RuntimeError("Supabase JWKS URL is not configured")

    resp = await get_supabase_client(control=True).get(
        jwks_url, timeout=_AUTH_HTTP_TIMEOUT_SECONDS
    )
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, dict):
        raise RuntimeError("Invalid JWKS response")
    keys = payload.get("keys")
    if not isinstance(keys, list):
        raise RuntimeError("Invalid JWKS response")
    return payload


async def _get_jwks(*, force_refresh: bool = False) -> dict[str, Any]:
    """Return cached JWKS, refreshing it when expired or explicitly requested."""
    global _jwks_cache, _jwks_cache_expires_at

    now = time.monotonic()
    if not force_refresh and _jwks_cache is not None and now < _jwks_cache_expires_at:
        return _jwks_cache

    payload = await _fetch_jwks()
    ttl = get_settings().supabase_jwks_cache_ttl_seconds
    _jwks_cache = payload
    _jwks_cache_expires_at = now + max(ttl, 0)
    return payload


def _get_jwk_for_kid(jwks: dict[str, Any], kid: str) -> dict[str, Any] | None:
    """Find the JWK matching the given kid."""
    keys = jwks.get("keys", [])
    if not isinstance(keys, list):
        return None
    for key in keys:
        if isinstance(key, dict) and key.get("kid") == kid:
            return key
    return None


async def _get_supabase_signing_key(
    token: str,
) -> tuple[Any, str]:
    """Resolve the signing key for a Supabase JWT."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.DecodeError as exc:
        raise ValueError("Invalid JWT header") from exc

    alg = header.get("alg")
    kid = header.get("kid")
    if not isinstance(alg, str) or alg not in _TRUSTED_SUPABASE_ALGORITHMS:
        raise _UnsupportedLocalAlgorithmError("Unsupported JWT signing algorithm")
    if not isinstance(kid, str) or not kid:
        raise ValueError("JWT kid is missing")

    jwks = await _get_jwks(force_refresh=False)
    jwk = _get_jwk_for_kid(jwks, kid)
    if jwk is None:
        jwks = await _get_jwks(force_refresh=True)
        jwk = _get_jwk_for_kid(jwks, kid)
    if jwk is None:
        raise ValueError("Signing key not found for JWT kid")

    jwk_alg = jwk.get("alg")
    if isinstance(jwk_alg, str) and jwk_alg != alg:
        raise ValueError("JWT algorithm does not match JWK")

    pyjwk = jwt.PyJWK.from_dict(jwk)
    return pyjwk.key, alg


async def _verify_supabase_jwt(token: str) -> _SupabaseJwtVerificationResult:
    """Verify and decode a Supabase JWT using the project's JWKS."""
    settings = get_settings()
    issuer = settings.get_supabase_jwt_issuer()
    if not settings.supabase_url or not issuer:
        return _SupabaseJwtVerificationResult(None, False)

    try:
        signing_key, algorithm = await _get_supabase_signing_key(token)
        payload = jwt.decode(
            token,
            signing_key,
            algorithms=[algorithm],
            audience=settings.supabase_jwt_audience,
            issuer=issuer,
        )
        return _SupabaseJwtVerificationResult(payload, False)
    except (httpx.HTTPError, RuntimeError) as exc:
        logger.warning("Supabase JWKS fetch failed: {}", exc)
        return _SupabaseJwtVerificationResult(None, True)
    except jwt.ExpiredSignatureError:
        logger.debug("Supabase JWT expired")
    except jwt.InvalidTokenError as exc:
        logger.debug("Supabase JWT validation failed: {}", exc)
    except _UnsupportedLocalAlgorithmError:
        # Projects still on legacy symmetric (HS256) signing keys cannot be
        # verified against JWKS at all. Without this branch every Supabase login
        # would fail as a silent 401 with no diagnosable cause. Hand off to the
        # authoritative remote check instead.
        logger.warning(
            "Supabase token uses a symmetric signing key; JWKS verification is "
            "not possible. Falling back to remote verification. Migrate the "
            "project to asymmetric JWT signing keys to avoid this round trip."
        )
        return _SupabaseJwtVerificationResult(None, True)
    except ValueError as exc:
        logger.debug("Supabase JWT validation failed: {}", exc)
    return _SupabaseJwtVerificationResult(None, False)


async def _verify_supabase_token_remote(token: str) -> dict[str, Any] | None:
    """Fallback: verify token via Supabase HTTP endpoint (~100-200ms)."""
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_anon_key:
        logger.warning("Supabase URL or anon key not configured; skipping auth")
        return None
    try:
        resp = await get_supabase_client(control=True).get(
            settings.get_supabase_auth_user_url(),
            headers={
                "Authorization": f"Bearer {token}",
                "apikey": settings.supabase_anon_key,
            },
            timeout=_AUTH_HTTP_TIMEOUT_SECONDS,
        )
        if resp.status_code == 200:
            return resp.json()
        logger.debug("Supabase token verification failed: {}", resp.status_code)
    except httpx.TimeoutException:
        logger.warning("Supabase auth endpoint timed out")
    except Exception:
        logger.opt(exception=True).warning("Unexpected error verifying Supabase token")
    return None


def _extract_user_from_jwt_payload(payload: dict[str, Any]) -> AuthUser | None:
    """Extract AuthUser from a locally-decoded JWT payload."""
    user_id = payload.get("sub", "")
    if not user_id:
        return None
    return AuthUser(id=user_id, email=payload.get("email", ""))


def _extract_user_from_api_response(data: dict[str, Any]) -> AuthUser | None:
    """Extract AuthUser from the Supabase Auth user response."""
    user_id = data.get("id", "")
    if not user_id:
        return None
    return AuthUser(id=user_id, email=data.get("email", ""))


def _extract_user_from_ideago_payload(payload: dict[str, Any]) -> AuthUser | None:
    """Extract AuthUser from a backend-issued JWT payload."""
    user_id = payload.get("sub", "")
    if not user_id:
        return None
    return AuthUser(
        id=user_id,
        email=payload.get("email", ""),
        provider=str(payload.get("provider") or ""),
        session_id=str(payload.get("sid") or ""),
    )


# Profile lookups that failed upstream, as opposed to a missing profile.
_TRANSIENT_PROFILE_ERRORS = frozenset({"profile_fetch_failed", "network_error"})


def _profile_blocks_custom_session(profile: dict[str, Any]) -> bool:
    return bool(profile.get("deletion_pending") or profile.get("deleted_at"))


async def _is_custom_session_user_active(user_id: str) -> bool:
    """Return True when a custom-session user still has an active profile row."""
    if not user_id:
        return False
    if not supabase.is_configured():
        return True
    try:
        profile = await supabase_admin.get_profile(user_id)
    except Exception:
        logger.debug("Could not verify custom-session user activity")
        return False

    if not isinstance(profile, dict):
        return False
    error_code = str(profile.get("error") or "")
    if error_code:
        if error_code in _TRANSIENT_PROFILE_ERRORS:
            logger.debug(
                "Could not verify custom-session user activity due to transient profile error: {}",
                error_code,
            )
            return True
        return False
    return not _profile_blocks_custom_session(profile)


async def get_optional_user(request: Request) -> AuthUser | None:
    """Extract and verify the user from bearer token or auth cookie.

    Resolution is memoized per request because two independent callers run for
    the same request: the rate-limit middleware and the route dependency.
    Without memoization the whole verification — including its network calls —
    happened twice.

    The memo lives on ``request.state`` when available. Callers that pass a
    lightweight request stub (no ``state``) still work; they just do not get
    the memo.
    """
    state = getattr(request, "state", None)
    if state is not None:
        cached: AuthUser | None | Literal[_Unresolved.TOKEN] = getattr(
            state, "_auth_user_resolution", _UNRESOLVED
        )
        if cached is not _UNRESOLVED:
            return cached

    user = await _resolve_user(request)

    if state is not None:
        with contextlib.suppress(AttributeError):  # immutable stub
            state._auth_user_resolution = user
    return user


async def _resolve_user(request: Request) -> AuthUser | None:
    candidate_tokens = session_tokens_from_request(request)
    if not candidate_tokens:
        return None

    for token in candidate_tokens:
        user = await _authenticate_token(token)
        if user is not None:
            return user
    return None


async def _custom_session_state(user: AuthUser) -> session_cache.SessionState:
    """Resolve session + profile liveness, using the short-lived cache."""
    cached = session_cache.get(user.session_id)
    if cached is not None:
        return cached

    session_active = True
    if user.session_id:
        session_active = await is_auth_session_active(user.session_id, user_id=user.id)

    # Skip the profile round trip when the session is already known dead.
    profile_active = (
        await _is_custom_session_user_active(user.id) if session_active else False
    )

    state = session_cache.SessionState(
        session_active=session_active, profile_active=profile_active
    )
    if user.session_id:
        session_cache.put(user.session_id, user.id, state)
    return state


async def _authenticate_token(token: str) -> AuthUser | None:
    """Best-effort token authentication for one candidate token."""
    settings = get_settings()

    if settings.auth_session_secret and _should_try_ideago_jwt(token):
        payload = _verify_ideago_jwt(token, settings.auth_session_secret)
        if payload is not None:
            user = _extract_user_from_ideago_payload(payload)
            if user is None:
                return None
            state = await _custom_session_state(user)
            return user if state.is_usable else None

    jwks_result = await _verify_supabase_jwt(token)
    if jwks_result.payload is not None:
        return _extract_user_from_jwt_payload(jwks_result.payload)
    if not jwks_result.should_fallback_remote:
        return None

    user_data = await _verify_supabase_token_remote(token)
    if user_data is None:
        return None
    return _extract_user_from_api_response(user_data)


async def get_current_user(
    user: AuthUser | None = Depends(get_optional_user),
) -> AuthUser:
    """Require an authenticated user. Raises 401 when unauthenticated."""
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


async def _resolve_admin_role(user: AuthUser) -> AuthUser:
    """Admin comes only from ``profiles.role``, never from a token claim.

    A Supabase token's ``role`` claim is the Postgres role (``authenticated``)
    and backend tokens carry none, so the profile row is the one authority.
    """
    profile = await supabase_admin.get_profile(user.id)
    if isinstance(profile, dict) and profile.get("error") in _TRANSIENT_PROFILE_ERRORS:
        raise DependencyUnavailableError(
            "Profile service temporarily unavailable", dependency="supabase_profiles"
        )
    if isinstance(profile, dict) and profile.get("role") == "admin":
        return user.model_copy(update={"role": "admin"})
    return user.model_copy(update={"role": "user"})


async def require_admin(
    user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    """Require an admin user. Raises 403 when the user lacks the admin role."""
    user = await _resolve_admin_role(user)
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user
