# Governance task pool

Ranked by entropy removed per unit of risk. Each item names evidence, the
intended end state, and the guard that will keep it there. Move finished items
to [progress.md](progress.md). Items needing a product or breaking decision sit
under "Pending decision" and are not started.

## Ready

### T18 Frontend state duplicates
History snapshot cache shared by Home (limit 5) and History (limit 20) under
one key, so each page evicts the other; dead `seededCache` state beside
`seededCacheRef`; ProfilePage refetches profile + quota whenever `user`
changes identity (every `patchUser`).

### T19 Frontend copy-paste helpers and constants
Five `toPercent` copies with different NaN handling; the platform badge JSX
twice; pipeline event types listed three times; platform order twice;
`ViewMode`/`SectionNavItem` types twice; Terms/Privacy pages identical apart
from copy; two full-page loaders outside `RouteLoading`; page-title suffix
hand-written at 9 call sites with two separators.

### T20 Toolchain drift
Dev dependencies split across two extras and a dependency group (AGENTS.md's
`uv sync` misses pytest-cov/ruff/mypy); unused `langchain`, `pytest-mock`,
`anyio`; empty `docker-entrypoint.sh`; inert `env_nested_delimiter`; docs name
`VITE_SENTRY_DSN` where the image reads `FRONTEND_SENTRY_DSN`.

### T21 Constructor defaults drift from settings
`LangGraphEngine`, `ChatModelClient`, caches and two `getattr(..., n)` reads
carry their own defaults that disagree with `Settings`; the retrieval eval
script builds a `ChatModelClient` without retries/fallbacks. End state: one
`build_chat_model_client(settings)`, no shadow defaults.

### T22 Observability leftovers
`emit_observability_event` re-implements level dispatch for 4 info calls;
Sentry capture uses deprecated `Hub.current`/`push_scope` with a dead
`ImportError` branch.

### T23 Menus share no keyboard logic (needs keyboard tests first)
`ThemeModeMenu`, `UserMenu`, `ReportHeaderActionsMenu` each hand-roll ~80
lines of focus/escape/arrow handling; `UserMenu` hand-counts items. Extract
`useMenuNavigation` after adding keyboard tests.

### T24 Pager and theme ownership (visible or cross-cutting)
Admin and History each implement debounce + page reset + prev/next, with two
sets of locale keys; theme mode is owned by `App` and prop-drilled while
`LoginPage` re-derives it with a `MutationObserver`.

### T13b Design system adoption (needs visual review)
38 raw `<button>` vs `<Button>`: most are menu items, chips and toggles with no
matching variant; adding `link`/`chip`/`menuItem` variants and migrating
changes visuals, so it needs a browser pass per screen. The app and landing
top bars differ on purpose (blur, hover motion, pricing colour); unifying them
is a design call. Arbitrary `text-[10px]` sizes belong to the same pass.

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
