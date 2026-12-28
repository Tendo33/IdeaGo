# Governance by area

The twelve areas the governance goal names, each with its single owner, the
guard that keeps it that way, and what is still open. Paths are relative to
`src/ideago/` (backend) or `frontend/src/` (frontend). Open items point at
[task-pool.md](task-pool.md); "none" means no known duplicate or deviation.

## 1. UI components and design system

- **Owner:** `components/ui/` primitives (`Button` + `buttonVariants`,
  `Pager`, `Dialog`, `Badge`, `Alert`, `Skeleton`, `useMenu`); theme in
  `components/theme/`; shared shell & brand pieces (`PlatformBrand`,
  `ThemeModeMenu`, `LanguageToggle`, `RouteLoading`) in `components/`;
  localized platform display names in `lib/i18n/platforms.ts`.
- **Guards:** ESLint: no `<button className={buttonVariants(...)}>` outside
  `Button.tsx`; `lib/` cannot import `components/`; `components/` cannot
  import `features/` or `app/`; `translations.test.ts` rejects missing,
  mismatched or dead translation keys.
- **Open:** none (app and landing top-bar actions keep their intentional
  `.topbar-action` styling).

## 2. Business logic and domain models

- **Owner:** report and research models in `models/research.py`; pipeline
  stages in `pipeline/` (intent → query planning → sources → extraction →
  aggregation → assembly); the daily quota in the database
  (`get_plan_limit`, per-user `plan_limit_override`, quota RPCs) behind
  `auth/supabase_admin.py`, whose `DEFAULT_DAILY_LIMIT` mirror is pinned to the
  SQL by `tests/test_quota_default.py`.
- **Guards:** layer ranks (`test_packages_only_import_lower_layers`);
  contract tests on the report shape (`research.contract.test.ts`).
- **Open:** none (`QueryFamily` now unifies all 10 discovery families with
  backward-compatible planner aliases in `utils/text_utils.canonical_query_family`,
  and `slugify_term` lives in `utils/text_utils.py`).

## 3. API and data contracts

- **Owner:** routes in `api/routes/`; shared request/response models in
  `api/schemas.py`, route-local ones next to their route (config, auth,
  billing, admin); error codes and the one error envelope
  (`error_response`) in `api/errors.py`. Frontend: domain types in
  `lib/types/`, endpoint DTOs next to their client in `lib/api/*Client.ts`,
  requests through `lib/api/core.request`.
- **Guards:** `test_every_error_code_is_raised`; ESLint blocks raw `fetch`
  outside `lib/api/core`, except the SSE stream (`lib/api/useSSE.ts`) and
  the runtime-config bootstrap (`lib/config/runtime.ts`), which run before or
  beside the request helper; report field-order contract test.
- **Open:** D04 (auth profile failures map to 503, 400 or 403 depending on
  the route).

## 4. State management and data flow

- **Owner:** server state stays on the server (reports, status, quota);
  client state: session in `lib/auth` (`AuthProvider`, `token.ts` as the one
  access-token owner), theme in `ThemeProvider`, history pages in
  `features/history/historyCache`, run progress in `lib/api/useSSE` and
  `features/reports/hooks/*` (run-over check: `isSettledRuntimeStatus`);
  backend process state: run registries in `api/runtime_state.py` behind
  `api/dependencies.py`, plus three small module caches listed in the
  README state table.
- **Guards:** single-launcher ESLint rule (`startAnalysis` only via
  `useCreateAnalysis`); state ownership table in the README.
- **Open:** none.

## 5. Data access and caching

- **Owner:** reports through `cache/base.ReportRepository` (Supabase in
  hosted, `FileCache` in dev); every service-role Supabase call through
  `http/supabase.py`; user-facing Auth URLs (issuer, JWKS, `/auth/v1/user`)
  derive from the normalised `SUPABASE_URL` in `Settings`; caches: `auth/session_cache.py`, JWKS in
  `auth/dependencies.py`, `features/history/historyCache.ts`.
- **Guards:** `test_postgrest_urls_are_only_built_by_the_gateway` (also
  rejects `auth/v1` literals outside the gateway and settings),
  `test_service_role_key_is_only_read_by_the_gateway`,
  `test_async_clients_are_only_created_by_shared_pools_or_sources`.
- **Open:** none.

## 6. Configuration and environment variables

- **Owner:** backend `config/settings.py` (the only env reader); frontend
  `lib/config/runtime.ts` (the only `import.meta.env` reader) plus the
  public config served by `GET /api/v1/config`.
- **Guards:** `test_environment_is_only_read_by_settings` (attribute reads
  and `from os import environ/getenv`); ESLint `no-restricted-syntax` on
  `import.meta.env` outside `runtime.ts`.
