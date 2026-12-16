"""Regenerate supabase/migrations/000_all_migrations.sql from the numbered files.

The snapshot is the numbered migrations concatenated in order, so a new project
can bootstrap from one file. ``--check`` exits 1 when the snapshot is stale.
"""

from __future__ import annotations

import sys
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[1] / "supabase" / "migrations"
SNAPSHOT = MIGRATIONS / "000_all_migrations.sql"


def build() -> str:
    files = sorted(p for p in MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql") if p != SNAPSHOT)
    parts = [
        f"-- BOOTSTRAP SNAPSHOT: {files[0].name} through {files[-1].name}, in order.\n"
        "-- Run EITHER this file OR the numbered files on a new project, not both.\n"
        "-- Generated; do not edit. Regenerate after adding a migration:\n"
        "--   uv run python scripts/build_migration_snapshot.py\n"
    ]
    for path in files:
        rule = "-- " + "=" * 76
        body = path.read_text(encoding="utf-8").rstrip("\n")
        parts.append(f"\n{rule}\n-- {path.name}\n{rule}\n\n{body}\n")
    return "".join(parts)


if __name__ == "__main__":
    expected = build()
    if "--check" in sys.argv:
        sys.exit(0 if SNAPSHOT.read_text(encoding="utf-8") == expected else 1)
    SNAPSHOT.write_text(expected, encoding="utf-8")
