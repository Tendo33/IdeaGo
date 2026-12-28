# Governance progress

Branch `refactor/saas-architecture-governance`, cut from `saas` at `e53fab2`.

Baseline at the cut: backend 920 passed / 1 failed (`test_settings` asserted
the checkout directory is named `IdeaGo`); ruff, mypy, frontend lint,
249 frontend tests and the build all green.

## Status: converged (46 batches)

- One commit per batch on top of `e53fab2`.
- Every concern listed under "Canonical implementations" in the
  [README](README.md) has one owner and a guard (AST rules in
  `tests/test_architecture.py`, ESLint restrictions, the i18n key test,
  contract tests). The README also carries the actual backend package graph
  and frontend unit graph; both match the enforced layer rules.
- Two rounds of independent whole-codebase audits followed the first 16
  batches: three area audits (batches 17–28) and one full sweep (batches
  29–36). Every confirmed finding is either done or recorded in the task
  pool. Each range had an independent regression review (17–18, 19–24,
  25–28, 29–36, 37–40, 41–43); the 29–36 review found a test-isolation
  leak, fixed in batch 37. Batches 38–39 took the non-visual parts of
  T24/T13b. [areas.md](areas.md) maps all twelve governance areas to owner,
  guard and open items; an independent per-area verification drove batches
  41–43.
- Final check (batch 43): backend ruff/format/mypy clean, 787 passed,
  coverage 86.6%; frontend lint/typecheck green, 260 tests passed, build
  green; `pre-commit run --all-files` passes. The Docker image was not built
  (no container runtime here); its stages were reproduced by hand and the
  app served health, SPA and config (batch 41).
- All decisions are made (2026-12-16). D04–D09 are done (batches 44–47).
  T13b and T24 are done alongside the 9-source UI brand and report UX pass
  (batches 48–49). D02 and D03 are resolved alongside ADR-009 performance and
  resilience refactoring (batch 50: unified 10-family `QueryFamily` vocabulary +
  `slugify_term` in `utils/text_utils.py`, modular `config/sections.py` +
  single-pass typed `OrchestrationProfile`, lifecycle checkpointer, streaming
  source-to-extractor pipeline, single-roundtrip owned reads, and zero-dep SVG
  `LandscapeChart`). D01 waits for the billing launch.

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

## Batch 1 review fixes (independent review of `4110030`)

Reviewer found no correctness regressions in the 13 migrated modules; two
risks were fixed:
- Pool contention: fast-deadline calls now run on a separate Supabase
  control-plane pool (ADR-001 amended).
- Alert drift: retention RPC codes catalogued at WARNING; dead
  `RATE_LIMIT_PG_CLEANUP_*` entries removed; catalog guard added (ADR-003).
- Not changed: `rest(..., json=...)` with GET/DELETE would raise `TypeError`
  from httpx (no caller does this); `register_rate_limit_middleware` now reads
  Supabase configuration from the gateway rather than its `settings` argument
  (same object in production).
- Result: backend 749 passed, coverage 84.1%.

## Batch 3 — Apply logging configuration (T03)

- Bug: `setup_logging` only ran via convenience wrappers nobody called, so
  production logged at loguru's default DEBUG to stderr and `LOG_LEVEL` /
  `LOG_FILE` (documented in `.env.example`) had no effect.
- `ideago.__main__` now calls `setup_logging(settings)` once; it applies the
  level, the documented file sink (10 MB rotation, 1 week retention) and
  disables `diagnose`/`backtrace` in production.
- Deleted the wrappers, lazy-init global, JSON variant, second project-root
  computation and the forwarding `observability/__init__` barrel.
- Result: backend 747 passed, coverage 84.1%.

## Batch 4 — Frontend bootstrap, session expiry, layering (ADR-004)

- Bug fixed: Supabase client was built before runtime config loaded.
- Bug fixed: an SSE 401 logged the user out without trying the session
  renewal fetch requests use; now both share `refreshSessionOnce` +
  `expireSession`.
- `lib/` no longer imports `features/`; `import.meta.env` read in one module;
  `VITE_SENTRY_DSN` declared.
- Guards: two ESLint architecture rules; 5 new regression tests.
- Result: frontend lint/typecheck/build green, 254 tests passed.

## Batch 5 — Remove compatibility shims (T07)

- Deleted aliases kept only for tests: `api/app.py` (`time`,
  `RequestValidationError`, `ErrorCode`, `_rate_limit_store`),
  `api/dependencies.py` registry dict aliases, `rate_limit.get_rate_limit_store`.
- Pipeline: deleted `aggregate_node`, `Aggregator.aggregate`,
  `_build_aggregator_analyze_kwargs` signature probing, `extract_typed_output`,
  `Extractor.extract`, `_safe_pop_task_llm_metrics` duck typing and the
  `llm/invoke_helpers.py` pass-through; every LLM caller now uses
  `ChatModelClient.invoke_json_with_meta` (`invoke_json`, `_invoke_with_retry`
  deleted).
- Frontend: deleted the `useReportViewLifecycle` re-export alias.
- Kept: `query_builder.build_queries` — a pure function (`build_query_families`
  + capped flatten) that characterises per-platform query output in tests.
- Tests now patch the injected LLM instance instead of module attributes.
- Result: backend 746 passed, coverage 84.3%; frontend typecheck/lint green.

## Batch 6 — Fixes from the batch 3–4 review

- Bug: `useSSE` reset the one-shot renewal flag only after a confirmed
  connection, so after a failed renewal a manual `retry()` or a new report id
  expired the session without trying renewal. Both paths now share
  `startFresh`, which resets every per-connection ref (regression test added,
  verified failing on the old code).
