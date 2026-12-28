"""Typed query orchestration profiles and single-pass parsing for Settings."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ideago.utils.coerce import non_negative_float, positive_int
from ideago.utils.text_utils import canonical_query_family

DEFAULT_SOURCE_QUERY_CAPS: dict[str, int] = {
    "github": 5,
    "tavily": 5,
    "hackernews": 5,
    "appstore": 5,
    "producthunt": 5,
    "reddit": 5,
    "xiaohongshu": 2,
    "bilibili": 3,
    "x": 3,
}

DEFAULT_QUERY_FAMILY_WEIGHTS: dict[str, float] = {
    "competitor_discovery": 1.0,
    "alternative_discovery": 1.1,
    "pain_discovery": 1.15,
    "commercial_discovery": 1.0,
    "migration_discovery": 1.0,
    "workflow_discovery": 0.75,
    "ecosystem_discovery": 0.7,
    "launch_discovery": 0.85,
    "positioning_discovery": 0.85,
    "discussion_discovery": 0.8,
}

DEFAULT_ROLE_QUERY_BUDGETS: dict[str, int] = {
    "builder_signal": 5,
    "market_scan": 5,
    "user_feedback": 5,
    "launch_signal": 4,
    "discussion_signal": 4,
    "general": 4,
}


class OrchestrationProfile(BaseModel):
    """Typed app-type query orchestration profile validated once in Settings."""

    model_config = ConfigDict(frozen=True)

    role_query_budgets: dict[str, int] = Field(
        default_factory=lambda: dict(DEFAULT_ROLE_QUERY_BUDGETS)
    )
    family_weight_overrides: dict[str, float] = Field(default_factory=dict)
    family_trim_threshold: float = Field(default=0.0, ge=0.0)

    def __getitem__(self, key: str) -> Any:
        """Backward-compatible dict-style lookup for callers and tests."""
        if key == "role_query_budgets":
            return self.role_query_budgets
        if key == "family_weight_overrides":
            return self.family_weight_overrides
        if key == "family_trim_threshold":
            return self.family_trim_threshold
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default


DEFAULT_ORCHESTRATION_PROFILES: dict[str, OrchestrationProfile] = {
    "default": OrchestrationProfile(
        role_query_budgets=dict(DEFAULT_ROLE_QUERY_BUDGETS),
        family_weight_overrides={},
        family_trim_threshold=0.0,
    ),
    "web": OrchestrationProfile(
        role_query_budgets={
            "builder_signal": 5,
            "market_scan": 5,
            "user_feedback": 4,
            "launch_signal": 4,
            "discussion_signal": 4,
            "general": 4,
        },
        family_weight_overrides={
            "pain_discovery": 1.2,
            "commercial_discovery": 1.1,
        },
        family_trim_threshold=0.0,
    ),
    "mobile": OrchestrationProfile(
        role_query_budgets={
            "builder_signal": 3,
            "market_scan": 4,
            "user_feedback": 5,
            "launch_signal": 4,
            "discussion_signal": 4,
            "general": 4,
        },
        family_weight_overrides={
            "pain_discovery": 1.25,
            "commercial_discovery": 1.15,
            "ecosystem_discovery": 0.5,
        },
        family_trim_threshold=0.0,
    ),
    "browser-extension": OrchestrationProfile(
        role_query_budgets={
            "builder_signal": 5,
            "market_scan": 4,
            "user_feedback": 4,
            "launch_signal": 4,
            "discussion_signal": 5,
            "general": 4,
        },
        family_weight_overrides={
            "discussion_discovery": 1.15,
            "ecosystem_discovery": 1.0,
        },
        family_trim_threshold=0.0,
    ),
    "desktop": OrchestrationProfile(
        role_query_budgets={
            "builder_signal": 4,
            "market_scan": 4,
            "user_feedback": 4,
            "launch_signal": 4,
            "discussion_signal": 4,
            "general": 4,
        },
        family_weight_overrides={
            "pain_discovery": 1.1,
        },
        family_trim_threshold=0.0,
    ),
    "cli": OrchestrationProfile(
        role_query_budgets={
            "builder_signal": 5,
            "market_scan": 4,
            "user_feedback": 3,
            "launch_signal": 3,
            "discussion_signal": 5,
            "general": 4,
        },
        family_weight_overrides={
            "discussion_discovery": 1.2,
            "workflow_discovery": 1.0,
        },
        family_trim_threshold=0.0,
    ),
    "api": OrchestrationProfile(
        role_query_budgets={
            "builder_signal": 5,
            "market_scan": 5,
            "user_feedback": 3,
            "launch_signal": 3,
            "discussion_signal": 4,
            "general": 4,
        },
        family_weight_overrides={
            "commercial_discovery": 1.2,
            "alternative_discovery": 1.15,
        },
        family_trim_threshold=0.0,
    ),
}


def parse_json_object_setting(raw: Any) -> dict[str, Any]:
    """Parse an optional JSON-object string or dict setting leniently."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return {}
    payload = raw.strip()
    if not payload:
        return {}
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_source_query_caps(raw: str) -> dict[str, int]:
    """Return per-source query caps merged with defaults."""
    caps = dict(DEFAULT_SOURCE_QUERY_CAPS)
    for source_name, raw_value in parse_json_object_setting(raw).items():
        key = str(source_name).strip().lower()
        if key not in caps:
            continue
        parsed = positive_int(raw_value)
        if parsed is not None:
            caps[key] = parsed
    return caps


def parse_query_family_weights(raw: str) -> dict[str, float]:
    """Return canonical query-family weights merged with defaults."""
    weights = dict(DEFAULT_QUERY_FAMILY_WEIGHTS)
    for family_name, raw_value in parse_json_object_setting(raw).items():
        key = canonical_query_family(str(family_name))
        if key not in weights:
            continue
        parsed = non_negative_float(raw_value)
        if parsed is not None:
            weights[key] = parsed
    return weights


def parse_orchestration_profiles(raw: str) -> dict[str, OrchestrationProfile]:
    """Return typed app-type orchestration profiles validated once."""
    profiles = deepcopy(DEFAULT_ORCHESTRATION_PROFILES)
    for app_type, raw_profile in parse_json_object_setting(raw).items():
        app_key = str(app_type).strip().lower()
        if not app_key or not isinstance(raw_profile, dict):
            continue
        base = profiles.get(app_key, profiles["default"])
        role_budgets = dict(base.role_query_budgets)
        for role_name, raw_budget in parse_json_object_setting(
            raw_profile.get("role_query_budgets")
        ).items():
            role_key = str(role_name).strip().lower()
            if role_key not in DEFAULT_ROLE_QUERY_BUDGETS:
                continue
            parsed_budget = positive_int(raw_budget)
            if parsed_budget is not None:
                role_budgets[role_key] = parsed_budget

        family_overrides = dict(base.family_weight_overrides)
        for family_name, raw_weight in parse_json_object_setting(
            raw_profile.get("family_weight_overrides")
        ).items():
            family_key = canonical_query_family(str(family_name))
            if family_key not in DEFAULT_QUERY_FAMILY_WEIGHTS:
                continue
            parsed_weight = non_negative_float(raw_weight)
            if parsed_weight is not None:
                family_overrides[family_key] = parsed_weight

        threshold = non_negative_float(raw_profile.get("family_trim_threshold"))
        profiles[app_key] = OrchestrationProfile(
            role_query_budgets=role_budgets,
            family_weight_overrides=family_overrides,
            family_trim_threshold=(
                base.family_trim_threshold if threshold is None else threshold
            ),
        )
    return profiles
