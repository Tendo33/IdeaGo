<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-light.svg">
  <img alt="IdeaGo" src="docs/assets/hero-light.svg" width="100%">
</picture>

<br/>

<p><strong>Decision-first source intelligence that turns a rough startup idea into an evidence-backed validation report.</strong></p>

<p>
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/Release-v0.3.9-6366F1?style=flat-square&labelColor=18181B" alt="Release v0.3.9" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-27272A?style=flat-square&labelColor=18181B&logo=python&logoColor=E4E4E7" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/FastAPI-0.141%2B-27272A?style=flat-square&labelColor=18181B&logo=fastapi&logoColor=E4E4E7" alt="FastAPI 0.141+" />
  <img src="https://img.shields.io/badge/React-19-27272A?style=flat-square&labelColor=18181B&logo=react&logoColor=E4E4E7" alt="React 19" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-3F3F46?style=flat-square&labelColor=18181B" alt="License: MIT" /></a>
</p>

<p>
  <a href="#capabilities">Capabilities</a> &nbsp;&middot;&nbsp;
  <a href="#walkthrough">Walkthrough</a> &nbsp;&middot;&nbsp;
  <a href="#quick-start">Quick Start</a> &nbsp;&middot;&nbsp;
  <a href="#architecture">Architecture</a> &nbsp;&middot;&nbsp;
  <a href="#reference">Reference</a> &nbsp;&middot;&nbsp;
  <a href="DEPLOYMENT.md">Deployment</a>
</p>

<sub><strong>English</strong> &nbsp;·&nbsp; <a href="README_CN.md">简体中文</a></sub>

</div>

<br/>

> [!NOTE]
> This README describes the `main` branch — the anonymous, personal-deployment edition of IdeaGo. It runs the same Source Intelligence V2 analysis engine as `saas`, while intentionally excluding login, user profiles, Supabase, admin APIs, and billing/pricing UI. Switch to the `saas` branch if you need the hosted commercial product.

## Capabilities

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>01 · Decision-First Report Contract</h3>
      Every report follows an explicit eight-section sequence — <code>recommendation</code>, <code>why-now</code>, <code>pain</code>, <code>commercial</code>, <code>whitespace</code>, <code>competitors</code>, <code>evidence</code>, and <code>confidence</code> — aligned one-to-one with <code>SectionNav</code>.
    </td>
    <td width="50%" valign="top">
      <h3>02 · Six-Source Live Intelligence</h3>
      Queries six complementary platforms with fixed analytical roles: Tavily, Reddit, GitHub, Hacker News, App Store, and Product Hunt, orchestrated per app-type profile.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>03 · Streaming SSE With Fallback</h3>
      Idea submission transitions through a transient <code>/reports/new</code> handoff and streams stage progress over SSE, automatically falling back to <code>/api/v1/reports/{id}/status</code> if reconnects exhaust.
    </td>
    <td width="50%" valign="top">
      <h3>04 · Zero-Account Local Persistence</h3>
      Generates a stable anonymous <code>X-Session-Id</code> in the browser, persists report history in a local file cache, checkpoints LangGraph state in SQLite, and exports clean Markdown.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>05 · Evidence Attribution &amp; Trust Warnings</h3>
      Every pain signal, commercial indicator, and competitor entry carries its source platform, while the evidence panel flags conclusions supported by only a single source.
    </td>
    <td width="50%" valign="top">
      <h3>06 · Built-In Runtime Safeguards</h3>
      Keeps production <code>backtrace</code> and <code>diagnose</code> disabled by default, sets a baseline <code>Content-Security-Policy</code>, and isolates <code>/reports*</code> rate limits across read, status, stream, and mutation buckets.
    </td>
  </tr>
</table>

## Walkthrough

Real screenshots from a running analysis of *"an AI tool that summarises meeting notes"*:

### Landing & Idea Intake

Describe a product idea in one box while recent local research sits alongside with competitor counts.

![IdeaGo landing page with the idea input and recent research list](docs/assets/screenshots/landing.webp)

### Real-Time Research Pipeline

Progress streams stage by stage through intent parsing, query planning, platform adaptation, multi-source retrieval, extraction, aggregation, and report assembly.

![The research pipeline progress view](docs/assets/screenshots/pipeline.webp)

### Decision Summary

Reports open with a recommendation, why-now framing, opportunity score, and signal counts before drilling into raw evidence.

![The decision summary: recommendation, opportunity score, pain and commercial signal counts](docs/assets/screenshots/decision.webp)

### Evidence-Backed Landscape

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/screenshots/pain.webp" alt="Pain signals with intensity and frequency per item, each linked to a source" width="100%" />
      <p align="center"><sub><strong>Pain Signals</strong> — Intensity, frequency, and source attribution</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/screenshots/commercial.webp" alt="Commercial signals with intent scores and what each one implies" width="100%" />
      <p align="center"><sub><strong>Commercial Signals</strong> — Buying intent scores and implications</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/screenshots/competitors.webp" alt="The competitor table filtered by source platform, with strengths and gaps per competitor" width="100%" />
      <p align="center"><sub><strong>Competitors</strong> — Filterable by source platform with strengths and gaps</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/screenshots/evidence.webp" alt="Evidence highlights with trust metadata and trust warnings" width="100%" />
      <p align="center"><sub><strong>Evidence &amp; Trust</strong> — Source highlights and single-source warnings</sub></p>
    </td>
  </tr>
