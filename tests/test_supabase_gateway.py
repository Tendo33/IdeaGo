"""Contract for ideago.http.supabase, the single Supabase access point."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from ideago.http import supabase


class _Settings:
    supabase_url = "https://p.supabase.co"
    supabase_service_role_key = "srk"


@pytest.fixture
def client():
    fake = AsyncMock()
    fake.get = AsyncMock(return_value=httpx.Response(200, json=[]))
    fake.post = AsyncMock(return_value=httpx.Response(200, json=1))
    fake.delete = AsyncMock(return_value=httpx.Response(204))
    with (
        patch("ideago.http.supabase.get_settings", return_value=_Settings()),
        patch("ideago.http.supabase.get_supabase_client", return_value=fake) as pool,
    ):
        fake.pool = pool
        yield fake


def test_is_configured_requires_url_and_key() -> None:
    partial = type("S", (), {"supabase_url": "u", "supabase_service_role_key": ""})
    with patch("ideago.http.supabase.get_settings", return_value=partial()):
        assert supabase.is_configured() is False
    with patch("ideago.http.supabase.get_settings", return_value=_Settings()):
        assert supabase.is_configured() is True


@pytest.mark.asyncio
async def test_rest_builds_url_headers_and_only_passes_set_kwargs(client) -> None:
    await supabase.rest(
        "GET", "profiles", params={"id": "eq.1"}, accept_json=True, prefer="count=exact"
    )
    url = client.get.await_args.args[0]
    kwargs = client.get.await_args.kwargs
    assert url == "https://p.supabase.co/rest/v1/profiles"
    assert kwargs["headers"] == {
        "apikey": "srk",
        "Authorization": "Bearer srk",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Prefer": "count=exact",
    }
    assert kwargs["params"] == {"id": "eq.1"}
    assert "json" not in kwargs
    assert "timeout" not in kwargs


@pytest.mark.asyncio
async def test_rpc_posts_payload_and_forwards_timeout(client) -> None:
    await supabase.rpc("check_rate_limit", {"p_key": "k"}, timeout=3.0)
    assert client.post.await_args.args[0] == (
        "https://p.supabase.co/rest/v1/rpc/check_rate_limit"
    )
    assert client.post.await_args.kwargs["json"] == {"p_key": "k"}
    assert client.post.await_args.kwargs["timeout"] == 3.0
    # A deadline marks the call latency-critical: it must not queue behind
    # report traffic on the data pool.
    assert client.pool.call_args.kwargs == {"control": True}


@pytest.mark.asyncio
async def test_calls_without_deadline_use_the_data_pool(client) -> None:
    await supabase.rest("GET", "reports")
    assert client.pool.call_args.kwargs == {"control": False}


@pytest.mark.asyncio
async def test_auth_admin_and_ping_paths(client) -> None:
    await supabase.auth_admin("DELETE", "users/u1")
    assert client.delete.await_args.args[0] == (
        "https://p.supabase.co/auth/v1/admin/users/u1"
    )
    await supabase.ping(timeout=5.0)
    assert client.get.await_args.args[0] == "https://p.supabase.co/rest/v1/"


def test_escape_ilike_keeps_input_literal() -> None:
    assert supabase.escape_ilike("50%_a*b,(c)") == r"50\%\_a\*b\,\(c\)"
