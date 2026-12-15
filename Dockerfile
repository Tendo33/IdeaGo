FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend-build
WORKDIR /build
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN corepack enable && corepack prepare pnpm@10 --activate
RUN --mount=type=cache,id=pnpm-ideago,target=/pnpm/store \
    pnpm install --frozen-lockfile --store-dir=/pnpm/store
# Public config (Supabase, Turnstile, Sentry) is NOT baked in here — the SPA
# fetches it from GET /api/v1/config at startup, so one image serves any
# deployment. Only VITE_API_BASE_URL can still be a build input, because it is
# needed to locate that endpoint; leave it empty for same-origin deployments,
# which is the default for this image.
ARG VITE_API_BASE_URL=""
COPY frontend/ .
RUN export VITE_API_BASE_URL="${VITE_API_BASE_URL}" \
    && pnpm build

FROM python:3.13-slim AS python-build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock LICENSE README.md ./
RUN --mount=type=cache,id=uv-ideago,target=/root/.cache/uv \
    uv sync --no-dev --frozen --no-install-project
COPY src/ src/
RUN --mount=type=cache,id=uv-ideago,target=/root/.cache/uv \
    uv sync --no-dev --frozen

FROM python:3.13-slim
WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd -r appuser && useradd -r -g appuser -d /app appuser

COPY --from=python-build --chown=appuser:appuser /app/.venv /app/.venv
COPY --from=python-build --chown=appuser:appuser /app/src /app/src
COPY --from=frontend-build --chown=appuser:appuser /build/dist /app/frontend/dist

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN sed -i 's/\r//' /usr/local/bin/docker-entrypoint.sh \
    && chmod +x /usr/local/bin/docker-entrypoint.sh \
    && mkdir -p .cache/ideago \
    && chown appuser:appuser /app /app/frontend \
    && chown -R appuser:appuser /app/.cache

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f\"http://localhost:{os.getenv('PORT', '8000')}/api/v1/health\")" || exit 1

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "-m", "ideago"]
