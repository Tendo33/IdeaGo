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