- **Open:** D06 (container defaults). (`Settings` fields are now split across
  domain sections in `config/sections.py` + `config/orchestration.py` with
  single-pass typed `OrchestrationProfile` validation while preserving 100% flat
  env vars.)

## 7. Error handling and retries

- **Owner:** upstream outages are `http/errors.DependencyUnavailableError`,
  mapped once to 503 in `api/exception_handlers.py` (ADR-007); malformed
  JSON from search sources is `sources/errors.json_body` (Supabase responses
  are parsed directly; a bad body there surfaces as 500, and changing that to
  503 is a contract change); frontend errors are `lib/api/core.ApiError`.
- **Retries:** each is a different policy on purpose: LLM calls retry with
  jittered exponential backoff and endpoint failover (`llm/chat_model.py`);
  Product Hunt retries a rate limit once if it fits the budget; Reddit
  refreshes an expired token once; Stripe relies on webhook redelivery;
  status polling backs off (`api/routes/analyze.py`, frontend
  `useReportStatusResolution`); SSE reconnects through `useSSE`; a 401
  refreshes the session once and replays the request (`lib/api/core`,
  `useSSE`).
- **Guards:** `test_routes_do_not_remap_dependency_errors`.
- **Open:** none.

## 8. Logging and observability

- **Owner:** `observability/log_config.py` (`get_logger`,
  `emit_observability_event`), `error_catalog.py` (error event codes),
  `metrics.py`, `audit.py`, `retention.py`; Sentry initialised once per side
  (`api/app._init_sentry`, frontend `app/main.tsx`).
- **Guards:** `test_log_error_event_codes_match_the_catalog`;
  `tests/test_retention.py` (every cleanup function has a caller).
- **Open:** D06 (`LOG_FILE` default in containers).

## 9. Auth and permissions

- **Owner:** session tokens and OAuth `state` tokens in `auth/session.py`
  (the only `jwt.encode`); request identity in
  `auth/dependencies.py`; admin role only from `profiles.role`; report
  ownership in `api/report_access.py`; frontend session in `lib/auth`
  (`isUsableSession` decides whether a Supabase session can be used).
- **Guards:** `test_session_tokens_have_one_owner`; route tests for
  ownership.
- **Open:** D04; billing vs auth redirect check (with D01, billing routes
  disabled).

## 10. Naming, directories and module boundaries

- **Owner:** ADR-004 (frontend layers: `app` > `features` > `components` >
  `lib`), ADR-005 (backend package ranks); the public surface table in the
  README.
- **Guards:** layer test; ESLint layering, feature isolation for alias and
  relative imports (only `history/useReportsList` crosses features); private
  names never imported across modules.
- **Open:** none.

## 11. Utilities and shared infrastructure

- **Owner:** `utils/coerce.py` (all lenient converters, ADR-006),
  `utils/text_utils.py`, `pipeline/text.py` (pipeline string helpers),
  `http/clients.py` (HTTP pools); frontend `lib/utils/` (`text`,
  `dateLocale`, `safeUrl`, `useDocumentTitle`, `useSearchPaging`),
  `lib/i18n/language.ts`; reduced motion through framer-motion's
  `useReducedMotion` (the landing page reads the media query itself to keep
  framer-motion out of its chunk).
- **Guards:** `test_value_coercion_lives_in_utils_coerce`; i18n key test.
- **Open:** none.

## 12. Tests, build and toolchain

- **Owner:** `pyproject.toml` (one dev dependency group, ruff, mypy over
  `src` and `scripts`, pytest with an 80% coverage floor);
  `frontend/package.json` (`packageManager` pins pnpm, read by CI and the
  Dockerfile); `.github/workflows/` (CI, image, release); shared test
  helpers in `tests/conftest.py` and `tests/support.py`.
- **Guards:** CI runs ruff, format, mypy, pytest, frontend lint, typecheck,
  test and build; pre-commit runs ruff, ruff format and mypy through `uv run`,
  so hook versions come from `uv.lock` like CI's.
- **Image check:** no container runtime on the governance machine. Batch 41
  reproduced the Dockerfile stages by hand instead: corepack resolved
  pnpm 10.17.1 from `package.json`, `uv sync --no-dev --frozen` on Python
  3.13 installed no dev packages, and `python -m ideago` served
  `/api/v1/health`, `/` and `/api/v1/config` with 200 and shut down cleanly.
- **Open:** D06 (tag runs CI twice, migration
  snapshot mismatch, `HEALTHCHECK` reads `PORT` from the process env while the
  app also reads `.env`).
