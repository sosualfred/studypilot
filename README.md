# StudyPilot

A personal AI study companion. It captures deadlines from photos, PDFs, pasted text and ICS feeds, plans study time around Google Calendar, ingests course materials, generates verified practice, grades attempts against the real grading scheme, tracks topic mastery and recommends what to study next.

v1 is single-user. Every table carries `user_id`, so multi-user later is a policy change, not a migration.

## Stack

- Backend: Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2, DBOS Transact
- AI: Pydantic AI. Anthropic Claude for generation, extraction, grading and tutoring; OpenAI as the cross-provider verifier; local FastEmbed embeddings
- Database: PostgreSQL 17 with pgvector
- Frontend: React 19, Vite, TypeScript, TanStack Router and Query, shadcn/ui, Tailwind
- Deploy: Docker Compose on Dokploy behind Traefik

## Quick start

Needs [uv](https://docs.astral.sh/uv/), Node 24 with pnpm (`corepack enable`), Docker and [just](https://just.systems).

```sh
just setup   # creates .env, installs deps, starts Postgres (port 5433) and MinIO, runs migrations
just dev     # API on :8000, worker, Vite dev server
```

Then fill in `.env` (Google OAuth client, Anthropic and OpenAI keys). Every variable is listed in `docs/ARCHITECTURE.md` under Configuration.

## Commands

| Command | Does |
|---|---|
| `just test` | Backend and web tests. No network, no real LLM calls. |
| `just lint` / `just fmt` | ruff, import-linter, eslint, prettier |
| `just typecheck` | pyright and tsc |
| `just migrate` | Apply migrations |
| `just gen-client` | Regenerate the TypeScript API client |
| `just evals [suite]` | Eval suites against real models (needs API keys) |

`just --list` shows the rest.

## Layout

```
backend/            FastAPI app, worker, migrations, evals
web/                React SPA
packages/api-client generated TypeScript client
infra/              compose files, Dockerfiles, backups (see infra/README.md to deploy)
docs/               specs, the source of truth
```

## Docs

Start with `docs/PRD.md` for the why and `docs/IMPLEMENTATION_PLAN.md` for progress. `CLAUDE.md` has the working rules.
