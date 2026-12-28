"""Intent-aware query planning and rewriting before platform adaptation."""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from typing import Any

from ideago.llm.chat_model import ChatModelClient
from ideago.llm.prompt_loader import load_prompt
from ideago.models.research import (
    Intent,
    Platform,
    QueryFamily,
    QueryGroup,
    QueryPlan,
    QueryRewrite,
)
from ideago.observability.log_config import get_logger
from ideago.pipeline.llm_metrics import TaskLLMMetrics
from ideago.pipeline.text import clean_keywords, dedupe_terms
from ideago.utils.text_utils import canonical_query_family, slugify_term

logger = get_logger(__name__)
_MAX_REWRITES_PER_GROUP = 4
_MAX_GROUPS = 6
_MIN_GROUPS = 2
# Bad or unparsable LLM output (pydantic's ValidationError and JSONDecodeError are
# ValueErrors) and transport errors. Other exception types are logged with a
# traceback because they usually point at a bug in this module.
_EXPECTED_PLANNER_FAILURES = (
    ValueError,
    RuntimeError,
    TimeoutError,
    OSError,
)


class QueryPlanner(TaskLLMMetrics):
    """LLM-first query planner with deterministic fallback."""

    def __init__(self, llm: ChatModelClient) -> None:
        self._llm = llm
        super().__init__()

    async def plan(self, intent: Intent) -> QueryPlan:
        """Generate a typed query plan, falling back to deterministic rules."""
        fallback_plan = build_query_plan(intent)
        try:
            prompt = load_prompt(
                "query_planning_rewriting",
                intent_json=json.dumps(
                    intent.model_dump(mode="json"), ensure_ascii=False
                ),
            )
            data, llm_metrics = await self._llm.invoke_json_with_meta(
                prompt=prompt,
                system="You are a search strategist. Return only valid JSON.",
            )
            self._store_metrics_for_current_task(llm_metrics)
            normalized_data = _normalize_query_plan_payload(data)
            normalized = _normalize_query_plan(
                QueryPlan.model_validate(normalized_data),
                fallback_plan=fallback_plan,
            )
            if normalized.query_groups:
                return normalized
        except Exception as exc:  # noqa: BLE001 # Any LLM failure falls back to the rule plan.
            if isinstance(exc, _EXPECTED_PLANNER_FAILURES):
                logger.warning("Query planner LLM fallback engaged: {}", exc)
            else:
                logger.opt(exception=exc).warning(
                    "Query planner LLM fallback engaged by unexpected error: {}", exc
                )
        return fallback_plan


def resolve_embedded_query_plan(raw_data: Any, intent: Intent) -> QueryPlan | None:
    """Resolve an embedded single-hop query_groups payload, or None if absent/invalid.

    Returning None when the model omits or mangles ``query_groups`` ensures
    ``plan_queries_node`` invokes the dedicated ``QueryPlanner`` LLM instead of
    silently degrading directly to mechanical templates.
    """
    if not isinstance(raw_data, dict):
        return None
    raw_groups = raw_data.get("query_groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        return None
    fallback_plan = build_query_plan(intent)
    try:
        normalized_data = _normalize_query_plan_payload({"query_groups": raw_groups})
        parsed = QueryPlan.model_validate(normalized_data)
        if not parsed.query_groups:
            return None
        normalized = _normalize_query_plan(
            parsed,
            fallback_plan=fallback_plan,
        )
        if normalized.query_groups:
            return normalized
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "Embedded single-hop query_groups invalid, deferring to QueryPlanner: {}",
            exc,
        )
    return None


