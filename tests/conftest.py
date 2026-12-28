"""Pytest configuration and fixtures for ideago tests.

提供测试所需的通用 fixtures 和配置。
"""

import os
from collections.abc import Generator

import pytest

from ideago.config import settings as settings_module


@pytest.fixture(autouse=True, scope="session")
def _force_dev_environment():
    """Ensure ENVIRONMENT=development during the test run.

    Prevents production-only guards (e.g. CORS origin checks) from
    blocking test startup when the developer's .env sets
    ENVIRONMENT=production.
    """
    prev = os.environ.get("ENVIRONMENT")
    prev_env_file = settings_module.Settings.model_config.get("env_file")
    os.environ["ENVIRONMENT"] = "development"
    settings_module.Settings.model_config["env_file"] = None
    settings_module.get_settings.cache_clear()
    yield
    settings_module.Settings.model_config["env_file"] = prev_env_file
    settings_module.get_settings.cache_clear()
    if prev is None:
        os.environ.pop("ENVIRONMENT", None)
    else:
        os.environ["ENVIRONMENT"] = prev


@pytest.fixture(autouse=True)
def _fresh_settings() -> Generator[None]:
    """Give every test the environment's Settings, whatever the last one did.

    Autouse fixtures tear down after ``monkeypatch``. Resetting the override
    here also covers ``reload_settings(env_file=...)``, which sets it directly.
    """
    yield
    settings_module._settings_override = None
    settings_module.get_settings.cache_clear()
