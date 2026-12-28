# IdeaGo architecture map

This is the current architecture as it really is, not as it was planned. Each
governance batch updates it in the same commit as the code it describes.

- Decisions and the rules they create: [decisions.md](decisions.md)
- Open work, ranked: [task-pool.md](task-pool.md)
- Batch log: [progress.md](progress.md)
- The twelve governance areas, owner and guard for each: [areas.md](areas.md)

## Product in one paragraph

A user submits a startup idea. The backend parses intent with an LLM, plans
queries per source, fetches up to nine sources (GitHub / Tavily / Hacker News /
App Store / Product Hunt / Reddit / Xiaohongshu / Bilibili / X) in parallel,
extracts competitors with an LLM, aggregates
a decision-first report, and streams progress over SSE. The hosted edition adds
Supabase auth + LinuxDo OAuth, per-user daily quota, Stripe billing, an admin
console, account deletion and retention jobs.

## Backend (`src/ideago`)

Dependency direction is top to bottom. A module may import from its own row or
any row below it, never above.

| Layer | Packages | Owns |
| --- | --- | --- |
| Entry | `api/app.py`, `__main__.py` | App factory, middleware order, lifespan, SPA fallback |
| HTTP surface | `api/routes/*`, `api/schemas.py`, `api/http_middleware.py`, `api/rate_limit.py`, `api/exception_handlers.py` | Request/response contracts, admission, rate limiting |
| Composition | `api/dependencies.py`, `api/runtime_state.py` | Singleton wiring (cache, orchestrator, sources), in-process run registry, dedup reservations |
| Hosted domain | `auth/*`, `billing/*`, `notifications/*` | Identity, sessions, profiles/quota, account-deletion saga, Stripe |
| Research domain | `pipeline/*`, `sources/*`, `llm/*` | LangGraph engine, nodes, query planning, source adapters, LLM client |
| Data | `cache/*`, `models/*` | `ReportRepository` (Supabase or dev FileCache), Pydantic report model |
| Infrastructure | `http/*`, `config/*`, `observability/*` | Outbound HTTP pools, **the Supabase gateway**, settings, logging, metrics, audit, retention |

The package-level ranks are spelled out in ADR-005 and enforced by
`tests/test_architecture.py::test_packages_only_import_lower_layers`; there are
no known violations.

Actual package imports (absolute `ideago.*` imports, generated at batch 30;
`utils` imports no other package; `config` only `utils`; `models` none):

```text
api           -> auth, billing, cache, config, http, llm, models, notifications,
                 observability, pipeline, sources
auth          -> billing, config, http, models, observability
billing       -> config, http, observability
cache         -> config, http, models, observability
pipeline      -> cache, config, llm, models, observability, sources, utils
sources       -> models, observability, utils
llm           -> config, observability
notifications -> observability
observability -> config, http
http          -> config
```

### Public surface

What other packages actually import from each package (generated at batch
40 from absolute imports). Everything else is internal to its package, and
names starting with `_` never cross a module boundary
(`test_modules_do_not_import_private_names_from_other_modules`).

| Package | Used by other packages |
| --- | --- |
| `api` | `app.create_app` (entry point only) |
| `auth` | `dependencies` (`get_current_user`, `get_optional_user`, `require_admin`), `session` (token and cookie helpers), `session_store`, `session_cache`, `supabase_admin` (profiles, quota), `account_deletion.delete_user_account`, `models.AuthUser` |
| `billing` | `stripe_service` (checkout, portal, webhook, customer data) |
| `cache` | `ReportRepository` and its two implementations |
| `config` | `Settings`, `get_settings` |
| `http` | `supabase` gateway, `clients` pools, `errors.DependencyUnavailableError` |
| `llm` | `ChatModelClient`, `load_prompt` |
| `models` | report/domain Pydantic models and enums |
| `notifications` | `notify_quota_warning`, `notify_report_ready` |
| `observability` | `get_logger`, `setup_logging`, `emit_observability_event`, `log_error_event`, `log_audit_event`, `metrics`, `run_retention_jobs` |
| `pipeline` | `LangGraphEngine`, the stage classes (`IntentParser`, `QueryPlanner`, `Extractor`, `Aggregator`), `EventType`/`PipelineEvent` |
| `sources` | the nine source classes, `AgentReachCloudClient`, `DataSource`, `SourceRegistry`, `query.infer_query_family` |
| `utils` | `coerce` converters, `text_utils.decode_entities_and_strip_html` |

### Canonical implementations