def build_query_plan(intent: Intent) -> QueryPlan:
    """Create a typed query plan from intent anchors, comparisons, and keywords."""
    explicit_anchor_terms = dedupe_terms(intent.exact_entities)
    anchor_terms = explicit_anchor_terms or _fallback_anchors(intent)
    comparison_anchors = dedupe_terms(intent.comparison_anchors)
    keywords = clean_keywords(intent.keywords_en)
    generic_base_terms = _build_generic_base_terms(
        anchor_terms=explicit_anchor_terms,
        keywords=keywords,
    )

    groups: list[QueryGroup] = []
    if anchor_terms:
        groups.append(
            QueryGroup(
                family=QueryFamily.DIRECT_COMPETITOR,
                anchor_terms=anchor_terms,
                comparison_anchors=comparison_anchors,
                rewritten_queries=_build_direct_competitor_rewrites(
                    anchor_terms=anchor_terms,
                    keywords=keywords,
                    app_type=intent.app_type,
                ),
            )
        )
        groups.append(
            QueryGroup(
                family=QueryFamily.WORKFLOW_INTERFACE,
                anchor_terms=anchor_terms,
                comparison_anchors=comparison_anchors,
                rewritten_queries=_build_workflow_interface_rewrites(
                    anchor_terms=anchor_terms,
                    keywords=keywords,
                    app_type=intent.app_type,
                ),
            )
        )
    if comparison_anchors:
        groups.append(
            QueryGroup(
                family=QueryFamily.ADJACENT_ANALOGY,
                anchor_terms=anchor_terms,
                comparison_anchors=comparison_anchors,
                rewritten_queries=_build_adjacent_analogy_rewrites(
                    anchor_terms=anchor_terms,
                    comparison_anchors=comparison_anchors,
                ),
            )
        )

    if keywords:
        groups.append(
            QueryGroup(
                family=QueryFamily.PAIN_DISCOVERY,
                anchor_terms=explicit_anchor_terms,
                comparison_anchors=comparison_anchors,
                rewritten_queries=_build_generic_rewrites(
                    family=QueryFamily.PAIN_DISCOVERY,
                    base_terms=generic_base_terms,
                    suffixes=["pain points", "friction", "complaints"],
                    purpose="Find recurring user pain signals around the product shape.",
                ),
            )
        )
        groups.append(
            QueryGroup(
                family=QueryFamily.COMMERCIAL_DISCOVERY,
                anchor_terms=explicit_anchor_terms,
                comparison_anchors=comparison_anchors,
                rewritten_queries=_build_generic_rewrites(
                    family=QueryFamily.COMMERCIAL_DISCOVERY,
                    base_terms=generic_base_terms,
                    suffixes=["pricing", "paid plan", "buying intent"],
                    purpose="Find demand and monetization evidence.",
                ),
            )
        )
        groups.append(
            QueryGroup(
                family=QueryFamily.DISCUSSION_DISCOVERY,
                anchor_terms=explicit_anchor_terms,
                comparison_anchors=comparison_anchors,
                rewritten_queries=_build_generic_rewrites(
                    family=QueryFamily.DISCUSSION_DISCOVERY,
                    base_terms=generic_base_terms,
                    suffixes=["discussion", "recommend", "review"],
                    purpose="Find discussion and recommendation threads.",
                ),
            )
        )

    return _normalize_query_plan(
        QueryPlan(query_groups=[group for group in groups if group.rewritten_queries]),
        fallback_plan=None,
    )


def adapt_query_plan_for_platform(
    platform: Platform,
    plan: QueryPlan,
    intent: Intent,
) -> dict[str, list[str]]:
    """Translate planning groups into legacy platform query families."""
    families: OrderedDict[str, list[str]] = OrderedDict()
    keywords = clean_keywords(intent.keywords_en)
    zh_keywords = [term.strip() for term in intent.keywords_zh if term.strip()]

    for group in plan.query_groups:
        for rewrite in group.rewritten_queries:
            family_name = _map_family_to_platform_bucket(platform, group.family)
            if not family_name:
                continue
            platform_query = _adapt_rewrite_for_platform(
                platform=platform,
                rewrite_query=rewrite.query,
                family=group.family,
                anchor_terms=group.anchor_terms,
                keywords=keywords,
                zh_keywords=zh_keywords,
            )
            if not platform_query:
                continue
            families.setdefault(family_name, []).append(platform_query)
            if _should_duplicate_into_competitor_discovery(
                platform=platform,
                family=group.family,
                query=platform_query,
            ):
                families.setdefault("competitor_discovery", []).append(platform_query)

    return families


def build_plan_family_coverage(plan: QueryPlan) -> dict[str, int]:
    """Summarize query-plan family coverage for observability."""
    coverage: dict[str, int] = {}
    for group in plan.query_groups:
        family = group.family.value
        coverage[family] = coverage.get(family, 0) + 1
    return coverage