- `setup_logging`: an unwritable log directory now warns and keeps stderr
  instead of crashing startup (read-only rootfs, arbitrary `runAsUser`).
- ESLint layering rule uses a regex for `@/` and any relative depth, so
  external packages such as `firebase/app/compat` no longer match.
- `main.tsx` comment corrected; SSE auth tests unstub `fetch`.
- Result: backend 747 passed, coverage 84.3%; frontend lint/typecheck/build
  green, 255 tests passed.

## Batch 7 — One owner for the access token (T04b)

- `AuthSession.access_token` was written but never read and went stale after
  every refresh; `lib/auth/token.ts` is the only owner now and the field is
  gone from the type (the compiler is the guard).
- `AuthCallback` reuses `sessionBootstrap.recoverCookieSession` instead of a
  hand-built copy; `recoverCookieSession` no longer claims to return `null`.
- Result: frontend lint/typecheck green, 255 tests passed.

## Batch 8 — Package layering (T08, ADR-005)

- Moved `DependencyUnavailableError` to `ideago.http.errors`, removing the
  `auth -> api` and `cache -> api` cycles.
- Guard: ranked package layering test; verified it fails on a reintroduced
  `cache -> api` import. Known debts `sources/contracts -> pipeline` are
  listed for T05. (The error-code catalog half of T08 shipped as ADR-003.)
- Result: backend 749 passed, coverage 84.3%.

## Review of batches 5–6

- Independent review: no regressions; the removed pipeline paths were pure
  pass-through or dead fallbacks; `useSSE` reconnect frequency unchanged.
- Fixed: `Extractor` kept every `ExtractionOutput` in a per-task dict that
  nothing popped (unbounded growth in long-running workers) plus a "latest"
  snapshot; both deleted — `extract_structured` already returns the output.
- Fixed: the log-file fallback notice is printed to stderr so `LOG_LEVEL=ERROR`
  cannot hide degraded logging.

## Batch 9 — One source base, honest protocol (T05)

- `sources/base.py`: `DataSource` now states everything the pipeline calls
  (`max_concurrent_queries`, runtime concurrency, diagnostics, `close`), and
  `QuerySource` owns the shared state and the concurrent fan-out with
  isolation, de-duplication (`_dedup_key` hook) and partial-failure
  diagnostics. GitHub/App Store/HN/Tavily shrink to `platform` +
  `_search_single_query`; Reddit and Product Hunt keep their own `search` but
  reuse the base. Six copies of query resolution and diagnostics code deleted
  (about 650 lines).
- `sources/query.py` owns `ResolvedQuery`, `resolve_query` and
  `infer_query_family` (moved down from `pipeline/query_builder.py`), so
  `sources -> pipeline` is gone. `contracts/` deleted: `ProgressCallback` lives
  with `PipelineEvent`.
- Pipeline drops its `getattr` probes (`safe_*_source_*`) and the app lifespan
  its `hasattr(source, "close")`.
- Behaviour note: a query counts as timed out when the error or its cause is
  an httpx or asyncio timeout for every source (previously HTTP sources only
  checked the cause and Tavily only the error itself).
- Guard: the layering test now has no known upward imports.
- Result: backend 749 passed, coverage 84.8%.

## Batch 10 — Pipeline helper duplicates (T06)

- `pipeline/text.py` owns `localized_text` (was 5 copies) and `clean_keywords`
  (2 copies); `nodes_confidence.dedupe_evidence_items` is the one evidence
  de-duplicator; `pipeline/llm_metrics.TaskLLMMetrics` replaces four copies of
  per-task LLM metrics bookkeeping in IntentParser, QueryPlanner, Extractor
  and Aggregator.
- Kept apart on purpose: the two `_slugify` functions (GitHub topic slugs vs.
  planner family slugs behave differently) and the two one-line evidence
  category counters.
- Result: backend 751 passed, coverage 84.9%.

## Review of batch 9 (T05)

- No regressions above low severity. Fixed: `asyncio.TimeoutError` added to
  the timeout check (not a `TimeoutError` subclass on Python 3.10, which
  `requires-python` still allows); ADR-005 text updated.
- Accepted: App Store de-duplication keys on `trackId` when present, else URL;
  the old code also skipped a later id-less result whose URL matched an
  earlier tracked one. iTunes always returns `trackId`, so this is not
  observable in practice.
- Pre-existing, unchanged: diagnostics live on the shared source instance, so
  two concurrent runs can read each other's partial-failure diagnostics.
  Recorded as T14 in the task pool.

## Batch 11 — Frontend dead code and i18n integrity (T10)

- Bug: 16 keys used by the admin page, password recovery, profile deletion
  errors and admin pagination existed in neither locale, so Chinese users saw
  the English fallback strings. Added to both locales.
- Deleted test-only `HeroPanel`, `ConfidenceCard`, the unused
  `InsightsSection`, and 83 unused translation keys per locale (591 + 16 - 83 = 524).
- Kept: keys built at runtime (`home.prompt*`, `report.sort.*`,
  `report.stepper.steps.*`) and the subscription strings waiting on D01.
- Guard: `lib/i18n/__tests__/translations.test.ts` checks locale parity, that
  every statically used key exists, and that no key is unused. It caught one
  over-deletion during this batch.
- Pre-commit ruff hook pinned to the locked 0.15.8.
- Result: frontend lint/typecheck/build green, 254 tests passed.

## Batch 12 — One frontend request helper (T09)

- `lib/api/core.request` / `requestJson` / `apiUrl` replace 18 hand-written
  `fetchWithTimeout` + error blocks and two copies of query-string building.
