# Architecture decisions

Each entry states the decision, why, and the check that keeps it true. A rule
without a check is marked as such.

## ADR-001 One Supabase gateway, two shared HTTP pools

Status: accepted (batch 1)

**Context.** Twelve modules talked to Supabase on their own: each built
`/rest/v1` URLs, service-role headers and an "is Supabase configured" check.
Five owned a private `httpx.AsyncClient` with its own close hook, which the
lifespan had to call by hand. Some logged raw PostgREST bodies (`resp.text`),
contradicting the redaction policy that `supabase_admin` applied. Other modules
reached into `supabase_admin._get_client/_headers/_is_configured`.

**Decision.**
- `ideago.http.supabase` is the only code that knows Supabase URL layout,
  service-role headers, configuration and error-body redaction. It exposes
  `is_configured`, `rest`, `rpc`, `auth_admin`, `ping`, `safe_error_detail` and
  `escape_ilike`.
- `ideago.http.clients` owns the pools: Supabase data (15s, 100 conns),
  Supabase control-plane (5s, 40 conns) behind the same accessor
  (`get_supabase_client(control=True)`), and `external` (third-party
  OAuth/Turnstile). A gateway call that passes a `timeout` (rate limit 3s,
  health/audit/admin stats/webhook ledger 5s) is latency-critical and runs on
  the control-plane pool, so it never waits for a connection behind report
  traffic. JWKS and token verification also use the control-plane pool.
- Source adapters keep their own scraping clients; they carry provider-specific
  base headers and are closed by their source.
- The rate-limit cleanup RPC joins the single retention sweep.
- Tests intercept Supabase at one seam: `ideago.http.supabase.get_supabase_client`.

**Consequences.** Shutdown closes pools in one call. Upstream bodies are never
logged. A new table or RPC is one call to `supabase.rest`/`supabase.rpc`.

**Enforced by** `tests/test_architecture.py`:
no `AsyncClient(` outside `http/clients.py` and `sources/`; no `rest/v1` or
`auth/v1/admin` string outside the gateway; no read of
`supabase_service_role_key` outside the gateway and settings.

## ADR-002 Every module is reachable from a production entrypoint

Status: accepted (batch 2)

**Context.** The package still carried a "Python Template" scaffold: generic
file/JSON/date/decorator utilities, a context-variable framework, eight file
I/O protocols and example models (~2,600 LOC) that no production code
imported. Tests and a "public API" test froze that scaffold in place, and two
runtime dependencies (`aiofiles`, `jinja2`) existed only for it.

**Decision.** Production code is what `ideago.__main__` and `ideago.api.app`
can reach through imports. Anything else is deleted together with the tests
that only exercised it. Package `__init__` files hold a docstring, not
forwarding re-exports nobody uses.

**Enforced by** `tests/test_architecture.py::test_every_module_is_reachable_from_an_entrypoint`
(import graph walk, lazy imports included).

## ADR-003 Every structured log code is catalogued

Status: accepted (batch 1 review)

**Context.** `log_error_event` codes are free strings; uncatalogued codes
silently defaulted to ERROR, so moving the rate-limit cleanup into the
retention sweep would have turned an hourly WARNING into an ERROR alert, and
four catalog entries outlived their emitters.

**Decision.** `observability/error_catalog.ERROR_LEVEL_BY_CODE` lists every
code passed to `log_error_event` with an explicit level, and nothing else.

**Enforced by** `tests/test_architecture.py::test_log_error_event_codes_match_the_catalog`.

## ADR-004 Frontend layering, runtime config and one session-expiry path

Status: accepted (batch 4)

**Context.** `main.tsx` statically imported `lib/api/core`, which imported
`lib/supabase/client`, which called `createClient` at module scope — before
bootstrap fetched `/api/v1/config`. Images built without `VITE_SUPABASE_*`
therefore always got the fallback client, the exact failure the bootstrap
comment warned about. Separately, the SSE stream had its own copy of the
logout redirect and skipped the silent session renewal that fetch requests
use, and three `lib/` modules imported `features/history`.

**Decision.**
- The Supabase client is created on first `supabase.auth` access, so import
  order cannot pin stale config.
- `lib/config/runtime.ts` is the only reader of `import.meta.env`; it owns
  `API_BASE`.
