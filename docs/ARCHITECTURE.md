# Architecture

## 1. Overview

```mermaid
flowchart TB
  SPA["React SPA / PWA"] -->|"session cookie, SSE, chat stream"| API
  subgraph VPS["Dokploy VPS behind Traefik"]
    WEB["web: nginx serving the SPA"]
    API["api: FastAPI"]
    WK["worker: DBOS dispatcher and workflows"]
    PG[("Postgres 17: app data, vectors, FTS, outbox, DBOS state")]
  end
  SPA --> WEB
  API --> PG
  WK --> PG
  API --> R2[("Cloudflare R2")]
  WK --> R2
  WK --> ANT["Anthropic API: Claude"]
  API --> ANT
  WK --> OAI["OpenAI API: verifier"]
  WK --> GCAL["Google Calendar API"]
  WK --> YT["YouTube Data API (V1)"]
  API --> GOOG["Google OIDC"]
  API -.->|OTLP| LF["Langfuse"]
  WK -.->|OTLP| LF
```

One Python codebase runs as two processes. `api` serves HTTP, SSE and interactive AI streaming. `worker` runs the outbox dispatcher and every durable workflow. Postgres is the only stateful service you operate.

## 2. Principles

1. Modular monolith. Domain modules own their tables and talk through events or narrow service functions.
2. Postgres is the single source of truth for relational data, vectors, full-text search, the outbox and DBOS workflow state.
3. Orchestration inside a pipeline (DBOS workflow), choreography between modules (outbox events).
4. Deterministic core. LLMs do language tasks with structured outputs. Code does every number, date and schedule.
5. Confirm before side effects. Extracted data and calendar writes wait for the user.
6. Least privilege: Google scopes, database roles, container capabilities.
7. Replayable: projections rebuild from events without calling any model.

## 3. Stack and version policy

Pin exact versions in `uv.lock` and `pnpm-lock.yaml`. Renovate opens weekly update PRs. Pydantic AI, DBOS and Docling upgrades merge only when evals stay green.

| Layer | Choice | Notes |
|---|---|---|
| Language | Python 3.12 | |
| API | FastAPI + Uvicorn | App factory `studypilot.api.app:create_app` |
| ORM and migrations | SQLAlchemy 2 (async, asyncpg) + Alembic | Typed `Mapped[...]` models |
| Validation and settings | Pydantic v2, pydantic-settings | |
| AI | `pydantic-ai-slim[anthropic,dbos,google,openai]` v2.x, exact pin | v2.67.0 was current on 2026-11-10. Durability uses the `DBOSDurability` capability; `DBOSAgent` is deprecated and goes away in v3. |
| Evals | pydantic-evals (same version as Pydantic AI) | |
| Durable execution | DBOS Transact (Python), exact pin | System database is a separate Postgres database on the same server |
| Database | PostgreSQL 17 (`pgvector/pgvector:pg17`) | Extensions: `vector`, `citext`, `pg_trgm` |
| Embeddings | FastEmbed, `BAAI/bge-base-en-v1.5` (768 dims), CPU | Local; no vendor. Swap to `intfloat/multilingual-e5-base` (also 768) if French materials appear, then re-embed. |
| Documents | Docling, pypdfium2, Pillow + pillow-heif, filetype | Docling runs only in the worker |
| Spaced repetition | py-fsrs 6.x | |
| Auth | Authlib (OIDC client and JOSE), cryptography (AES-GCM) | In-house; see `AUTH_SECURITY.md` |
| HTTP | httpx; respx in tests | |
| Calendar feeds | icalendar (V1) | |
| Logs and traces | structlog, OpenTelemetry SDK, OTLP exporter | Langfuse Cloud first |
| Frontend | React 19, Vite, TypeScript 5 strict, TanStack Router + Query, Tailwind v4, shadcn/ui | |
| Frontend extras | react-hook-form + zod, react-markdown + remark-math + rehype-katex + Shiki, Tiptap (the notes docs, ADR-016), Recharts (shadcn charts), Mermaid (V1), vite-plugin-pwa | |
| AI streaming UI | AI SDK v6 (`@ai-sdk/react` `useChat`) against Pydantic AI's `VercelAIAdapter` with `sdk_version=6` | Enables tool approval in the UI |
| API client | @hey-api/openapi-ts (TanStack Query plugin) | Generated into `packages/api-client` |
| Runtime | Node LTS, pnpm | |