- Bug: 16 endpoints threw a plain `Error`, dropping the backend error `code`
  and status (`isApiError` was false). All now throw `ApiError`; messages are
  unchanged. `buildErrorMessage` deleted; the `client.ts` barrel forwards only
  what callers use.
- Guard: ESLint `no-restricted-globals` on `fetch` outside `core.ts`,
  `useSSE.ts`, `config/runtime.ts`; regression test for the error code.
- Not done: a shared `Paginated<T>` type (two list shapes, low value).
- Result: frontend lint/typecheck/build green, 255 tests passed.

## Batch 13 — One analysis launcher, report feature layout (T11)

- Bug: the "try a broader search" button (`BlueOceanState`) created its own
  `useCreateAnalysis` instance, so on `QUOTA_EXCEEDED` the quota panel never
  appeared. It now uses the page's launcher; `useReportLifecycle` requires the
  launcher instead of silently falling back to raw `startAnalysis`.
- Guard: ESLint forbids importing `startAnalysis` in features/app outside
  `useCreateAnalysis`.
- Layout: report hooks moved to `features/reports/hooks/`, pure modules
  (`progressModel`, `query`, `competitor`) to `features/reports/model/`.
- Result: frontend lint/typecheck green, 255 tests passed.

## Batch 14 — Canonical value coercion (T12, ADR-006)

- Characterization table first (`tests/test_coerce.py`, 31 cases), then
  replaced 15 private converters in pre_filter, nodes_confidence,
  nodes_extraction and five sources with `ideago.utils.coerce`.
- Semantics now uniform: `True` is not `1`; `"12.7"` -> 12 everywhere; `inf`
  no longer raises. Upstream count fields are plain integers, so no observable
  output changes.
- Guard: architecture rule against private converters outside `utils/coerce`.
- Result: backend 770 passed, coverage 85.9%.

## Review of batches 11–13 (T09–T11)

- No behaviour regressions: every endpoint keeps its method, headers, query,
  timeout and message text; quota info now renders for the broaden action.
- Fixed: lint gaps — `window.fetch`/`globalThis.fetch`, importing
  `startAnalysis` from `reportsClient` or by relative path, and the
  `lib/`/`components/` scope are now covered (probed); README states the
  dynamic-`import()` limit.
- Fixed: new Chinese strings use the file's 您/账户/支持人员 wording.

## Batch 15 — Shared shell pieces, features below app (T13 part)

- `features/landing` imported `ThemeModeMenu` from `app/`; it moved to
  `components/`, and ESLint now forbids features -> app imports.
- One `LanguageToggle` (was copied in the app and landing top bars, with two
  copies of the display-name helper) and one `RouteLoading` (was copied in
  `App.tsx` and `ProtectedRoute.tsx`). Markup is unchanged.
- Remaining design-system work needs visual review: T13b.
- Result: frontend lint/typecheck/build green, 255 tests passed.

## Batch 16 — Per-run source state (T14)

- Sources are shared across concurrent analyses, but the pipeline set the
  query concurrency with a setter and read partial-failure diagnostics back
  with `consume_last_search_diagnostics()`, so two runs could swap each
  other's concurrency and diagnostics.
- `search(queries, limit, *, max_concurrency=None, diagnostics=None)` now
  takes both per call; the fetch node passes a fresh dict per source. The
  setter, the consume method and the two instance fields are deleted.
- Guard: a test runs two searches on one source concurrently and checks each
  run keeps its own peak concurrency (1 vs 4), failures and source-specific
  diagnostic fields; the engine test checks the fetch node passes the
  adaptive concurrency through to `search()`.
- Review: no regressions. The first version of the test only failed on the
  old code because of the signature; it now asserts the race itself.
- Result: ruff/mypy clean, backend 772 passed.

## Convergence audit

Three independent read-only audits covered what the batches had not gone deep
on: API contracts, error handling and auth (backend); state, data flow and
components (frontend); config, caching, observability and toolchain. Their
verified findings are in [task-pool.md](task-pool.md); the safe ones are done
in the batches below.

## Batch 17 — One mapping for upstream outages (ADR-007)

- Added the `DependencyUnavailableError` handler; deleted 7 route-level
  re-mappings in `reports.py`/`admin.py`. Paths that used to leak a 500
  (`get_report` last status read, owner lookup for stream/cancel) now get 503.
- Deleted `DedupReservationUnavailableError`; dedup raises the shared error
  tagged `supabase_processing_dedup`.
- Quota RPCs share one fail-closed helper that raises instead of returning
  `allowed=False`/`{"error": ...}`; `start_analysis` releases its reservation
  first. Deleted `check_quota_available` (no production caller) and the dead
  tuple-or-list branch in the admin user list.
- Guards: AST rule against pure re-mapping in routes; handler test; release
  test.
- Result: ruff/mypy clean, backend 774 passed, coverage 86.1%.

## Batch 18 — Auth duplicates (T15, T16, T17)

- Report ownership ("report owner, else status owner, else 404") had three
  copies in `reports.py`/`analyze.py`; now `api/report_access.py`. The status
  endpoint keeps answering `not_found` instead of 404.
- Session tokens: issue, decode, audience and bearer/cookie extraction moved
  to `auth/session.py`; the routes, the auth dependency and the CSRF
  middleware call it. The "AUTH_SESSION_SECRET is not configured" 503 went from
  five copies to one `_session_secret()`.
- Admin comes only from `profiles.role`; the JWT `role` claim (the Postgres
  role for Supabase tokens, absent from backend tokens) is no longer read, and
  the dead `try/except` around `get_profile` is gone.
- Guard: AST rule that the audience literal and the session cookie name appear
  only in `auth/session.py`.
- Result: ruff/mypy clean, backend 776 passed.

