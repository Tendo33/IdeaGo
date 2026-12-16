# Governance task pool

Ranked by entropy removed per unit of risk. Each item names evidence, the
intended end state, and the guard that will keep it there. Move finished items
to [progress.md](progress.md). Items needing a product or breaking decision sit
under "Pending decision" and are not started.

## Ready

### T24 One pager (visible)
The search debounce and page reset are shared since batch 38
(`lib/utils/useSearchPaging`). What remains is visible: Admin shows
"n / total" with `history.previous/next` ("Previous"), History shows a
"Page n" badge with `history.prevPage/nextPage` ("Previous page"), with
different spacing. One `Pager` means choosing one look and one copy, so it
belongs with the T13b visual pass.

### T13b Design system adoption (needs visual review)
Decided 2026-12-16: next round, as one visual pass with T24.
Batch 39 moved the eight raw `<button>`s that already used `buttonVariants`
to `<Button>` (same markup) and added a lint rule against the pattern. The
~30 left are menu items, chips, toggles, auth-provider buttons, the search
submit and top-bar actions with no matching variant; adding `link`/`chip`/`menuItem` variants and migrating
changes visuals, so it needs a browser pass per screen. The app and landing
top bars differ on purpose (blur, hover motion, pricing colour); unifying them
is a design call. Arbitrary `text-[10px]` sizes belong to the same pass.

## Pending decision

### D01 Pricing flag vs. billing stubs (product)
Decided 2026-12-16: keep as is until billing launches; do the wiring and the
redirect-check merge then.
`featureFlags.pricing_enabled` can be turned on, but frontend billing calls
always throw "Billing is temporarily disabled" while the backend Stripe routes
exist. Either wire the frontend to the real endpoints or remove the pricing
route until billing launches. Needs a product call. When billing is wired,
also merge `billing._validate_redirect_url` into the auth same-origin check
(`auth._is_safe_redirect`): billing lets a malformed URL through, auth
rejects it. Billing routes return 404 today, so nothing is exposed.

### D02 One query-family vocabulary (major refactor)
Decided 2026-12-16: next round, together with D03.
`QueryFamily` enum (6) vs. string platform buckets (10) bridged by two alias
tables; `query_builder.py` and `query_planning.py` are two generations of the
same layer. Unifying changes planner output and settings defaults.

### D03 Settings restructuring (env contract)
Decided 2026-12-16: next round, together with D02.
`config/settings.py` is 914 lines / ~78 fields. Nesting into sub-models changes
how operators set env vars unless aliases are kept. Needs a deployment call.
Same area: orchestration profiles are validated twice (settings
`get_orchestration_profiles` and again in `pipeline/nodes_orchestration`)
because settings hands out `dict[str, Any]`. A typed profile model removes
the second pass; do it with D02/D03 since it reshapes the planner input.
