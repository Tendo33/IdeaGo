"""Search query values handed to sources: text plus research-intent family."""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

# Product Hunt topics searched when nothing more specific is known.
DEFAULT_LAUNCH_TOPICS = ("productivity", "developer-tools")


class ResolvedQuery(NamedTuple):
    text: str
    family: str


def resolve_query(query: object) -> ResolvedQuery:
    """Read text and family from a plain string, a ``QueryString``, a dict or an object."""
    text = _extract_query_text(query)
    if not text:
        return ResolvedQuery("", "competitor_discovery")
    family = _extract_query_family(query)
    return ResolvedQuery(text, family or infer_query_family(text))


def resolve_queries(queries: Iterable[object]) -> list[ResolvedQuery]:
    """Resolve ``queries``, dropping empty ones."""
    return [resolved for query in queries if (resolved := resolve_query(query)).text]


def infer_query_family(query: str) -> str:
    """Infer the research-intent family for a flat query string."""
    preserved_family = getattr(query, "query_family", None)
    if isinstance(preserved_family, str) and preserved_family:
        return preserved_family

    normalized = query.strip().lower()
    if not normalized:
        return "competitor_discovery"
    if "switch from" in normalized or "migration" in normalized:
        return "migration_discovery"
    if "pricing" in normalized or "price" in normalized or "paid" in normalized:
        return "commercial_discovery"
    if "pain" in normalized or "frustrat" in normalized or "complaint" in normalized:
        return "pain_discovery"
    if "alternative" in normalized:
        return "alternative_discovery"
    if "workflow" in normalized or "recommend" in normalized:
        return "workflow_discovery"
    if "show hn" in normalized or "ask hn" in normalized:
        return "discussion_discovery"
    if "topic:" in normalized:
        return "ecosystem_discovery"
    if normalized in DEFAULT_LAUNCH_TOPICS or "-apps" in normalized:
        return "launch_discovery"
    if (
        "competitor" in normalized
        or "竞品" in normalized
        or normalized.startswith("best ")
    ):
        return "competitor_discovery"
    return "competitor_discovery"


def _extract_query_text(query: object) -> str:
    if isinstance(query, str):
        return query.strip()
    if isinstance(query, dict):
        for key in ("query", "text", "value"):
            value = query.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""
    for attr in ("query", "text", "value"):
        value = getattr(query, attr, None)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _extract_query_family(query: object) -> str:
    if isinstance(query, dict):
        value = query.get("query_family") or query.get("family")
        return value.strip() if isinstance(value, str) and value.strip() else ""
    value = getattr(query, "query_family", None) or getattr(query, "family", None)
    return value.strip() if isinstance(value, str) and value.strip() else ""