def build_plan_anchor_coverage(plan: QueryPlan) -> dict[str, list[str]]:
    """Summarize preserved anchors for observability and downstream reporting."""
    exact_entities = dedupe_terms(
        [anchor for group in plan.query_groups for anchor in group.anchor_terms]
    )
    comparison_anchors = dedupe_terms(
        [anchor for group in plan.query_groups for anchor in group.comparison_anchors]
    )
    return {
        "exact_entities": exact_entities,
        "comparison_anchors": comparison_anchors,
    }


def _fallback_anchors(intent: Intent) -> list[str]:
    if intent.keywords_en:
        return [intent.keywords_en[0]]
    return []


def _build_generic_base_terms(
    *,
    anchor_terms: list[str],
    keywords: list[str],
) -> list[str]:
    if anchor_terms:
        return anchor_terms
    joined_keywords = " ".join(keywords[:3]).strip()
    return [joined_keywords] if joined_keywords else []


def _build_direct_competitor_rewrites(
    *,
    anchor_terms: list[str],
    keywords: list[str],
    app_type: str,
) -> list[QueryRewrite]:
    anchor = anchor_terms[0]
    keyword = _select_keyword_hint(keywords, anchor=anchor, fallback="tool")
    candidates = [
        f'"{anchor}" {keyword}',
        f"{anchor} competitor",
        f"{anchor} alternative",
    ]
    if _prefer_ui_rewrites(keywords, app_type):
        candidates.extend([f"{anchor} visual editor", f"{anchor} gui"])
    else:
        candidates.extend(
            [
                f"{anchor} workflow",
                f"{anchor} automation",
            ]
        )
    return _make_rewrites(
        QueryFamily.DIRECT_COMPETITOR,
        candidates,
        "Find direct products built around the exact anchor entity.",
    )


def _build_workflow_interface_rewrites(
    *,
    anchor_terms: list[str],
    keywords: list[str],
    app_type: str,
) -> list[QueryRewrite]:
    anchor = anchor_terms[0]
    keyword = _select_keyword_hint(keywords, anchor=anchor, fallback="workflow")
    if _prefer_ui_rewrites(keywords, app_type):
        candidates = [
            f"visual interface for {anchor}",
            f"{anchor} workflow editor",
            f"gui for {anchor}",
            f"{anchor} workflow",
            f"{anchor} automation",
            f"{anchor} {keyword}",
        ]
    elif app_type.lower() in {"api", "cli"}:
        candidates = [
            f"{anchor} workflow",
            f"{anchor} automation",
            f"{anchor} {keyword}",
            f"{anchor} developer workflow",
        ]
    else:
        candidates = [
            f"{anchor} workflow",
            f"{anchor} automation",
            f"{anchor} {keyword}",
            f"{anchor} user workflow",
        ]
    return _make_rewrites(
        QueryFamily.WORKFLOW_INTERFACE,
        candidates,
        "Find UI and workflow interface variants around the anchor entity.",
    )


def _build_adjacent_analogy_rewrites(
    *,
    anchor_terms: list[str],
    comparison_anchors: list[str],
) -> list[QueryRewrite]:
    anchor = anchor_terms[0] if anchor_terms else ""
    comparison = comparison_anchors[0]
    candidates = [
        f"{comparison} for {anchor}".strip(),
        f"agent IDE for {anchor}".strip(),
        f"{anchor} desktop client".strip(),
        f"{comparison} alternative for {anchor}".strip(),
    ]
    return _make_rewrites(
        QueryFamily.ADJACENT_ANALOGY,
        candidates,
        "Find analogue products that express the intended product shape.",
    )


def _build_generic_rewrites(
    *,
    family: QueryFamily,
    base_terms: list[str],
    suffixes: list[str],
    purpose: str,
) -> list[QueryRewrite]:
    base = base_terms[0]
    return _make_rewrites(
        family,
        [f"{base} {suffix}" for suffix in suffixes],
        purpose,
    )


def _make_rewrites(
    family: QueryFamily,
    candidates: list[str],
    purpose: str,
) -> list[QueryRewrite]:
    seen: set[str] = set()
    rewrites: list[QueryRewrite] = []
    for candidate in candidates:
        normalized = candidate.strip()
        if not normalized:
            continue
        lowered = normalized.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        rewrites.append(QueryRewrite(query=normalized, family=family, purpose=purpose))
        if len(rewrites) >= _MAX_REWRITES_PER_GROUP:
            break
    return rewrites