| Concern | The one place | Enforced by |
| --- | --- | --- |
| Supabase service-role access (tables, RPC, auth admin, URL, headers, redaction) | `http/supabase.py` | `tests/test_architecture.py` |
| Outbound HTTP pools | `http/clients.py` (`supabase`, `external`); sources own scraping clients | `tests/test_architecture.py` |
| Retention / cleanup RPCs | `observability/retention.py` | `tests/test_retention.py` |
| Settings / env vars | `config/settings.py` | `tests/test_architecture.py` |
| API error codes | `api/errors.py` `ErrorCode`; every member is raised somewhere | `test_every_error_code_is_raised` |
| Module privacy | names starting with `_` are not imported across `src` modules | `test_modules_do_not_import_private_names_from_other_modules` |
| Report ownership | `api/report_access.py` (`owns_report`, `assert_report_owner`) | route tests |
| Session tokens (issue, decode, read from request) | `auth/session.py`; admin only from `profiles.role` | `test_session_tokens_have_one_owner` |
| Upstream-unavailable error | `http/errors.py` `DependencyUnavailableError`, mapped to 503 `DEPENDENCY_UNAVAILABLE` only in `api/exception_handlers.py` (ADR-007) | layering test; `test_routes_do_not_remap_dependency_errors` |
| Source contract and query fan-out | `sources/base.py` (`DataSource`, `QuerySource`); per-run concurrency and diagnostics are `search()` arguments, never instance state | mypy at registration; concurrent-search test |
| Agent Reach Cloud HTTP `/v1` client | `sources/agent_reach_client.py` (`AgentReachCloudClient`); owns API key header, `idempotency_key` and `202` task polling | `tests/test_architecture.py` |
| Query text/family resolution | `sources/query.py` (`resolve_query`, `infer_query_family`) | layering test |
| Pipeline progress callback | `pipeline/events.py` `ProgressCallback` | mypy |

### State ownership

| State | Owner | Lifetime |
| --- | --- | --- |
| Reports, report status, processing slots | Supabase tables via `cache/supabase_cache.py` (`FileCache` in dev) | Persistent |
| Live pipeline runs, SSE history, task handles | `api/runtime_state.py` registries behind `api/dependencies.py` | Process |
| Rate-limit windows | Supabase `check_rate_limit` RPC; in-memory fallback in `api/rate_limit.py` | Window |
| Session liveness cache | `auth/session_cache.py` | TTL |
| JWKS cache | `auth/dependencies.py` | TTL |
| HTTP pools | `http/clients.py` | Process, closed in lifespan |
| Dev-mode auth sessions (no Supabase) | `auth/session_store.py` `_memory_sessions` | Process |
| Readiness probe result | `api/routes/health.py` `_probe_cache` | Short TTL |
| "Quota warning sent today" per user | `api/routes/analyze.py` `_quota_warning_sent` (bounded) | Day |

## Frontend (`frontend/src`)

| Layer | Path | Owns |
| --- | --- | --- |
| Shell | `app/` | Bootstrap (runtime config first), routing, nav |
| Features | `features/{home,reports,history,auth,profile,admin,pricing,landing,legal}` | Pages and feature hooks |
| Shared UI | `components/ui/` | Design-system primitives (`Button` is the only `<button>` styled with `buttonVariants`, lint-enforced; `Pager`, `Dialog`, `Badge`, ...) and `useMenu` (the one menu-button keyboard/dismissal implementation) |
| Shared shell pieces | `components/` | `theme/` (`ThemeProvider`, `useTheme`: the one theme owner), `PlatformBrand`, `ThemeModeMenu`, `LanguageToggle`, `RouteLoading` used by `app/` and features |
| Platform | `lib/api`, `lib/auth`, `lib/config`, `lib/i18n`, `lib/types`, `lib/utils`, `lib/supabase` | API client, session, runtime config, i18n, shared types |

Inside a feature: `components/` for React components, `hooks/` for hooks,
`model/` for pure data logic (see `features/reports`). `lib/` and
`components/` never import `features/` or `app/`, `lib/` never imports
`components/`, and features do not import each other except
`history/useReportsList` (ESLint, ADR-004). Route guards (`ProtectedRoute`,
`AdminRoute`) live in `app/`.

Actual imports between units (generated at batch 30, tests excluded):

```text
app              -> components, lib, every feature
features/*       -> components, lib
features/home    -> features/history (useReportsList, the recent-reports list)
components       -> lib
lib              -> (nothing above it)
```
Backend calls go through `lib/api/core.request` (raw `fetch` is lint-blocked
elsewhere); `startAnalysis` may only be imported by
`features/reports/hooks/useCreateAnalysis`, owned by `ReportPage` (dynamic
`import()` is not covered by the lint rule).

## Verification

```bash
uv run ruff check src tests scripts && uv run ruff format --check src tests scripts
uv run mypy src
uv run pytest
pnpm --prefix frontend run lint && pnpm --prefix frontend run typecheck
pnpm --prefix frontend run test && pnpm --prefix frontend run build
```
