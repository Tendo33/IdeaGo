"""Architecture rules enforced by AST/text scans of ``src/ideago``.

Each rule records a decision in ``docs/architecture/decisions.md``. When a rule
fails, route the new code through the canonical module named in the message
instead of widening the allowlist.
"""

from __future__ import annotations

import ast
import re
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
            elif "auth/v1" in value and rel != "config/settings.py":
                offenders.append(f"{rel}:{lineno} (derive Auth URLs in Settings)")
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


# ADR-002: every module is reachable from a production entrypoint.
_ENTRYPOINTS = ("ideago.__main__", "ideago.api.app")


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(PACKAGE.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imported_modules(path: Path, known: set[str]) -> set[str]:
    """Modules a file imports, including lazy imports inside functions."""
    name = _module_name(path)
    package = name if path.name == "__init__.py" else name.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".")
                anchor = anchor[: len(anchor) - (node.level - 1)]
                base = ".".join([*anchor, base] if base else anchor)
            found.add(base)
            # ``from pkg import submodule`` imports the submodule too.
            found.update(f"{base}.{alias.name}" for alias in node.names)
    resolved: set[str] = set()
    for module in found:
        # Importing a.b.c also executes a and a.b.
        parts = module.split(".")
        for i in range(1, len(parts) + 1):
            candidate = ".".join(parts[:i])
            if candidate in known:
                resolved.add(candidate)
    return resolved


def test_every_module_is_reachable_from_an_entrypoint() -> None:
    paths = {_module_name(p): p for p in _modules()}
    known = set(paths)
    reached: set[str] = set()
    frontier = [m for m in _ENTRYPOINTS if m in known]
    while frontier:
        module = frontier.pop()
        if module in reached:
            continue
        reached.add(module)
        frontier.extend(_imported_modules(paths[module], known) - reached)
    unreachable = sorted(known - reached)
    assert not unreachable, (
        "Modules no production code imports (delete them, or wire them in): "
        f"{unreachable}"
    )


# ADR-005: top-level packages form layers; imports only point downwards.
_LAYER_RANK = {
    "utils": -1,
    "config": 0,
    "models": 0,
    "http": 1,
    "observability": 2,
    "billing": 3,
    "cache": 3,
    "llm": 3,
    "notifications": 3,
    "auth": 4,
    "sources": 4,
    "pipeline": 5,
    "api": 6,
    "__main__": 7,
}
# Upward imports still to remove. The test fails once one disappears so the
# list only shrinks.
_KNOWN_UPWARD_IMPORTS: set[tuple[str, str]] = set()


def _top_package(module: str) -> str:
    parts = module.split(".")
    return parts[1] if len(parts) > 1 else ""


def test_packages_only_import_lower_layers() -> None:
    paths = {_module_name(p): p for p in _modules()}
    known = set(paths)
    unranked = sorted({_top_package(m) for m in known} - set(_LAYER_RANK) - {""})
    assert not unranked, f"Give new top-level packages a layer rank: {unranked}"
    upward: dict[tuple[str, str], list[str]] = {}
    for module, path in paths.items():
        src = _top_package(module)
        for target in _imported_modules(path, known):
            dst = _top_package(target)
            if not src or not dst or dst == src:
                continue
            if _LAYER_RANK[dst] >= _LAYER_RANK[src]:
                upward.setdefault((src, dst), []).append(module)
    unexpected = {k: v for k, v in upward.items() if k not in _KNOWN_UPWARD_IMPORTS}
    assert not unexpected, (
        f"Import only from lower layers (move shared code down instead): {unexpected}"
    )
    resolved = _KNOWN_UPWARD_IMPORTS - set(upward)
    assert not resolved, f"Remove fixed entries from _KNOWN_UPWARD_IMPORTS: {resolved}"


@pytest.mark.parametrize("path", _modules(), ids=_rel)
def test_modules_parse(path: Path) -> None:
    """Guard the scans above against silently skipping unparsable files."""
    ast.parse(path.read_text())


# ADR-003: every structured log code is catalogued with an explicit level.
def test_log_error_event_codes_match_the_catalog() -> None:
    from ideago.observability.error_catalog import ERROR_LEVEL_BY_CODE

    emitted: dict[str, str] = {}
    for path in _modules():
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.Call)
                and _attribute_chain(node.func).endswith("log_error_event")
            ):
                continue
            for keyword in node.keywords:
                if keyword.arg == "error_code" and isinstance(
                    keyword.value, ast.Constant
                ):
                    emitted[keyword.value.value] = f"{_rel(path)}:{node.lineno}"

    missing = {
        code: where
        for code, where in emitted.items()
        if code not in ERROR_LEVEL_BY_CODE
    }
    unused = sorted(set(ERROR_LEVEL_BY_CODE) - set(emitted))
    assert not missing, f"Add these codes to ERROR_LEVEL_BY_CODE: {missing}"
    assert not unused, f"Catalog entries no code emits (delete them): {unused}"


# ADR-006: one set of lenient converters for upstream values.
_COERCION_NAME = re.compile(
    r"^_?(safe|to|coerce|parse|normalize)_(\w+_)?(int|float|str|iso\w*|datetime\w*)$"
)
_COERCION_OWNER = "utils/coerce.py"


def test_value_coercion_lives_in_utils_coerce() -> None:
    offenders: list[str] = []
    for path in _modules():
        rel = _rel(path)
        if rel == _COERCION_OWNER:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.FunctionDef) and _COERCION_NAME.match(node.name):
                offenders.append(f"{rel}:{node.lineno} {node.name}")
    assert not offenders, (
        f"Use ideago.utils.coerce instead of a private converter: {offenders}"
    )


