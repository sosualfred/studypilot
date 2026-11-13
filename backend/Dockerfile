# syntax=docker/dockerfile:1
# Backend images (ARCHITECTURE.md 13): `--target api` or `--target worker`. The migrate one-shot
# runs the api image with `alembic upgrade head`. Base images are pinned by digest (AUTH_SECURITY.md
# 17); the project is installed editable from /app/src, so config/ and prompt paths match dev.
ARG PYTHON=python:3.12-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv

FROM ${PYTHON} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev

FROM ${PYTHON} AS base
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && install -d -o app /models
WORKDIR /app
COPY --from=build /app/.venv ./.venv
COPY src ./src
COPY config ./config
COPY migrations ./migrations
COPY alembic.ini ./
# The root filesystem is read-only at run time, so compile the app's bytecode now.
RUN python -m compileall -q src migrations
# Models download on first use into the `models` volume at /models, which a new volume creates
# owned by app: Docling's and the tokenizer's under HF_HOME, FastEmbed's under SP_FASTEMBED_CACHE
# (default /models/fastembed). The worker parses and embeds; the api embeds search queries.
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HF_HOME=/models/huggingface
USER 10001

FROM base AS api
EXPOSE 8000
# Traefik is the only client; a short graceful shutdown cuts open SSE streams, which reconnect.
CMD ["uvicorn", "studypilot.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "2", "--proxy-headers", "--forwarded-allow-ips", "*", \
     "--timeout-graceful-shutdown", "5", "--no-server-header"]

FROM base AS worker
# glibc gives each thread its own malloc arena, which keeps what Docling's and torch's threads
# free; two cut a parse's peak.
ENV MALLOC_ARENA_MAX=2
CMD ["python", "-m", "studypilot.worker"]
