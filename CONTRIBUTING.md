# Contributing to IdeaGo

This guide describes how to contribute to IdeaGo on `main` (and the standalone `skill` branch).

## Branch Model

- `main`: unified web application (FastAPI + React/Vite, supporting full Supabase auth/persistence/quota/admin in production and local `FileCache` fallback in development)
- `skill`: standalone zero-dependency Agent Skill (`skills/ideago/`), maintained independently without merging into `main`

## Before You Edit

Read the current project standards first:

- `AGENTS.md` (`CLAUDE.md` points to `@AGENTS.md`)
- `docs/architecture/README.md` and `docs/architecture/decisions.md`

## Local Setup

```bash
git clone https://github.com/Tendo33/ideago.git
cd ideago
uv sync
pnpm --prefix frontend install
uv run pre-commit install
```

Create env files:

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env
```

## Coding Standards

- Keep functions small, typed, and testable.
- Do not bypass explicit report contracts with ad hoc dict payloads.
- Keep `pipeline/merger.py` limited to deterministic competitor dedupe.
- Keep whitespace and recommendation synthesis in `pipeline/aggregator.py`.
- Preserve the decision-first report ordering.
- Respect backend package layering (ADR-005), the Supabase gateway (ADR-001), the Agent Reach Cloud gateway (ADR-008), and frontend module layering (ADR-004).
- Do not expose pricing UI or upgrade CTAs unless the task explicitly restores billing discovery.

## Running The App

Backend:

```bash
uv run uvicorn ideago.api.app:create_app --factory --reload --port 8000
```

Frontend:

```bash
pnpm --prefix frontend dev
```

Single-process:

```bash
pnpm --prefix frontend build
uv run python -m ideago
```

## Verification

Run the checks that match your change:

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

## Documentation Hygiene

Keep these aligned when conventions change:

- `AGENTS.md`
- `docs/architecture/`
- `README.md`
- `README_CN.md`
- `DEPLOYMENT.md`
- `frontend/README.md`
