# Governance task pool

Ranked by entropy removed per unit of risk. Each item names evidence, the
intended end state, and the guard that will keep it there. Move finished items
to [progress.md](progress.md). Items needing a product or breaking decision sit
under "Pending decision" and are not started.

## Ready

### T02 Delete template leftovers with no production callers
`utils/{common,date,file,json,decorator}_utils.py` (~2,100 LOC), `core/context.py`,
the unused protocols in `contracts/protocols.py`, `models/examples.py`,
`models/base.py:model_dump_json_safe`, and their tests. Only `utils/text_utils.py`
is live (3 callers). End state: no module without a production caller.
Guard: `scripts/run_vulture.py` in CI or an import-reachability test.

### T03 Logging configuration is never applied
`observability/log_config.setup_logging` runs only through wrapper functions
nobody calls, so `settings.log_level`/`log_file` have no effect. Three separate
project-root computations (`settings.py`, `log_config.py`, `api/app.py`). End
state: `create_app`/`__main__` call one `setup_logging(settings)`; wrappers and
the unused JSON variant deleted; one project-root helper.

### T04 Frontend: runtime config, auth and SSE correctness
- `lib/supabase/client.ts` builds the client at import time, before
  `main.tsx` awaits `/api/v1/config` (static import chain via `lib/api/core.ts`).
- `useSSE.ts` re-implements `redirectToLogin`/auth headers and skips
  `refreshSessionOnce` on 401.
- `lib/*` imports `features/history/historyCache` (dependency inversion).
- `AuthContext.session.access_token` is written but never read; `token.ts` is the real owner.
End state: lazy Supabase client, one request/refresh path shared by fetch and
SSE, `lib/auth` emits session-ended to subscribers. Guard: ESLint
`no-restricted-imports` forbidding `@/features/*` from `lib/`.

### T05 Source adapters: one base, honest protocol
Six byte-identical copies of `_resolve_query`, `_extract_query_*`,
`set_runtime_max_concurrent_queries`, `consume_last_search_diagnostics`;
`DataSource` omits these so `nodes_extraction.py` duck-types with `getattr` and
reads `source._max_concurrent_queries`. All sources import
`pipeline.query_builder.infer_query_family` (sources -> pipeline inversion).
End state: `sources/base.py` with the shared behaviour, widened protocol,
`infer_query_family` moved below both layers. Guard: import-direction test.

### T06 Pipeline helper duplicates
`_localized_text` x5, `_dedupe_evidence_items` x2, `_clean_keywords` x2,
`_dedupe_preserve_order`/`_dedupe_terms`, per-task LLM-metrics plumbing x4.
End state: one `pipeline/_text.py` (or similar) plus one metrics recorder.
Note: `_slugify` has two **different** behaviours; keep both semantics explicit.

### T07 Compatibility shims with no real caller
`api/app.py` aliases (`time`, `RequestValidationError`, `ErrorCode`,
`_rate_limit_store`), `api/dependencies.py` dict aliases, `pipeline/nodes.aggregate_node`,
`Aggregator.aggregate`, `_build_aggregator_analyze_kwargs` signature probing,
`llm/invoke_helpers.py` pass-through, `ChatModelClient.invoke_json`,
`query_builder.build_queries` (tests only), `useReportViewLifecycle` alias.

### T08 Error types in the right layer
`DependencyUnavailableError` lives in `api/errors.py` but is raised by
`auth/` and `cache/`. `observability/error_catalog` codes are untyped strings;
8 used codes are missing from `ERROR_LEVEL_BY_CODE`. End state: neutral
`ideago/errors.py` for domain errors; catalog covers every emitted code
(test scans `error_code="..."` literals).

### T09 Frontend API client: one request helper
18 endpoints repeat `fetchWithTimeout + buildErrorMessage`; 16 lose the error
`code`. `client.ts` is a forwarding barrel with unused exports. Pagination
query building duplicated. Abort detection done three ways. End state:
`request<T>()` always throwing `ApiError`, `Paginated<T>`, a lean barrel.

### T10 Frontend dead code and i18n integrity
`HeroPanel.tsx`, `ConfidenceCard.tsx` are test-only; unused exports in
`research.ts`, `progressModel.ts`, `InsightCard.tsx`. 16 used i18n keys missing
from both locales; ~55 unused keys. Guard: key-parity + usage test.

### T11 Frontend report feature layout
Hooks and models under `features/reports/components/`; four code paths create
an analysis (quota state dropped in one). End state: `features/reports/{hooks,model}`,
one launcher hook owning quota state.

### T12 Value coercion helpers with diverging semantics
`_safe_int`/`_to_int` x5 disagree on booleans; `_safe_str` x2; ISO parsing x3;
positive-int coercion x4. Behaviour-sensitive: add characterization tests first.

### T13 Design system adoption
38 raw `<button>` vs 25 `<Button>`; missing `link`/`chip` variants; duplicated
nav bar and route spinner; arbitrary `text-[10px]` sizes.

## Pending decision

### D01 Pricing flag vs. billing stubs (product)
`featureFlags.pricing_enabled` can be turned on, but frontend billing calls
always throw "Billing is temporarily disabled" while the backend Stripe routes
exist. Either wire the frontend to the real endpoints or remove the pricing
route until billing launches. Needs a product call.

### D02 One query-family vocabulary (major refactor)
`QueryFamily` enum (6) vs. string platform buckets (10) bridged by two alias
tables; `query_builder.py` and `query_planning.py` are two generations of the
same layer. Unifying changes planner output and settings defaults.

### D03 Settings restructuring (env contract)
`config/settings.py` is 914 lines / ~78 fields. Nesting into sub-models changes
how operators set env vars unless aliases are kept. Needs a deployment call.
