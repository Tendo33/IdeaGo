"""Pytest configuration and fixtures for ideago tests.

提供测试所需的通用 fixtures 和配置。
"""

import os
from collections.abc import Generator

import pytest

from ideago.config.settings import get_settings


@pytest.fixture(autouse=True, scope="session")
def _force_dev_environment():
    """Ensure ENVIRONMENT=development during the test run.

    Prevents production-only guards (e.g. CORS origin checks) from
    blocking test startup when the developer's .env sets
    ENVIRONMENT=production.
    """
    prev = os.environ.get("ENVIRONMENT")
    os.environ["ENVIRONMENT"] = "development"
    yield
    if prev is None:
        os.environ.pop("ENVIRONMENT", None)
    else:
        os.environ["ENVIRONMENT"] = prev


@pytest.fixture(autouse=True)
def _fresh_settings_cache() -> Generator[None, None, None]:
    """Drop the cached Settings after each test.

    Autouse fixtures tear down after ``monkeypatch``, so any
    ``_settings_override`` a test installed is already undone here.
    """
    yield
    get_settings.cache_clear()
