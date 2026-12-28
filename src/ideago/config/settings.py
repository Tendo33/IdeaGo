"""Application settings composed from cohesive domain sections (D03).

Loads configuration from environment variables and ``.env`` with full
backward compatibility for flat env-var names while validating query
orchestration profiles once into typed ``OrchestrationProfile`` instances.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from ideago.config.orchestration import (
    OrchestrationProfile,
    parse_orchestration_profiles,
    parse_query_family_weights,
    parse_source_query_caps,
)
from ideago.config.sections import (
    AuthCacheSettingsSection,
    LlmSourceSettingsSection,
    PipelineSettingsSection,
    RuntimeLogSettingsSection,
    ServerOpsSettingsSection,
)


class Settings(
    ServerOpsSettingsSection,
    AuthCacheSettingsSection,
    PipelineSettingsSection,
    LlmSourceSettingsSection,
    RuntimeLogSettingsSection,
    BaseSettings,
):
    """Application settings singleton backed by environment variables and ``.env``."""

    # Kept directly on Settings so ADR-001 and ADR-008 AST guards trace a single
    # config owner for privileged service-role and Agent Reach Cloud keys/URLs.
    supabase_service_role_key: str = Field(
        default="",
        description="Supabase service_role key for backend-only DB operations "
        "(Dashboard → Settings → API → service_role). NEVER expose to frontend.",
    )
    agent_reach_api_key: str = Field(
        default="",
        description="Agent Reach Cloud API key for social intelligence sources",
    )
    agent_reach_base_url: str = Field(
        default="https://agent-reach.ai",
        description="Agent Reach Cloud HTTP API base URL",
    )
    agent_reach_enabled_platforms: str = Field(
        default="xiaohongshu,bilibili,x",
        description=(
            "Comma-separated Agent Reach platforms enabled in this deployment "
            "(subset of xiaohongshu,bilibili,x)"
        ),
    )
    agent_reach_poll_wait_seconds: int = Field(
        default=15,
        ge=1,
        le=60,
        description="Long-poll wait_seconds per Agent Reach search/task request",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("supabase_url", "agent_reach_base_url")
    @classmethod
    def normalize_supabase_url(cls, v: str) -> str:
        """One spelling of base URLs, so every ``f"{url}/..."`` is valid."""
        return v.strip().rstrip("/")

    def get_agent_reach_enabled_platforms(self) -> set[str]:
        """Return normalized set of enabled Agent Reach native platforms."""
        return {
            token.strip().lower()
            for token in self.agent_reach_enabled_platforms.split(",")
            if token.strip()
        }

    @field_validator("environment")
    @classmethod
    def validate_environment(cls, v: str) -> str:
        allowed = ["development", "staging", "production"]
        if v not in allowed:
            raise ValueError(f"Environment must be one of {allowed}")
        return v

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        allowed = ["TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"]
        v_upper = v.upper()
        if v_upper not in allowed:
            raise ValueError(f"Log level must be one of {allowed}")
        return v_upper

    @model_validator(mode="after")
    def validate_production_config(self) -> Settings:
        """Ensure critical settings are present in production."""
        if self.environment != "production":
            return self
        required = {
            "auth_session_secret": self.auth_session_secret,
            "supabase_url": self.supabase_url,
            "supabase_service_role_key": self.supabase_service_role_key,
            "frontend_app_url": self.frontend_app_url,
        }
        missing = [k for k, v in required.items() if not v.strip()]
        if missing:
            names = ", ".join(k.upper() for k in missing)
            raise ValueError(f"Production requires the following settings: {names}")
        return self

    def get_project_root(self) -> Path:
        current_file = Path(__file__).resolve()
        return current_file.parent.parent.parent.parent

    def get_log_file_path(self) -> Path:
        log_path = Path(self.log_file)
        if log_path.is_absolute():
            return log_path
        return self.get_project_root() / log_path

    def get_forwarded_allow_ips(self) -> str | list[str]:
        raw = self.forwarded_allow_ips.strip()
        if not raw or raw == "*":
            return "*"
        return [item.strip() for item in raw.split(",") if item.strip()]

    def get_cors_allow_origins(self) -> list[str]:
        raw = self.cors_allow_origins.strip()
        if not raw or raw == "*":
            return ["*"]
        origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
        return origins or ["*"]

    # User-facing Supabase Auth URLs (anon key / user token). Service-role URLs
    # (/rest/v1, /auth/v1/admin) belong to ideago.http.supabase.
    def get_supabase_jwt_issuer(self) -> str:
        return f"{self.supabase_url}/auth/v1" if self.supabase_url else ""

    def get_supabase_jwks_url(self) -> str:
        issuer = self.get_supabase_jwt_issuer()
        return f"{issuer}/.well-known/jwks.json" if issuer else ""

    def get_supabase_auth_user_url(self) -> str:
        issuer = self.get_supabase_jwt_issuer()
        return f"{issuer}/user" if issuer else ""

    def get_openai_fallback_endpoints(self) -> list[dict[str, Any]]:
        raw = self.openai_fallback_endpoints.strip()
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(parsed, list):
            return []

        endpoints: list[dict[str, Any]] = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            endpoints.append(
                {
                    "name": item.get("name"),
                    "base_url": item.get("base_url"),
                    "api_key": item.get("api_key"),
                    "model": item.get("model"),
                    "timeout": item.get("timeout"),
                }
            )
        return endpoints

    def get_source_query_caps(self) -> dict[str, int]:
        return parse_source_query_caps(self.source_query_caps)

    def get_query_family_default_weights(self) -> dict[str, float]:
        return parse_query_family_weights(self.query_family_default_weights)

    def get_orchestration_profiles(self) -> dict[str, OrchestrationProfile]:
        return parse_orchestration_profiles(self.app_type_orchestration_profiles)


@lru_cache
def get_settings() -> Settings:
    """Return the cached global Settings instance."""
    if _settings_override is not None:
        return _settings_override
    return Settings()


_settings_override: Settings | None = None


def reload_settings(env_file: Path | None = None) -> Settings:
    """Reload settings from environment or explicit env_file."""
    global _settings_override
    get_settings.cache_clear()
    if env_file is not None:
        _settings_override = Settings(_env_file=str(env_file))
    else:
        _settings_override = None
    return get_settings()
