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
- `ideago.http.clients` owns exactly two pools: `supabase` (15s default) and
  `external` (third-party OAuth/Turnstile). Calls that must fail fast pass a
  per-request `timeout` (rate limit 3s, health/audit/admin stats/webhook ledger
  5s) instead of creating a pool.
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
