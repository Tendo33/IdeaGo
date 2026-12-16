"""Shared test helpers (fixtures live in conftest.py)."""

from __future__ import annotations

from typing import Any

import pytest

from ideago.config import settings as settings_module
from ideago.config.settings import Settings


def install_settings(monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> Settings:
    """Make ``get_settings()`` return Settings built from ``overrides`` only.

    Ignores ``.env``; ``monkeypatch`` undoes it and conftest clears the cache.
    """
    overrides.setdefault("environment", "development")
    settings = Settings(_env_file=None, **overrides)
    monkeypatch.setattr(settings_module, "_settings_override", settings)
    settings_module.get_settings.cache_clear()
    return settings
