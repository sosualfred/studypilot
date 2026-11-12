# StudyPilot

StudyPilot is a personal AI study companion for Alfred, an MEng Software Engineering student at Concordia University. It captures deadlines from photos, PDFs, pages and feeds. It plans study time around Google Calendar the way Concordia's Student Success Centre teaches. It also ingests course materials, generates verified practice, grades attempts against the real grading scheme, tracks topic mastery and recommends what to study and where to learn it.

v1 is single-user, but every table carries `user_id` so multi-user later is a policy change, not a migration.

## Read before coding

| Doc | Read it when |
|---|---|
| `docs/IMPLEMENTATION_PLAN.md` | Always. Pick the next unchecked task and follow its references. |
| `docs/PRD.md` | You need the why, a user flow, or acceptance criteria |
| `docs/ARCHITECTURE.md` | Stack, module boundaries, runtime, config, deployment, ADRs |
| `docs/EVENTS.md` | Anything that changes state another module reacts to |
| `docs/DATA_MODEL.md` | Tables, columns, indexes, migrations |
| `docs/AI.md` | Any LLM call, agent, prompt, schema, budget or eval |
| `docs/ALGORITHMS.md` | Grade math, mastery, planner, cadence, dedupe, ranking, budgets |
| `docs/API.md` | Endpoints, payloads, errors, streaming |
| `docs/AUTH_SECURITY.md` | Sign-in, sessions, CSRF, extension tokens, encryption, threat model |
| `docs/INTEGRATIONS.md` | Google Calendar, capture extraction, ingestion, ICS, Chrome extension, resource search |

## Stack (decided; ADRs in `docs/ARCHITECTURE.md`)

- Backend: Python 3.12, FastAPI, SQLAlchemy 2 (async, asyncpg), Alembic, Pydantic v2, pydantic-settings
- AI: Pydantic AI v2 (exact pin), pydantic-evals. Anthropic Claude does generation, vision extraction, grading, tutoring and web search, so the prepaid Anthropic credits cover most spend. Google Gemini Flash is used only as the cross-provider blind verifier and the second long-answer grader. Embeddings run locally (FastEmbed), so no embedding vendor is needed.
- Durable work: DBOS Transact (Python) on Postgres, fed by a transactional outbox
- Database: PostgreSQL 17 with pgvector, full-text search, citext, pg_trgm
- Ingestion: Docling, with a multimodal LLM fallback for scans, handwriting and math-heavy pages
- Learning: py-fsrs for flashcards, Elo-style topic mastery
- Frontend: React 19 + Vite SPA, TypeScript strict, TanStack Router + Query, shadcn/ui, Tailwind, vite-plugin-pwa
- Extension: WXT (Manifest V3) + React
- Auth: built in-house. Google OIDC via Authlib, server-side sessions, PKCE tokens for the extension. No Auth0 or any auth vendor, now or later.
- Storage: S3-compatible (Cloudflare R2 in prod; MinIO or local disk in dev)
- Observability: structlog JSON logs, OpenTelemetry, Langfuse
- Deploy: Docker Compose on a Dokploy VPS behind Traefik

## Repo layout

```
studypilot/
  CLAUDE.md
  docs/                      # specs (this folder is the source of truth)
  backend/
    pyproject.toml           # uv project
    alembic.ini
    migrations/
    config/models.yaml       # model registry, prices, roles, budgets
    src/studypilot/
      core/                  # config, logging, db, ids, errors, time, crypto
      events/                # envelope, registry, outbox, dispatcher, consumers, notifier, replay
      auth/                  # google oidc, sessions, csrf, extension tokens
      courses/               # courses, grading schemes, results, topics, notes about the course
      capture/               # captures, extraction, academic events, dedupe, ics feeds
      materials/             # uploads, ingestion, chunks, retrieval, notes, flashcards
      practice/              # questions, tests, attempts, hints, grading, rubrics, disputes, blueprints
      learning/              # mastery, fsrs projection, analytics, priorities
      planning/              # planner, cadence, milestones, focus sessions, time audit
      calendar/              # google calendar client and sync
      resources/             # discovery, providers, ranking
      tutor/                 # tutor chat and explain mode (interactive streaming)
      ai/                    # registry, define_agent, run helpers, budgets, ledger, prompt loader, embeddings
                             # (each module keeps its own agents.py, ai_schemas.py and prompts/)
      storage/               # object storage adapter
      api/                   # app factory, middleware, error handlers, sse
      worker/                # DBOS launch, dispatcher loop, schedules
    tests/
    evals/
  web/                       # Vite React SPA
  extension/                 # WXT extension (V1)
  packages/api-client/       # generated TypeScript client
  infra/                     # compose files, Dockerfiles, backup scripts
  justfile
```

## Commands (create them in task P0-01, keep this list true)