## Batch 19 — Frontend state duplicates (T18)

- The report-list snapshot cache had one slot shared by Home (limit 5) and
  History (limit 20), and each discarded the other's snapshot, so "show cached,
  then refresh" rarely hit. The cache now keeps one first page per page size
  for the current user.
- Deleted `seededCache` state in `useReportsList` (set in four places, read
  nowhere; the ref holds the same data).
- `ProfilePage` refetched profile and quota and reset the form on every
  `patchUser`, because the effect depended on the `user` object; it now keys
  on `user.id`.
- Page tests seed the cache through `writeHistoryCache`, not the storage
  format. Result: frontend lint/typecheck green, 256 tests passed.

## Batch 20 — Frontend copy-paste (T19)

- One `toPercent` (`features/reports/model/format.ts`) replaces five copies
  that disagreed on null/NaN/Infinity; one `PlatformBadge` replaces two
  identical JSX blocks.
- Pipeline event types: the `EventType` union, the parser's list and the SSE
  hook's set are now one `PIPELINE_EVENT_TYPES` array the type is derived
  from. The searched-platform list (progress model, competitor filter) is one
  `SEARCH_PLATFORMS`. `ViewMode` and `SectionNavItem` are defined once.
- Terms and Privacy share `features/legal/LegalDocument.tsx`; each page keeps
  only its copy (229 → 116 lines each).
- `useDocumentTitle` moved to `lib/utils` (the stray `src/hooks/` is gone) and
  owns the " — IdeaGo" suffix. Fixed: Home and Landing set the tab title to
  "Idea — Go" (the two halves of the logo); they now show "IdeaGo". Legal pages
  use the same separator as every other page.
- Profile and the OAuth callback use `RouteLoading` (with an optional label)
  instead of two more hand-written loaders.
- Result: frontend lint/typecheck/build green, 256 tests passed.

## Batch 21 — Review leftovers and toolchain drift (T20)

- Review of 17–18 found no regressions. Follow-ups: the initial-status persist
  failure now compensates and re-raises to the shared handler instead of
  building its own 503 with the exception text in the body; the
  `reservation_unavailable` metric wraps only the reservation call, so a status
  store outage during the stale-reservation check is no longer mislabelled.
- One dev toolchain: `[dependency-groups] dev` (pytest, pytest-asyncio,
  pytest-cov, ruff, mypy, pre-commit, vulture). The `dev`/`test` extras are
  gone, so the documented `uv sync` now installs what `uv run pytest` and
  `ruff` need; CI uses `uv sync --frozen`. Removed unused `langchain` (and
  transitive `markupsafe`), `pytest-mock`, and the direct `anyio` pin.
- Deleted `docker-entrypoint.sh` (`exec "$@"`) and its Dockerfile lines; the
  image runs `CMD` directly as before. Removed the inert
  `env_nested_delimiter="_"` (no nested settings exist; it would split every
  underscored env name once D03 adds some).
- Docs: the browser Sentry DSN is `FRONTEND_SENTRY_DSN` (README, README_CN,
  DEPLOYMENT listed `VITE_SENTRY_DSN` under the backend `.env`);
  `frontend/README.md` and `.env.example` now say `VITE_*` is a local-dev
  fallback behind runtime config. AGENTS.md lists the same checks CI runs.
- Not run here: a Docker image build (the change removes a no-op wrapper).
- Result: ruff/format/mypy clean, backend 776 passed, coverage 86.1%.

## Batch 22 — Settings-owned defaults and observability leftovers (T21, T22)

- `ChatModelClient.from_settings` is the one way to build the production LLM
  client; the API wiring and `scripts/eval_retrieval.py` use it, so retrieval
  evals now get the same retries and fallback endpoints as production.
