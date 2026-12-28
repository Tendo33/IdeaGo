# Governance task pool

Ranked by entropy removed per unit of risk. Each item names evidence, the
intended end state, and the guard that will keep it there. Move finished items
to [progress.md](progress.md). Items needing a product or breaking decision sit
under "Pending decision" and are not started.

## Ready

None. Every non-decision item is resolved; remaining items sit under "Pending
decision".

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
