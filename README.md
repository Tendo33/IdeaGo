<div align="center">
  <img src="assets/banner_new.png" alt="IdeaGo banner" width="640" />

  <h1>IdeaGo</h1>

  <p><strong>Decision-first source intelligence for startup idea validation.</strong></p>

  <p>
    IdeaGo turns a rough product idea into an auditable, decision-first validation report backed by
    live evidence across up to nine sources: GitHub, Tavily, Hacker News, App Store, Product Hunt,
    Reddit, Xiaohongshu, Bilibili, and X.
  </p>

  <p>
    <a href="README_CN.md">简体中文</a> ·
    <a href="#quick-start">Quick Start</a> ·
    <a href="#product-surface">Product Surface</a> ·
    <a href="#how-it-works">How It Works</a> ·
    <a href="DEPLOYMENT.md">Deployment</a> ·
    <a href="frontend/README.md">Frontend Docs</a>
  </p>

  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-2EA043?style=flat-square" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/Python-3.13%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.13+" />
    <img src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React 19" />
    <img src="https://img.shields.io/badge/FastAPI-0.141%2B-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Supabase-Auth%20%2B%20Data-3ECF8E?style=flat-square&logo=supabase&logoColor=white" alt="Supabase" />
    <img src="https://img.shields.io/badge/Stripe-Integrated%20but%20Hidden-635BFF?style=flat-square&logo=stripe&logoColor=white" alt="Stripe integration present" />
  </p>
</div>

---

## Overview

`main` is the unified IdeaGo web application (FastAPI backend + React/Vite Neo-Brutalist frontend):

