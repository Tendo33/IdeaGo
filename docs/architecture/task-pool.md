# Governance task pool

Ranked by entropy removed per unit of risk. Each item names evidence, the
intended end state, and the guard that will keep it there. Move finished items
to [progress.md](progress.md). Items needing a product or breaking decision sit
under "Pending decision" and are not started.

## Ready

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

### T14 Per-run source diagnostics
Search diagnostics are stored on the shared source instance and read back via
`consume_last_search_diagnostics()`, so concurrent analyses can swap
partial-failure diagnostics. End state: `search()` returns results plus
diagnostics (or diagnostics keyed per task). Touches every source and the
pipeline fetch node; do with characterization tests.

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
