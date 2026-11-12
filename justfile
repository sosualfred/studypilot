# StudyPilot commands (keep CLAUDE.md "Commands" in sync).
# Prerequisites: uv, Node 24 + pnpm (corepack enable), Docker, just.

set dotenv-load := true

compose := "docker compose -f infra/compose.dev.yml"

default:
    @just --list

# Install Python and Node deps, start dev Postgres and MinIO, run migrations, install git hooks
setup: env
    cd backend && uv sync
    pnpm install
    just up
    just migrate
    command -v pre-commit >/dev/null || uv tool install pre-commit
    pre-commit install

# Start dev Postgres and MinIO (the bucket one-shot is not awaited: `--wait` fails on exited containers)
up:
    {{ compose }} up -d --wait postgres minio
    {{ compose }} up -d minio-init

# Stop dev services (data volumes are kept)
down:
    {{ compose }} down

# Run API (reload), worker, and Vite dev server
dev: up
    #!/usr/bin/env bash
    trap 'trap - INT TERM HUP EXIT; kill 0' INT TERM HUP EXIT
    (cd backend && exec uv run uvicorn studypilot.api.app:create_app --factory --reload --reload-dir src --timeout-graceful-shutdown 1 --port 8000) &
    (cd backend && exec uv run python -m studypilot.worker) &
    (cd web && exec pnpm dev) &
    wait

# Backend and web tests. No network, no real LLM calls.
test:
    cd backend && uv run pytest
    pnpm -r test

# ruff, import-linter, eslint, prettier
lint:
    cd backend && uv run ruff check . && uv run ruff format --check . && uv run lint-imports
    pnpm -r lint
    pnpm exec prettier --check web packages/api-client

# Auto-fix lint and formatting
fmt:
    cd backend && uv run ruff check --fix . && uv run ruff format .
    pnpm -r lint --fix
    pnpm exec prettier --write web packages/api-client

# pyright on backend, tsc on web (and the extension once it exists)
typecheck:
    cd backend && uv run pyright
    pnpm -r typecheck

# alembic upgrade head
migrate:
    cd backend && uv run alembic upgrade head

# New Alembic revision: `just migration name=add_users` (review autogenerate output by hand)
[positional-arguments]
migration name:
    cd backend && uv run alembic revision --autogenerate -m "${1#name=}"

# Export OpenAPI and regenerate packages/api-client
gen-client:
    cd backend && uv run python -c 'import json; from studypilot.api.app import create_app; print(json.dumps(create_app().openapi(), indent=2))' > ../packages/api-client/openapi.json
    pnpm --filter @studypilot/api-client generate

# Run pydantic-evals suites against real models (needs API keys): `just evals deadline_extraction`
evals suite="":
    cd backend && uv run python -m evals {{ suite }}

# Sync private eval data (backend/evals/data) with evals/data/ in the SP_S3_* bucket (R2 for backups)
evals-sync:
    cd backend && uv run python -m evals.sync

# Rebuild a projection from the event log: `just replay projection=mastery user=<id>` (MVP)
replay *args:
    cd backend && uv run python -m studypilot.worker.replay {{ args }}

# Re-encrypt stored secrets with the active key ID
rotate-keys:
    cd backend && uv run python -m studypilot.worker.rotate_keys

# Create .env from .env.example with a fresh dev encryption key (never overwrites)
[private]
env:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -f .env ] && exit 0
    key=$(openssl rand -base64 32)
    sed "s|^SP_ENC_KEYS=.*|SP_ENC_KEYS='{\"k1\":\"$key\"}'|" .env.example > .env
    echo "Created .env with a fresh dev encryption key."