- `LangGraphEngine` no longer carries its own timeouts/result caps (30/60/60
  against settings' 60/240/180); they are required keyword arguments fed from
  settings. Kept: `max_concurrent_llm` (no setting exists) and cache
  constructor defaults (every caller passes them).
- mypy covers `scripts/` (one real error fixed); the scope lives only in
  `[tool.mypy] files`, which pre-commit, CI and AGENTS.md all use.
- `emit_observability_event` lost its unused level dispatch (all callers log
  at info). Sentry capture uses `is_initialized()`/`new_scope()` instead of the
  deprecated `Hub.current`/`push_scope`, with a test.
- Result: ruff/format/mypy clean, backend 777 passed, coverage 86.2%.

## Batch 23 — One theme owner (T24 part)

- Theme mode lived in `App`'s `useThemeMode` and was passed through
  `AppShell` → `NavBar`/`HomeOrLanding` → `LandingPage` → `ThemeModeMenu`,
  while `LoginPage` re-derived it by watching `<html class>` with a
  `MutationObserver`. Now `components/theme/ThemeProvider` owns it and
  `useTheme()` reads it; the props and the observer are gone.
- No visible change: storage key, `system` following the OS, and the `<html>`
  class/color-scheme are as before.
- Result: frontend lint/typecheck/build green, 256 tests passed.

## Batch 24 — One menu-button implementation (T23)

- Baseline first: added tests for opening on the last item with ArrowUp,
  closing on an outside click, and the theme menu opening on the selected
  option; they passed on the old code.
- `components/ui/useMenu` (from the report actions `Dropdown`, the most
  robust copy) replaces three ~80-line hand-rolled implementations in
  `ThemeModeMenu`, `UserMenu` and `ReportHeaderActionsMenu`. Items are found by
  role in the DOM, so `UserMenu`'s hand-counted `menuItemCount` and per-item
  refs are gone. Escape now returns focus to the trigger in every menu.
- Callers destructure the hook result (the React Compiler lint treats
  property reads on an object holding refs as render-time ref access).
- Result: frontend lint/typecheck/build green, 258 tests passed.

## Batch 25 — One rule for malformed upstream JSON

- GitHub, Hacker News and App Store let `resp.json()`'s `ValueError` escape, so
  a malformed body was logged as an unexpected bug with a traceback; Reddit
  and Product Hunt wrapped `ValueError` around their whole parse, which also
  hid real parsing bugs as quiet source failures. `sources.errors.json_body`
  guards only the decode and raises `SourceSearchError`; five sources use it
  and the two broad `except ValueError` blocks are gone.
- Result: backend 778 passed.

## Batch 26 — Frontend dead code

- `REPORT_DETAIL_V2_FIELD_ORDER` was production code read only by one test
  that compared it with the same literal; it now lives in that contract test.
- Deleted `clearErrors` from the report status hook (returned, never called).
- Result: frontend lint/typecheck green, 258 tests passed.

## Review of batches 19–24

- No regressions (frontend 258, backend 777 at review time; `uv lock --check`
  clean). Confirmed: `useMenu` Escape is handled once and now always returns
  focus; the theme provider fixes the Turnstile first-frame theme; old-format
  history snapshots are ignored and rewritten; `toPercent` changes only
  non-finite inputs (undefined used to render `NaN%`).
- Fixed: ArrowDown with focus on the report menu container skipped the first
  item (also true of the old `Dropdown`).
- Accepted: the initial-status persist failure logs both its route event and
  the handler's `DEPENDENCY_UNAVAILABLE`; the first-paint theme flash predates
  this work (needs an inline script in `index.html`).

## Batch 27 — Small frontend duplicates

- `lib/i18n/language.ts` (`toUiLanguage`, `useUiLanguage`) replaces six
  hand-written `startsWith('zh')` checks (login, legal pages, language toggle,
  report header, date locale).
- `truncateMiddle` moved from `lib/auth/AuthContext` to `lib/utils/text`.
- `useSSE` kept two reconnect counters that always held the same value; one
  remains, and `reconnectAttempts`/`lastFailureReason` are no longer optional,
  so the lifecycle hook drops its defaults.
- Result: frontend lint/typecheck/build green, 258 tests passed.

## Batch 28 — Toolchain versions

- CI ran Node 20 while the image builds on Node 22; CI now uses 22.
- The pnpm version was written in three places. CI (`pnpm/action-setup`) and
  the Dockerfile (`corepack enable`) now read `packageManager` from
  `frontend/package.json`.
- Removed the `slow`/`integration`/`unit` pytest markers; no test used them.
- Result: backend 778 passed; full checks on both stacks green (see Status).

## Review of batches 25–28

An independent reviewer found no regressions. Visible differences that are
intended: App Store, GitHub and Hacker News now raise `SourceSearchError`
for bad JSON (handled the same as before by `QuerySource`); the Product Hunt
message is the shared "Invalid JSON response"; ArrowDown from the menu
container now lands on the first item.

## Batch 29 — Deferred internal duplicates

- `useReportStatusResolution` loaded the report in two copies (first load
  in an effect, manual refresh in a callback) that differed only in the
  reveal animation, abort signal and processing callback; both now call one
  `loadReport`. The result type no longer redeclares `retryQuery`.
- `auth/supabase_admin.py` and `auth/session_cache.py` read
  `daily_analysis_limit` and `auth_session_cache_ttl_seconds` through
  `getattr` with a second default; the defaults live only in `Settings`.
- Result: backend 778 passed, mypy clean; frontend lint/typecheck green,
  258 tests passed.

## Batch 30 — Real dependency map, `lib` below `components`

- Generated the actual backend package graph and frontend unit graph into
  [README](README.md). The backend graph matches the ADR-005 ranks.
- The frontend graph showed a cycle: `lib/auth/ProtectedRoute.tsx` imported
  `components/` while `components/` imports `lib/`. The route guards are used
  only by `app/App.tsx`, so they moved to `app/ProtectedRoute.tsx` (with
  their test). A new ESLint pattern (`LIB_BELOW_COMPONENTS`) rejects any
  `lib/` import of `components/`; checked by adding such an import and
  seeing lint fail.
- `features/home -> features/history` is the one cross-feature edge (home
  shows the recent-reports list); it is documented, not removed.
- Result: frontend lint/typecheck green, 258 tests passed.

## Batch 31 — Backend dead code (sweep finding 1)

A second whole-codebase audit after batch 28 listed ten findings; this and
the following batches work through them.

- Deleted, each with zero `src`/`scripts` callers: `Aggregator.build_failure_result`
  (the node calls the module function), `graph_state.merge_graph_state`,
  `session_cache.size`, `ReportRepository.update_report_user_id` and both
  implementations, `dependencies.set_pipeline_task` and
  `get_processing_reports` (tests now use the registries directly, as other
  tests already did), `notifications.notify_welcome`, and Tavily's write-only
  `_base_url`.
- The notification sender docstring no longer points at a
  `NOTIFICATION_PROVIDER` variable that does not exist.
- Result: backend 778 passed, coverage 86.3%, mypy clean.

## Batch 32 — Pipeline string helpers (sweep finding 3)

- Three line-for-line copies of "trim, drop empties, de-duplicate
  case-insensitively, keep first spelling" (`intent_parser._dedupe_terms`,
  `query_planning._dedupe_preserve_order`, `merger._unique_strs`) are now
  `pipeline/text.dedupe_terms`.
- Two copies of "trimmed non-empty strings from an untrusted list"
  (`aggregator._parse_string_list`, `extractor._normalize_string_list`) are
  now `pipeline/text.string_items`.
