"""The bootstrap snapshot must equal the numbered migrations concatenated."""

import runpy
from pathlib import Path

_SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts" / "build_migration_snapshot.py"
)


def test_snapshot_matches_numbered_migrations() -> None:
    module = runpy.run_path(str(_SCRIPT))
    current = module["SNAPSHOT"].read_text(encoding="utf-8")
    assert current == module["build"](), (
        "000_all_migrations.sql is stale; run "
        "`uv run python scripts/build_migration_snapshot.py`"
    )