## 4. Repository layout

```
studypilot/
  CLAUDE.md
  justfile
  pnpm-workspace.yaml          # web, packages/*
  .env.example
  docs/
  backend/
    pyproject.toml
    uv.lock
    alembic.ini
    migrations/
    config/
      models.yaml              # model registry, prices, roles, budgets
      institutions/concordia.yaml
    src/studypilot/
      core/                    # config.py logging.py db.py ids.py errors.py time.py crypto.py http.py
      events/                  # envelope.py registry.py outbox.py dispatcher.py consumers.py notifier.py replay.py
      ai/                      # registry.py agents.py run.py budget.py ledger.py prompts.py embeddings.py guardrails.py testing.py
      storage/                 # base.py s3.py local.py
      auth/                    # google.py sessions.py csrf.py crypto_store.py deps.py router.py models.py
      courses/                 # institutions, courses, grading, results, topics, instructor and convention notes, outline and graded-exam extraction
      capture/                 # captures, academic events, extraction, dedupe, ics
      materials/               # uploads, ingestion, chunks, retrieval, notes
      practice/                # questions, generation, verification, tests, attempts, hints, grading, rubrics, disputes, blueprints
      learning/                # mastery, flashcards and FSRS, priorities, analytics
      planning/                # planner, cadence, milestones, focus sessions, time audit, semester overview
      calendar/                # google client, mirror and sync workflows
      resources/               # discovery, providers, ranking
      tutor/                   # tutor chat, explain mode
      api/                     # app.py middleware.py errors.py sse.py routers.py
      worker/                  # __main__.py schedules.py
    tests/
      unit/  integration/  fixtures/
    evals/
      datasets/  suites/  reports/
  web/
    src/
      routes/                  # TanStack Router file routes
      features/                # capture, courses, practice, planning, learning, resources, tutor, settings
      components/ui/           # shadcn
      lib/                     # api.ts (client setup), sse.ts, csrf.ts, markdown.tsx, time.ts
  packages/api-client/         # generated, do not edit by hand
  infra/
    compose.dev.yml
    compose.prod.yml           # Dokploy
    nginx/web.conf
    backup/backup.sh  backup/restore.sh
    README.md
  .github/workflows/ci.yml
```

Each domain module has the same file layout: `models.py`, `schemas.py`, `service.py`, `router.py`, `events.py`, `consumers.py`, `workflows.py`, and where it uses AI, `agents.py`, `ai_schemas.py` and `prompts/<agent>.v<N>.md`. Agents live in the module that owns the feature. The `ai` package holds infrastructure only.

## 5. Backend modules

