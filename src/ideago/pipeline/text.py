"""Small text helpers shared by pipeline stages."""

from __future__ import annotations


def localized_text(output_language: str, zh: str, en: str) -> str:
    """Pick the Chinese or English variant for the report's output language."""
    return zh if output_language == "zh" else en


def clean_keywords(keywords: list[str]) -> list[str]:
    """Lower-case, trim and de-duplicate keywords, keeping first-seen order."""
    seen: set[str] = set()
    result: list[str] = []
    for keyword in keywords:
        normalized = keyword.strip().lower()
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result


def dedupe_terms(values: list[str]) -> list[str]:
    """Trim, drop empties and de-duplicate case-insensitively.

    Keeps the first-seen spelling (unlike ``clean_keywords``, which lower-cases).
    """
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        cleaned = value.strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def string_items(value: object) -> list[str]:
    """Trimmed non-empty strings from an untrusted (LLM-produced) list."""
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]
