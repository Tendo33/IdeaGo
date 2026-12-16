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
