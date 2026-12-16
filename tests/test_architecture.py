"""Architecture rules enforced by AST/text scans of ``src/ideago``.

Each rule records a decision in ``docs/architecture/decisions.md``. When a rule
fails, route the new code through the canonical module named in the message
instead of widening the allowlist.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "ideago"


def _modules() -> list[Path]:
    return sorted(PACKAGE.rglob("*.py"))


def _rel(path: Path) -> str:
    return path.relative_to(PACKAGE).as_posix()


def _string_constants(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append((node.lineno, node.value))
    return found


def _attribute_chain(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


# ADR-001: one Supabase gateway, two shared pools.
_HTTP_POOL_OWNERS = {"http/clients.py"}
_SCRAPER_PREFIX = "sources/"
_SUPABASE_GATEWAY = {"http/supabase.py"}
_SERVICE_ROLE_READERS = {"http/supabase.py", "config/settings.py"}


def test_async_clients_are_only_created_by_shared_pools_or_sources() -> None:
    offenders: list[str] = []
    for path in _modules():
        rel = _rel(path)
        if rel in _HTTP_POOL_OWNERS or rel.startswith(_SCRAPER_PREFIX):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and _attribute_chain(node.func).endswith(
                "AsyncClient"
            ):
                offenders.append(f"{rel}:{node.lineno}")
    assert not offenders, (
        "Create no private httpx.AsyncClient; use ideago.http.clients "
        f"(or ideago.http.supabase for Supabase): {offenders}"
    )


def test_postgrest_urls_are_only_built_by_the_gateway() -> None:
    offenders: list[str] = []
    for path in _modules():
        rel = _rel(path)
        if rel in _SUPABASE_GATEWAY:
            continue
        for lineno, value in _string_constants(ast.parse(path.read_text())):
            if "rest/v1" in value or "auth/v1/admin" in value:
                offenders.append(f"{rel}:{lineno}")
    assert not offenders, (
        f"Call Supabase through ideago.http.supabase (rest/rpc/auth_admin): {offenders}"
    )


def test_service_role_key_is_only_read_by_the_gateway() -> None:
    offenders: list[str] = []
    for path in _modules():
        rel = _rel(path)
        if rel in _SERVICE_ROLE_READERS:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "supabase_service_role_key"
            ):
                offenders.append(f"{rel}:{node.lineno}")
        for lineno, value in _string_constants(tree):
            if value == "supabase_service_role_key":
                offenders.append(f"{rel}:{lineno}")
    assert not offenders, (
        "Only ideago.http.supabase may hold the service-role key; use "
        f"supabase.is_configured() to test for it: {offenders}"
    )


@pytest.mark.parametrize("path", _modules(), ids=_rel)
def test_modules_parse(path: Path) -> None:
    """Guard the scans above against silently skipping unparsable files."""
    ast.parse(path.read_text())
