# Governance progress

Branch `refactor/saas-architecture-governance`, cut from `saas` at `e53fab2`.

Baseline at the cut: backend 920 passed / 1 failed (`test_settings` asserted
the checkout directory is named `IdeaGo`); ruff, mypy, frontend lint,
249 frontend tests and the build all green.

## Batch 1 — Supabase gateway (ADR-001)

- Added `ideago.http.supabase`; migrated 12 modules (auth, billing, cache,
  dedup, rate limit, audit, retention, health, admin stats, account deletion).
- Deleted 5 private `httpx.AsyncClient`s, their close hooks, the probe pool,
  the `close_audit_client` no-op, cross-module reach-ins to
  `supabase_admin._*`, and the `globals().get("get_profile")` test seam.
- Upstream PostgREST bodies are no longer logged anywhere
  (`session_store`, `audit` used to log `resp.text`).
- Rate-limit cleanup moved into the retention sweep.
- Tests: one interception seam; added `test_supabase_gateway.py` and
  `test_architecture.py` (3 rules). Fixed the directory-name test.
- Result: backend 1019 passed, coverage 84.9%.

## Batch 2 — Delete the template scaffold (ADR-002)

- Removed `utils/{common,date,file,json,decorator}_utils.py`, `core/`,
  8 unused protocols, `models/examples.py`, `BaseModel.model_dump_json_safe`,
  template scripts `rename_package.py`/`setup_pre_commit.py`, and 11 test
  modules that only covered them. Package barrels reduced to docstrings.
- Dropped runtime deps `aiofiles`, `jinja2` (and transitive `markupsafe`).
- Added the entrypoint-reachability rule.
- Result: 84 source files (was 92), backend 747 passed, coverage 84.2%.
