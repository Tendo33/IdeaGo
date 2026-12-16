"""The default daily quota has one authority: public.get_plan_limit()."""

from __future__ import annotations

import re
from pathlib import Path

from ideago.auth.supabase_admin import DEFAULT_DAILY_LIMIT

MIGRATIONS = Path(__file__).resolve().parents[1] / "supabase" / "migrations"


def _latest_get_plan_limit_body() -> str:
    definitions = [
        path
        for path in sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql"))
        if path.name != "000_all_migrations.sql"
        and "function public.get_plan_limit" in path.read_text(encoding="utf-8")
    ]
    assert definitions, "public.get_plan_limit() is not defined in any migration"
    sql = definitions[-1].read_text(encoding="utf-8")
    match = re.search(
        r"function public\.get_plan_limit.*?\$\$(?P<body>.*?)\$\$", sql, re.S
    )
    assert match, f"cannot read get_plan_limit body in {definitions[-1].name}"
    return match.group("body")


def test_backend_default_mirrors_the_database() -> None:
    body = _latest_get_plan_limit_body()
    assert re.fullmatch(r"\s*select\s+(\d+)\s*;\s*", body), (
        "get_plan_limit() is no longer a constant; read it through the RPC "
        "instead of DEFAULT_DAILY_LIMIT"
    )
    assert int(re.findall(r"\d+", body)[0]) == DEFAULT_DAILY_LIMIT
