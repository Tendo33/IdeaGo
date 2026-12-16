"""Shared HTTP connection pools.

Creating an ``httpx.AsyncClient`` per call costs a fresh TLS handshake every
time, and every private pool needs its own shutdown hook. The backend therefore
owns exactly two pools, split by destination:

- ``get_supabase_client``: Supabase (PostgREST, RPC, auth). Only
  ``ideago.http.supabase`` and the auth verifier use it directly.
- ``get_external_client``: third-party providers (LinuxDo OAuth, Turnstile).

Per-source scraping clients in ``ideago.sources`` are deliberately separate:
they carry provider-specific base headers and are closed by their source.

Calls that must fail faster than the pool default pass ``timeout=`` per
request instead of creating another pool.
"""

from __future__ import annotations

import httpx

_supabase_client: httpx.AsyncClient | None = None
_external_client: httpx.AsyncClient | None = None


def get_supabase_client() -> httpx.AsyncClient:
    """Pool for all Supabase traffic. 15s default fits report-sized payloads."""
    global _supabase_client
    if _supabase_client is None:
        _supabase_client = httpx.AsyncClient(
            timeout=15.0,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=30),
        )
    return _supabase_client


def get_external_client() -> httpx.AsyncClient:
    """Pool for third-party providers (LinuxDo OAuth, Turnstile)."""
    global _external_client
    if _external_client is None:
        _external_client = httpx.AsyncClient(
            timeout=10.0,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
    return _external_client


async def close_all_clients() -> None:
    """Close every shared pool. Called during application shutdown."""
    global _supabase_client, _external_client
    for client in (_supabase_client, _external_client):
        if client is not None:
            await client.aclose()
    _supabase_client = None
    _external_client = None
