"""Exceptions for source search failures."""

from __future__ import annotations

from typing import Any

import httpx


class SourceSearchError(RuntimeError):
    """Raised when a source search request fails with a non-timeout error."""

    def __init__(
        self,
        platform: str,
        message: str,
        *,
        status_code: int | None = None,
    ) -> None:
        detail = f"{platform} search failed: {message}"
        if status_code is not None:
            detail = f"{detail} (status={status_code})"
        super().__init__(detail)
        self.platform = platform
        self.status_code = status_code


def json_body(resp: httpx.Response, platform: str) -> Any:
    """Decode an upstream JSON body; a malformed body is an upstream failure.

    Only the decode is guarded, so a ``ValueError`` from our own parsing of a
    valid body still surfaces as a bug instead of a quiet source failure.
    """
    try:
        return resp.json()
    except ValueError as exc:
        raise SourceSearchError(platform, "Invalid JSON response") from exc
