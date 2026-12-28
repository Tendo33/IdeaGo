"""Query orchestration helpers for pipeline nodes."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TypeVar

from ideago.config.orchestration import (
    DEFAULT_ORCHESTRATION_PROFILES,
    OrchestrationProfile,
)
from ideago.models.research import Intent, Platform, QueryPlan
from ideago.observability.log_config import get_logger
from ideago.pipeline.query_builder import (
    QueryString,
    build_query_families,
)
from ideago.sources.query import infer_query_family
from ideago.utils.coerce import non_negative_float, positive_int
from ideago.utils.text_utils import canonical_query_family

logger = get_logger(__name__)

_DEFAULT_SOURCE_QUERY_CAP = 5
_DEFAULT_ROLE_QUERY_BUDGET = 4
_DEFAULT_QUERY_FAMILY_WEIGHT = 1.0
_MANDATORY_QUERY_FAMILIES = {"competitor_discovery"}
_SOURCE_ROLE_BY_PLATFORM: dict[Platform, str] = {
    Platform.GITHUB: "builder_signal",
    Platform.TAVILY: "market_scan",
    Platform.APPSTORE: "user_feedback",
    Platform.REDDIT: "user_feedback",
    Platform.PRODUCT_HUNT: "launch_signal",
    Platform.HACKERNEWS: "discussion_signal",
    Platform.XIAOHONGSHU: "user_feedback",
    Platform.BILIBILI: "discussion_signal",
    Platform.X: "discussion_signal",
}
_ZH_ONLY_PLATFORMS: frozenset[Platform] = frozenset(
    {Platform.XIAOHONGSHU, Platform.BILIBILI}
)
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_QueryTextT = TypeVar("_QueryTextT", bound=str)


def is_chinese_intent(intent: Intent) -> bool:
    """Return True when the intent targets Chinese language or carries Chinese anchors."""
    if intent.output_language.strip().lower().startswith("zh"):
        return True
    if any(term.strip() for term in intent.keywords_zh):
        return True
    text_pool = [
        *intent.exact_entities,
        *intent.comparison_anchors,
        *intent.keywords_en,
        intent.target_scenario,
    ]
    return any(_CJK_CHAR_RE.search(segment) for segment in text_pool if segment)


def build_orchestrated_queries(
    *,
    platform: Platform,
    intent: Intent,
    query_plan: QueryPlan | None,
    source_query_caps: Mapping[str, int],
    family_default_weights: Mapping[str, float],
    orchestration_profiles: Mapping[str, OrchestrationProfile | Mapping[str, object]],
) -> tuple[list[str], dict[str, object]]:
    """Build weighted, capped query list for one source platform."""
    profile = _resolve_orchestration_profile(orchestration_profiles, intent.app_type)
    source_role = _SOURCE_ROLE_BY_PLATFORM.get(platform, "general")
    source_cap = source_query_caps.get(platform.value, _DEFAULT_SOURCE_QUERY_CAP)
    role_cap = _resolve_role_budget(profile, source_role)
    effective_cap = max(1, min(source_cap, role_cap))

    if platform in _ZH_ONLY_PLATFORMS and not is_chinese_intent(intent):
        return [], {
            "source_role": source_role,
            "source_cap": source_cap,
            "role_cap": role_cap,
            "effective_cap": effective_cap,
            "selected_query_count": 0,
            "selected_family_counts": {},
            "skipped_reason": "non_zh_intent",
        }

    families = build_query_families(
        platform=platform,
        intent=intent,
        query_plan=query_plan,
    )
    if not families:
        return [], {
            "source_role": source_role,
            "source_cap": source_cap,
            "role_cap": role_cap,
            "effective_cap": effective_cap,
            "selected_query_count": 0,
            "selected_family_counts": {},
        }
    family_weights = _merge_family_weights(family_default_weights, profile)
    trim_threshold = profile.family_trim_threshold
    trimmed_families = _trim_query_families(
        families=families,
        family_weights=family_weights,
        trim_threshold=trim_threshold,
    )
    queries = _weighted_family_queries(
        families=trimmed_families,
        family_weights=family_weights,
        max_queries=effective_cap,
    )
    selected_family_counts = build_query_family_coverage(queries)
    observability_payload: dict[str, object] = {
        "source_role": source_role,
        "source_cap": source_cap,
        "role_cap": role_cap,
        "effective_cap": effective_cap,
        "selected_query_count": len(queries),
        "selected_family_counts": selected_family_counts,
    }
    logger.debug(
        "Orchestration profile: platform={}, role={}, app_type={}, selected_queries={}, cap={}",
        platform.value,
        source_role,
        intent.app_type,
        len(queries),
        effective_cap,
    )
    return queries, observability_payload


def build_query_family_coverage(queries: list[str]) -> dict[str, int]:
    coverage: dict[str, int] = {}
    for query in queries:
        family = infer_query_family(query).strip().lower()
        if not family:
            continue
        coverage[family] = coverage.get(family, 0) + 1
    return coverage


def _coerce_ad_hoc_profile(raw: Mapping[str, object]) -> OrchestrationProfile:
    """Support ad-hoc raw dicts passed directly in unit tests while runtime uses OrchestrationProfile."""
    raw_budgets = raw.get("role_query_budgets")
    budgets: dict[str, int] = {}
    if isinstance(raw_budgets, Mapping):
        for k, v in raw_budgets.items():
            parsed = positive_int(v)
            if parsed is not None:
                budgets[str(k)] = parsed
    raw_overrides = raw.get("family_weight_overrides")
    overrides: dict[str, float] = {}
    if isinstance(raw_overrides, Mapping):
        for k, v in raw_overrides.items():
            weight = non_negative_float(v)
            if weight is not None:
                overrides[canonical_query_family(str(k))] = weight
    threshold = non_negative_float(raw.get("family_trim_threshold")) or 0.0
    return OrchestrationProfile(
        role_query_budgets=budgets,
        family_weight_overrides=overrides,
        family_trim_threshold=threshold,
    )


def _resolve_orchestration_profile(
    orchestration_profiles: Mapping[str, OrchestrationProfile | Mapping[str, object]],
    app_type: str,
) -> OrchestrationProfile:
    app_key = app_type.strip().lower()
    candidate = orchestration_profiles.get(app_key)
    if candidate is None:
        candidate = orchestration_profiles.get("default")
    if isinstance(candidate, OrchestrationProfile):
        return candidate
    if isinstance(candidate, Mapping):
        return _coerce_ad_hoc_profile(candidate)
    return DEFAULT_ORCHESTRATION_PROFILES["default"]


def _resolve_role_budget(profile: OrchestrationProfile, source_role: str) -> int:
    budgets = profile.role_query_budgets
    if source_role in budgets:
        return budgets[source_role]
    if "general" in budgets:
        return budgets["general"]
    return _DEFAULT_ROLE_QUERY_BUDGET


def _merge_family_weights(
    family_default_weights: Mapping[str, float],
    profile: OrchestrationProfile,
) -> dict[str, float]:
    merged = {
        canonical_query_family(str(key)): float(value)
        for key, value in family_default_weights.items()
    }
    for family_key, weight in profile.family_weight_overrides.items():
        if family_key in merged:
            merged[family_key] = weight
    return merged


def _trim_query_families(
    *,
    families: dict[str, list[_QueryTextT]],
    family_weights: dict[str, float],
    trim_threshold: float,
) -> dict[str, list[_QueryTextT]]:
    trimmed: dict[str, list[_QueryTextT]] = {}
    for family_name, queries in families.items():
        weight = family_weights.get(family_name, _DEFAULT_QUERY_FAMILY_WEIGHT)
        if weight >= trim_threshold or family_name in _MANDATORY_QUERY_FAMILIES:
            trimmed[family_name] = queries
    if trimmed:
        return trimmed
    best_family = max(
        families.keys(),
        key=lambda name: family_weights.get(name, _DEFAULT_QUERY_FAMILY_WEIGHT),
    )
    return {best_family: families[best_family]}


def _weighted_family_queries(
    *,
    families: dict[str, list[_QueryTextT]],
    family_weights: dict[str, float],
    max_queries: int,
) -> list[str]:
    if max_queries <= 0:
        return []
    ordered_families = [
        (name, queries)
        for name, queries in families.items()
        if queries and any(query.strip() for query in queries)
    ]
    if not ordered_families:
        return []

    sort_indexes = {name: index for index, (name, _) in enumerate(ordered_families)}
    sorted_family_names = sorted(
        [name for name, _ in ordered_families],
        key=lambda name: (
            -family_weights.get(name, _DEFAULT_QUERY_FAMILY_WEIGHT),
            sort_indexes[name],
        ),
    )
    query_offsets = {name: 0 for name in sorted_family_names}
    source_queries = {name: families[name] for name in sorted_family_names}

    weighted_cycle: list[str] = []
    for family_name in sorted_family_names:
        weight = family_weights.get(family_name, _DEFAULT_QUERY_FAMILY_WEIGHT)
        tickets = max(1, min(6, int(round(weight * 2))))
        weighted_cycle.extend([family_name] * tickets)
    if not weighted_cycle:
        return []

    result: list[str] = []
    seen: set[str] = set()
    while len(result) < max_queries:
        progressed = False
        for family_name in weighted_cycle:
            offset = query_offsets[family_name]
            queries = source_queries[family_name]
            while offset < len(queries):
                original_candidate = queries[offset]
                offset += 1
                candidate = _normalize_query_object(original_candidate)
                candidate_text = candidate.strip()
                if not candidate_text:
                    continue
                lowered = candidate_text.lower()
                if lowered in seen:
                    continue
                seen.add(lowered)
                result.append(candidate)
                progressed = True
                break
            query_offsets[family_name] = offset
            if len(result) >= max_queries:
                break
        if not progressed:
            break
    return result


def _normalize_query_object(value: str) -> str:
    """Trim query text while preserving string-subclass metadata when possible."""
    normalized = value.strip()
    if normalized == value:
        return value

    query_family = getattr(value, "query_family", None)
    if isinstance(query_family, str) and query_family:
        return QueryString(normalized, query_family=query_family)
    return normalized