- Not merged: the evidence category count in `aggregator` and
  `nodes_report_assembly` is a one-line `Counter`, and a shared helper would
  add an import between two stages for no gain.
- Result: backend 778 passed, mypy clean.

## Batch 33 — Test scaffolding (sweep finding 4)

- `tests/conftest.py` carried seven template fixtures (`temp_dir`,
  `sample_dict`, ...) that no test used; deleted.
- Seven test modules built `Settings(_env_file=None, ...)`, set
  `_settings_override`, cleared the cache and restored it by hand (four of
  them with a copied `_install` + `_restore_settings` pair). They now call
  `tests/support.install_settings(monkeypatch, **overrides)`, and one
  autouse fixture in `conftest.py` clears the settings cache after every
  test (it tears down after `monkeypatch`, so the override is already gone).
- Result: backend 778 passed.

## Batch 34 — Error-code contract, module privacy, vulture (sweep findings 5–7)

- `ErrorCode.AUTH_NOT_CONFIGURED` and `AUTH_FAILED` were never raised and
  no client reads them; deleted. The README claimed a "frontend contract
  test" guarded the codes; none existed. The guard is now
  `test_every_error_code_is_raised`.
- `src` imported two private names across modules:
  `pre_filter._quality_score` (now public `quality_score`, imported at module
  top) and `dependencies._orchestrator` (the lifespan now calls
  `dependencies.close_sources()`). `test_modules_do_not_import_private_names_from_other_modules`
  keeps it at zero.
- `scripts/run_vulture.py` was template scaffolding nobody ran (no CI or doc
  reference, and at useful confidence it reports mostly FastAPI handler
  false positives); deleted with the `vulture` dev dependency.
- Result: backend 780 passed, mypy clean.

## Batch 35 — Bounded converters, coercion guard gaps (sweep finding 2)

- The ADR-006 guard only matched names like `_safe_int` at module top level,
  so six qualified copies survived: `settings._coerce_positive_int` /
  `_coerce_non_negative_float` (static methods), `chat_model._safe_non_negative_int`,
  `nodes_orchestration._safe_positive_int` / `_safe_non_negative_float`, and
  `admin._coerce_nullable_int`. Two of them counted `True` as 1, against
  ADR-006.
- `utils/coerce.py` gained `positive_int`, `non_negative_int` and
  `non_negative_float`; all six copies are gone. Edge semantics now follow
  ADR-006 everywhere: booleans are not numbers, `"12.7"` truncates, `inf` is
  missing. Only malformed config/metadata values are affected.
- `utils` moved below `config` in the ADR-005 ranks so settings can import
  it (`utils` imports nothing).
- The guard now matches qualified names (`_safe_<qualifier>_int`) and walks
  class bodies.
- Settings and the orchestration node still validate the same profiles
  twice; recorded under D03 because the fix is a typed profile model.
- Result: backend 787 passed, mypy clean.

## Batch 36 — Toolchain notes, frontend leftovers (sweep findings 8–10)

- `langsmith`, `cryptography` and `pygments` are declared but never
  imported; they are security floors for transitive packages. Each now says
  so in `pyproject.toml` instead of looking like a stray dependency.
- `actions/checkout` was `@v4` in CI and release and `@v7` in the image
  workflow; all use `@v7`.
- Frontend: `getPlatformShortLabel` and `getPlatformLabel` read the same
  i18n key with different fallbacks; one remains (the keys exist for every
  platform, so the fallback never shows). Four functions exported but used
  only in their own file are now module-private.
- New ESLint rule: a feature may not import another feature (patterns are
  generated per `src/features/*` directory); the one allowed edge is
  `history/useReportsList`, which home uses for recent reports. Checked by
  adding an admin → reports import and seeing lint fail.
- Recorded, not done: the phantom `Platform.GOOGLE_TRENDS` enum value (D08,
  changes the report contract) and the billing/auth redirect check
  divergence (with D01, billing routes are disabled).
- Result: frontend lint/typecheck/build green, 258 tests passed; `uv lock
  --check` clean.

## Review of batches 29–36, batch 37

An independent reviewer found no production regressions; the coercion edge
changes are the intended ADR-006 tightening (bool ignored, `"12.7"`
truncates, `inf`/`NaN` fall back; an `Infinity` int cap in env JSON used to
crash Settings construction). Admin stats only differ for non-integer
payloads, which Supabase counts never are.

One test-only leak: `test_settings` calls `reload_settings(env_file=...)`,
which sets `_settings_override` to production settings directly. The old
per-file restore fixtures happened to clear it; the batch 33 conftest
fixture did not. Batch 37: the conftest autouse fixture now resets the
override as well as the cache, checked by a probe test run after
`test_settings`.

## Batch 38 — One search-paging hook (T24, non-visual part)

- Admin and History each had the same three pieces: search input state, a
  300 ms debounce to a trimmed query, and a reset to the first page when the
  query changes. They now share `lib/utils/useSearchPaging`.