- `lib/api/core.expireSession` is the single "session is gone" path; fetch and
  SSE both renew once via `refreshSessionOnce` before calling it.
- Dependency direction: `app/` -> `features/` -> `components/`, `lib/`.
  `lib/` signals session end through `lib/auth/token.onSessionEnd`; the app
  shell subscribes feature state (history cache) to it.

- Endpoint functions call the backend only through `lib/api/core.request` /
  `requestJson`, which pick read vs. write headers, renew the session on 401
  and always throw `ApiError` with the backend error code. Raw `fetch` is
  limited to `core.ts`, the SSE stream and the runtime-config bootstrap.

**Enforced by** `frontend/eslint.config.js`: `no-restricted-syntax` on
`import.meta.env` outside `lib/config/runtime.ts`; `no-restricted-globals` on
`fetch` outside the three files above; `no-restricted-imports` forbidding
`features/` and `app/` from `lib/` and `components/`. Regression
tests: `lib/supabase/client.test.ts`, `lib/api/__tests__/useSSE.auth.test.tsx`.

## ADR-005 Backend packages are layered

**Context.** `auth/` and `cache/` imported `DependencyUnavailableError` from
`api/errors.py`, creating `auth -> api -> auth` and `cache -> api` cycles; the
package graph had no stated direction, so nothing stopped new ones.

**Decision.** Top-level packages have a rank and import only lower ranks:
`utils` (-1, since batch 35) < `config`/`models` (0) < `http` (1) < `observability` (2) <
`billing`/`cache`/`llm`/`notifications` (3) < `auth`/`sources` (4)
< `pipeline` (5) < `api` (6) < `__main__` (7). Errors raised by upstream-calling
modules live in `ideago.http.errors`; `api/errors.py` keeps only HTTP-facing
`ErrorCode`/`AppError`. The last inversions (`sources -> pipeline`, `contracts -> pipeline`) were
removed with T05: sources own `DataSource`/`QuerySource` and query
resolution; `contracts/` is gone.

**Enforced by** `tests/test_architecture.py::test_packages_only_import_lower_layers`
(new packages must be ranked; fixed debts must be deleted from the list).

## ADR-006 One set of lenient value converters

**Context.** Seven modules had private `_safe_int`/`_to_int`/`_safe_str`/ISO
helpers for untrusted upstream JSON that disagreed on edge cases: booleans
became `0` in some and `1` in others, `"12.7"` parsed in one and failed in the
rest, one ISO helper existed twice byte for byte, and `inf` crashed `int()`.

**Decision.** `ideago/utils/coerce.py` is the only place for these: booleans
are never numbers, numeric strings may carry decimals (truncated), non-finite
numbers are missing, `optional_*` return `None` for missing and `to_*` return
zero/empty. UTC parsing (`parse_utc_datetime`, `to_utc_iso`,
`unix_to_utc_iso`) and the App Store's calendar-day `to_local_iso_date` live
there too, as do the bounded forms `positive_int`, `non_negative_int` and
`non_negative_float` (caps, counts, weights; added in batch 35 when settings,
the LLM metadata merge, the orchestration node and the admin stats route each
had their own, two of them counting `True` as 1). `utils` sits below `config`
(ADR-005) so settings can use them.

**Enforced by** `tests/test_architecture.py::test_value_coercion_lives_in_utils_coerce`
(private `_safe_/_to_/_coerce_/_parse_/_normalize_` int/float/str/iso/datetime
helpers elsewhere fail, including qualified names such as `_safe_positive_int`
and methods) and the tables in `tests/test_coerce.py`.

## ADR-007 Upstream outages are one error, mapped once

**Context.** Seven route handlers caught `DependencyUnavailableError` only to
re-raise the same 503; three paths forgot and returned 500 `INTERNAL_ERROR`.
The dedup store had its own exception class mapped to 503 `INTERNAL_ERROR`, and
a failed quota RPC returned `allowed=False`, so an outage was reported as
429 "Daily limit reached (0 analyses per day)" and `/auth/quota` answered 200
with `{"error": "rpc_failed"}`.