def _map_family_to_platform_bucket(
    platform: Platform,
    family: QueryFamily,
) -> str:
    if family == QueryFamily.ALTERNATIVE_DISCOVERY and platform == Platform.GITHUB:
        return QueryFamily.ECOSYSTEM_DISCOVERY.value
    if family == QueryFamily.DISCUSSION_DISCOVERY and platform not in {
        Platform.HACKERNEWS,
        Platform.BILIBILI,
        Platform.X,
    }:
        return QueryFamily.WORKFLOW_DISCOVERY.value
    return family.value


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _adapt_chinese_social_rewrite(
    *,
    platform: Platform,
    rewrite_query: str,
    family: QueryFamily,
    anchor_terms: list[str],
    zh_keywords: list[str],
) -> str:
    """Keep CJK rewrites as-is; otherwise pair Chinese terms/anchors with native phrasing."""
    cleaned = rewrite_query.replace('"', "").strip()
    if _CJK_RE.search(cleaned):
        return cleaned

    zh_base = zh_keywords[0] if zh_keywords else ""
    if not zh_base:
        cjk_anchors = [a.strip() for a in anchor_terms if _CJK_RE.search(a)]
        zh_base = (
            cjk_anchors[0]
            if cjk_anchors
            else (anchor_terms[0].strip() if anchor_terms else "")
        )
    if not zh_base:
        return ""

    if platform == Platform.XIAOHONGSHU:
        suffix_by_family = {
            QueryFamily.PAIN_DISCOVERY: "避坑",
            QueryFamily.ADJACENT_ANALOGY: "平替",
            QueryFamily.COMMERCIAL_DISCOVERY: "值得买吗",
            QueryFamily.WORKFLOW_INTERFACE: "真实体验",
            QueryFamily.DISCUSSION_DISCOVERY: "使用感受",
            QueryFamily.DIRECT_COMPETITOR: "推荐 对比",
        }
    else:
        suffix_by_family = {
            QueryFamily.PAIN_DISCOVERY: "缺点 避坑",
            QueryFamily.ADJACENT_ANALOGY: "平替 推荐",
            QueryFamily.COMMERCIAL_DISCOVERY: "价格 对比",
            QueryFamily.WORKFLOW_INTERFACE: "使用体验",
            QueryFamily.DISCUSSION_DISCOVERY: "测评",
            QueryFamily.DIRECT_COMPETITOR: "横评 对比",
        }
    suffix = suffix_by_family.get(family, "测评")
    return f"{zh_base} {suffix}".strip()


def _adapt_rewrite_for_platform(
    *,
    platform: Platform,
    rewrite_query: str,
    family: QueryFamily = QueryFamily.DIRECT_COMPETITOR,
    anchor_terms: list[str],
    keywords: list[str],
    zh_keywords: list[str] | None = None,
) -> str:
    anchor = anchor_terms[0] if anchor_terms else ""
    keyword = keywords[0] if keywords else ""

    if platform in {Platform.XIAOHONGSHU, Platform.BILIBILI}:
        return _adapt_chinese_social_rewrite(
            platform=platform,
            rewrite_query=rewrite_query,
            family=family,
            anchor_terms=anchor_terms,
            zh_keywords=zh_keywords or [],
        )

    if platform == Platform.X:
        return rewrite_query.replace('"', "").strip()

    if platform == Platform.GITHUB:
        if "workflow editor" in rewrite_query.lower():
            slug_terms = [
                f"topic:{slugify_term(term)}" for term in keywords[:2] if term
            ]
            slug_terms.append(f"{anchor} gui".strip())
            return " ".join(part for part in slug_terms if part).strip()
        return rewrite_query.strip()

    if platform == Platform.TAVILY:
        if rewrite_query.lower().startswith("gui for ") and anchor:
            return f"{anchor} gui".strip()
        return rewrite_query.strip()

    if platform == Platform.REDDIT:
        if "interface" in rewrite_query.lower() or "gui" in rewrite_query.lower():
            return f"{anchor} recommend".strip()
        return rewrite_query.strip()

    if platform == Platform.HACKERNEWS:
        if "interface" in rewrite_query.lower():
            return f"{anchor} show hn".strip()
        return rewrite_query.strip()

    if platform == Platform.PRODUCT_HUNT:
        return rewrite_query.strip()

    if platform == Platform.APPSTORE:
        sanitized = rewrite_query.replace('"', "").strip()
        return sanitized or keyword

    return rewrite_query.strip()