- Source Intelligence V2 pipeline across up to nine global and Chinese research sources
- Supabase-backed auth, profile ownership, persisted report history, daily quotas, and PostgREST rate limiting (automatically degrades to local `FileCache` in development when Supabase is not configured)
- Email/password, Supabase OAuth (GitHub / Google), and LinuxDo OAuth with HTTP-only session cookies
- Admin dashboard and operational APIs
- Looking for a zero-server Agent Skill for Claude Code / Codex? Check out the [`skill` branch](https://github.com/Tendo33/IdeaGo/tree/skill).

## Product Surface

### Current product contract

IdeaGo is no longer just a competitor lookup tool. The report contract is decision-first:

1. recommendation and why-now
2. pain signals
3. commercial signals
4. whitespace opportunities
5. competitors
6. evidence
7. confidence

Competitor discovery is still required, but it is only one section in the broader idea-validation
report.

### Current hosted product surface

- Public routes: landing page, login, auth callback, legal pages
- Signed-in routes: home workspace, report history, report detail, profile
- Admin route: `/admin`
- API families: `analyze`, `reports`, `auth`, `admin`, `billing`, `health`
- Report persistence: `ReportRepository` abstraction with file cache and Supabase-backed storage
- Runtime state: SQLite checkpoints plus shared hosted runtime state
- Progress updates: SSE

### Billing status

Stripe integration code exists, but pricing discovery is intentionally hidden right now:

- frontend `PRICING_ENABLED` is `false`
- `/pricing` is not exposed in the SPA
- `POST /api/v1/billing/checkout`
- `POST /api/v1/billing/portal`
- `GET /api/v1/billing/status`

These user-facing billing endpoints currently return a temporary not-found response until pricing
is re-enabled on purpose.

## Product Walkthrough

The four stages below describe the flow a signed-in user goes through. The illustrations are
concept diagrams of that flow, not product screenshots.

### Landing And Idea Intake

Signed-out visitors land on a marketing page. Signed-in users go directly to the product workspace
to submit an idea and start analysis.

### Real-Time Research Pipeline

Each analysis streams progress through intent parsing, query planning, platform adaptation,
multi-source retrieval, extraction, aggregation, and report assembly.

![Concept diagram of the idea-to-report pipeline: idea input, analysis and processing, report generation](assets/usage_new.png)

### Decision Summary

The report opens with the recommendation, why-now framing, opportunity score, and high-level
signal counts.

### Evidence-Backed Landscape

The report workspace includes history, competitor details, counted platform filters, trust metadata,
charts, and supporting evidence across up to nine sources.

![Concept banner showing the evidence sources feeding the IdeaGo engine](assets/banner_new.png)

## Quick Start

### Prerequisites

- Python 3.13+
- [uv](https://github.com/astral-sh/uv)
- Node.js 22+
- `pnpm`
- an OpenAI API key
- a Supabase project (optional for local development; required for multi-user hosted persistence)

Recommended for richer retrieval and production deployments:

- Tavily API key
- Agent Reach Cloud API key (`AGENT_REACH_API_KEY` for Xiaohongshu, Bilibili, X, and Reddit cloud fallback)
- Cloudflare Turnstile site and secret keys
- GitHub token
- Product Hunt token
- Reddit OAuth credentials
- Sentry DSN

Optional today, but already wired in code:

- Stripe secret key, webhook secret, and price ID
- LinuxDo OAuth client credentials

### Install

```bash
uv sync
pnpm --prefix frontend install
```

### Configure

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env
```

Environment file policy:

- Root `.env`: backend runtime and Docker Compose variables
- `frontend/.env`: frontend local development only
- Production deployment: use root `.env` only (do not use `.env.prod` / `.env.production`)

Minimum practical backend configuration for the hosted branch:

- `OPENAI_API_KEY`
- `SUPABASE_URL`
- `SUPABASE_ANON_KEY`
- `SUPABASE_SERVICE_ROLE_KEY`
- `SUPABASE_DB_URL`
- `AUTH_SESSION_SECRET`
- `FRONTEND_APP_URL`
- `TURNSTILE_SECRET_KEY`

Frontend configuration is served at runtime from `GET /api/v1/config`, so the
browser values live in the root `.env` next to the backend ones:

- `TURNSTILE_SITE_KEY` (paired with `TURNSTILE_SECRET_KEY`)
- `SUPABASE_URL` and `SUPABASE_ANON_KEY` (reused for the browser)

Optional: `FRONTEND_SENTRY_DSN`, `PRICING_ENABLED`.

The only build-time frontend input is `VITE_API_BASE_URL`, and it is only needed
when the API is on a different origin than the SPA.

Optional auth extensions:

- Supabase GitHub and Google providers in your Supabase dashboard
- `LINUXDO_CLIENT_ID`
- `LINUXDO_CLIENT_SECRET`

Optional observability and billing:

- `SENTRY_DSN`
- `FRONTEND_SENTRY_DSN`
- `STRIPE_SECRET_KEY`
- `STRIPE_WEBHOOK_SECRET`
- `STRIPE_PRO_PRICE_ID`

Docker builds no longer need Supabase/Turnstile values at build time — the SPA
fetches them from the running backend. Only `VITE_API_BASE_URL` is a build arg,
and it stays empty for the default same-origin deployment (the CI-published image is built
with it empty).

### Run In Development

Terminal 1:

```bash
uv run uvicorn ideago.api.app:create_app --factory --reload --port 8000
```

Terminal 2:

```bash
pnpm --prefix frontend dev
```

Open:

- frontend: [http://localhost:5173](http://localhost:5173)
- backend health: [http://localhost:8000/api/v1/health](http://localhost:8000/api/v1/health)

### Single-Process Local Run

```bash
pnpm --prefix frontend build
uv run python -m ideago
```

Open: [http://localhost:8000](http://localhost:8000)

### Docker Compose

CI publishes multi-arch (`linux/amd64`, `linux/arm64`) images from `main` to GHCR as
`ghcr.io/tendo33/ideago:latest` (plus a `sha-<7 chars>` tag per commit). `docker-compose.yml` pulls
it directly; the server never builds:

```bash
docker compose pull
docker compose up -d
```

Roll back with `IMAGE_TAG=sha-abc1234 docker compose up -d`. To build from source instead:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

See [DEPLOYMENT.md](DEPLOYMENT.md) for the full hosted deployment checklist.

## How It Works

IdeaGo runs an explicit Source Intelligence V2 pipeline:

`intent_parser -> query_planning_rewriting -> platform_adaptation -> sources -> extractor -> aggregator`

The hosted edition wraps that pipeline with auth, persistence ownership, quota, admin, and session
handling.

```mermaid
flowchart TD
    A["User idea"] --> B["POST /api/v1/analyze"]
    B --> C["LangGraph engine"]
    C --> D["Intent parsing"]
    D --> E["Query planning + rewriting"]
    E --> F["Platform adaptation"]
    F --> G{"Cache / hosted runtime"}
    G -->|Hit| H["Return persisted report"]
    G -->|Miss| I["Fetch up to nine live sources"]
    I --> J["Extract structured signals"]
    J --> K["Aggregate findings"]
    K --> L["Assemble decision-first report"]
    L --> M["Persist report + runtime status"]
    M --> N["History / detail / export / admin visibility"]
    C -.-> O["SSE progress stream"]
```

Source roles:

- Tavily for broad web recall
- Reddit for pain and migration language (with optional Agent Reach Cloud fallback when OAuth is unconfigured or rate-limited)
- GitHub for open-source maturity and ecosystem signals
- Hacker News for builder sentiment
- App Store for mobile review-cluster pain
- Product Hunt for launch positioning
- Xiaohongshu for real Chinese user complaints and buyer feedback (Chinese-intent gated)
- Bilibili for Chinese product teardowns and video comparisons (Chinese-intent gated)
- X (Twitter) for real-time indie builder and user discussion

## Auth And User Model

The hosted branch currently supports:

- Supabase email/password auth
- Supabase OAuth providers such as GitHub and Google
- LinuxDo OAuth via backend callback and HTTP-only session cookie

User-facing account features include:

- current-user bootstrap through `/api/v1/auth/me`
- quota visibility through `/api/v1/auth/quota`
- editable profile through `/api/v1/auth/profile`
- account deletion through `/api/v1/auth/account`

Quota contract notes:

- admin overrides are stored in `profiles.plan_limit_override`
- API responses continue exposing `plan_limit` as the effective display limit
- `503 DEPENDENCY_UNAVAILABLE` means Supabase or hosted persistence is degraded, not that the user has no data
- failed account deletion attempts use phase-aware compensation: early failures try to clear
  `deletion_pending`; later failures may only restore access, or leave the account stuck pending
  until an operator intervenes

## API Overview

### Analysis and reports

- `POST /api/v1/analyze`
- `GET /api/v1/reports`
- `GET /api/v1/reports/{id}`
- `GET /api/v1/reports/{id}/status`
- `GET /api/v1/reports/{id}/stream`
- `GET /api/v1/reports/{id}/export`
- `DELETE /api/v1/reports/{id}`
- `DELETE /api/v1/reports/{id}/cancel`
- `GET /api/v1/health`

### Auth

- `POST /api/v1/auth/linuxdo/start`
- `GET /api/v1/auth/linuxdo/callback`
- `GET /api/v1/auth/me`
- `POST /api/v1/auth/refresh`
- `POST /api/v1/auth/logout`
- `GET /api/v1/auth/quota`
- `GET /api/v1/auth/profile`
- `PUT /api/v1/auth/profile`
- `DELETE /api/v1/auth/account`

Mutating auth/admin/report requests that rely on the cookie-backed session must send
`X-Requested-With`, and when browsers provide `Origin` or `Referer` those headers must match the
configured allowlist.

### Admin

- `GET /api/v1/admin/users`
- `PATCH /api/v1/admin/users/{user_id}/quota`
- `GET /api/v1/admin/stats`
- `GET /api/v1/admin/metrics`
- `GET /api/v1/admin/health`

### Billing integration

- `POST /api/v1/billing/checkout`
- `POST /api/v1/billing/portal`
- `GET /api/v1/billing/status`
- `POST /api/v1/billing/webhook`

Remember: checkout, portal, and status are intentionally hidden from users until pricing is
re-enabled. The webhook route stays mounted so Stripe events can still update hosted billing state.

Analysis persistence notes:

- the initial `processing` status write is treated as a critical dependency
- if hosted status persistence fails, `POST /api/v1/analyze` now returns `503` and rolls back quota plus processing reservation

## Project Structure

### Backend

- `src/ideago/api`: FastAPI app, routes, middleware, schemas, dependencies
- `src/ideago/auth`: auth dependencies, session helpers, Supabase admin helpers
- `src/ideago/billing`: Stripe integration layer
- `src/ideago/cache`: file and Supabase-backed report repositories
- `src/ideago/config`: runtime settings
- `src/ideago/models`: domain models and report contracts
- `src/ideago/pipeline`: orchestration, extraction, aggregation, typed report assembly
- `src/ideago/sources`: GitHub, Tavily, Hacker News, App Store, Product Hunt, Reddit, Xiaohongshu, Bilibili, X, and the shared `AgentReachCloudClient`

### Frontend

- `frontend/src/app`: router, shell, navbar, error boundary
- `frontend/src/features/auth`: login and callback flows
- `frontend/src/features/history`: persisted report history
- `frontend/src/features/home`: signed-in workspace
- `frontend/src/features/landing`: marketing entry for signed-out users
- `frontend/src/features/profile`: user settings and subscription state
- `frontend/src/features/reports`: report detail and progress UI
- `frontend/src/features/admin`: hosted admin dashboard
- `frontend/src/lib/api`: typed API client and SSE logic
- `frontend/src/lib/auth`: auth context, redirect helpers, token/session handling

## Documentation Map

- Frontend-specific notes: [frontend/README.md](frontend/README.md)
- Deployment runbook: [DEPLOYMENT.md](DEPLOYMENT.md)
- Contribution guide: [CONTRIBUTING.md](CONTRIBUTING.md)

## Verification

Run what applies before you call a change complete:

```bash
# Backend
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy
uv run pytest

# Frontend
pnpm --prefix frontend lint
pnpm --prefix frontend typecheck
pnpm --prefix frontend test
pnpm --prefix frontend build
```