</table>

## Quick Start

### Prerequisites

- **Python 3.10+** & [uv](https://github.com/astral-sh/uv)
- **Node.js 20+** & `pnpm`
- **Minimum required key**: `OPENAI_API_KEY`
- **Optional keys for broader coverage**: `TAVILY_API_KEY`, `GITHUB_TOKEN`, `PRODUCTHUNT_DEV_TOKEN`, `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`

> [!IMPORTANT]
> Frontend package management on `main` is `pnpm` only — do not run `npm install` or commit npm lockfiles. Public read-only Reddit fallback is enabled by default on `main` even without OAuth credentials.

### Install & Configure

```bash
uv sync --all-extras
pnpm --prefix frontend install

cp .env.example .env
cp frontend/.env.example frontend/.env
```

Set `OPENAI_API_KEY` in `.env` (plus any optional source tokens). No extra frontend environment variables are required for anonymous session identity or SSE recovery.

### Development Mode

```bash
# Terminal 1 — FastAPI backend (http://localhost:8000/api/v1/health)
uv run uvicorn ideago.api.app:create_app --factory --reload --port 8000

# Terminal 2 — Vite frontend (http://localhost:5173)
pnpm --prefix frontend dev
```

### Single-Process Local Run

```bash
pnpm --prefix frontend build
uv run python -m ideago
```

Open [http://localhost:8000](http://localhost:8000).

### Docker Compose

`main` ships with a `docker-compose.yml` pulling prebuilt multi-arch images (`linux/amd64`, `linux/arm64`) from GHCR (`ghcr.io/tendo33/ideago`):

```bash
docker compose pull
docker compose up -d
```

> [!TIP]
> `latest` tracks `main`. Pin a release or commit with `IMAGE_TAG=0.3.9 docker compose up -d` or `IMAGE_TAG=sha-abc1234 docker compose up -d`. To build locally from source instead, run `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.

## Architecture

IdeaGo executes an explicit Source Intelligence V2 pipeline backed by LangGraph:

`intent_parser -> query_planning_rewriting -> platform_adaptation -> sources -> extractor -> aggregator`

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'primaryColor': '#18181B', 'primaryTextColor': '#F4F4F5', 'primaryBorderColor': '#3F3F46', 'lineColor': '#71717A', 'secondaryColor': '#27272A', 'tertiaryColor': '#09090B', 'fontFamily': 'ui-sans-serif, system-ui, sans-serif'}}}%%
flowchart TD
    A["User Idea"] --> B["POST /api/v1/analyze"]
    B --> C["LangGraph Engine"]
    C --> D["Intent Parsing"]
    D --> E["Query Planning + Rewriting"]
    E --> F["Platform Adaptation"]
    F --> G{"Local Cache Hit?"}
    G -->|Yes| H["Return Persisted Report"]
    G -->|No| I["Fetch Six Live Sources"]
    I --> J["Extract Structured Signals"]
    J --> K["Aggregate Findings"]
    K --> L["Assemble Decision-First Report"]
    L --> M["Persist Report + Runtime Status"]
    M --> N["History / Detail / Export"]
    C -.-> O["SSE Progress Stream"]

    classDef surface fill:#18181B,stroke:#3F3F46,color:#F4F4F5,stroke-width:1.2px
    classDef accent fill:#6366F1,stroke:#6366F1,color:#FFFFFF,stroke-width:1.2px
    class A,B,D,E,F,G,H,I,J,K,M,N,O surface
    class C,L accent
```

### Fixed Source Roles

| Source | Primary Signal Role |
| --- | --- |
| **Tavily** | Broad web recall and market discovery |
| **Reddit** | User pain language and tool migration threads |
| **GitHub** | Open-source maturity and ecosystem traction |
| **Hacker News** | Builder sentiment and technical critique |
| **App Store** | Review-cluster pain points for mobile workflows |
| **Product Hunt** | Launch positioning and early-adopter framing |

## Reference

<details>
<summary><strong>Public API, Routes &amp; Request Behavior</strong></summary>

### Active Routes (`main`)

- `/` — Landing page and idea intake
- `/reports` — Local report history
- `/reports/:id` — Report detail and Markdown export (submissions first pass through transient `/reports/new` before a persisted report id exists)

### Public API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/v1/analyze` | Start a new idea analysis |
| `GET` | `/api/v1/reports` | List locally persisted reports |
| `GET` | `/api/v1/reports/{id}` | Fetch a completed report |
| `GET` | `/api/v1/reports/{id}/status` | Poll execution status (SSE fallback) |
| `GET` | `/api/v1/reports/{id}/stream` | Stream real-time stage progress via SSE |
| `GET` | `/api/v1/reports/{id}/export` | Export report as Markdown |
| `DELETE` | `/api/v1/reports/{id}` | Delete a persisted report |
| `DELETE` | `/api/v1/reports/{id}/cancel` | Cancel an in-flight analysis |
| `GET` | `/api/v1/health` | Service health check |

### Anonymous Request &amp; Validation Rules

- Mutating requests require `X-Requested-With`.
- Report reads, status checks, SSE streams, and exports attach an auto-generated `X-Session-Id`.
- Rate limiting on `/reports*` is bucketed separately for read, status, stream, and mutation requests.
- Query validation collapses whitespace and requires at least 4 meaningful alphanumeric characters including at least one letter.
- `main` does not expose auth, billing, profile, pricing, or admin endpoints.

</details>

<details>
<summary><strong>Environment Variables &amp; Configuration</strong></summary>

### Core Backend Settings (`.env`)

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Required LLM API key |
| `OPENAI_MODEL` | Chat model identifier (default: `gpt-4o-mini`) |
| `TAVILY_API_KEY` | Optional Tavily search key for broad web recall |
| `GITHUB_TOKEN` | Optional GitHub token for higher rate limits |
| `PRODUCTHUNT_DEV_TOKEN` | Optional Product Hunt developer token |
| `CACHE_DIR` | Local report cache directory (default: `.cache/ideago`) |
| `ANONYMOUS_CACHE_TTL_HOURS` | Cache expiration window in hours (default: `24`) |
| `FILE_CACHE_MAX_ENTRIES` | Maximum persisted report entries (default: `500`) |
| `LANGGRAPH_CHECKPOINT_DB_PATH` | SQLite checkpoint path (default: `.cache/ideago/langgraph-checkpoints.db`) |
| `RATE_LIMIT_ANALYZE_MAX` / `RATE_LIMIT_ANALYZE_WINDOW_SECONDS` | Analysis endpoint throttle budget (default: `10` / `60s`) |
| `RATE_LIMIT_REPORTS_MAX` / `RATE_LIMIT_REPORTS_WINDOW_SECONDS` | Reports endpoint throttle budget (default: `60` / `60s`) |
| `CORS_ALLOW_ORIGINS` | Allowed CORS origins (must be explicit in `production`) |

### Optional Reddit Settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `REDDIT_CLIENT_ID` | empty | Reddit OAuth client id |
| `REDDIT_CLIENT_SECRET` | empty | Reddit OAuth client secret |
| `REDDIT_ENABLE_PUBLIC_FALLBACK` | `true` | Allow public read-only fallback without OAuth |
| `REDDIT_PUBLIC_FALLBACK_LIMIT` | `10` | Maximum items fetched via public fallback |
| `REDDIT_PUBLIC_FALLBACK_DELAY_SECONDS` | `1.5` | Delay between public fallback requests |

### Frontend Settings (`frontend/.env`)

- `VITE_API_BASE_URL` — Leave empty for same-origin, or set a backend URL.
- `VITE_SENTRY_DSN` — Optional Sentry DSN.

</details>

<details>
<summary><strong>Project Structure, Branch Model &amp; Documentation Map</strong></summary>

### Directory Structure

```text
src/ideago/
├── api/            FastAPI app factory, routes, middleware, schemas
├── cache/          Local file-cache report persistence
├── config/         Pydantic runtime settings
├── models/         Domain models and report contracts
├── pipeline/       LangGraph orchestration, extraction, aggregation, assembly
└── sources/        Six data-source adapters (Tavily, Reddit, GitHub, HN, App Store, PH)

frontend/src/
├── app/            Router, shell, navbar, theme toggle, error boundary
├── features/home/  Landing page and idea intake
├── features/history/  Local report history
├── features/reports/  Report detail and live pipeline progress
├── lib/api/        Typed API client and SSE hook
├── lib/i18n/       Locale setup and translations
└── components/ui/  Shared UI primitives
```

### Branch Model

- `main`: anonymous / personal deployment line
- `saas`: hosted / commercial line built on top of `main`
- Sync direction: shared product work lands on `main`, and `saas` pulls from `main`; hosted-only runtime dependencies are never moved back into `main`.

### Documentation Map

- Trellis spec entrypoint: [.trellis/spec/README.md](.trellis/spec/README.md)
- Backend conventions: [.trellis/spec/backend/index.md](.trellis/spec/backend/index.md)
- Frontend conventions: [.trellis/spec/frontend/index.md](.trellis/spec/frontend/index.md)
- Settings &amp; logging: [.trellis/spec/backend/config-logging.md](.trellis/spec/backend/config-logging.md)
- Deployment runbook: [DEPLOYMENT.md](DEPLOYMENT.md)

</details>

<details>
<summary><strong>Verification Commands</strong></summary>

Run the checks matching your changed surface before marking work complete:

```bash
# Backend
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy src
uv run pytest

# Frontend
pnpm --prefix frontend lint
pnpm --prefix frontend typecheck
pnpm --prefix frontend test
pnpm --prefix frontend build
```

</details>

---

<p align="center">
  <sub>Released under the <a href="LICENSE">MIT License</a> &middot; Built by <a href="https://github.com/Tendo33">Tendo33</a></sub>
</p>
