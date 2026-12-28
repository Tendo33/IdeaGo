"""Text normalization helpers."""

from __future__ import annotations

import html
import re

_HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
_WHITESPACE_PATTERN = re.compile(r"\s+")
_NON_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")

CANONICAL_QUERY_FAMILIES: tuple[str, ...] = (
    "competitor_discovery",
    "alternative_discovery",
    "workflow_discovery",
    "pain_discovery",
    "commercial_discovery",
    "discussion_discovery",
    "migration_discovery",
    "ecosystem_discovery",
    "launch_discovery",
    "positioning_discovery",
)

_QUERY_FAMILY_ALIASES: dict[str, str] = {
    "direct_competitor": "competitor_discovery",
    "adjacent_analogy": "alternative_discovery",
    "adjacent_analogue": "alternative_discovery",
    "workflow_interface": "workflow_discovery",
    "workflow_interface_variant": "workflow_discovery",
}


def canonical_query_family(family: str) -> str:
    """Map legacy planner/LLM family aliases onto the canonical 10-family vocabulary."""
    cleaned = family.strip().lower()
    return _QUERY_FAMILY_ALIASES.get(cleaned, cleaned)


def slugify_term(text: str) -> str:
    """Convert text to a lowercase hyphen-separated topic slug."""
    return _NON_SLUG_PATTERN.sub("-", text.lower().strip()).strip("-")


def decode_entities_and_strip_html(value: str) -> str:
    """Decode HTML entities and strip HTML tags into plain text."""
    if not value:
        return ""

    decoded = value
    for _ in range(2):
        next_value = html.unescape(decoded)
        if next_value == decoded:
            break
        decoded = next_value

    no_tags = _HTML_TAG_PATTERN.sub(" ", decoded)
    return _WHITESPACE_PATTERN.sub(" ", no_tags).strip()
