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
Batch 39 moved the eight raw `<button>`s that already used `buttonVariants`
to `<Button>` (same markup) and added a lint rule against the pattern. The
~30 left are menu items, chips, toggles, auth-provider buttons, the search
submit and top-bar actions with no matching variant; adding `link`/`chip`/`menuItem` variants and migrating
changes visuals, so it needs a browser pass per screen. The app and landing
top bars differ on purpose (blur, hover motion, pricing colour); unifying them
is a design call. Arbitrary `text-[10px]` sizes belong to the same pass.

## Pending decision

### D01 Pricing flag vs. billing stubs (product)
`featureFlags.pricing_enabled` can be turned on, but frontend billing calls
always throw "Billing is temporarily disabled" while the backend Stripe routes
exist. Either wire the frontend to the real endpoints or remove the pricing
route until billing launches. Needs a product call. When billing is wired,
also merge `billing._validate_redirect_url` into the auth same-origin check
(`auth._is_safe_redirect`): billing lets a malformed URL through, auth
rejects it. Billing routes return 404 today, so nothing is exposed.

### D02 One query-family vocabulary (major refactor)
`QueryFamily` enum (6) vs. string platform buckets (10) bridged by two alias
tables; `query_builder.py` and `query_planning.py` are two generations of the
same layer. Unifying changes planner output and settings defaults.

### D03 Settings restructuring (env contract)
`config/settings.py` is 914 lines / ~78 fields. Nesting into sub-models changes
how operators set env vars unless aliases are kept. Needs a deployment call.
Same area: orchestration profiles are validated twice (settings
`get_orchestration_profiles` and again in `pipeline/nodes_orchestration`)
because settings hands out `dict[str, Any]`. A typed profile model removes
the second pass; do it with D02/D03 since it reshapes the planner input.

### D04 Auth profile failure convention (contract)
`get_profile`/`update_profile` return `{"error": "..."}` strings that three
callers interpret differently, so one outage becomes 503, 400 or 403 depending
on the route. Normalising to `None`/raise changes those status codes on the
auth hot path; do it with a decision on the intended codes.

### D05 Python support range (contract)
`requires-python >=3.10` and ruff/mypy target 3.10, but CI and Docker only run
3.13. Either raise the floor or add a 3.10 CI job.

### D06 Container defaults and release flow (deployment)
`LOG_FILE` defaults to `logs/app.log`, which in the container is an unmounted
second copy of stderr; a `v*` tag runs CI verify twice (image + release
workflows); the `000_all_migrations.sql` snapshot claims 001–012 but contains
parts of 013–018 and lacks 017/019. Each changes operator-facing behaviour.

### D07 Stale `.cursor/` and `.agents/` rules
20 tracked files describe template modules that no longer exist; `main`
removed them, but saas `AGENTS.md` says not to delete them casually.

### D08 Phantom `Platform.GOOGLE_TRENDS` (API enum)
`models/research.py` defines it and `pre_filter`, two tests, the frontend
icon map and `lib/types/research.ts` handle it, but no source has ever
produced it. Deleting it changes the public `Platform` enum in the report
contract; decide whether stored reports or clients can carry it first.

### D09 Default daily quota has two sources (data + deployment)
Enforcement uses `public.get_plan_limit()`, which returns a hard-coded `5`
(`supabase/migrations/002_quota_functions.sql`), while display paths and
admin views fall back to `settings.daily_analysis_limit`. Changing
`DAILY_ANALYSIS_LIMIT` alone makes the shown limit disagree with the enforced
one. One source means either a migration that reads a config table or
removing the setting; both change operator-facing behaviour.
