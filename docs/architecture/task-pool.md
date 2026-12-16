# Governance task pool

Ranked by entropy removed per unit of risk. Each item names evidence, the
intended end state, and the guard that will keep it there. Move finished items
to [progress.md](progress.md). Items needing a product or breaking decision sit
under "Pending decision" and are not started.

## Ready

### T13b Design system adoption (needs visual review)
38 raw `<button>` vs `<Button>`: most are menu items, chips and toggles with no
matching variant; adding `link`/`chip`/`menuItem` variants and migrating
changes visuals, so it needs a browser pass per screen. The app and landing
top bars differ on purpose (blur, hover motion, pricing colour); unifying them
is a design call. Arbitrary `text-[10px]` sizes belong to the same pass.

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