# Settings are the only reader of environment variables (README, canonical table).
_SETTINGS_MODULE = "config/settings.py"


def test_environment_is_only_read_by_settings() -> None:
    offenders: list[str] = []
    for path in _modules():
        rel = _rel(path)
        if rel == _SETTINGS_MODULE:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            chain = (
                _attribute_chain(node.func)
                if isinstance(node, ast.Call)
                else _attribute_chain(node)
                if isinstance(node, ast.Attribute)
                else ""
            )
            if chain in {"os.environ", "os.getenv", "os.environ.get", "getenv"}:
                offenders.append(f"{rel}:{node.lineno}")
            elif (
                isinstance(node, ast.ImportFrom)
                and node.module == "os"
                and {alias.name for alias in node.names} & {"environ", "getenv"}
            ):
                offenders.append(f"{rel}:{node.lineno} imports os.environ/getenv")
    assert not offenders, (
        f"Add a field to config/settings.py instead of reading env: {offenders}"
    )


# Upstream outages map to 503 DEPENDENCY_UNAVAILABLE in one handler
# (api/exception_handlers.py). A route may catch DependencyUnavailableError only
# to compensate (refund, release, log) — never just to re-raise it as AppError.
def test_routes_do_not_remap_dependency_errors() -> None:
    offenders: list[str] = []
    for path in _modules():
        rel = _rel(path)
        if not rel.startswith("api/routes/"):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.ExceptHandler)
                and isinstance(node.type, ast.Name)
                and node.type.id == "DependencyUnavailableError"
            ):
                continue
            only_raises = len(node.body) == 1 and isinstance(node.body[0], ast.Raise)
            if only_raises and node.body[0].exc is not None:  # type: ignore[attr-defined]
                offenders.append(f"{rel}:{node.lineno}")
    assert not offenders, (
        f"Let the shared handler map DependencyUnavailableError: {offenders}"
    )


# Backend session tokens are issued, decoded and read from requests only in
# auth/session.py (README, canonical table).
_SESSION_TOKEN_OWNER = "auth/session.py"


def test_session_tokens_have_one_owner() -> None:
    offenders: list[str] = []
    for path in _modules():
        rel = _rel(path)
        if rel == _SESSION_TOKEN_OWNER:
            continue
        tree = ast.parse(path.read_text())
        offenders += [
            f"{rel}:{line} audience literal"
            for line, value in _string_constants(tree)
            if value == "ideago-auth"
        ]
        offenders += [
            f"{rel}:{node.lineno} reads the session cookie"
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and node.id == "AUTH_SESSION_COOKIE_NAME"
        ]
        # Our own tokens (sessions, OAuth state) are signed in one place.
        offenders += [
            f"{rel}:{node.lineno} signs a JWT"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and _attribute_chain(node.func) == "jwt.encode"
        ]
    assert not offenders, f"Use ideago.auth.session helpers: {offenders}"


def test_modules_do_not_import_private_names_from_other_modules() -> None:
    """A leading underscore means module-private; export a public name instead."""
    violations: list[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.ImportFrom) and node.module):
                continue
            if not node.module.startswith("ideago"):
                continue
            for alias in node.names:
                if alias.name.startswith("_") and not alias.name.startswith("__"):
                    violations.append(
                        f"{_rel(path)}:{node.lineno} imports {node.module}.{alias.name}"
                    )
    assert not violations, "\n".join(violations)


def test_every_error_code_is_raised() -> None:
    """``ErrorCode`` is the API contract; a member nothing raises is a false promise."""
    from ideago.api.errors import ErrorCode

    used: set[str] = set()
    for path in _modules():
        if _rel(path) == "api/errors.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "ErrorCode"
            ):
                used.add(node.attr)
    unused = sorted(member.name for member in ErrorCode if member.name not in used)
    assert not unused, f"ErrorCode members never raised: {unused}"


# ADR-008: one Agent Reach Cloud client, decoupled from hosted auth/billing/Supabase.
_AGENT_REACH_CLIENT = "sources/agent_reach_client.py"
_AGENT_REACH_KEY_READERS = {
    _AGENT_REACH_CLIENT,
    "config/settings.py",
    "api/dependencies.py",
}


def test_agent_reach_cloud_calls_go_through_one_client() -> None:
    offenders: list[str] = []
    for path in _modules():
        rel = _rel(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if rel not in {_AGENT_REACH_CLIENT, "config/settings.py"}:
            for lineno, value in _string_constants(tree):
                if (
                    "agent-reach.ai" in value
                    or "/v1/search" in value
                    or "/v1/tasks/" in value
                ):
                    offenders.append(f"{rel}:{lineno} ({value!r})")
        if rel not in _AGENT_REACH_KEY_READERS:
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Attribute)
                    and node.attr == "agent_reach_api_key"
                ):
                    offenders.append(f"{rel}:{node.lineno} reads agent_reach_api_key")
        if rel.startswith("sources/"):
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                    ("ideago.auth", "ideago.billing", "ideago.http.supabase")
                ):
                    offenders.append(
                        f"{rel}:{node.lineno} couples sources to {node.module}"
                    )
    assert not offenders, (
        "Route all Agent Reach Cloud HTTP calls through "
        f"ideago.sources.agent_reach_client without hosted coupling: {offenders}"
    )