- The page reset now happens during render (React's "adjust state when a
  prop changes"), not in an effect, so a new query no longer fetches the old
  page once before fetching page one.
- The two pagers render differently on purpose (counter vs. badge, different
  copy), so merging them stays in T24/T13b as a visual decision.
- Result: frontend lint/typecheck green, 260 tests passed (two new hook
  tests: settle + reset, unchanged query keeps the page).

## Batch 39 — `<Button>` for every variant-styled button (T13b, non-visual part)

- Eight raw `<button className={buttonVariants(...)}>` (compare bar, report
  header menu trigger, content pane retry, two status states, landscape chart
  chips) reimplemented `<Button>` by hand. They now use `<Button variant size
  className>`, which calls the same `buttonVariants` with the same arguments,
  so the rendered class strings and elements are identical; no browser pass
  was needed for this part.
- ESLint `no-restricted-syntax` rejects `buttonVariants(...)` inside a
  `<button>` outside `components/ui/Button.tsx` (links may still use it). The
  rule found the eighth instance the first sweep missed.
- The remaining raw buttons have their own looks; they stay in T13b.
- Result: frontend lint/typecheck/build green, 260 tests passed.

## Batch 40 — Public surface map

Generated what each backend package exposes to the others and recorded it
in the README. Every package's cross-package surface is a short list of
capabilities (`api` exposes only `create_app`, `config` only
`Settings`/`get_settings`, `pipeline` only the engine, stage classes and event
types). No change to code was needed; the private-name rule from batch 34
keeps the rest internal.

## Review of batches 37–40

No regressions. Settings isolation, the render-time page reset (History no
longer fires one aborted fetch for the old page), the eight `<Button>`
migrations (identical class strings, `type`, `ref` and ARIA) and the ESLint
block layout were each checked. Known and accepted: the report header menu
item builds `buttonVariants` into a variable shared by its `<a>` and
`<button>` forms, which the syntax rule cannot see; that sharing is the
point, so it stays.

## Batch 41 — Backend findings from the per-area check

`docs/architecture/areas.md` now lists the twelve governance areas with
owner, guard and open items. An independent verifier checked each line
against the code; this batch and the next fix what it found.

- One error envelope: `api/errors.error_response(status, code, message)`
  replaces seven hand-built `{"error": {"code", "message"}}` responses in the
  exception handlers, the CSRF/origin middleware and the rate limiter.
  Payloads are unchanged.
- OAuth `state` tokens were signed and verified in `api/routes/auth.py` with
  their own `"HS256"` literal; `auth/session.py` now owns them
  (`issue_oauth_state`, `decode_oauth_state`) next to session tokens.
  `test_session_tokens_have_one_owner` also rejects `jwt.encode` anywhere else.
- `SUPABASE_URL` is normalised once in `Settings` (trimmed, no trailing
  slash). The gateway used it raw, so a trailing slash produced `//rest/v1`.
  User-facing Auth URLs (issuer, JWKS, `/auth/v1/user`) derive in `Settings`;
  `auth/dependencies.py` no longer builds `/auth/v1/user` itself. The URL
  guard now rejects any `auth/v1` literal outside the gateway and settings.
- Image check: no container runtime on this machine, so the Dockerfile stages
  were reproduced by hand (see `areas.md`, area 12); the app served health,
  SPA and config with 200 and shut down cleanly.
- Result: backend 787 passed, mypy clean.

## Batch 42 — Frontend findings from the per-area check

- "The run is over" was spelled as the same four-status check three times
  (`ReportPage` twice, `useReportLifecycle`); it is now
  `isSettledRuntimeStatus` next to the `RuntimeStatus` type.
- "A Supabase session we can act on" (`access_token && user.id`) was
  checked by hand in five places across `lib/auth` and `features/auth`; it is
  now `isUsableSession` in `lib/auth/sessionBootstrap`.
- `SectionNav` and `LandscapeChart` read `prefers-reduced-motion` through
  `matchMedia` while the rest of the report feature uses framer-motion's
  `useReducedMotion`; they now use the hook too. The landing page keeps its
  own reader on purpose (it keeps framer-motion out of the landing chunk),
  now with a comment saying so.
- The report header menu's button item is a `<Button>`; only its download
  link keeps `buttonVariants`. The chart placeholder is written once.
- Result: frontend lint/typecheck/build green, 260 tests passed.

## Batch 43 — Guard gaps and doc corrections from the per-area check

- Guards: the env rule also rejects `from os import environ/getenv`; the
  feature-isolation lint rule also catches relative imports that climb into a
  sibling feature (checked with an `admin → ../reports` import).
- pre-commit ran ruff from a pinned hook repo (`v0.15.8`) next to the
  `uv.lock` pin; ruff and ruff format now run through `uv run` like mypy, so
  one lock decides the version. `pre-commit run --all-files` passes.
- `supabase_admin._coerce_plan_limit` (a converter the name rule missed)
  accepted `True` as a limit of 1; it is now `_effective_plan_limit` on top
  of `non_negative_int`.
- README state table lists the three small module-level caches it was
  missing (dev auth sessions, readiness probe, quota-warning de-dup).
- `areas.md` corrected where the verifier showed it was wrong: two
  documented `fetch` exceptions, route-local schemas and client-local DTOs,
  `json_body` scope, the 401 refresh-and-replay retry, and area 2/4/11 open
  items. New decision D09: the default daily quota has two sources (SQL
  `get_plan_limit` returns 5; display uses `DAILY_ANALYSIS_LIMIT`).
- Result: backend 787 passed, mypy clean; frontend lint green.

## Review of batches 41–43

No regressions: the seven error responses keep their status codes and
bodies (none carried headers before), OAuth state claims/TTL/audience and
the 400/503 paths are unchanged, the normalised `SUPABASE_URL` keeps the
issuer `<url>/auth/v1`, plan-limit overrides are `int >= 0` in the schema so
real data is unaffected, and the frontend helpers are equivalent for every
status value. Accepted difference: framer-motion's `useReducedMotion` is read
at mount, so toggling the OS setting applies after the component remounts
(it used to be read at click time).

## Batch 44 — One source for the default daily quota (D09, decided)

Decision (user): the database is the authority.

- `public.get_plan_limit()` enforces the default; `DAILY_ANALYSIS_LIMIT` only
  changed what displays and dev mode showed, so changing it made the UI
  disagree with enforcement. The setting is gone (Settings ignores unknown
  env vars, so deployments that still set it keep starting).
- `auth/supabase_admin.DEFAULT_DAILY_LIMIT` mirrors the SQL for displays and
  Supabase-less dev; `tests/test_quota_default.py` parses the newest
  `get_plan_limit` migration and fails if the two differ (checked by changing
  the constant).
- `.env.example` explains where the limit lives instead of offering a knob.
- Result: backend 787 passed, mypy clean.

## Batch 45 — Remove the phantom platform (D08, decided)

Decision (user): delete it.

- `Platform.GOOGLE_TRENDS` was never produced by any source. Removed from the
  backend enum, the frontend `Platform` union and the icon/colour maps, and
  `pre_filter`'s special case for it.
- With every platform now having its own query builder, `query_builder`'s
  generic fallback (only reachable through the phantom) is gone; the builder
  table is indexed directly, so a new platform without a builder fails
  loudly in tests. The two tests that exercised the phantom were removed.
- Result: backend 785 passed, mypy clean; frontend lint/typecheck green,
  260 tests passed.

## Batch 46 — Python 3.13 floor, stale agent rules (D05, D07, decided)

Decisions (user): raise the floor; delete the stale rules.

- `requires-python`, ruff `target-version` and mypy `python_version` are 3.13,
  matching CI and the image; the 3.10–3.12 classifiers are gone. Ruff's
  pyupgrade fixes were applied (`datetime.UTC`, builtin `TimeoutError`,
  `AsyncGenerator[T]`). Two rewrites were declined and ignored in config:
  `StrEnum` (changes `str()`/`format()` of every enum) and PEP 695 generics
  (style only).
- The 20 tracked `.cursor/` and `.agents/` files described template modules
  that no longer exist (main had already removed them); deleted, and the
  AGENTS.md line protecting them is gone.
- Result: backend 785 passed, mypy clean.

## Review — batches 44–46

An independent review of 2d74075, 842b722 and 6a0333d found no regressions.
- Nothing still refers to the removed setting, platform or builder.
- No source ever produced `google_trends`, so stored reports load unchanged.
- The builder table covers every `Platform`.
- Dockerfile, CI and `uv.lock` all agree on 3.13.
- The `TimeoutError`, `UTC` and `AsyncGenerator` rewrites behave the same as before.

The `.cursor` exclude patterns in `.dockerignore` and `pyproject.toml` stay. They protect against local editor directories, not the deleted tracked files.

## Batch 47 — profile outages are 503, container and release defaults (D04, D06, decided)

Decisions (user, 2026-12-16): unify dependency failures on 503; fix all three
D06 items; D01 waits for the billing launch; D02, D03, T13b and T24 go to the
next round.

- D04: `PATCH /auth/me` answered a profile outage with 400 and `require_admin`
  silently demoted to 403. Both now go through the ADR-007 path (503
  `DEPENDENCY_UNAVAILABLE`); a missing profile stays 404/403 as before.
  `_TRANSIENT_PROFILE_ERRORS` in `auth/dependencies.py` names the outage codes once.
- D06: the image sets `LOG_FILE=""` (stderr only); `release.yml` now runs on
  `workflow_run` of Image instead of re-running `ci.yml` on the same tag;
  `000_all_migrations.sql` is generated by `scripts/build_migration_snapshot.py`
  from 001–019, and `tests/test_migration_snapshot.py` fails when it is stale.

## Batch 48 — Agent Reach Cloud 9-source integration (ADR-008)

- Added `sources/agent_reach_client.py` (`AgentReachCloudClient`) as the single
  gateway to `https://agent-reach.ai/v1`, owning `Authorization: Bearer`, deterministic
  `idempotency_key` reuse across retries, and HTTP 202 `task_ref` polling
  within caller timeout budgets; guarded by AST checks in
  `tests/test_architecture.py`.
- Added `XiaohongshuSource`, `BilibiliSource`, `XSource`, and an opt-in
  Agent Reach Cloud fallback inside `RedditSource` when Reddit OAuth is
  unconfigured or returns `403`/`429`.
- Added Chinese-intent language gating (`skipped_reason="non_zh_intent"` for
  non-Chinese intents on `xiaohongshu`/`bilibili` so zero requests/credits are
  spent), domain attribution alignment in `tavily_source.py` and quality
  scoring in `pre_filter.py`.

## Batch 49 — Design system convergence and 9-source UI polish (T13b, T24)

- T24: extracted `components/ui/Pager.tsx` with `tabular-nums`, accessible
  navigation/live-region semantics, and boundary/loading disabled states;
  replaced the divergent pagers in `HistoryPage` and `AdminPage` and removed
  five duplicate pagination keys from `en`/`zh` `translation.json`.
- T13b: extended `components/ui/buttonVariants.ts` with `chip`, `chipActive`,
  `menuItem`, `menuItemActive`, `link` variants and `xs`, `chip`, `inline`
  sizes (preserving intentional `.topbar-action` top-bar styling); migrated
  bespoke raw `<button>` controls across home, search, menus, report sections,
  history, admin and auth, and upgraded arbitrary `text-[10px]` / `text-[9px]`
  micro-text to `text-xs`.
- Unified 9-source monochrome geometric brand icons (`components/PlatformBrand.tsx`)
  and localized display names (`lib/i18n/platforms.ts`), compacted competitor
  filter chips to show only platforms with hits (plus active filters) and hit
  counts, added sticky `SectionNav` `scroll-mt-36 sm:scroll-mt-40` clearance,
  calibrated OKLCH contrast tokens for WCAG AA, and verified across 6 real
  browser environments.