def _normalize_query_plan(
    plan: QueryPlan,
    *,
    fallback_plan: QueryPlan | None,
) -> QueryPlan:
    """Apply hard caps, dedupe, and anchor-preservation rules."""
    normalized_groups: list[QueryGroup] = []
    seen_families: set[str] = set()
    fallback_groups_by_family = {
        group.family.value: group
        for group in (fallback_plan.query_groups if fallback_plan else [])
    }

    for raw_group in plan.query_groups:
        family_key = raw_group.family.value
        if family_key in seen_families:
            continue
        normalized_rewrites = _normalize_rewrites(
            raw_group.rewritten_queries,
            fallback_group=fallback_groups_by_family.get(family_key),
        )
        if not normalized_rewrites:
            continue
        normalized_groups.append(
            QueryGroup(
                family=raw_group.family,
                anchor_terms=dedupe_terms(raw_group.anchor_terms),
                comparison_anchors=dedupe_terms(raw_group.comparison_anchors),
                rewritten_queries=normalized_rewrites,
            )
        )
        seen_families.add(family_key)
        if len(normalized_groups) >= _MAX_GROUPS:
            break

    if fallback_plan and len(normalized_groups) < _MIN_GROUPS:
        for fallback_group in fallback_plan.query_groups:
            family_key = fallback_group.family.value
            if family_key in seen_families:
                continue
            normalized_groups.append(fallback_group)
            seen_families.add(family_key)
            if len(normalized_groups) >= _MIN_GROUPS:
                break

    return QueryPlan(query_groups=normalized_groups[:_MAX_GROUPS])


def _normalize_query_plan_payload(payload: Any) -> Any:
    """Normalize known LLM family aliases before typed validation."""
    if isinstance(payload, dict):
        normalized_payload: dict[str, Any] = {}
        for key, value in payload.items():
            if key == "family" and isinstance(value, str):
                normalized_payload[key] = canonical_query_family(value)
            else:
                normalized_payload[key] = _normalize_query_plan_payload(value)
        return normalized_payload
    if isinstance(payload, list):
        return [_normalize_query_plan_payload(item) for item in payload]
    return payload


def _normalize_rewrites(
    rewrites: list[QueryRewrite],
    *,
    fallback_group: QueryGroup | None,
) -> list[QueryRewrite]:
    seen: set[str] = set()
    normalized: list[QueryRewrite] = []
    required_anchors = fallback_group.anchor_terms if fallback_group else []

    for rewrite in rewrites:
        query = rewrite.query.strip()
        if not query:
            continue
        lowered = query.lower()
        if lowered in seen:
            continue
        if required_anchors and not any(
            anchor.strip().lower() in lowered for anchor in required_anchors
        ):
            continue
        seen.add(lowered)
        normalized.append(
            QueryRewrite(
                query=query,
                family=rewrite.family,
                purpose=rewrite.purpose.strip(),
            )
        )
        if len(normalized) >= _MAX_REWRITES_PER_GROUP:
            break

    if normalized or fallback_group is None:
        return normalized
    return fallback_group.rewritten_queries[:_MAX_REWRITES_PER_GROUP]


def _prefer_ui_rewrites(keywords: list[str], app_type: str) -> bool:
    ui_markers = ("visual", "editor", "gui", "interface", "dashboard", "frontend")
    if any(marker in keyword for keyword in keywords for marker in ui_markers):
        return True
    return app_type.lower() in {"desktop", "mobile", "browser-extension"}


def _select_keyword_hint(keywords: list[str], *, anchor: str, fallback: str) -> str:
    normalized_anchor = anchor.strip().lower()
    for keyword in keywords:
        cleaned = keyword.strip()
        if not cleaned:
            continue
        if cleaned.lower() == normalized_anchor:
            continue
        return cleaned
    return fallback


def _should_duplicate_into_competitor_discovery(
    *,
    platform: Platform,
    family: QueryFamily,
    query: str,
) -> bool:
    if platform != Platform.TAVILY or family != QueryFamily.WORKFLOW_INTERFACE:
        return False
    normalized = query.lower()
    return any(
        marker in normalized
        for marker in ("visual interface", "gui", "workflow editor")
    )