**Decision.** Every upstream outage raises `DependencyUnavailableError` (with a
`dependency` tag). One handler in `api/exception_handlers.py` logs it and
returns 503 `DEPENDENCY_UNAVAILABLE` with a generic message. Routes catch it
only to compensate (refund, release a reservation, record a metric) and then
re-raise. Quota RPCs fail closed by raising, never by pretending the quota is
exhausted.

**Contract change.** Outage responses that used to be 500, 503
`INTERNAL_ERROR`, 429 `QUOTA_EXCEEDED` or 200-with-error are now 503
`DEPENDENCY_UNAVAILABLE`. The frontend keys only on `QUOTA_EXCEEDED`, which
now means a real exhausted quota; the profile page already treats a failed
quota request as "no quota shown".

**Enforced by** `tests/test_architecture.py::test_routes_do_not_remap_dependency_errors`
and the handler test in `tests/test_api.py`.

## ADR-008 One Agent Reach Cloud client, decoupled from hosted auth and billing

Status: accepted

**Context.** Adding Xiaohongshu, Bilibili and X as live sources — plus an
optional commercial fallback for Reddit when OAuth credentials are absent or
throttled — talks to the Agent Reach Cloud HTTP `/v1` API
(`POST /v1/search` and `GET /v1/tasks/{uuid}` with `idempotency_key` and an API
key). Scattering `/v1/search` calls, task-polling loops or `agent_reach_api_key`
reads across individual sources would duplicate idempotency handling (risking
double billing or 409 conflicts on retries) and make key redaction harder to
audit. Coupling the client to hosted `auth/`, `billing/` or `http/supabase.py`
would also block future backporting to `main`.

**Decision.**
- `ideago.sources.agent_reach_client` (`AgentReachCloudClient`) is the only
  module that builds Agent Reach Cloud `/v1/*` requests, holds the runtime API
  key header, generates per-query idempotency keys and polls queued `202`
  `task_ref` handles.
- Concrete `QuerySource` adapters (`XiaohongshuSource`, `BilibiliSource`,
  `XSource`) and `RedditSource`'s optional cloud fallback share one injected
  `AgentReachCloudClient` instance created in `api/dependencies.py` and closed
  during shutdown.
- Neither `agent_reach_client` nor the Agent Reach sources may import `auth`,
  `billing` or `http/supabase`; availability and platform allowlists are driven
  purely by `Settings`.

**Enforced by** `tests/test_architecture.py`:
`test_agent_reach_cloud_calls_go_through_one_client` and
`test_packages_only_import_lower_layers`.

## ADR-009 Lifecycle checkpointer, single-hop streaming pipeline and single-roundtrip owned reads

Status: accepted

**Context.** Opening and running `setup()` on `AsyncSqliteSaver` /
`AsyncPostgresSaver` inside every `LangGraphEngine.run()` call caused
`sqlite3.OperationalError: database is locked` under 10x concurrent analyses.
Sequentially chaining `IntentParser` and `QueryPlanner` incurred two blocking
LLM round-trips before retrieval, while a full-stage barrier between
`fetch_sources`, `pre_filter` and `extract_map` forced fast sources to sit idle
until the slowest source finished. On the read path, calling
`assert_report_owner` (`get_report_user_id`) before `get_by_id(report_id, user_id)`
issued two `reports` SELECT queries for every view and export.

**Decision.**
- `LangGraphEngine` initializes and reuses one event-loop-scoped checkpoint
  saver (`PRAGMA busy_timeout=5000` on SQLite) protected by an `asyncio.Lock`
  and closes it during shutdown.
- `raw_cache_lookup_node` performs a 0-LLM L1 normalized raw-query lookup
  before `parse_intent_node`; `IntentParser` embeds single-hop `query_groups`
  (falling back to deterministic `build_query_plan`), and
  `retrieve_and_extract_node` streams per-source fetch → pre-filter → LLM
  extraction immediately while preserving Tavily cross-source native URL
  deduplication.
- Owned report reads/exports/deletes authorize and act in a single
  `user_id`-scoped repository operation (failing closed when `user_id` is empty
  or mismatched), and orphaned `processing` statuses without an active slot heal
  immediately on SSE attach instead of stalling 180s.

**Enforced by** `tests/test_analysis_resilience.py` and `tests/test_langgraph_engine.py`.
