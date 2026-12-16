"""Errors raised by modules that call upstream services."""

from __future__ import annotations


class DependencyUnavailableError(RuntimeError):
    """Raised when an upstream dependency is unavailable or returns an invalid response."""

    def __init__(self, message: str, *, dependency: str = "") -> None:
        super().__init__(message)
        self.dependency = dependency