| Module | Owns tables | Emits | Consumes |
|---|---|---|---|
| `auth` | users, identities, sessions, oauth_states, oauth_credentials, audit_log, user_settings | CalendarConnected, CalendarDisconnected | none |
| `courses` | institution_profiles, courses, grade_components, assessment_results, topics, learning_objectives, instructor_notes, convention_notes, outline_extractions, graded_exam_extractions | CourseCreated, CourseUpdated, OutlineSubmitted, OutlineExtracted, OutlineConfirmed, GradingSchemeSet, TopicsUpdated, ResultRecorded, InstructorNoteAdded, ConventionNoteAdded, GradedExamSubmitted, GradedExamExtracted | OutlineSubmitted, GradedExamSubmitted, DisputeResolved |
| `capture` | captures, academic_events, ics_feeds | CaptureReceived, DeadlineCaptured, CaptureFailed, DeadlineConfirmed, DeadlineChanged, DeadlineCancelled, IcsFeedAdded, IcsFeedSynced | CaptureReceived, IcsFeedAdded, OutlineConfirmed |
| `materials` | materials, chunks, chunk_topics, notes | MaterialUploaded, MaterialIndexed, MaterialFailed, AssignmentSubmitted, ChunksTagged, NotesRequested, NotesGenerated, NotesFailed | MaterialUploaded, TopicsUpdated, NotesRequested |
| `practice` | questions, question_topics, tests, test_items, attempts, attempt_hints, grades, disputes, rubrics, rubric_anchors, test_blueprints | TestRequested, TestAssembled, QuestionReady, QuestionQuarantined, QuestionFlagged, AttemptSubmitted, HintUsed, ResponseGraded, GradeConfirmed, DisputeOpened, DisputeResolved, BlueprintDraftRequested, BlueprintCreated, RubricAnchorAdded | TestRequested, AttemptSubmitted, DisputeOpened, BlueprintDraftRequested, ConventionNoteAdded |
| `learning` | card_requests, flashcards, review_logs, mastery | CardsRequested, CardsCreated, CardsFailed, CardReviewed, MasteryChanged | CardsRequested, ResponseGraded, GradeConfirmed, ResultRecorded (CardReviewed is applied inline, section 9) |
| `planning` | plans, study_sessions, practice_cadences, milestones, focus_sessions | PlanRequested, PlanProposed, PlanApproved, SessionCompleted, SessionMissed, PracticeCadenceSet, PracticeSessionScheduled, MilestonesCreated, FocusSessionCompleted | PlanRequested, DeadlineConfirmed, DeadlineChanged, DeadlineCancelled, MasteryChanged, SessionCompleted, SessionMissed, SessionMoved, SessionCancelled, PracticeCadenceSet, FocusSessionCompleted |
| `calendar` | calendar_links | SessionMoved, SessionCancelled | CalendarConnected, CalendarDisconnected, DeadlineConfirmed, DeadlineChanged, DeadlineCancelled, PlanApproved, PracticeSessionScheduled, MilestonesCreated |
| `resources` | resources, resource_recommendations, trusted_domains | ResourceDiscoveryRequested, ResourceRecommended, ResourceSaved, ResourceRated | ResourceDiscoveryRequested, MasteryChanged (V1, capped auto-discovery) |
| `tutor` | tutor_conversations, tutor_messages | none (approved tool actions emit the owning module's events through its service) | none |
| `ai` | ai_runs, budgets, credit_balances | BudgetThresholdReached, BudgetExhausted | none |

Cross-module reads use the owning module's `service.py` (for example `materials.service.retrieve(...)`, `calendar.service.freebusy(...)`, `auth.service.google_access_token(...)`). A module never writes another module's tables.

Import rules (enforce with import-linter in `pyproject.toml`; check contract syntax against the installed version):

```toml
[tool.importlinter]
root_package = "studypilot"

[[tool.importlinter.contracts]]
name = "Layers"
type = "layers"
layers = [
  "studypilot.api | studypilot.worker",
  "studypilot.tutor : studypilot.resources : studypilot.planning : studypilot.calendar : studypilot.learning : studypilot.practice : studypilot.materials : studypilot.capture : studypilot.courses : studypilot.auth",
  "studypilot.ai | studypilot.storage",
  "studypilot.events",
  "studypilot.core",
]

[[tool.importlinter.contracts]]
name = "Domain modules only touch each other through service.py"
type = "forbidden"
source_modules = ["studypilot.courses", "studypilot.capture", "studypilot.materials", "studypilot.practice", "studypilot.learning", "studypilot.planning", "studypilot.calendar", "studypilot.resources", "studypilot.tutor"]
forbidden_modules = ["studypilot.*.models", "studypilot.*.workflows", "studypilot.*.consumers"]
allow_indirect_imports = true
# import-linter skips overlapping pairs, so a module may still import its own models.
```

`studypilot.*.consumers` also matches the framework module `studypilot.events.consumers`, so domain modules import the events API from the package: `from studypilot.events import consumer, load_event, emit, new_event`.

## 6. Runtime processes

| Process | Command | Responsibilities | Notes |
|---|---|---|---|
| `api` | `uvicorn studypilot.api.app:create_app --factory --workers 2` | REST, auth flows, SSE fan-out (Postgres LISTEN), interactive AI streaming (tutor, explain) | Never launches DBOS. Writes state and events only. |
| `worker` | `python -m studypilot.worker` | Imports every module's consumers and agents, calls `DBOS.launch()`, runs the dispatcher loop and scheduled workflows | Docling and FastEmbed models are cached in a volume |
| `web` | nginx | Serves `web/dist` with SPA fallback, security headers, immutable caching for hashed assets | |
| `migrate` | `alembic upgrade head` | One-shot before `api` and `worker` start | `depends_on: condition: service_completed_successfully` |
| `postgres` | `pgvector/pgvector:pg17` | Databases `studypilot` and `studypilot_dbos` | Internal network only, never published |
| `minio` | dev only | S3-compatible storage for local runs | |

Scheduled workflows (worker): calendar incremental sync every 15 minutes (V1), ICS sync every 6 hours (V1), missed-session check nightly (V1), daily to-do at 06:30 local (V1), session and OAuth-state cleanup hourly, budget month rollover at 00:05 UTC on day 1, dispatcher lag check every minute.

## 7. Request and event lifecycle

1. A command endpoint validates input and calls the module's service.
2. The service opens one transaction, writes state, and calls `events.emit(session, Event(...))`. `emit` inserts into `events` and issues `pg_notify('sp_events', ...)`, which Postgres delivers only on commit.
3. On commit the worker's dispatcher wakes up (LISTEN, with a 2-second poll as fallback). It claims undispatched rows with `FOR UPDATE SKIP LOCKED`, starts a `route_event` DBOS workflow with the event ID as workflow ID, and marks the row dispatched.
4. `route_event` enqueues one child workflow per subscribed consumer with ID `{event_id}:{consumer}`, on that consumer's queue and partition.
5. Consumers do their work in DBOS steps (LLM calls, Google API calls, storage) and write their own module's state, emitting follow-up events in the same transaction.
6. The API's LISTEN connection receives the notification and forwards a small `domain` message over SSE to that user's open tabs. The SPA invalidates the matching TanStack Query keys and refetches.

```mermaid
sequenceDiagram
  participant U as SPA
  participant A as api
  participant P as Postgres
  participant W as worker
  participant L as Claude
  participant G as Google Calendar
  U->>A: POST /api/captures (photo)
  A->>P: insert capture + CaptureReceived (one tx)
  P-->>W: NOTIFY
  W->>W: route_event starts extract_deadlines
  W->>L: deadline_extractor (DBOS step)
  W->>P: insert candidates + DeadlineCaptured
  P-->>A: NOTIFY
  A-->>U: SSE domain event
  U->>A: POST /api/captures/{id}/confirm
  A->>P: confirm events + DeadlineConfirmed
  P-->>W: NOTIFY
  W->>G: upsert event in Study calendar (DBOS step)
```

Details, envelope and the full event catalog: `EVENTS.md`.

## 8. Durable workflows (DBOS)

- Queues: `dispatch` (route_event, concurrency 8, partitioned by `user_id`, 1 per partition, priority `global_seq`, 0.2-second polling), `default` (8), `llm` (3 per worker, protects rate limits and budget), `ingest` (1, Docling is heavy), `calendar` (partitioned by `user_id`, 1 per partition), `projections` (partitioned by `user_id`, 1 per partition). DBOS 3.5 registers them after launch with `DBOS.register_queue_async(name, worker_concurrency=..., partition_concurrency=1)` and enqueues with `SetEnqueueOptions(queue_partition_key=..., priority=...)`. Every queue dequeues by priority, then creation time. Queue definitions live in `events/consumers.py` (`QUEUES`).
- Workflow IDs: `route_event` uses `{event_id}`; consumers use `{event_id}:{consumer}`; debounced work uses `{kind}:{user_id}:{window_start}`.
- Every external call is a step with retries (exponential backoff, up to 5 attempts for 429 and 5xx). Agents with `DBOSDurability` turn model requests and tool calls into steps automatically, but only when `agent.run()` is called inside your own `@DBOS.workflow()`.
- Workflow bodies must be deterministic. Read the clock, random values and the database inside steps or transactions.
- Inputs and outputs stay small (IDs, not documents). Agent deps passed into durable runs must be serializable and small (under about 2 MB). Tools open their own DB sessions.
- Import every module that defines workflows, consumers and durable agents before `DBOS.launch()` (at the top of `worker/__main__.py`).
- The worker pins `application_version` so a restarted worker recovers the previous release's workflows. A change to the steps of a workflow needs `DBOS.patch_async()` (our workflows are async).

## 9. Read models and projections

| Projection | Table | Source events | Rebuild |
|---|---|---|---|
| Topic mastery | `mastery` | ResponseGraded, GradeConfirmed, ResultRecorded | `just replay projection=mastery` |
| Flashcard schedule | `flashcards.fsrs_state`, `due_at` | CardReviewed (applied inline), CardsCreated | `just replay projection=fsrs` |
| Adherence and time audit | query over `study_sessions`, `focus_sessions` | SessionCompleted, SessionMissed, FocusSessionCompleted | query only |
| Semester overview, dashboard | queries | none | query only |

Projection consumers are idempotent and ordered per user (`projections` queue, partition `user_id`). `projection_checkpoints` stores the last applied `global_seq` per projection and user.

The flashcard schedule is the exception (M-09, Alfred's choice): the review endpoint applies FSRS in the transaction that writes `CardReviewed`, so the due queue is current when the request returns and no consumer or checkpoint is needed. Replay applies the same function to the events.

## 10. Frontend architecture

- Routes: `/login`, `/` (dashboard), `/capture/$id` (capture review), `/plan` (semester overview and week), `/courses`, `/courses/$id` (overview, deadlines and capture, grading, topics, materials, notes, results), `/practice/$testId`, `/review` (flashcards), `/mistakes`, `/resources` (V1), `/tutor` (V1), `/settings`, `/usage`.
- Server state lives in TanStack Query using the generated client. The SPA keeps no global store beyond UI state.
- SSE: one `useDomainEvents()` hook opens `/api/events/stream` and maps event types to query invalidations (table in `API.md`).
- Chat and explain streams use AI SDK v6 `useChat` with a transport pointing at `/api/tutor/chat`, sending credentials and the CSRF header.
- Rendering: Markdown with KaTeX and Shiki; page images rendered on the server (pypdfium2) with bbox highlight overlays for citations and capture sources, so the browser loads no PDF library (M-08, Alfred's choice over react-pdf); Mermaid for UML items (V1).
- PWA: installable. Offline flashcard queue and today's plan; background sync for captures (V1).
- Accessibility: WCAG 2.2 AA, a keyboard-complete quiz flow, KaTeX with MathML output.

## 11. Configuration

All settings are loaded by `core.config.Settings` (pydantic-settings, prefix `SP_` unless noted).

| Variable | Example | Purpose |
|---|---|---|
| `SP_ENV` | `dev` / `test` / `prod` | Environment |
| `SP_BASE_URL` | `https://study.example.com` | Public origin for redirects, CORS and Origin checks |
| `SP_DATABASE_URL` | `postgresql+asyncpg://sp:...@postgres:5432/studypilot` | App database |
| `SP_DBOS_SYSTEM_DATABASE_URL` | `postgresql://sp:...@postgres:5432/studypilot_dbos` | DBOS system database |
| `SP_ENC_KEYS` | `{"k1":"<base64 32 bytes>"}` | AES-256-GCM key ring |
| `SP_ENC_ACTIVE_KID` | `k1` | Key used for new ciphertexts |
| `SP_ALLOWED_GOOGLE_EMAILS` | `alfred@example.com` | Single-user allowlist (verified emails) |
| `SP_MULTI_USER` | `false` | V2 switch |
| `SP_DEFAULT_TIMEZONE` | `America/Toronto` | Default for new users |
| `SP_MONTHLY_BUDGET_USD` | `25` | Total monthly LLM cap; unset or empty uses `budgets.monthly_total_usd` in `models.yaml` (per-feature split there too) |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | | Web OAuth client |
| `ANTHROPIC_API_KEY` | | Claude (prepaid credits) |
| `OPENAI_API_KEY` | | OpenAI verifier and second grader (ADR-009) |
| `GEMINI_API_KEY` | optional | Only if `models.yaml` gives Gemini a role; paid tier only |
| `YOUTUBE_API_KEY` | | YouTube Data API, restricted key (V1) |
| `BRAVE_SEARCH_API_KEY` | optional | Fallback web search (V1) |
| `SP_S3_ENDPOINT_URL`, `SP_S3_BUCKET`, `SP_S3_ACCESS_KEY_ID`, `SP_S3_SECRET_ACCESS_KEY`, `SP_S3_REGION` | | Object storage |
| `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS` | Langfuse OTLP endpoint and Basic auth header | Traces |
| `SP_LOG_LEVEL` | `INFO` | Logging |
| `SP_FASTEMBED_CACHE` | `/models/fastembed` | Embedding model cache |

Deploy-only variables, read by `infra/compose.prod.yml` and not by the app: `STUDY_HOST` (the public host; `SP_BASE_URL` is built from it), `POSTGRES_PASSWORD` (both database URLs are built from it), and `BACKUP_AGE_RECIPIENT` and `BACKUP_S3_ENDPOINT_URL`, `BACKUP_S3_BUCKET`, `BACKUP_S3_ACCESS_KEY_ID`, `BACKUP_S3_SECRET_ACCESS_KEY`, `BACKUP_S3_REGION` for the backup service. `infra/README.md` lists the full production set.

## 12. Observability

- Logs: structlog JSON to stdout with `request_id`, `user_id`, `workflow_id` and `event_id`. A redaction processor drops values for keys matching `token|secret|password|authorization|cookie|code_verifier|refresh`.
- Traces: OpenTelemetry instrumentation for FastAPI, SQLAlchemy, httpx and Pydantic AI, exported over OTLP to Langfuse Cloud. Span attributes include `feature`, `agent`, `prompt_version` and `course_id`. Exam images are masked before export.
- Cost: the `ai_runs` ledger is the source of truth. `/usage` shows spend by feature, by model and against prepaid credit balances.
- Health signals logged as warnings: dispatcher lag over 2 minutes (oldest undispatched event), failed workflows in the last hour, calendar sync errors, budget thresholds.

## 13. Deployment

- Dokploy Docker Compose app built from `infra/compose.prod.yml`. Traefik routes `study.<domain>` to `web`, and `study.<domain>/api` to `api` (higher priority). TLS through Traefik's ACME resolver.
- Images: `backend/Dockerfile` (multi-stage with uv; targets `api` and `worker`; non-root user; read-only root filesystem where possible) and `web/Dockerfile` (build, then nginx).
- Secrets come from Dokploy environment settings. Nothing secret lives in images or the repo.
- Backups: `infra/backup/backup.sh` runs nightly. It dumps both databases with `pg_dump -Fc`, encrypts with `age` to a public key, and uploads to R2 under a 30-day lifecycle rule. `restore.sh` restores into a scratch database, and a weekly restore test proves it works.
- Sizing: the worker's own imports take about 240 MB. Ingestion runs Docling, then the embedder, each in a process of its own that exits after the step: a parse peaks at about 2.1 GB and embedding at about 1.2 GB, under the worker's 3 GB `mem_limit`. Run ingestion with concurrency 1. The api loads FastEmbed's model from the same `models` volume on its first search: about 1 s and 400 MB per uvicorn worker, so about 800 MB for two. Check VPS headroom before the MVP deploy.
- CI (GitHub Actions): lint, typecheck, unit and integration tests, import-linter, pip-audit, pnpm audit, gitleaks, then build and push images to GHCR. Dokploy deploys on a tag.

## 14. Architecture decision records

Each ADR: decision, why, rejected options, and when to revisit. Add new ADRs at the end. Never edit an accepted one; supersede it.

**ADR-001 React + Vite SPA, not Next.js.** FastAPI is the backend, so Next.js server features would duplicate it and add a Node server to patch. Self-hosted React Server Components had a CVSS 10.0 pre-auth RCE (CVE-2025-55182, December 2025). A static SPA has no server runtime. Rejected: Next.js, TanStack Start, React Router framework mode. Revisit for a public marketing site with SEO needs.

**ADR-002 One FastAPI backend plus a worker from the same codebase.** The AI, document and learning-science libraries are Python-first, and Alfred already knows FastAPI. Rejected: Django + Ninja (admin is nice, but conventions cost time), Laravel (thin AI tooling), two backends (double the auth, deploy and schema work). Revisit if an admin UI becomes painful to build.

**ADR-003 Pydantic AI v2 for all LLM work.** It gives typed structured outputs, multiple providers, native DBOS durability (`DBOSDurability`), Vercel AI and AG-UI adapters, `TestModel` for tests and pydantic-evals. Most features are single structured calls or fixed pipelines, and only the tutor is a real tool-using agent. Rejected: Microsoft Agent Framework (weekly releases with breaking items, durability not in core), LangChain or LangGraph (heavier than needed). Revisit if the tutor grows into branching multi-agent graphs with long human-in-the-loop waits.

**ADR-004 Event-driven modular monolith with a Postgres transactional outbox.** You get exactly-once reactions, replay and decoupling without running a broker. Rejected for v1: Redis Streams, NATS, Kafka, microservices. Revisit when a second deployable consumer appears: add an outbox relay to Redis Streams with FastStream. Kafka (KRaft) is for product scale or a portfolio demo only.

**ADR-005 DBOS Transact for durable workflows, queues and cron.** It is a library on the same Postgres with no broker to operate, and Pydantic AI integrates with it natively. Rejected: Celery and ARQ (no durable multi-step workflows), Temporal (a server to run), Inngest and Trigger.dev (SaaS-first). Revisit if the app moves to many services on Kubernetes.

**ADR-006 Auth is built in-house in every phase.** Google OIDC via Authlib, server-side sessions with opaque cookies, CSRF tokens, PKCE-issued tokens for the extension, and encrypted Google refresh tokens. No Auth0, Clerk, WorkOS, Entra External ID or any auth SaaS, including for the multi-user product. No passwords: later methods are passkeys, email magic links and extra OIDC providers. The consequence is that we own session security, token storage, account lifecycle and abuse controls. The mitigations are in `AUTH_SECURITY.md`. Revisit only through a new ADR.

**ADR-007 PostgreSQL + pgvector + full-text search with reciprocal rank fusion.** One store, transactional with the outbox, and enough for a single user's corpus. Rejected: Qdrant and other vector databases, MongoDB vector search. Revisit past millions of chunks.

**ADR-008 Deterministic core, LLMs for language only.** Grades, mastery, schedules and budgets must be exact, testable and explainable.

**ADR-009 Providers and roles: Anthropic first, a second provider as independent verifier, local embeddings.** Alfred has $100 in prepaid Anthropic credits, so Claude handles generation, vision extraction (Claude reads images and PDFs), grading, tutoring and web search. A second provider is used only to blind-solve generated items and as the second grader in long-answer ensembles. A second provider catches errors that same-family checks miss, and its share of spend is small. Embeddings run locally with FastEmbed, so course text never leaves the VPS for indexing. An Anthropic-only mode is one config change (`verifier: claude-sonnet-5-5`), with weaker independence. Revisit when credits run out, or if eval results show the verifier's disagreement is mostly noise.

Amended 2026-11-14 (M-10): the second provider is OpenAI's `gpt-6.1-terra`, because Alfred has OpenAI keys and no Gemini key. It costs about what Gemini Flash did ($1 and $5 per million tokens against $0.75 and $3.75) and is a reasoning model, with `effort` mapped to OpenAI's reasoning effort. Runs send `store: false`, so OpenAI keeps no response state. Gemini Flash stays in the registry, so switching back is two role lines. Until Alfred's OpenAI account has API credit (it answered `insufficient_quota` on 2026-11-14), the registry runs in Anthropic-only mode: `verifier: claude-sonnet-5-5`, `grader_b: claude-haiku-5-5`.

**ADR-010 WXT for the Chrome extension.** It is actively maintained, Vite-based, cross-browser and works well with React. Rejected: Plasmo, plain CRXJS. Revisit if WXT stalls.

**ADR-011 Self-host on the Dokploy VPS, with R2 for objects and Langfuse Cloud for traces.** The VPS is already paid for and hardened, and R2 gives durable off-box storage. Self-hosting Langfuse v3 needs ClickHouse, so start in the cloud. Revisit if VPS RAM is too tight (move Postgres to a managed service) or for Canadian data residency (V2).

**ADR-012 Docling plus multimodal fallback for ingestion.** Docling is MIT-licensed, CPU-viable and handles PDF, PPTX and DOCX with page provenance. Claude vision handles scans, handwriting and math-heavy pages. Rejected: Marker (best mode wants a GPU and has license limits), Unstructured, LlamaParse (SaaS). Revisit if most materials are scans.

**ADR-013 Resource discovery uses Claude's web search tool first.** Search allowed domains first (the trusted list), then the open web, with the YouTube Data API for video metadata. Claude web search costs $10 per 1,000 searches plus tokens and draws on the Anthropic credits. Brave Search API is an optional fallback. Third-party captions are never scraped. Revisit if search quality is poor for course-specific topics.

**ADR-014 Opaque server-side sessions instead of JWTs for the web app.** Revocation is instant and nothing sensitive sits in the browser. The extension also uses opaque, hashed bearer tokens. Revisit only if a stateless edge service needs to verify tokens.

**ADR-015 No browser extension.** Alfred dropped the Chrome extension on 2026-11-12. Capture happens in the web app (photo, screenshot, PDF or pasted text) and through ICS feeds. This supersedes ADR-010 and the extension parts of ADR-006 and ADR-014: the session cookie is the only API credential, so there are no PKCE-issued tokens, `/api/ext/*` routes or CORS allowlist. Rejected: the WXT extension planned as V1-01 and V1-02. Revisit if copying pages into the capture page becomes a daily chore.

**ADR-016 Tiptap for the notes docs.** Alfred wants his notes to be docs he edits like a Google Doc, with AI drafts inserted into them (M-25, 2026-11-14). It was one doc per course at first; since M-26 each topic has its own, so a test can target a topic, a week or the whole course. Tiptap is MIT-licensed, built on ProseMirror, and has React bindings and extensions for math with KaTeX, which the app already uses. The doc is stored as Tiptap's JSON, so custom nodes such as citation chips round-trip without a Markdown dialect, and drafts arrive as Markdown that Tiptap's Markdown extension parses on insert. Notes drafts use Claude's web search too (ADR-013's tool, on the open web), with the course's passages listed first. Rejected: a Markdown text box with a preview (no new dependency, but not a Google Docs feel), BlockNote (built on Tiptap, with weaker math support) and Lexical (no math extension). Revisit for live collaboration between users, which would need Yjs.