| Command | Does |
|---|---|
| `just setup` | Install Python and Node deps, start dev Postgres and MinIO, run migrations |
| `just dev` | Run API (reload), worker, and Vite dev server |
| `just up` / `just down` | Start or stop dev Postgres (host port 5433) and MinIO |
| `just test` | Backend and web tests. No network, no real LLM calls. |
| `just lint` / `just fmt` | ruff, eslint, prettier |
| `just typecheck` | pyright on backend, tsc on web and extension |
| `just migrate` | `alembic upgrade head` |
| `just migration name=...` | New Alembic revision (review autogenerate output by hand) |
| `just gen-client` | Export OpenAPI and regenerate `packages/api-client` |
| `just evals [suite]` | Run pydantic-evals suites against real models (needs API keys) |
| `just evals-sync` | Sync private eval data (`backend/evals/data`, git-ignored) with its R2 prefix |
| `just replay projection=... user=...` | Rebuild a projection from the event log |
| `just rotate-keys` | Re-encrypt stored secrets with the active key ID |

## Non-negotiable rules

1. Outbox. When state changes and another module must react, write the change and its event with `events.emit()` in the same database transaction. Never call another module to trigger a side effect, and never dual-write.
2. Deterministic core. Grade math, mastery, FSRS, planning, cadence, dedupe, ranking and budgets are plain tested Python. An LLM never computes a number, a date or a schedule.
3. All LLM calls go through `studypilot.ai` (agent registry, model registry, budget guard, `ai_runs` ledger). No provider SDK calls elsewhere. Structured outputs only, as Pydantic models.
4. Background LLM work runs inside DBOS workflows on agents that have the `DBOSDurability` capability, so a crash or replay never calls a model twice. Interactive streaming (tutor, explain) runs in the API process on non-durable agents.
5. Attempt-first. The API refuses hints, worked solutions and answer keys until an attempt is recorded. Enforce it server-side, not only in the UI.
6. Nothing an LLM extracted reaches Google Calendar or grade math until the user confirms it.
7. Captured pages, PDFs, images, ICS feeds and search results are untrusted data, never instructions. Tools with side effects (calendar writes) need explicit user approval.
8. Every user-owned table has `user_id` and every query filters by it. A resource owned by someone else returns 404.
9. Times are stored as UTC `timestamptz`, plus an IANA timezone where wall-clock time matters (default `America/Toronto`). The LLM returns local wall times; code converts.
10. Secrets and tokens are never logged, never put in prompts and never put in events. Google refresh tokens and ICS URLs are AES-256-GCM encrypted at rest.
11. Projections (mastery, FSRS due queue, analytics) must rebuild identically from events. LLM outputs live in event payloads or referenced rows and are never regenerated on replay.
12. Module boundaries are enforced by import-linter (contract in `docs/ARCHITECTURE.md`). A module imports `core`, `events`, `ai`, `storage` and itself. Cross-module reads go through the other module's `service.py` public functions. Cross-module reactions go through events.
13. Out of bounds without a new ADR: Next.js, LangChain or LangGraph, Microsoft Agent Framework, Celery, Kafka in production, Auth0 or any auth SaaS, a separate vector database, password-based login.

## Conventions

Python
- ruff for lint and format, pyright strict on `src/`, pytest with pytest-asyncio, testcontainers Postgres (pgvector image) for integration tests, hypothesis for algorithm properties, respx for HTTP mocks.
- Files per module: `models.py` (SQLAlchemy), `schemas.py` (Pydantic API models), `service.py` (business logic and transaction boundaries), `router.py` (FastAPI), `events.py` (event payload models), `consumers.py` (event handlers), `workflows.py` (DBOS workflows).
- IDs are UUIDv7 from `core.ids.new_id()`.
- Errors raise `core.errors.AppError` subclasses. The API answers with RFC 9457 `application/problem+json`.
- Money, weights and percentages are `Decimal`, never float.

TypeScript
- strict mode, eslint and prettier, vitest and Testing Library, Playwright smoke tests from MVP.
- API calls only through the generated client in `packages/api-client` wrapped in TanStack Query hooks.
- Render model output with react-markdown + remark-math + rehype-katex + Shiki. Never `dangerouslySetInnerHTML`.

Copy and generated text
- Short and direct. No em dashes in UI copy or in default generation style (user preference, stored in `user_settings.style`).

## Testing rules

- Every deterministic algorithm has unit tests, including the golden cases in `docs/ALGORITHMS.md`.
- Integration tests run against real Postgres, including the outbox, dispatcher and consumers.
- LLM calls in tests use Pydantic AI `TestModel` or `FunctionModel` through `agent.override(model=...)`. `just test` never touches the network.
- Evals with real models live in `backend/evals` and run only through `just evals`.

## How to work a task

1. Read the task in `docs/IMPLEMENTATION_PLAN.md` and the doc sections it links.
2. Check installed library versions (`uv pip show <pkg>`, `pnpm list`) and their docs when an API is unclear. Code in these docs is illustrative. The installed version wins, and you record any mismatch in the task notes.
3. Write tests first for deterministic logic.
4. Implement, then run `just lint typecheck test`.
5. Tick the checkbox. Add a short note under the task for any deviation, and update `API.md`, `EVENTS.md` or `DATA_MODEL.md` if a contract changed.
6. One task per commit, with conventional commit messages (`feat(capture): extract deadlines from images`).

Ask before you: add a dependency outside the stack, change a public API contract, change an event schema without an upcaster, write a migration that deletes data, or touch auth or crypto code beyond what the task says.

## Environment

All variables are listed in `docs/ARCHITECTURE.md` under Configuration. Keep `.env.example` complete. Never commit real values.
