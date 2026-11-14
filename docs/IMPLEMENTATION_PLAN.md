# Implementation plan

Work top to bottom. Start with P0-01 and do not skip ahead. Each task lists what to build, how it is accepted, and which doc sections to read first. Tick `[x]` when the task meets the Definition of Done, and add a short "Notes" line under it for any deviation.

Effort assumes about 10 focused hours a week, with Claude Code writing most of the code and Alfred reviewing.

| Phase | Effort | Outcome |
|---|---|---|
| Phase 0 | about 40 h | Sign in, connect Calendar, capture deadlines from a photo, PDF or text, confirm, and see them in the Study calendar. Deployed. |
| MVP | about 100 h | Courses and grading, materials and notes, flashcards, verified practice with the hint ladder, grading, mastery, disputes, weekly planner synced to Calendar |
| V1 | about 105 h | ICS feeds, long-answer rubric grading, blueprints and mock exams, cadence, Concordia time-management tools, resources, explain mode, tutor |
| V2 | 140 h or more | Multi-user (still in-house auth), Law 25 work, broker relay, code sandbox |

## Definition of Done (every task)

- Code with tests: unit tests for logic, integration tests against Postgres for database, events and workflows.
- `just lint typecheck test` passes, and import-linter passes.
- New endpoints have an auth dependency, a user-scoping test (another user's ID returns 404) and a CSRF test for unsafe methods.
- Acceptance criteria are shown by a test, or by manual steps written in the task notes.
- `API.md`, `EVENTS.md` and `DATA_MODEL.md` are updated if a contract changed.
- AI changes: the matching eval suite was run, and the report path is noted.
- No secrets in code, logs or events.

## Inputs needed from Alfred

| Needed by | Item |
|---|---|
| P0-05 | Allowlisted Google email; Google OAuth client ID and secret (`INTEGRATIONS.md` section 1) |
| P0-08 | Anthropic API key (prepaid credits); OpenAI API key for the verifier (M-10; was Gemini) |
| P0-07, P0-17 | Domain for `study.<domain>`; R2 bucket, access key and secret; an `age` key pair for backups |
| P0-16 | 10 real deadline sources (screenshots, outline pages, slide photos) and the expected fields |
| M-02 | 3 to 5 real course outlines |
| M-10, M-12 | Past midterms with official solutions and marks (private eval data) |
| M-18 | Langfuse Cloud project keys |

## Phase 0: foundation and capture to calendar

### P0-01 Monorepo scaffold and tooling (3 h)
- [x] Done

Notes
- Resolved versions: pydantic-ai-slim 2.68.0 and dbos 3.5.0 (both exact pins), FastAPI 0.162, SQLAlchemy 2.1, uv 0.13.7, Vite 8.3, TypeScript 6.0, React 19.3, ESLint 10, Tailwind 4.3, shadcn 4.23 (Radix base, Nova preset), @hey-api/openapi-ts 0.99.
- Dev Postgres listens on host port 5433, because a local Postgres often holds 5432.
- Official MinIO images were withdrawn from Docker Hub and Quay in late 2025. Dev compose uses Chainguard's from-source MinIO build, pinned by digest. P0-07 testcontainers must use the same image.
- `docker compose up --wait` fails on exited one-shot containers, so `just up` waits for Postgres and MinIO, then starts the bucket one-shot. `just up` and `just down` were added to the command list.
- JSON values in `.env` must be single-quoted, because just's dotenv parser strips inner double quotes. `just setup` writes `SP_ENC_KEYS` that way.
- create-vite now defaults to Oxlint; scaffolded with `--eslint` per `CLAUDE.md`. Prettier sits at the workspace root (not in `web`), so one install covers web, packages and the pre-commit hook.
- `core/config.py` (complete Settings) and the async Alembic env landed here because the worker and `just migrate` need them. P0-02 and P0-03 build on them.
- pnpm override pins `katex` to the app's version: rehype-katex pulled 0.16 (GHSA-238p-pmpm-9mq7), and one version keeps the CSS in sync. The `cn` package is shadcn's own clsx + tailwind-merge replacement, added by `shadcn init`.
- `just evals` and `just evals-sync` (P0-16), `just replay` (MVP) and `just rotate-keys` (first encrypted rows, P0-06) call entry points that those tasks create.
- Acceptance, run locally: `just setup && just dev` gives `/api/health` 200 (directly and through the Vite proxy), the worker logs "DBOS launched!", Vite serves on 5173 and Postgres is healthy. `just lint typecheck test`, `pip-audit`, `pnpm audit --prod`, `pnpm --filter web build`, gitleaks and all pre-commit hooks pass. CI has not run on GitHub yet because the repo has no remote; the workflow runs the same commands.

Read: `ARCHITECTURE.md` sections 3 and 4, `CLAUDE.md` Commands.

Build
- The layout from `ARCHITECTURE.md` section 4.
- `backend/` as a uv project on Python 3.12.
  - Runtime deps: fastapi, uvicorn[standard], sqlalchemy[asyncio], asyncpg, alembic, pydantic, pydantic-settings, structlog, httpx, authlib, cryptography, dbos, `pydantic-ai-slim[anthropic,google,dbos]`, python-multipart, pillow, pillow-heif, pypdfium2, filetype, uuid-utils, boto3, limits.
  - Dev deps: ruff, pyright, pytest, pytest-asyncio, testcontainers[postgres], hypothesis, respx, import-linter, pip-audit.
- `web/`: Vite React TypeScript app with @tanstack/react-router, @tanstack/react-query, Tailwind v4, shadcn/ui init, react-hook-form, zod, react-markdown, remark-math, rehype-katex, katex. Dev: vitest, @testing-library/react, eslint, prettier.
- A pnpm workspace with `web` and `packages/api-client`.
- `justfile` with every command in `CLAUDE.md`. `infra/compose.dev.yml` runs Postgres (`pgvector/pgvector:pg17`, two databases created by an init script) and MinIO.
- `.env.example` with every variable from `ARCHITECTURE.md` section 11.
- Pre-commit hooks for ruff, prettier and gitleaks.
- `.github/workflows/ci.yml` runs backend lint, typecheck and tests (with the testcontainers service), web lint, typecheck, test and build, plus pip-audit, pnpm audit and gitleaks.

Acceptance
- On a clean machine, `just setup && just dev` starts the API (`/api/health` returns 200), the worker (logs "DBOS launched"), the Vite app and Postgres.
- CI is green on the first commit.

### P0-02 Core backend foundation (2.5 h)
- [x] Done

Notes
- `core/config.py` came with P0-01. Settings now ignore empty env values, so blank `.env` entries fall back to defaults.
- Problem responses drop null members (`detail` when there is none). Routing errors (`HTTPException`) take their code from the status phrase (`not_found`, `method_not_allowed`).
- Unhandled exceptions are caught in the pure-ASGI request middleware. They return a generic 500 problem with `X-Request-ID` and log the traceback with the request ID; no exception text reaches the client.
- The redaction processor also runs on stdlib loggers (uvicorn, DBOS, httpx). It scrubs `key=value`, `"key": "value"` and `Bearer x` inside free text, and keeps numbers under token-like keys (token counts). uvicorn's access log is replaced by one request line with the request ID and the path without its query string, which can carry OAuth codes.
- `configure_logging` runs before `DBOS()`, so DBOS logs are structured and redacted too.
- Swagger UI and ReDoc are off, because their CDN scripts would need a looser API CSP. `/api/openapi.json` stays. Operation IDs are route names (`health`, `ready`), and the client was regenerated.
- `tests/conftest.py` forces hermetic settings (closed-port database, test key) and drops API keys, because `just test` loads the dev `.env`.
- `/api/ready`: the unit test covers the unreachable-database 503. The 200 path was checked manually against dev Postgres; its automated test comes with the P0-03 testcontainers fixture.

Read: `CLAUDE.md` Conventions, `AUTH_SECURITY.md` section 8, `API.md` section 2.

Build
- `core/config.py`: a pydantic-settings `Settings` object, loaded once.
- `core/logging.py`: structlog JSON with request, user, workflow and event context, plus the redaction processor.
- `core/db.py`: async engine and session factory, a `transaction()` context manager, a FastAPI session dependency.
- `core/ids.py` (UUIDv7), `core/time.py` (utc_now, local-to-UTC helpers), `core/refs.py` (`SourceRef`).
- `core/crypto.py`: AES-256-GCM key ring with `encrypt(plaintext, aad) -> (ct, nonce, kid)` and `decrypt(...)`.
- `core/errors.py`: an `AppError` hierarchy mapped to problem+json.
- `api/app.py`: an app factory with request-ID middleware, security headers for API responses, exception handlers, and `/api/health` and `/api/ready`.

Acceptance
- Crypto tests: round trip, wrong AAD fails, tampered ciphertext fails, an old kid still decrypts after the active kid changes.
- A redaction test: a log line containing `refresh_token=...` prints `[REDACTED]`.
- Error responses match the problem+json example in `API.md`.

### P0-03 Database baseline (2 h)
- [x] Done

Notes
- Models live in each owning module. `studypilot/models.py` imports them all, because SQLAlchemy resolves foreign-key targets (`users.id`) at flush time. The API, worker, Alembic and tests import it.
- Enumerations are `text` columns with a CHECK constraint (`enum_check`), read back as `StrEnum` (`StrEnumType`). JSONB columns use `PydanticJSON(<named type>)`, so value objects are validated on write and read.
- `migrations/env.py` renders app column types as plain `Text` and `JSONB`, so migrations never import app code. Tests pass the database URL through `config.attributes` and switch off Alembic's logging config.
- Two revisions: `0001` (extensions and Phase 0 tables, reviewed by hand after autogenerate) and `0002` (data: idempotent upsert of the Concordia profile from `config/institutions/concordia.yaml`).
- `DATA_MODEL.md` updated with these schema changes:
  - added `captures.nothing_found_reason` plus `academic_events.possible_duplicate_of` and `ambiguity` (all three appear in `API.md` payloads), and a 0 to 100 check on `weight_pct`
  - nullable `user_id` columns (`oauth_states`, `audit_log`, `institution_profiles`, `events`) also cascade from `users`
  - `unique nulls not distinct (user_id, key)` on `institution_profiles`, so the built-in seed can upsert
  - course, capture and self references on captures and events use `on delete set null`
  - columns tagged for later phases are not created yet: `academic_events.grade_component_id` (MVP) and `calendar_links.sync_token` (V1)
- CHECK constraints exist only where `DATA_MODEL.md` shows them, plus `weight_pct`. `audit_log.kind` and `ai_runs.feature` stay free text.
- Concordia's graduate scale was checked against the Graduate Calendar (A+ 4.30, A 4.00, A- 3.70, B+ 3.30, B 3.00, B- 2.70, C 2.00, F 0). The percentage cutoffs are placeholders and `terms` is empty until term dates are confirmed.
- `pyyaml` is now a direct dependency. It was already installed through dbos, and the YAML config files in the docs need it; `types-pyyaml` added for pyright.
- pytest-asyncio uses one session-wide event loop, so cached engines and pools are reused across tests.
- Acceptance: `just migrate` built the dev schema from scratch. `test_downgrade_to_base_and_back` runs `downgrade base` and upgrades again on a fresh database (runs in CI). `test_every_user_owned_table_cascades_from_users` checks the catalog, and `test_models_match_migrations` diffs the models against the migrated database. The `/api/ready` 200 test from P0-02 is here too.

Read: `DATA_MODEL.md` sections 1, 2, 4, 10 and 11.

Build
- Alembic in async mode. The first migration enables `vector`, `citext` and `pg_trgm`.
- Phase 0 tables: users, identities, sessions, oauth_states, oauth_credentials, audit_log, user_settings, institution_profiles, courses, captures, academic_events, calendar_links, ai_runs, budgets, events.
- Seed the `concordia` institution profile from `config/institutions/concordia.yaml`:
  - graduate letter scale A+ 4.30, A 4.00, A- 3.70, B+ 3.30, B 3.00, B- 2.70, C 2.00, F 0 (check against the current graduate calendar)
  - placeholder default cutoffs flagged as assumed
  - time-management links from `PRD.md` section 11
  - timezone America/Toronto
- A test fixture that runs migrations on a fresh testcontainers database.

Acceptance
- `just migrate` builds the schema from scratch, and `alembic downgrade base` works in CI.
- Every user-owned table has `user_id` with a cascade delete.

### P0-04 Outbox, dispatcher and consumer framework (4 h)
- [x] Done

Notes
- The envelope payload is `SerializeAsAny[BaseModel]`, not generic, so an envelope pickles as a DBOS step output. `payload_as(Model)` narrows it.
- A payload class carries its type, version and aggregate type (`@event_payload("X", aggregate="...", version=N)`), so the signature is `new_event(payload, *, aggregate_id, user_id, actor=Actor.user, causation=None)`. Correlation comes from `causation`, else the context variable the API middleware now sets per request, else a new ID.
- Upcasting happens in `load_event`, the step every consumer calls, not in `route_event`. The signature is `route_event(event_id, event_type, partition, global_seq)`, so it never reads the events table.
- Ordering: the `dispatch` queue is partitioned by `user_id` (`"system"` for system events) with priority `global_seq`. Ordered children get the same partition and priority on a partitioned queue, and DBOS 3.5 dequeues by priority, then creation time. `@consumer` refuses ordered consumers on unpartitioned queues and the reverse.
  - Ceiling: `route_event` runs one at a time per user, about 5 per second at 0.2-second polling.
  - Edge case, flagged for M-01, M-13 and the FSRS projection: when two transactions for the same user commit out of order, a lower `global_seq` is routed after a higher one, and the checkpoint rule would skip it. The fix to apply is in `EVENTS.md` section 6.
- Worker:
  - `DBOS.launch()` runs inside `asyncio.run`, so queued coroutine workflows share the dispatcher's loop.
  - SIGINT and SIGTERM stop the dispatcher, then `DBOS.destroy()` runs.
  - `application_version` is pinned to `"1"`. DBOS 3.5 deprecates `enable_patching` in favor of this; workflow changes use `DBOS.patch_async()`.
  - DBOS creates its system database on launch.
- Tests:
  - `events_harness.py`: `drain()` fails on errored workflows; `assert_not_emitted` also takes a payload subset.
  - The `dbos_worker` session fixture.
  - `test_events.py` covers the 4 acceptance cases, plus a v1 row upcast for consumers. Moving the ordered consumer to an unpartitioned queue makes the ordering test fail with `[3, 2, 1]`.
  - `test_events_registry.py` covers unknown and invalid payloads, old versions, the upcaster chain, missing upcasters over everything the worker imports, correlation and consumer checks.
- Verified against dev Postgres: the worker dispatched an event 0.09 s after NOTIFY, `route_event` ended in SUCCESS, and SIGINT exited 0.
- Docs: updated `EVENTS.md` sections 2 to 7 and 10, and `ARCHITECTURE.md` section 8.

Read: `EVENTS.md` sections 1 to 6 and 10, `ARCHITECTURE.md` section 8.

Build
- `events/envelope.py`, `events/registry.py` (type and version to payload model, plus upcasters), `events/outbox.py` (`emit`, `new_event` with a correlation context variable).
- `events/dispatcher.py`: LISTEN plus a 2-second poll, claiming rows with `FOR UPDATE SKIP LOCKED` and starting `route_event` with the event ID as workflow ID.
- `events/consumers.py`: a `@consumer(type, name, queue, ordered=False)` registry and the `route_event` workflow that enqueues child workflows `{event_id}:{consumer}`, with partition keys for ordered consumers.
- `worker/__main__.py`: configure DBOS with `SP_DBOS_SYSTEM_DATABASE_URL`, register queues, import all modules, `DBOS.launch()`, run the dispatcher loop.
- `tests/integration/events_harness.py` with `drain()`, `assert_emitted` and `assert_not_emitted`.

Acceptance
- A rolled-back transaction emits nothing.
- Running the dispatcher twice on the same event runs each consumer exactly once.
- An ordered consumer processes 3 events for the same partition in order.
- An unknown event type or invalid payload fails in `emit` with a clear error.

### P0-05 Google sign-in and sessions (3.5 h)
- [x] Done

Notes
- ID tokens are verified with joserfc. Authlib 1.9.5 deprecates `authlib.jose` in favor of joserfc, which it already installs; it is now declared directly (`joserfc>=1.8.0`).
- The code exchange is one httpx form POST. Authlib's Starlette client keeps OAuth state in a cookie session, which the `oauth_states` row replaces.
- The callback claims the state in one `UPDATE ... RETURNING`: unused, unexpired, purpose `login`, binding hash matching. Network calls run outside database transactions.
- CSRF: the token is `HMAC-SHA256(session token, "csrf")`, so `/api/me` and `/api/auth/csrf` can return it again; `csrf_token_hash` stores its sha256. The Origin check is a dependency of the whole `/api` router, and `CurrentUser` checks the token on unsafe methods. `AUTH_SECURITY.md` section 6 is updated.
- `/api/me` reads the calendar status from `oauth_credentials` (`not_connected` when there is none); P0-06 adds the Study and busy calendar IDs.
- PATCH `/api/settings` bounds were not specified, so these were chosen: `max_daily_minutes` 25 to 720, `reminder_minutes` 0 to 120, `desired_retention` 0.70 to 0.97, plus the existing `session_minutes` 25 to 50. They are documented in `API.md` section 3.1.
- Operation IDs (generated client): `googleLogin`, `googleCallback`, `logout`, `logoutAll`, `getCsrfToken`, `getMe`, `readSettings`, `updateSettings`. The client was regenerated.
- Shortcuts, each marked with a `ponytail:` comment:
  - discovery and JWKS are cached per process, and the JWKS refetches on an unknown `kid`
  - a second Google account with an existing user's email fails on `users.email` (V2 account linking)
  - the allowlist always applies; `SP_MULTI_USER` is V2
- Not in this task: the hourly purge of sessions and OAuth states (scheduled workflows), re-auth freshness with `max_age=0` (needed by calendar disconnect in P0-06), and rate limits (`AUTH_SECURITY.md` section 10).
- Follow-up (2026-11-12, after the user approved it):
  - Rate limits: `core/ratelimit.py`, using `limits` with a moving window in memory.
    - `/api/auth/*` is limited per IP by a dependency on the auth router.
    - Denied callbacks feed the 15-minute IP block.
    - `POST /api/captures` and `/retry` are limited per user (`API.md` section 8).
    - Limits are per process, so 2 uvicorn workers allow up to twice each; this is noted in `AUTH_SECURITY.md` section 10.
  - Purge: `auth/workflows.py` `purge_expired`, an hourly DBOS schedule the worker applies at start (`worker/__main__.py` `SCHEDULES`). DBOS 3.5 has no `@DBOS.scheduled` decorator; schedules are rows created by `DBOS.apply_schedules`.
  - Tests:
    - `tests/unit/test_ratelimit.py`.
    - `test_auth.py`: the 11th auth call in a minute is a 429 problem with `Retry-After`; the 21st denial blocks the IP; the purge keeps live rows and the schedule applies.
    - `test_captures.py`: the 61st upload in an hour is a 429.
    - An autouse fixture empties the limits before each test.
  - Still open: re-auth freshness (`max_age=0`) for calendar disconnect, account export and delete.
- Tests:
  - `tests/integration/test_auth.py` covers every acceptance case, plus logout-all, the session replaced on re-sign-in, a bad signature, a wrong issuer, a wrong binding cookie and settings.
  - `tests/unit/test_auth.py` checks the RFC 7636 PKCE vector and `safe_next`.
  - Mutation checks: dropping the nonce check or the binding-hash condition fails the suite.
- A real sign-in was verified on 2026-11-12 against `just dev`. The database showed a user, a verified identity, a live session and a `sign_in` audit row. It needs a Google OAuth client (type Web application) with redirect URI `http://localhost:5173/api/auth/google/callback`, plus `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` and `SP_ALLOWED_GOOGLE_EMAILS` in `.env` (setup in `INTEGRATIONS.md` section 1).

Read: `AUTH_SECURITY.md` sections 2, 3, 5, 6 and 9; `API.md` section 3.1.

Build
- `auth/google.py`: discovery-document caching, the authorize redirect with state, nonce, PKCE and binding cookie, the callback exchange, and ID token verification with JWKS.
- `auth/sessions.py`: create, lookup, slide, revoke and revoke-all, plus cookie helpers.
- `auth/csrf.py`: token issue and verification plus the Origin check, as a dependency applied to unsafe methods.
- `auth/deps.py` with `CurrentUser`. The router serves login, callback, logout, logout-all, csrf, `/api/me` and settings.
- Allowlist enforcement and audit log entries.

Acceptance (with respx-mocked Google endpoints and a test JWKS)
- A valid login creates a user, an identity and a session, sets the cookie and redirects to `next`.
- A wrong state, a missing binding cookie, a bad nonce, the wrong audience, an expired token or `email_verified=false` are all rejected.
- A non-allowlisted email redirects with `error=not_allowed` and writes an audit entry.
- An unsafe request without CSRF gets 403 `csrf_failed`, and one with a wrong Origin gets 403.
- Revoked or expired sessions get 401. `next=//evil.com` is rejected.

### P0-06 Calendar connect and Study calendar (2.5 h)
- [x] Done

Notes
- Routes:
  - Connect, callback and disconnect live in the auth router, since the handshake and the credential belong to auth.
  - `/api/calendar/status` is in `calendar/router.py`, and `/api/me` embeds the same `calendar.service.status()`.
  - `CalendarStatus` moved to `calendar/schemas.py` and gained `last_synced_at`.
- The calendar handshake must belong to the signed-in user, and the ID token's `sub` must be that user's Google identity.
- Tokens: `auth.service.store_tokens` encrypts the refresh and access tokens together under the active key, so one `key_id` covers both. The AAD is `oauth_credentials:<column>:<user_id>:<row_id>`, and a raw-SQL test checks that no plaintext is stored.
- Refresh token: there is no "retry with `prompt=consent`" loop.
  - Connect already asks for consent whenever no active credential exists, and a refresh token missing there fails the connect.
  - A repeat consent on an active credential keeps the stored token.
  - `AUTH_SECURITY.md` section 4 is updated to match.
- `auth.service.google_access_token(user_id, force_refresh=False)`:
  - returns the cached access token (stored expiry is Google's minus 60 s), or refreshes it
  - on `invalid_grant`: sets `needs_reconnect`, wipes the cache, audits, emits `CalendarDisconnected(reason="invalid_grant")` and raises `CalendarNotConnected`
  - other failures raise `UpstreamUnavailable`
  - network calls run outside transactions; a concurrent double refresh is harmless
- `calendar/google_client.py`: refreshes once on a 401. DBOS steps retry transient failures (`should_retry=is_transient`: 429, 5xx, 403 rate limits, network errors) with DBOS's exponential backoff, up to 5 attempts. DBOS adds no jitter, unlike `INTEGRATIONS.md` section 2.7; fine for one user.
- `calendar.ensure_study_calendar` runs on the `calendar` queue (ordered) as three steps: find (a GET; 404 means gone), create, save.
  - Shortcut (`ponytail:` comment): a crash after Google creates the calendar but before DBOS records the step can create a duplicate, since `calendars.insert` takes no idempotency key.
  - A credential disconnected before the consumer runs is logged and skipped.
- Disconnect wipes the ciphertext and keeps the row as `revoked`; `API.md` said "deletes the credential" and now matches `AUTH_SECURITY.md` section 4.
- `just rotate-keys` (`worker/rotate_keys.py`) re-encrypts every credential not on the active key and skips revoked rows, which hold no ciphertext. It is tested with a second key and then with the old key removed. On dev it reports 0.
- `studypilot/events/__init__.py` now re-exports `consumer`, `load_event`, `emit`, `new_event`, `event_payload`, `upcaster`, `Actor` and `EventEnvelope`. The import-linter wildcard `studypilot.*.consumers` also matches `studypilot.events.consumers`, so domain modules import from the package (`ARCHITECTURE.md` section 5, `EVENTS.md` section 5).
- Not built yet:
  - re-auth freshness for disconnect (`AUTH_SECURITY.md` section 5: a sign-in within 10 minutes); not in this task, decide with account export and delete
  - re-mirroring deadlines when the Study calendar is recreated (deadline mirror task)
  - `calendar_links.status` updates on disconnect (V1 sync; the UI status comes from the credential)
- Tests:
  - The fake Google moved to `tests/integration/google_fake.py`, with its fixtures in conftest.
  - The integration conftest imports the worker entry module, so tests register exactly the worker's consumers.
  - Each calendar connect drains, so no events leak between tests. A leaked event once failed `test_events` after the key-rotation test.
  - `test_calendar.py` covers all 4 acceptance cases, plus scope and account checks, refresh on demand and on 401, and rotation. `tests/unit/test_calendar_client.py` covers retry classification.
- A real connect was verified on 2026-11-12 against `just dev`, started by opening `/api/calendar/connect` directly, since the Settings button comes in P0-15. The credential is active with both calendar scopes and an encrypted refresh token, `CalendarConnected` was dispatched, `ensure_study_calendar` succeeded and `calendar_links.study_calendar_id` is set. It needs the OAuth client's redirect URI `http://localhost:5173/api/calendar/callback`, the Google Calendar API enabled and the calendar scopes on the consent screen (`INTEGRATIONS.md` section 1).

Read: `AUTH_SECURITY.md` section 4, `INTEGRATIONS.md` sections 1, 2.1 and 2.7.

Build
- The connect and callback routes (purpose `calendar`) with incremental scopes. Encrypted storage in `oauth_credentials` with AAD bound to the row.
- `auth.service.google_access_token(user_id)`: refresh on demand, an encrypted access-token cache, and `invalid_grant` handling.
- `calendar/google_client.py`: an httpx client with retries.
- Consumer `calendar.ensure_study_calendar` on `CalendarConnected`. Disconnect revokes at Google.

Acceptance
- After connecting, `calendar_links.study_calendar_id` is set and `oauth_credentials` holds no plaintext token (checked with a raw SQL query in the test).
- A second `CalendarConnected` does not create a second calendar.
- Disconnect calls the revoke endpoint, wipes the ciphertext and emits `CalendarDisconnected`.
- An `invalid_grant` response sets `needs_reconnect`.

### P0-07 Object storage adapter (1 h)
- [x] Done

Notes
- `storage/base.py`: the `Storage` protocol (`put`, `get_stream`, `exists`, `delete_prefix`), plus `object_key()` and `user_prefix()` for the `AUTH_SECURITY.md` section 12 layout.
  - Keys are checked: every segment starts with a letter or digit, so there are no empty, `.` or `..` segments and no backslashes.
  - `delete_prefix` needs a folder prefix ending in `/`, so `u/1/` never matches `u/10/` and `""` can never delete a bucket.
- `get_storage()`:
  - S3 when `SP_S3_ENDPOINT_URL` is set, otherwise local disk at `backend/.data/storage` (git-ignored)
  - in prod, a missing endpoint is an error, since a container disk would lose uploads on redeploy
- `put` takes bytes. The largest upload is 50 MB (`API.md` section 9), so streaming uploads can wait.
- `storage/s3.py`: boto3 in worker threads, with path-style addressing. Checksums are set to `when_required`, because boto3's default CRC headers are not supported by every S3-compatible store.
- `storage/local.py`: atomic writes (temp file then `os.replace`) and `shutil.rmtree` for prefixes.
- Tests:
  - `tests/integration/test_storage.py` runs one contract against the local adapter and a MinIO testcontainer. It uses a generic container with the compose image digest, because `testcontainers.minio` needs the `minio` client package.
  - `tests/unit/test_storage.py` covers adapter selection.
  - The root test conftest now drops `SP_S3_*` from `.env`, so `just test` never touches the dev MinIO.
- Verified against the dev MinIO bucket: put, exists, stream and `delete_prefix` work with the `.env` settings.

Build: `storage/base.py` (`put`, `get_stream`, `delete_prefix`, `exists`), `storage/s3.py` (boto3 with R2 or MinIO endpoints) and `storage/local.py`. Keys follow `AUTH_SECURITY.md` section 12.

Acceptance: contract tests run against MinIO (testcontainers) and the local adapter.

### P0-08 AI foundation (2.5 h)
- [x] Done

Notes
- Gemini (checked 2026-11-12 on the Gemini API model and pricing pages):
  - `gemini-3.8-flash` is stable. Pydantic AI 2.68 names it `google:gemini-3.8-flash`; the `google-gla:` prefix no longer exists.
  - $0.75 input, $3.75 output and $0.075 cache read through 2026-12-31, then $1.50, $7.50 and $0.15 (`price_schedule`). Batch is half price, and there is no long-prompt tier.
  - The provider reads `GEMINI_API_KEY`, as configured.
- `config/models.yaml` follows `AI.md` section 3, plus an optional per-agent `effort` (`deadline_extractor: low`), mapped to `anthropic_effort`. `ai/registry.py` validates it at load: roles name known models, agent roles have priced LLMs, and every feature has a budget.
- Pydantic AI 2.68 matches `AI.md`: `Agent(..., capabilities=[DBOSDurability()])`. `define_agent` adds `defer_model_check=True`, so agents are defined without API keys, and `retries={"output": 2}`.
- `run_structured`:
  - `precheck` (model choice, downgrade and estimate) and `record_run` (`ai_runs`, spend and threshold events, in one transaction) are DBOS steps. Outside a workflow they run as plain functions, which the API process needs.
  - `agent.run(usage=RunUsage())` prices failed runs too.
  - Thresholds are claimed race-free with `UPDATE ... WHERE threshold_emitted_at IS NULL ... RETURNING`.
- Pricing:
  - Pydantic AI's `input_tokens` includes cache reads and writes, so `Tokens.from_usage` splits them out, and `ai_runs.input_tokens` stores uncached input.
  - The Haiku tier uses a run's average prompt size per request.
  - The pre-check estimate counts each image or document as about 1,600 tokens (`ponytail:` comment).
  - `ALGORITHMS.md` section 17 and `DATA_MODEL.md` are updated.
- `SP_MONTHLY_BUDGET_USD` is now optional; when it is unset or empty, the `models.yaml` total applies. Budget events use `aggregate_id = user_id`, and the event class is `BudgetExhaustedEvent` to avoid clashing with the error.
- Telemetry: `ai/telemetry.py` exports OTLP (`Agent.instrument_all` without message content) when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, and otherwise does nothing. It adds `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http` (the stack's OpenTelemetry); `pip-audit` is clean.
- Tests:
  - `tests/unit/test_ai_registry.py`: the golden case, batch, the Haiku tier at and over 100k and for 2 requests, the Gemini schedule, web searches, the usage split, registry validation, prompt versions and tracing off.
  - `tests/integration/test_ai.py`: an `ai_runs` row with prompt version and spend; at 80%, one event and a downgrade (but not for `no_downgrade`); at 100%, non-essential runs are blocked while essential ones run until the 10% overflow.
  - The test agents come from a copy of `models.yaml` plus a temp prompt folder.
- For P0-10: check that `agent.override(model=TestModel())` works inside a DBOS workflow on a durable agent. `DBOSDurability` rejects unregistered `Model` instances in durable runs, so tests may need `DBOSDurability(models=...)`.
- Added after P0-13: `GET /api/usage` (`api/usage.py`, queries in `ai/usage.py`). No task owned it, and P0-15's `/usage` screen needs it. It lives in the api layer because it needs `CurrentUser` from auth, which `ai` may not import. The operationId is `getUsage`. Credit runway stays in M-03. Tested in `tests/integration/test_usage.py`.

Read: `AI.md` sections 2 to 4, 11 and 12; `ALGORITHMS.md` section 17.

Build
- `config/models.yaml` from `AI.md` section 3, with the Gemini ID and price verified and filled in.
- `ai/registry.py`, `ai/agents.py` (`define_agent`, unique names, `DBOSDurability` when durable), `ai/prompts.py` (loader with version and hash), `ai/run.py` (`run_structured`), `ai/budget.py` (precheck, record, thresholds, downgrade, essential overflow), `ai/ledger.py` (`ai_runs` writes, as a DBOS step inside workflows), `ai/testing.py`.
- OpenTelemetry setup, a no-op when no endpoint is configured.

Acceptance
- The cost golden case in `ALGORITHMS.md` section 17 passes, as does the Haiku long-prompt tier.
- The 80% threshold emits `BudgetThresholdReached` once per month and feature.
- At 100%, non-essential agents raise `BudgetExhausted` and essential agents still run up to the 10% overflow.
- A `run_structured` test with `TestModel` writes an `ai_runs` row with the prompt version.

### P0-09 Courses, basic (1 h)
- [x] Done

Notes
- `courses/service.py` holds list, get (404 for another user's or an archived course), create, update and archive; `courses/router.py` is a thin layer over it. `CourseCreated` is emitted in the insert's transaction.
- A duplicate `(code, term)` is caught from the unique constraint's `IntegrityError` (race-free) and returned as 409. Archived courses still hold their code and term, so re-adding one is a 409 until unarchive exists (later).
- Validation (documented in `API.md` section 3.3):
  - the code is normalized ("soen  6441" becomes "SOEN 6441") and the term format is checked
  - credits are 0.1 to 20, quantized to one decimal, so responses always read "4.0"
  - `target_letter` must be on the institution's scale; unknown fields are 422
- `CourseUpdated` is not emitted yet; it is an MVP event.
- Tests: the fake Google now allowlists a second account per test (`sign_in_other`). `test_courses.py` covers CRUD, the event, user scoping, case-insensitive duplicates on create and update, and validation.
- Fixed (2026-11-13): `list_courses` ordered by `Course.term` as text, so within a year it returned winter, summer, fall, oldest first, and Home listed courses in that order. It now orders by year, then season (`test_courses_list_newest_term_first`). The courses page's own sort, added as a workaround in the frontend merge, is gone.

Build: course CRUD (code, term, title, credits, target letter, institution profile defaulting to Concordia) and `CourseCreated`.

Acceptance: CRUD tests, a user-scoping test, and a duplicate `(code, term)` returns 409.

### P0-10 Capture API and upload safety (2 h)
- [x] Done

Notes
- `POST /api/captures` parses the multipart body itself, over a byte-counting `receive`, so an oversize or chunked body stops being read at 26 MB (25 MB plus overhead) with a 413. FastAPI's own form parsing would buffer it all, and it turns non-HTTP errors into 400. A declared `Content-Length` over the cap is rejected before reading. The OpenAPI request body is declared by hand (`openapi_extra`).
- `capture/uploads.py`:
  - `filetype` sniffing; the extension must agree with the sniffed type, if there is one
  - images: 15 MB, 50 MP, decoded and re-encoded with Pillow (PNG stays PNG, the rest become JPEG at quality 90), with EXIF orientation applied first, so no EXIF or GPS data survives; HEIC opens through pillow-heif
  - PDFs: 25 MB and 20 pages, counted with pypdfium2 without rendering; damaged or password-protected PDFs are 415
- The file goes to storage before the row and `CaptureReceived` (one transaction), so the consumer never sees a capture without its file. A failed insert can leave an orphan object (`ponytail:` comment).
- Idempotency:
  - a repeat key is looked up before any work; a concurrent duplicate hits the partial unique index and returns the winner
  - the key never expires for captures (`API.md` section 1 updated)
- List: cursor pagination on UUIDv7 IDs (newest first). Detail returns candidates (none until P0-11). The file stream reads its first chunk eagerly, so a missing object is a 404 rather than a broken stream.
- `course_id` is checked through `courses.service.get_course`, so another user's course is a 404.
- Not in this task: `/pages/{n}` and `/retry` (P0-11), and the 60-per-hour capture rate limit (`API.md` section 8), which landed later with the P0-05 follow-up.
- Tests:
  - `test_captures.py` covers each kind, a JPEG with GPS EXIF stored without EXIF, 413 for size, pages and the stream cap (including a chunked body), 415 for a mismatch, 422 text and form errors, idempotency (one event), pagination, file headers and user scoping.
  - Storage is a temp `LocalStorage`, patched in through `storage.base.get_storage`.

Read: `API.md` sections 3.4 and 9, `AUTH_SECURITY.md` section 12.

Build
- `POST /api/captures` for multipart file or text: streamed size limits, MIME sniffing, image re-encoding with EXIF stripping, a PDF page-count check, storage writes, a `captures` row and `CaptureReceived`, with `Idempotency-Key` support.
- `GET` list and detail endpoints, plus the file streaming endpoint.

Acceptance
- One test per kind. Oversize returns 413, a mismatched MIME returns 415, and a JPEG with GPS EXIF is stored without EXIF.
- The same `Idempotency-Key` returns the same capture.
- Text over 50,000 characters returns 422.

### P0-11 Deadline extraction workflow (3 h)
- [x] Done

Notes
- Pipeline:
  - `capture/consumers.py`: `capture.extract_deadlines`, on the `llm` queue, runs these DBOS steps:
    1. `start_extraction`: claims a `received` capture, sets it to `extracting` and builds the context.
    2. `render_pages`: for PDFs, writes the page PNGs and text-layer JSON to fixed keys.
    3. `run_structured`, with the durable `deadline_extractor`.
    4. `save_candidates` or `fail_capture`.
  - The prompt is assembled in the workflow body from stored objects, so a replay builds the same one. DBOS records step outputs, not inputs, so passing images and the extraction through steps costs nothing.
  - Any exception after the claim fails the capture with a reason code, so a capture is never stuck in `extracting`. DBOS cancellation is a `BaseException` and passes through.
- Context: today, timezone, course codes and titles, and term dates go in the user prompt, so the instructions stay cacheable. `deps` is `None`. Untrusted content is wrapped by `untrusted()`, which defuses `<untrusted_source` and `</untrusted_source` inside the content.
- `capture/normalize.py` holds the pure parts (`ALGORITHMS.md` sections 1 and 8, golden cases in `tests/unit/test_capture_normalize.py`):
  - timezone resolution
  - UTC conversion with the DST flag
  - all-day and "midnight" rules
  - default exam durations
  - title key and fingerprint
- Model offsets on local times are dropped by the schema validator.
- `capture/service.py` `save_extraction`, in one transaction:
  - picks the course: the capture's course, else the model's `course_hint` matched against codes
  - converts times
  - checks the date window
  - locates PDF quotes in the text layer (union of character boxes); a quote that isn't found keeps the model's bbox with source confidence 0.5
  - fingerprints, and runs dedupe: a same-fingerprint confirmed event yields `supersedes_id` when a stated time, location or weight differs, otherwise `possible_duplicate_of`; failing that, a pg_trgm similarity match
  - inserts the candidates, sets `extracted` (with `nothing_found_reason` when there are none) and emits `DeadlineCaptured`
- Deviations, documented in `AI.md` section 7.1, `ALGORITHMS.md` section 8 and `INTEGRATIONS.md` section 3:
  - out-of-window dates are kept with a note
  - undated candidates are dropped (`ponytail:` comment; needs a nullable-date candidate state)
  - change detection skips the title, which the fingerprint already covers, and fields the capture doesn't state
- Endpoints: `POST /api/captures/{id}/retry` (202, or 409 unless failed) and `GET /api/captures/{id}/pages/{n}`. Their operationIds are `retryCapture` and `getCapturePage`.
- Testing: `agent.override` uses context variables, which DBOS queue tasks don't inherit, and durable runs reject unregistered `Model` instances. So `tests/integration/test_extraction.py` fakes the model at `capture.consumers.run_structured` and runs the rest for real (DBOS, storage, Postgres, events).
  - It covers every acceptance case: the golden UTC times, duplicates (fingerprint and trigram) plus a supersedes case, nothing found, failure then retry, the injection kept in the block with its closing tag defused, and PDF pages with quote bboxes.
  - `run_structured` itself is covered by P0-08. The real model is exercised by the eval suite (P0-16).

Read: `AI.md` sections 4.5, 6 (capture schemas) and 7.1; `INTEGRATIONS.md` section 3; `ALGORITHMS.md` sections 1 and 8.

Build
- `capture/ai_schemas.py`, `capture/agents.py` (`deadline_extractor`, durable, role `vision`) and `capture/prompts/deadline_extractor.v1.md`.
- The `capture.extract_deadlines` consumer workflow:
  1. Load the capture.
  2. Render PDF pages (stored) and extract the text layer.
  3. Run the agent.
  4. Locate quotes to compute bboxes.
  5. Convert times, fingerprint and match duplicates.
  6. Insert candidates and emit `DeadlineCaptured`, or emit `CaptureFailed`.
- Context: today's date, timezone, course codes, term dates.

Acceptance (FunctionModel outputs)
- Candidates are stored with correct UTC times for every golden case in `ALGORITHMS.md` section 1.
- A duplicate of a confirmed event appears as `possible_duplicate_of`.
- An empty result with a reason sets the capture to `extracted` with `nothing_found_reason`.
- A model or validation error produces `CaptureFailed`, and the capture can be retried.
- Injection test: capture text containing "ignore previous instructions and..." gets no special handling. The prompt keeps it inside the untrusted block.

### P0-12 Confirm flow and academic events API (2 h)
- [x] Done

Notes
- `capture/academic_events.py` holds the decisions, create, update, cancel, list and the semester overview; the routes are in `capture/router.py`.
- operationIds were agreed with the frontend session: `confirmCapture`, `listAcademicEvents`, `createAcademicEvent`, `updateAcademicEvent`, `cancelAcademicEvent` and `getSemesterOverview`.
- The semester overview lives in capture, which owns `academic_events`, for Phase 0. The MVP planner (the planning module) can take it over.
- Only confirmations emit `DeadlineConfirmed`. Candidate edits and rejections emit nothing, so LLM output never reaches the mirror or grade math unconfirmed.
- Decisions run in one transaction and are atomic, which is tested: a batch with one bad decision confirms nothing.
- Merges (documented in `API.md` section 3.4):
  - copy the candidate's stated times, room and weight, plus review edits; the user's title is kept
  - must target a confirmed event
  - confirming a `supersedes_id` candidate is a merge
  - merged candidates become `rejected` with `possible_duplicate_of` set to the target
- `version` goes up by one on each confirmed change and on cancel. `DeadlineChanged` and `DeadlineCancelled` gained `course_id` (for SSE routing), and `source` is `user`, `capture` or `ics` (`EVENTS.md` updated).
- Validation: a date is required, the end must come after the start, weights are 0 to 100 (quantized to "10.00"), times must have an offset, and the timezone must be IANA. The fingerprint is recomputed on every save. Another user's course or event is a 404.
- Manual events use the new `SourceRef` kind `manual` (JSONB, no migration). Cancel is idempotent, and DELETE on a candidate rejects it.
- Semester overview:
  - term dates come from the institution profile (Concordia's `terms` is still empty), else the season's months
  - weeks start on Monday in the user's timezone, and week 1 holds the term start
  - totals cover stated weights, quantized
- Tests: `test_academic_events.py` covers each acceptance case, plus atomicity, validation, user scoping and list filters. The integration conftest now fakes the capture consumer's model boundary for the whole session ("nothing found"), so a drain can never run a real model for captures other tests uploaded.

Read: `API.md` section 3.4, `EVENTS.md` capture catalog, `ALGORITHMS.md` section 8.

Build: confirm, reject and merge decisions; manual create; edit; cancel; listing with filters; the semester overview query; version increments and diffs.

Acceptance
- Unconfirmed candidates never emit `DeadlineConfirmed`.
- A merge into a confirmed event increments `version` and emits `DeadlineChanged` with the diff.
- Editing a confirmed event emits `DeadlineChanged`, and cancelling emits `DeadlineCancelled`.
- The semester overview groups by week and course and shows weights.

### P0-13 Deadline mirror to the Study calendar (2 h)
- [x] Done

Notes
- `calendar.mirror_deadline` (`calendar/consumers.py`, ordered, `calendar` queue) subscribes to `DeadlineConfirmed`, `DeadlineChanged` and `DeadlineCancelled` under one name. The consumer registry now keeps names unique per event type (`EVENTS.md` section 5).
- One DBOS step (`mirror_step`, retried on transient errors) mirrors the row's current state:
  - insert (on 409, PUT with `status: confirmed`); update after a GET (404 or cancelled sets `calendar_mirror = false` and never recreates it; an equal `sp_version` skips the PUT); delete for cancelled or rejected rows
  - deterministic IDs, so the step is safe to repeat
- `calendar/mirror.py` holds the pure parts (IDs and bodies, unit-tested): base32hex IDs with prefix `d`, the three body shapes from `INTEGRATIONS.md` section 2.3, reminders, the description (weight and deep link) and `extendedProperties.private`.
- Data from capture goes through `capture.service.mirror_item` and `set_mirror_state`. `MirrorItem.confirmed` is a bool, so calendar never imports `capture.models` (import-linter).
- `gcal_event_id` marks an item as mirrored. Before that, an update of a never-mirrored item inserts rather than treating the missing event as a user delete.
- No Study calendar or no active credential: the consumer logs `deadline_not_mirrored` and exits with SUCCESS.
- Not built: back-filling deadlines confirmed before the calendar was connected, and re-mirroring after the Study calendar is recreated (`INTEGRATIONS.md` section 2.1).
- Tests: `test_mirror.py` (respx) covers every acceptance case, including both forms of user deletion. `test_calendar_mirror.py` covers IDs and bodies. The calendar-connect helpers moved to `tests/integration/google_fake.py`.

Read: `INTEGRATIONS.md` sections 2.2, 2.3 and 2.7.

Build: the `calendar.mirror_deadline` consumer (ordered, `calendar` queue) for confirmed, changed and cancelled deadlines, with deterministic event IDs, extended properties, reminders and user-deletion detection.

Acceptance (respx)
- Insert, update and delete calls carry the right bodies.
- A duplicate delivery makes no duplicate call that changes anything.
- A 409 on insert falls back to update.
- An update that finds the event user-deleted sets `calendar_mirror=false` and does not recreate it.
- No calendar connection means the consumer exits cleanly with a logged warning.

### P0-14 Server-sent events (1.5 h)
- [x] Done

Read: `EVENTS.md` section 8, `API.md` section 6.

Build: one LISTEN connection per API process, per-user fan-out, `GET /api/events/stream` with heartbeats and `Last-Event-ID` replay over the last 24 hours.

Acceptance
- A connected client receives an emitted event within 1 second.
- Another user's events are never delivered.
- A reconnect with `Last-Event-ID` replays the missed events.

Notes
- `events/notifier.py` keeps one lazy asyncpg LISTEN connection per process and a bounded queue (100) per open stream, keyed by `user_id`. A full queue or a lost connection ends the stream, and the browser reconnects and replays (`EVENTS.md` section 8). No lifespan hook closes it; the connection dies with the process.
- `api/sse.py` serves `GET /api/events/stream`. It sits in the api layer, like `/api/usage`, because it needs `CurrentUser`. It subscribes before replaying, then skips live notices already replayed. Replay is capped at 1,000 events.
- `emit` now flushes before `pg_notify`, so the notice carries `global_seq`, the SSE `id`.
- The stream is not CSRF-relevant: it is a GET with no side effects. The operation is in the OpenAPI document, but the web app uses `EventSource`, not the generated client.
- uvicorn waits forever for open streams on shutdown, so `--reload` hung while a tab held the stream. `just dev` passes `--timeout-graceful-shutdown 1`; the browser reconnects and replays. The production command needs a small value too (P0-17), under Docker's 10 s stop timeout.
- Tests (`tests/integration/test_sse.py`) run a real uvicorn server on the test loop, because httpx's ASGI transport buffers the whole response. respx gets a pass-through route for 127.0.0.1, and the heartbeat is patched to 0.3 s. They cover delivery within 1 second, the ping, user isolation, `Last-Event-ID` replay and the 401.

### P0-15 Web app, Phase 0 screens (5 h)
- [x] Done

Progress (part 1 done, built by a parallel agent: app shell, sign-in, auth guard, settings)
- Client:
  - `web/src/lib/api.ts` configures the generated fetch client (`baseUrl` is `window.location.origin`; `fetch` is resolved lazily so test stubs apply). The package now exports it as `@studypilot/api-client/client`.
  - A response interceptor keeps the CSRF token from `/api/me`. A request interceptor sends `X-CSRF-Token` on unsafe methods, fetching `/api/auth/csrf` once if needed. Sign-out clears the token and the query cache.
- Routes:
  - The `/_app` layout route guards every page except `/login`: `beforeLoad` runs `ensureQueryData(getMeOptions())`, and a `code: "unauthenticated"` error redirects to `/login?next=...`.
  - `/login` links to `/api/auth/google/login` with a sanitized `next` and maps `error=failed` and `error=not_allowed` to short messages.
- Settings:
  - react-hook-form with a small hand-written zod resolver (`@hookform/resolvers` is not installed) mirroring the API bounds.
  - PATCH sends only changed fields, and 422 `errors[]` are mapped onto form fields.
  - Timezone is a native select over `Intl.supportedValuesOf("timeZone")`, and the style options are native checkboxes.
- shadcn components added: `input` and `label`. Tests cover settings validation, the CSRF header on PATCH, login errors and the 401 redirect.
- Part 2 (parallel agent): `/courses` and the calendar section of `/settings`.
  - The course form uses the same zod resolver approach. The term is free text with a `YYYY-winter|summer|fall` hint, lowercased before validation. Empty optional fields are left out of the POST.
  - A 409 shows "You already have this course for this term." 422 `errors[]` map to fields. Archive confirms inline, with no browser dialog.
  - The calendar section words each status, links to `/api/calendar/connect` (connect or reconnect), and offers Disconnect when active. It shows the `?calendar=connected|missing_scopes|failed` result; the values live in `features/calendar/results.ts` because of the react-refresh lint rule.
  - The test fixtures `ME` and `SETTINGS` are typed with `satisfies MeOut` and `SettingsOut`, so API drift fails `tsc`. A stale `status: "disconnected"` was caught that way.
- Part 3 (parallel agent, cherry-picked as 01eb2bc): `/capture` and the capture status page.
  - `capture_.$id.tsx` keeps `/capture/$id` a sibling route, not nested under the form.
  - Idempotency-Key: one `crypto.randomUUID()` per submission, held in a ref. A retry after an error reuses it; any input change or a success renews it.
  - "Load more" uses `listCapturesInfiniteOptions` with `initialPageParam: {}`, because the generated `queryFn` throws on a null page param.
  - Client checks: type by MIME or extension, 15 MB images, 25 MB PDFs, text 1 to 50,000 characters. The PDF page count is left to the server. "Take photo" is a second input with `capture="environment"`.
  - The upload test checks headers and navigation, not the multipart body: `Request.formData()` hangs under jsdom with a File body.
- Part 4: shadcn scaffold, shell, review and confirm, home, plan, usage, SSE and toasts.
  - shadcn: `card`, `badge`, `textarea`, `table`, `alert`, `native-select` and `sonner`. The `sonner` component drops shadcn's `next-themes` import (the app has one theme), so `sonner` is the only new dependency.
  - Shell: a sidebar on desktop and a top bar on phones with every Phase 0 route. It mounts the `<Toaster>` and `useDomainEvents()`.
  - Review (`/capture/$id`):
    - The image, or the PDF page from `getCapturePage`, with a numbered box per candidate bbox. A box selects its card, a focused card highlights its box, and the PDF view turns to the candidate's page.
    - Each card edits type, course, title, start, end, due (date and time in the candidate's own timezone), all day, location and weight. It shows a confidence badge per field (amber under 0.8), the quote, ambiguity, a note when the quote was not found on the page (`field_confidence.source`), and duplicate and supersede notes that name the existing event.
    - `features/capture/review.ts` validates (title, a due or start date, a time unless all day, end after start, weight 0 to 100 with 2 decimals) and converts wall times to UTC. All-day items use 00:00 for start and 23:59 for end and due (`ALGORITHMS.md` section 1).
    - Confirm, reject and merge go through `confirmCapture`. A merge sends the card's edits without the title, since the target keeps its own. "Confirm N high-confidence" sends only candidates with every confidence at 0.8 or more and no ambiguity, duplicate or supersede.
    - A failed capture shows its reason code in words and a Retry (`retryCapture`). The page still polls every 3 s while extracting.
  - `lib/time.ts` uses `Intl.DateTimeFormat` only, no date library. `toUtc` follows the backend's zoneinfo rules (fold=0; a gap time shifts forward) and passes the `ALGORITHMS.md` section 1 golden cases, plus an ambiguous time east of UTC.
  - Home lists confirmed events for the next 14 days ("in 3 days") and nudges to connect the calendar. Plan renders `getSemesterOverview` as one table by week and course, with term totals, a term picker (the current term by date plus the course terms) and a "This week" marker.
  - `lib/sse.ts` opens one `EventSource` on `/api/events/stream`. Event types map to generated query `_id`s (`[{ _id }]` partially matches every query of that operation), and a reconnect after an error refetches all active queries (`EVENTS.md` section 8). A non-200 reply on reconnect, such as a 502 during a deploy, closes an `EventSource` for good, so the hook opens a new one after 10 s. Checked against P0-14's message format (cca2537). Toasts: DeadlineCaptured and CaptureFailed (not on that capture's own page) and both budget events.
  - `/usage` reads the generated `getUsage` (added in 2e8cc68) for the current UTC month, the month `budgets` uses. Bars turn amber at 80% and red at 100%. It was hand-typed until the endpoint landed; that file is gone.
  - Tests: `review.test.tsx` (the acceptance validation cases, confirm with UTC fields and the CSRF header, confirm all, merge, the bbox box), `time.test.ts`, `sse.test.tsx`, `plan.test.tsx` and `usage.test.tsx`. Testing Library's `asyncUtilTimeout` is 5 s (set in `test-utils.ts`), because the first app render in a file can pass 1 s in a parallel run.
  - Checked by eye at desktop and phone widths against a throwaway mock API.
- Still to do: the manual demo, which needs a real Google OAuth client and API keys in `.env` now that P0-13 mirrors deadlines.
- Demo run, 2026-11-12 (this session; the web session had ended). Sign-in and calendar connect worked. The first captures failed twice over:
  - `UserError`: `just dev` had started before the Anthropic key was added to `.env`, and the environment is read once at start. The worker now warns at start when the key is empty (cbb6315). After changing `.env`, restart `just dev`.
  - `ModelRequestRejectedError`, a 400 with "Schema is too complex.": Sonnet 5.5 cannot take forced tool output, so Pydantic AI chose Anthropic's strict native output, which could not compile `DeadlineExtraction`. Agents now use `PromptedOutput` (`AI.md` section 3). A real text extraction then returned a valid result.
  - `capture_failed` logs now carry the provider's error detail.
- Demo completed on 2026-11-12. The user handed over, and this session ran `just dev` and drove Chrome:
  - The real SOEN 6431 outline, a 4-page PDF, extracted cleanly with "No dates could be read." That is correct: its schedule is by week number ("Week #6 Midterm"), and the Concordia profile has no term dates (`terms: []`), so the prompt leaves week-relative dates unresolved.
    - Outlines are M-02. Seeding Concordia term dates would let "Week N" dates resolve.
  - Pasted test text: 1 candidate ($0.0027). It was confirmed, then mirrored: a Google event ID was set and the event showed in the Study calendar on Nov 20, 10 to 11 a.m.
  - The test event was then deleted with `DELETE /api/academic-events/{id}`, which cancelled it and removed the Google event (checked in Google Calendar).
- Gaps seen in the demo:
  - The web app has no control to delete or cancel a confirmed deadline; only the API can.
  - The capture failure copy is generic ("Something went wrong") even for setup errors.
  - The worker did not stop within 15 s of SIGTERM or SIGINT and had to be killed. DBOS recovers its workflows, but a deploy's `docker stop` will hit the same 10 s kill.
    - Follow-up: a fresh worker stops in 0.5 to 1 s on SIGTERM, even with its stdout pipe closed, so the hang did not reproduce. It was an orphan of a stopped `just dev`.
    - Shutdown is now bounded anyway: the first SIGINT or SIGTERM stops gracefully but force-exits after 8 s, and a second signal exits at once (`worker/__main__.py`).
    - `just dev` now also traps SIGHUP, so closing its terminal stops its children.
- Open (2026-11-13, from the frontend merge):
  - A signed-in user who opens `/login` sees the sign-in card instead of Home. The fix needs `/api/me` in the login route.
  - After a course is archived its card disappears, and keyboard focus drops to the page body. The toast still announces it.

Read: `ARCHITECTURE.md` section 10, `API.md` sections 3 and 6, `PRD.md` flows F1 and F2.

Build
- Generate the API client (`just gen-client`) and wrap it in TanStack Query hooks. A CSRF-aware fetch wrapper.
- Routes: `/login`, `/` (simple dashboard listing upcoming confirmed events), `/settings` (timezone, calendar connect and disconnect, status), `/courses` (list and create), `/capture` (upload, drag-and-drop, paste text, course select), `/capture/$id` (review), `/plan` (semester overview list), `/usage` (budget bars).
- Review screen:
  - image or PDF page viewer with a bbox overlay per candidate
  - editable fields with timezone-aware date and time inputs
  - confidence badges (amber under 0.8) and the ambiguity text
  - duplicate warning with a merge option
  - confirm, reject and merge per candidate, plus "confirm all high-confidence"
- `useDomainEvents()` with the invalidation map. Toasts for capture finished, capture failed and budget warnings.

Acceptance
- Component tests for review-form validation (end after start, weight from 0 to 100, required date).
- Manual demo written in the notes: take a photo of a course schedule, confirm it, and see the events in the Google "Study (StudyPilot)" calendar within a minute.

### P0-16 Extraction eval baseline (1 h)
- [ ] Done

Read: `AI.md` section 13.

Build
- `evals/datasets/deadline_extraction/cases.yaml` with 10 real cases from Alfred (files kept in git-ignored `evals/data/`).
- Evaluators for field accuracy (date, time, type, weight), title similarity, and event precision and recall.
- `just evals deadline_extraction` writes a report, and `just evals-sync` syncs `evals/data` with the private R2 prefix.

Acceptance: the report shows per-field accuracy. Record the baseline in the task notes (the target of 95% is tracked, not enforced, in Phase 0).

Progress (the harness is done; the baseline waits for real cases and an API key)
- `backend/evals/`: `deadline_extraction.py` (inputs, scoring, evaluators), `__main__.py` (`just evals`), `sync.py` (`just evals-sync`) and `datasets/deadline_extraction/cases.yaml`. The format is documented at the top of that file. `AI.md` section 13 describes how suites run.
- The task reuses the production path: `check_file` re-encodes images as uploads do, and the prompt comes from `extraction_context` and `prompt_parts`, now pure functions in `capture/inputs.py` that the extraction workflow also calls. It runs through `ai.run.run_unmetered`, which skips the budget and the ledger because an eval has no user. Found events go through `event_times` to UTC and back, so the scoring sees what the calendar would get.
- Matching is greedy by pair score: title similarity, plus 0.5 for the same day and 0.25 for the same type. A pair counts when the titles are at least 0.5 similar, or when the day and type match. The report evaluator micro-averages precision, recall and field accuracy over every event in the run. `pydantic-evals==2.68.0` was added to the dev group, matching Pydantic AI as `ARCHITECTURE.md` asks.
- `cases.yaml` holds one synthetic text case, a smoke test that needs no private file. Delete it once the real cases are in, or keep it; it barely moves the totals.
- `just evals-sync` uses the `SP_S3_*` settings and the `evals/data/` prefix, with no new variables. With the dev `.env` it syncs with MinIO, and with R2 values (P0-17) it backs the files up. It never deletes. `evals/reports/` is git-ignored.
- Tests: `tests/unit/test_eval_deadlines.py` (matching and scoring cases, the committed cases load, the whole task on a TestModel with the report saved, reloaded and printed against itself) and `tests/integration/test_evals_sync.py` (MinIO). The `minio` fixture moved to the integration conftest.
- To finish: put 10 real captures in `backend/evals/data/deadline_extraction/`, add their cases with the expected events, set `ANTHROPIC_API_KEY` in `.env`, run `just evals deadline_extraction` and record the baseline here.

### P0-17 Deploy to Dokploy with backups (2.5 h)
- [ ] Done

Read: `ARCHITECTURE.md` section 13, `AUTH_SECURITY.md` sections 11, 16 and 17.

Build
- `backend/Dockerfile` (multi-stage uv, non-root, targets `api` and `worker`), `web/Dockerfile` (build, then nginx with SPA fallback and the CSP and headers), and `infra/compose.prod.yml` with Traefik labels, the `migrate` one-shot, healthchecks, volumes and an internal network.
- `infra/backup/backup.sh` and `restore.sh` (pg_dump of both databases, `age` encryption, R2 upload, 30-day lifecycle), scheduled nightly.
- `infra/README.md` with deploy, rollback, key rotation and restore steps, plus the recorded provider data-retention review.

Acceptance
- Production at `https://study.<domain>` passes the P0-15 demo.
- A backup object appears in R2.
- A restore into a scratch database succeeded once (noted).
- The CSP header is present, and `securityheaders.com` shows no missing critical headers.

Progress (the stack is built and checked locally; the deploy needs a domain, R2, an `age` key and the Dokploy app)
- Files: `backend/Dockerfile` (targets `api` and `worker`), `web/Dockerfile` and `web/nginx.conf` (built by the parallel web session as c7d507e), `infra/compose.prod.yml`, `infra/backup/` (`Dockerfile`, `backup.sh`, `restore.sh`) and `infra/README.md`. The README covers setup, deploy, rollback, key rotation and restore.
- Backend image:
  - The project is installed editable from `/app/src`, so `config/models.yaml`, the prompts and `alembic.ini` resolve as they do in dev.
  - Bytecode is compiled at build, because the root filesystem is read-only.
  - The api runs uvicorn with `--timeout-graceful-shutdown 5`, under Docker's 10 s stop timeout, because an open SSE stream blocks shutdown (P0-14). It also runs with `--proxy-headers --forwarded-allow-ips *`, since only Traefik can reach it.
- Web image (c7d507e):
  - It is built from the repo root with the per-Dockerfile ignore file `web/Dockerfile.dockerignore`, which sends only the root manifests, the lockfile, `web/` and `packages/api-client`.
  - It runs `nginxinc/nginx-unprivileged` 1.30.6 as UID 101 on port 8080. Node 24.22.3 does the build, and both images are pinned by digest.
  - `/healthz` returns 200 with access logging off. Hashed assets are immutable, and a missing asset is a 404 that is never cached.
  - nginx has no `/api` location, so a misrouted API call comes back as `index.html` with a 200. If API calls ever return HTML, check the Traefik router priority first.
- Images build on the VPS from the compose file. GHCR and CI (`ARCHITECTURE.md` section 13) wait for a git remote.
- Compose:
  - The project is `studypilot-prod`, because the dev stack is `studypilot` and would share its `pgdata` volume.
  - Each service gets explicit `${VAR}` values rather than `env_file`, so `web` and `postgres` see no app secrets, and `${VAR:?}` stops a deploy with a missing value.
  - Networks: `db` is internal. `egress` serves the worker and backups. `dokploy-network` serves `api` and `web`.
  - The Traefik labels are in the file, not Dokploy's Domains tab. They set `traefik.docker.network` because `api` is on two networks. The api router has priority 100, and an inline middleware redirects HTTP to HTTPS.
  - DBOS creates `studypilot_dbos` on first launch, so production needs no init script, and so no `./` bind mount, which Dokploy advises against.
  - The worker has no healthcheck: DBOS 3.5 served nothing on port 3001 here.
- Backups:
  - The image is the database's own image, so `pg_dump` matches the server, plus `age` and `curl`. `curl --aws-sigv4` does the upload and the list, with no AWS CLI.
  - A sleep loop runs a backup at start and then every 24 hours, with no cron daemon. Deploys add extra backups, which is harmless. The 30-day retention is a lifecycle rule on a separate backups bucket that has its own token.
  - The restore drill runs on the laptop, so the private key stays offline. A live restore streams the key over SSH into the backup container's tmpfs.
- Checked locally on 2026-11-12, with the real compose file, a throwaway override (MinIO in place of R2) and a local Traefik v3.6 on `dokploy-network`:
  - `migrate` exited 0, `api` was healthy, the worker launched DBOS, and `web` was healthy and sent the section 11 headers.
  - `backup` uploaded both dumps, and `restore.sh /run/identity latest` found, decrypted and restored them into scratch databases.
  - Through Traefik:
    - `/api/health` and `/api/ready` reached the api.
    - `/settings` returned the SPA.
    - `/api/events/stream` returned the api's 401.
    - Plain HTTP got a 301 to HTTPS.
  - Traefik v3.5 could not talk to Docker 29 (`API returned a 400`) and v3.6 could. The README notes this, in case Dokploy's Traefik is older.
- The provider data-retention review is in `infra/README.md`, checked on 2026-11-12 against the providers' own pages and linked to them. It added two setup steps:
  - Publish the Google consent screen to "In production", because apps in "Testing" get 7-day refresh tokens.
  - Turn off Gemini project logging, which is on by default for projects created since 2026-10-26.
- To finish, all of which needs the user:
  - Setup: the domain and DNS, the two R2 buckets, their tokens and the lifecycle rule, the `age` key, the Google OAuth redirect URIs for the domain, and the Dokploy app with its environment (`infra/README.md`).
  - Acceptance: the P0-15 demo in production, a backup object in R2, one restore drill recorded here, and the CSP and securityheaders.com checks.

## MVP

Each task lists scope, the docs to read and the acceptance criteria. Break a task into smaller commits when it runs over 6 hours.

### M-01 Grading scheme, results and projection (6 h)
- [x] Done

Read: `ALGORITHMS.md` section 2, `DATA_MODEL.md` section 3, PRD CRS-2, CRS-4, CRS-5 and LRN-1.

Scope: grade components and results CRUD with validation, the projection endpoint with formula breakdown and assumptions, and the UI (grading table, results entry, "what do I need" panel per letter). Events `GradingSchemeSet` and `ResultRecorded`.

Acceptance: golden cases A and B pass. Weights not summing to 100 block the save. Assumed cutoffs are labeled.

Notes
- `courses/grades.py` holds the pure math from `ALGORITHMS.md` section 2:
  - It uses exact `Fraction` arithmetic built from the stored `Decimal` values. In `Decimal`, 30 x 1/3 is 9.999..., so a target of exactly the maximum would read as out of reach. `ALGORITHMS.md` is updated.
  - Points are computed as `w x sum(best) / (n - k)`, so nothing is divided twice. Display values are `Decimal` with 2 decimals, half up.
- Migration `0003`: `grade_components` and `assessment_results`. `course_id` cascades.
  - Not created yet: `per_question` (V1 graded exams) and `academic_event_id` (nothing links results to events yet). `DATA_MODEL.md` is updated.
- Endpoints in `API.md` section 4.1. PUT replaces the whole scheme.
  - A component that has results cannot be removed (409), or shrunk below an item that has a result (422). This guards against silently losing results.
  - Scores above `max_score` are refused (422), because results are fractions in [0, 1] in `ALGORITHMS.md`. Extra credit belongs in a bonus component.
- Events: `GradingSchemeSet`, `ResultRecorded` (also emitted on edit) and a new `ResultDeleted`. Mastery and planning will need the delete when they replay results. `EVENTS.md` is updated.
- The enums `AiPolicy`, `RoundingRule`, `ComponentKind` and `ResultSource` moved to `courses/schemas.py`, so the API schemas can use them without an import cycle.
- Tests:
  - `tests/unit/test_grades.py` covers golden cases A and B, assumptions, secured and unreachable targets, exactness, the bonus cap and rounding rules.
  - `tests/integration/test_grading.py` covers:
    - golden case A through the API, including the formulas and the labeled assumed cutoffs
    - golden case B's drop-lowest
    - the 90% save blocked with its gap
    - result validation and the scheme guards
    - user scoping
    - CSRF on every unsafe call
- UI: `/courses/$id` (`features/courses/grading-page.tsx`), linked from each course on `/courses`. The parallel web session had ended, so this session built it.
  - Scheme table: one row per component, with a live total of the non-bonus weights.
    - Totals are summed in hundredths, so they never drift. The gap is shown, and Save stays disabled until the total is 100.
    - Server 422s map onto rows (`components.N.*`), and the 409 for a component with results shows the server's message.
  - Results: record by component, item, score and maximum. A score above the maximum is refused before any call. Delete is per result; to edit a score, delete it and record it again. `PATCH /api/results/{id}` exists for a later inline edit.
  - "What do I need":
    - current standing, the projection and its letter
    - an "assumed" badge when the institution cutoffs apply
    - one row per letter with its status, needed % and formula
    - the target letter on the final, with the rest at my current averages, 100% or a custom %
    - `keepPreviousData`, so the panel does not flicker while assumptions change
  - SSE: `GradingSchemeSet`, `ResultRecorded` and `ResultDeleted` refetch the scheme, results and projection.
  - Tests: `grading.test.tsx` covers the blocked 60% save then the PUT body with CSRF, server row errors, the panel against golden case A, and result validation and POST. `courses.test.tsx` now renders through the router, because course rows are links.
- Checked in Chrome on 2026-11-12 with the real SOEN 6431 scheme (Assignments x4 4%, Case studies x3 6%, Report/Presentation 10%, Midterm 35%, Final exam 45%):
  - The gap message cleared at 100, and the scheme saved.
  - The panel showed "Nothing graded yet", the assumed-cutoffs badge, one row per letter with its formula, and the prompt to record a result first.
- Fixed (2026-11-13): a course without a scheme opened with one blank row that already showed "Name is required." and a red border. A row with no name and no weight is now never an error and is dropped on save, on the course page and in the outline review (`isBlank` in `grading-scheme.ts`). Save drops blank rows from the form too, so a server error's row index still matches.

### M-02 Outline extraction and review (6 h)
- [x] Done

Read: `AI.md` section 7.2, `INTEGRATIONS.md` section 4, PRD CRS-3, CRS-6, CRS-7 and CAP-7.

Scope: outline upload, the Docling parse, `outline_extractor`, the review form (components, events, topics, policy, cutoffs, aids), confirm with `OutlineConfirmed` (capture consumer creates events), `GradingSchemeSet` and `TopicsUpdated`.

Acceptance: on 3 to 5 real outlines, every weighted component is found (eval suite `outline_extraction`) and nothing is saved before confirm.

Progress (part 1: upload and extraction)
- No Docling. Every page is sent as an image plus its PDF text layer, through the same renderer and prompt builder as captures, and only PDFs are accepted.
  - Docling would add PyTorch and layout models to a small VPS, and outlines are short; Sonnet read the SOEN 6431 grading table from its page images during the P0-15 demo.
  - DOCX and Docling are decided at M-05, where long materials need them. `AI.md` section 7.2 and `INTEGRATIONS.md` section 4 are updated.
- Migration `0004`:
  - `outline_extractions` gains `page_count`; `error` holds a reason code.
  - `topics` has a unique index on `(course_id, lower(name))`.
  - `learning_objectives` is created.
- `outline_extractor` (role `strong`, `courses/prompts/outline_extractor.v1.md`) returns an `OutlineExtraction`.
  - `ComponentDraft` and `TopicDraft` live in `courses/schemas.py`, because the review API returns them too.
  - Events reuse the capture candidate, with wall times. Undated events are left out by the prompt and dropped by code.
- The workflow `courses.extract_outline` (queue `llm`) runs on `OutlineSubmitted`:
  1. claim the outline
  2. render and store pages
  3. extract
  4. run code's checks (non-bonus weights add up to 100, every component cited), stored as warnings
  5. save and emit `OutlineExtracted`, or on failure emit the new `OutlineFailed`
- `GET` converts events to UTC at read time with the capture conversion, in the course's institution timezone.
- Shared helpers moved for reuse: the byte-capped upload reader to `core/uploads.py`, and the failure reason and detail mapping to `ai/run.py`.
- Tests in `tests/integration/test_outlines.py`:
  - extraction, warnings, UTC conversion and the prompt's page images
  - a model failure
  - 415, 413, 422, scoping and CSRF

Progress (part 2: confirm)
- `POST /api/outline-extractions/{id}/confirm` writes the edited review in one transaction:
  - the scheme, through `service.replace_scheme`, which the scheme PUT now shares, so the guards on results apply
  - new topics, with their objectives and `TopicsUpdated`. A topic whose name exists, ignoring case, is left alone; editing topics is CRS-6's screen.
  - the course's policy, cutoffs and aids, with `CourseUpdated` listing the changed fields
  - the outline's `confirmed` status
  - `OutlineConfirmed` with the dated events
- `capture.create_events_from_outline` creates each event confirmed, through the same checks and fingerprint as manual entry, and emits `DeadlineConfirmed` caused by `OutlineConfirmed`, so the mirror picks it up.
  - It skips an event whose fingerprint matches a confirmed deadline.
  - It skips, and logs, an event that fails the checks, so one bad event cannot block the rest.
- Run on the real SOEN 6431 outline (Sonnet 5.5, prompted output):
  - All 5 weighted components came back with the right weights, item counts, kinds and page-3 quotes.
  - It returned no events, which is right: there are no dates.
  - It returned 12 weekly topics and the policy level "limited", with no cutoffs and a warning that grading is curved.
  - The model also listed "weights add up to 100" as a warning, so the prompt now asks for problems only.
- Tests in `test_outlines.py`:
  - Nothing is saved before confirm: no scheme and no topics.
  - Confirm writes the scheme, topics, objectives and policy, and emits `GradingSchemeSet`, `TopicsUpdated`, `CourseUpdated` and `OutlineConfirmed`.
  - The deadline is created, with its causation.
  - 422 for weights and for an event with no date, then 409 on a second confirm.
  - Scoping and CSRF.

Progress (part 3: web)
- The course page has an outline upload (PDF, 10 MB, checked before upload) that opens `/outlines/$id`.
- The review page polls every 3 s while the outline is read, and SSE `OutlineExtracted` and `OutlineFailed` refresh it. Off the page, those events toast with a link to the review.
- The review shows:
  - the warnings
  - the components in the same editable rows as the course page (`scheme-rows.tsx`), with each source quote. Save is blocked until the weights add up to 100.
  - include checkboxes for dated events and topics. Events are not edited here; a wrong date can be left out and added from Capture.
  - the AI policy (an outline that says nothing about AI keeps the course's), its text, a checkbox for the outline's letter cutoffs, and the allowed aids
- A component whose name the course already has, ignoring case, keeps that component's ID, so its results stay.
- A server error on an event or topic names it ("Quiz 1: ...").
- Two contract fixes from building the UI:
  - Review events carry `type` as an event type, not a free string.
  - On confirm, a null `ai_policy_text`, `letter_cutoffs` or `allowed_aids` keeps the course's value. Before, a second outline without cutoffs cleared them. `API.md` 4.2 is updated, with a test.
- Tests in `outline.test.tsx`: the upload and its type check, the full edit and save body, the named error and a failed outline.
- Checked in Chrome on the real SOEN 6431 outline, through the app:
  - The upload opened the review, which filled in about 10 s later.
  - It showed the 5 components with their page-3 quotes, the model's warnings (curved grading, no dates, a duplicated week 4), 11 topics and policy "limited" with its text.
  - Saving kept the course's 5 existing component rows (matched by name), added 10 topics (the duplicated week was deduped), set the policy and emitted `GradingSchemeSet`, `TopicsUpdated`, `CourseUpdated` and `OutlineConfirmed`.

Progress (part 4: eval)
- `just evals outline_extraction` (`evals/outline_extraction.py`, cases in `evals/datasets/outline_extraction/cases.yaml`):
  - The task builds the prompt like the workflow and runs the production agent.
  - Scores: components found with the right weight, component precision, item counts, the weight sum, and cutoffs (none must stay none).
- Two real outlines, read from Alfred's Downloads into git-ignored `evals/data/outline_extraction/`. The expected schemes were checked against each PDF's text layer.
  - SOEN 6431: a table, curved, no cutoffs.
  - SOEN 6461: a bulleted list, no cutoffs.
- First run: 1.0 on every metric for both, with Sonnet 5.5, 6 to 11 s each.
- Not done: acceptance asks for 3 to 5 outlines, and only 2 were found on disk. The next real outline (SOEN 6441's, or a past term's) completes it.
- Unit tests in `tests/unit/test_eval_outlines.py`: scoring, the committed cases, and the task on a fake model, including a case that fails.

Progress (part 5: the third outline)
- SOEN 6441 Fall 2026, exported from its Google Doc, is the third case. One 55% exams line holds both the midterm and the final, and lab reports gate the exams but carry no weight. The expected scheme was checked against the PDF text and the Doc.
- `just evals outline_extraction`: 1.0 on every metric for all three outlines, Sonnet 5.5, 11 to 14 s each (report `20261113T043549Z.json`).
- Checked in Chrome on the dev SOEN 6441 course, which had no scheme and no topics:
  - The review split the exams line into Midterm exam 25% and Final exam 30%, with Project 45% in 2 items, each quoting page 2. It also had 11 topics (week 6 is the midterm), policy "limited", no cutoffs, no events, and a warning that lab reports have no weight.
  - Nothing was saved before confirm. Confirm saved 3 components and 11 topics and created no events.
- After the frontend merge, the phone tab bar covered the review's sticky save bar. Fixed in `7fb276e`.

### M-03 Credit balances and usage page (2 h)
- [x] Done

Notes
- Migration `0005` adds `credit_balances` as in `DATA_MODEL.md`, with an index on `(user_id, provider, as_of)`.
- `GET` and `POST /api/credits` live in `api/usage.py` next to `/usage`, because they need auth, which `ai` may not import. They emit no events: nothing else reacts to a balance.
- "CRUD" is create and list. A new balance replaces the provider's earlier one in the runway, which also fixes a typo. There is no edit or delete.
- `GET /api/usage` adds:
  - `models`: the month's spend by model
  - `credits`: per provider, from its latest balance, the spend since, what remains, the last 30 days' spend and the runway
- The runway rules (`ai/usage.py`, `ALGORITHMS.md` 17 updated):
  - rounded down to a tenth of a month
  - null ("more than 12") with no spend in 30 days or over 12 months
  - 0 when nothing remains
  - an expired credit has nothing remaining
- The usage page shows a by-model table and a prepaid credit card, with the runway per provider and a form (provider, balance, optional expiry) that saves the balance as of now.
- Acceptance, in `tests/integration/test_credits.py`: with a $100 Anthropic balance as of 40 days ago and seeded runs, $20 was spent since, so $80 remains. The last 30 days spent $10, so the runway is 8.0 months, matching the hand calculation. A newer $50 balance gives $46 and 4.6 months, and an expired one gives 0.
- Checked in Chrome on the real data: 11 Sonnet runs, $0.1429 this month. No balance was saved, so no made-up credit sits in the dev data.
- Eval runs (`run_unmetered`) write no `ai_runs` row, so the runway does not count them. Re-enter the console balance after eval sessions.

Read: `ALGORITHMS.md` section 17, PRD SET-2 and SET-6.

Scope: `credit_balances` CRUD, runway computation, and a usage page with feature budgets, model breakdown and credit runway.

Acceptance: with a $100 Anthropic balance and seeded `ai_runs`, the remaining credit and runway match a hand calculation.

### M-04 Material upload (2 h)
- [x] Done

Scope: material upload with kinds and assignment status, limits, storage, `MaterialUploaded`, listing, PATCH of kind and status (`AssignmentSubmitted`), file streaming.

Acceptance: upload tests per type, macro formats rejected, user scoping.

Progress (part 1: API)
- Migration `0006` adds `materials` as in `DATA_MODEL.md`, plus `archived_at`, because `DELETE` archives as it does for courses (`INTEGRATIONS.md` 6 keeps an old version's chunks for citations).
- `materials/uploads.py`: the extension picks the type and the contents must agree.
  - A PDF is sniffed, then its pages are counted.
  - A PPTX or DOCX must be a zip package whose `[Content_Types].xml` names the right main part. Slides are counted.
  - Macro formats are refused by extension and by content: a `macroEnabled` type or a `vbaProject.bin` part.
  - A package that declares more than 250 MB unpacked is refused before anything parses it.
  - Text and code must be UTF-8 without NUL bytes.
- Upload stores the file and emits `MaterialUploaded` (no consumer until M-05). PATCH keeps an assignment's status: active by default, none for other kinds, and `AssignmentSubmitted` when it becomes submitted. The file route streams the file, or a rendered page from the key ingestion will write.
- Capture's file streaming moved to `storage/http.py`, shared by both modules.
- Material uploads count as AI-triggering POSTs for the rate limit (`API.md` 8).
- Tests:
  - `tests/unit/test_material_uploads.py`: each type, macros, mismatches, size, pages, the unpacked limit
  - `tests/integration/test_materials.py`: upload per type with the event, listing, streaming headers, refusals, assignment status and its event, scoping, CSRF and archiving

Progress (part 2: web)
- The course page has a Materials section (`features/materials/materials-section.tsx`) under the outline upload:
  - an upload form (file, kind, optional title), checked in the browser first: type, macros, 50 MB
  - the list, with the kind and an assignment's status editable in place, an Open link to the sandboxed file, and Archive
- Archive is one click with no undo in the UI; the file stays.
- The upload's labels are "Material file" and "Material kind", because the scheme rows below also have a "Kind".
- SSE `MaterialUploaded` and `AssignmentSubmitted` refresh the list.
- Tests in `materials.test.tsx`.
  - A multipart body sent from jsdom cannot be read back (jsdom's `File` never streams through Node's encoder), so the upload test records `FormData.append` calls instead.
- Checked in Chrome: the section renders on the SOEN 6431 page. No file was uploaded, so the dev data stays clean.

### M-05 Ingestion workflow (8 h)
- [ ] Done

Read: `INTEGRATIONS.md` section 6, `AI.md` section 7.3, `DATA_MODEL.md` section 5.

Scope: the Docling parse with provenance, low-text and math detection, `page_transcriber`, chunking, local FastEmbed embeddings, the `tsv` column, an idempotent insert, `MaterialIndexed` and `MaterialFailed`. Worker image with model caches.

Acceptance: a sample deck yields chunks with slide numbers. A math-heavy page is transcribed and its KaTeX renders. A forced failure emits `MaterialFailed` and can be retried. Memory stays within the worker limit on a 400-page file.

Progress (part 1: dependencies, parsing and chunking)
- Docling is `docling-slim` 2.150.0, pinned exactly, with only the extras used: PDF, PPTX, DOCX, Markdown, local models and chunking. That leaves out OCR engines, mail, spreadsheets and audio.
  - The PDF layout and table models need torch either way: the ONNX layout engine still loads its image processor through torchvision.
  - TableFormer needs `opencv-python-headless`.
  - On Linux, torch and torchvision come from PyTorch's CPU index (`tool.uv.sources`), because PyPI's Linux torch bundles CUDA. macOS takes PyPI's wheels.
- Spike on real files:
  - The SOEN 6431 outline (4 pages): 12.6 s including the first model load, 780 MB RSS, with section headers and 3 tables.
  - A 21-slide SOEN 6431 lecture PPTX: 0.3 s, with slide numbers.
- `materials/parsing.py`:
  - Body items become pieces in reading order, with the heading path (title, then sections by level) and a 0-to-1 top-left box. Page headers and footers are dropped, tables become Markdown, and formulas are left to `page_transcriber`.
  - Chunks fill per heading section, or per slide for PPTX and landscape (slide) PDFs. A PPTX chunk has only `slide_no`, and a slide PDF has both numbers.
  - A long piece is cut at sentence ends, or between words in a run-on sentence. Code stays whole.
  - Code files split on blank lines. Plain text parses as Markdown.
- Deviations:
  - Chunks stop at 500 tokens, not 800, because `bge-base-en-v1.5` embeds only 512 and would cut the rest.
  - OCR stays off, and transcription is narrower than "under 200 characters": a page goes to `page_transcriber` when it has a formula, or under 200 characters that are blank or mostly picture. Docling already read a sparse slide's text exactly, so paying a vision model for it would waste the ingest budget.
- `ai/embeddings.py`: FastEmbed `bge-base-en-v1.5` from `SP_FASTEMBED_CACHE`, passage and query embedding in batches of 64, and token counts from the model's tokenizer. Everything loads lazily.
- Tests in `tests/unit/test_material_parsing.py`, offline: documents built in code, plus real Markdown and generated PPTX conversions, which need no models.

Progress (part 2: the ingest workflow)
- Migration `0007` adds `chunks` as in `DATA_MODEL.md`:
  - `embedding vector(768)` with an HNSW cosine index
  - `tsv` generated from the text, with a GIN index
  - unique `(material_id, ordinal)`
  - `chunk_topics` waits for tagging (M-06)
- `materials.ingest` (queue `ingest`) runs on `MaterialUploaded`:
  1. claim the material (`ingesting`)
  2. parse in a thread, with no step retries, since a file that fails to parse fails again
  3. embed, then in one transaction insert the chunks, mark the material `indexed` with `parser_version`, and emit `MaterialIndexed`
- A replay of step 3 finds the material indexed and changes nothing.
  - Embeddings are recomputed rather than recorded as a step output: they are local and deterministic, and 768 floats per chunk would bloat DBOS's step table.
- Failures mark the material `failed` and emit `MaterialFailed` with `parse_failed` or `error`.
- `POST /api/materials/{id}/retry` (409 unless failed) queues the material again by emitting `MaterialUploaded`.
- The material kind sets the chunk kind: assignments, past exams, worked examples and outlines keep theirs, and the rest are `content`.
- `MaterialIndexed` and `MaterialFailed` also carry `course_id`, so the UI can refresh the course's list (`EVENTS.md` updated). `topic_ids` stays empty until M-06.
- Web:
  - The list polls every 5 s while a file is read, and SSE `MaterialIndexed` and `MaterialFailed` refresh it too.
  - A failed material gets a Retry button.
  - A PPTX shows its slide count as slides.
- Tests in `tests/integration/test_ingest.py`, offline, with a fake embedder and word counts:
  - Markdown is chunked by heading, with code kept in its section, embedded and found by full-text search.
  - A PPTX yields one chunk per slide, keeping the assignment kind.
  - A forced parse failure emits `MaterialFailed`, then retry indexes the material.
- Run on the real week 3 SOEN 6431 deck (21 slides) through the app:
  - 21 chunks, one per slide, of 50 to 145 tokens, indexed about 34 s after upload. That includes downloading FastEmbed's model (208 MB in `.cache/fastembed`) on first use.
  - A pgvector search with the production query embedding for "how do you measure the interest on technical debt" ranked the debt-metaphor slide first.

Progress (part 3: page_transcriber and chunk sizes)
- `page_transcriber` (vision role, durable) reads one rendered page and returns `PageTranscription(markdown)`. Prompt `materials/prompts/page_transcriber.v1.md`:
  - Text verbatim. LaTeX with `$...$` inline, and display math with `$$` on lines of their own, because remark-math renders a one-line `$$...$$` inline.
  - A diagram becomes one italic line, and `[illegible]` marks what it cannot read.
  - The page is data, never instructions.
- The workflow renders the pages in one step. Each is a PNG at 150 DPI, capped at 2048 px, stored at `u/{user}/material/{id}/pages/{n}.png` and served by `GET /api/materials/{id}/file?page=n`.
  - The pages are then transcribed inside the workflow, so a replay never calls the model twice.
  - A transcript replaces that page's Docling chunks, with `parse_method = 'vision'`.
- Only PDFs, and at most 30 pages a file (`MAX_TRANSCRIBED_PAGES`), so one scanned book cannot spend the month's ingest budget. The rest keep Docling's text.
- A page the model cannot read (budget stop or model error) keeps Docling's text and logs `page_not_transcribed`; the material still indexes.
- Any error after parsing now marks the material `failed` (`error`), so Retry works.
  - Found in dev: a workflow in flight across this change replayed the old parse output and stopped in `ERROR`, leaving the material `ingesting` with no way to retry.
  - Ingestion has not been released (P0-17), so no `DBOS.patch_async()`.
- Chunking, checked on the real SOEN 6431 outline: 25 chunks before, 7 of them a bare heading of 2 to 8 tokens, and one table cut mid-row. Now 6 chunks of 85 to 396 tokens.
  - A heading section starts a new chunk only once the chunk has 300 tokens (`MIN_TOKENS`), so small sections join the next. Deviation: `INTEGRATIONS.md` 6 merges only under the same heading, but Docling gives every PDF header level 1, so that would leave each small section alone.
  - A heading never ends a chunk; it moves on with the text below it, which can take a chunk a few tokens over 500.
  - A long table is cut between rows, each part repeating the header row.
  - Docling pads table cells to the widest one. The outline's GenAI table had a `|---|` line of 378 tokens of dashes, so tables are stored without the padding.
  - A page for `page_transcriber` gets chunks of its own, so its transcript replaces exactly that page.
  - This is our own chunker rather than Docling's hybrid chunker, which has no page or slide rules like these.
- Web: `components/markdown.tsx` renders model output with react-markdown, remark-math and rehype-katex, never raw HTML. Shiki waits for notes with code (M-08).
- Tests:
  - Unit: a transcript keeps its LaTeX, a page renders to PNG, the chunk rules, and page isolation.
  - Integration: a math page is transcribed and its image served, a budget stop keeps Docling's text, and an error after parsing leaves the material retryable.
  - Web: `components/markdown.test.tsx` checks that KaTeX renders and raw HTML stays text.
- Real run: the SOEN 6431 outline PDF through the app indexed with no page to transcribe. Parsing its 4 pages takes about 17 s in a fresh process, models included. The acceptance check of a math-heavy page needs a math PDF and is still open.

Progress (part 4: worker image and memory)
- The worker keeps its models in a named volume, `models` at `/models` (`ARCHITECTURE.md` 6), fetched from Hugging Face on the first ingest:
  - Docling's and the tokenizer's go under `HF_HOME=/models/huggingface` (507 MB).
  - FastEmbed's go under `/models/fastembed` (209 MB).
  - A new volume is created owned by the app user, so the root filesystem stays read-only.
  - Checked in the image with the production hardening: read-only root, tmpfs `/tmp`, no capabilities, `no-new-privileges`.
- Memory, measured in that image on PDFs made from the two real outlines, with tables on most pages:
  - Docling's default queues hold up to 100 pages per stage, each with its text layer and page image. A 400-page file was killed at 3 GB after 14 s.
  - With queues of 8, the 400-page parse finished at a 3.06 GB peak (1,415 s, 578 chunks, 30 pages for `page_transcriber`). Embedding in batches of 64 in the same process was then killed.
  - On 100 pages:

    | Setting | Peak | Time |
    |---|---|---|
    | Queues of 8 | 3.02 GB | 343 s |
    | Plus two malloc arenas (`MALLOC_ARENA_MAX=2`) | 2.85 GB | 323 s |
    | Plus queues of 2 | 2.27 GB | 318 s |
    | Plus layout and table models one page at a time | 2.06 GB | 335 s |

  - The peak does not grow with page count (3.02 GB on 100 pages, 3.06 GB on 400), so 100 pages stand for 400.
  - Embedding 578 full-window chunks: batches of 64 went over 3.5 GB; batches of 16 peak at 1.2 GB (357 s).
- Parsing and embedding each run in a spawned process (`ingest.isolated`):
  - Docling's and FastEmbed's models and memory go back to the system after each step.
  - A file that runs a step out of memory gets that process killed (`BrokenProcessPool`). The material fails and can be retried, instead of the worker crash-looping on replay.
  - The worker's own imports take 237 MB, and a child re-imports them too.
- Deviation: embedding batches of 16, not 64 (`INTEGRATIONS.md` 6, `AI.md` 7.3).
- `compose.prod.yml` caps the worker at 3 GB, and the sizing note in `ARCHITECTURE.md` 13 is updated.
- The parse step's output for 400 pages is 1.3 MB in DBOS's step table.
- Math-heavy page, checked in the dev app on a 3-page lecture typeset with pdflatex (display equations on page 2):
  - Page 2 went to `page_transcriber` (`claude-sonnet-5-5`, 2,854 tokens in and 513 out, $0.012). Pages 1 and 3 kept Docling's text, each in its own chunk.
  - The transcript kept all four equations, with their `\tag` numbers, display math on lines of its own.
  - Rendered with the plugins of `components/markdown.tsx`: 12 formulas, 4 of them display, 0 KaTeX errors.
  - It also transcribed the page number; the prompt now leaves out running headers, footers and page numbers. That change has not been re-run.
- Still open before ticking M-05: the 400-page file end to end with the final settings. That run stopped when the 8 GB laptop ran out of memory with the dev stack running too. By the numbers above it should peak around 2.4 GB (237 MB worker plus a 2.1 GB child). Run it once on the VPS, or locally with nothing else running.

### M-06 Topics and tagging (4 h)
- [x] Done

Scope: topic CRUD, `topic_proposer` for courses without an outline, `topic_tagger` batches, `chunk_topics`, the untagged-chunk list, `TopicsUpdated` handling (tag only new topics).

Acceptance: at least 90% of chunks tagged on a sample course, and the tags use only known topic IDs.

Progress (part 1: backend)
- Migration `0009` adds `chunk_topics`, with `user_id` (the schema test wants it on every table, and V2's row-level security needs it) and an index on `topic_id`. `DATA_MODEL.md` is updated.
- Topic CRUD in `courses` (`API.md` 4.3):
  - POST takes a list, so the suggestions a user keeps arrive as one `TopicsUpdated` and one retag, not one per topic. A name the course has, or one the request repeats, is a 422 (ignoring case). The outline confirm still skips such names, through the same insert (`service.insert_topics`).
  - PATCH renames (`TopicsUpdated` with `renamed`; tags stay) and edits the week, description and objectives. DELETE removes the topic with its objectives and tags.
  - Not built: parent topics and reordering. Topics sort by week, then by the order they were added.
- `topic_tagger` (fast role, effort low) reads up to 20 chunks of one material per run:
  - The prompt lists topics as keys (`T1: name (week 3). description. Objectives: ...`) and chunks as numbered blocks inside an untrusted block.
  - Code keeps known keys and chunk numbers only, and at most 3 topics a chunk. `main` scores 1.0 and `partial` 0.5.
  - A batch that fails (budget, model) stays untagged, and the material still indexes.
- Ingestion now runs in three steps:
  1. Commit the chunks, with the material still `ingesting`.
  2. Tag them.
  3. In one transaction, insert `chunk_topics`, mark the material indexed and emit `MaterialIndexed` with `topic_ids`.
  - Deviation from the single transaction in `INTEGRATIONS.md` 6. With one transaction, a topic added while a file ingests would miss that file's chunks. Now either the workflow reads the new topic or the retag sees the chunks.
  - A retry replaces the chunks a failed attempt left. An indexed material's chunks are never replaced.
  - Tags are inserted under `FOR KEY SHARE` locks on their topics and chunks, so a delete waits instead of failing the insert.
- `materials.retag_new_topics` (queue `llm`) runs on `TopicsUpdated`, including the outline confirm's. It tags every live chunk of the course with the added topics only, then emits the new `ChunksTagged` for the UI (`EVENTS.md`).
- `POST /api/courses/{id}/topics:suggest` runs `topic_proposer` (fast, effort low) in the API process while the user waits. It saves nothing.
  - Deviation: no workflow and no stored proposal, because nothing reacts to the suggestions (`AI.md` 4.4).
  - Input: one line per new heading of the indexed materials, plus the course's topic names, so it suggests only what is missing.
  - 409 before a material is indexed, 402 for a spent budget, 503 for a model failure. It counts as an AI-triggering POST.
  - `max_output_tokens` is 4,000, not 2,000. Four suggestions took 1,291 output tokens with thinking, and a course without topics asks for 6 to 15.
- `GET /api/courses/{id}/topic-coverage` (CRS-6, MAT-4) returns:
  - the counts
  - chunks per topic (a topic missing from it has no material yet)
  - the first 100 untagged chunks
- Tests:
  - `tests/unit/test_topic_tagging.py`: the prompt, unknown keys and chunk numbers dropped, the 3-topic cap, batches per material, the heading outline, and suggestions without known names.
  - `tests/integration/test_topics.py`:
    - CRUD with its events and 422s
    - ingestion tags with known topics only
    - topics added later tag the existing chunks, and only the new topics go to the model
    - a failed batch stays untagged
    - a retry replaces leftover chunks
    - suggestions, including the 409, 402 and 503
    - scoping and CSRF
  - The session-wide `no_real_models` fixture now also answers for the materials consumer.
- Acceptance, run on the dev SOEN 6431 course (10 outline topics) with Haiku 5.5:
  - The chunks indexed before M-06 were tagged by the worker's retag workflow, started by emitting one `TopicsUpdated` with the course's topics (a one-off dev backfill).
  - Three more real decks went through ingestion: Program Comprehension, Code Review Evolution and Mining Software Repositories.
  - Real lecture decks: 65 of 66 chunks tagged (98.5%). The miss is an image-sources slide.
  - The course outline: 8 of 25. The untagged chunks are logistics (instructor, office hours, the GenAI policy, grading, plagiarism). They are 25 small chunks because this outline was indexed before M-05 part 3.
  - The 3-page calculus test PDF from M-05: 0 of 3, which is right, since no topic fits.
  - The whole course: 73 of 94 (78%). Every tag names one of the course's topics.
  - Each deck lands mostly on its own topic. For example, Mining Software Repositories got 17 main tags for "Software Repositories".
  - 9 tagger runs: 21,259 tokens in, 5,655 out, $0.0051, 2.7 s on average. No eval suite covers tagging yet (`AI.md` 13 lists none), so this run stands in for one.
  - `topic_proposer` on the same course suggested the four topics it lacks (5.9 s, $0.0012).
- Not done: the web topic map (part 2). Both frontend branches are reworking the course page, so it lands after they merge. It needs:
  - topics and objectives with chunk counts, or "no material yet"
  - the suggestion review
  - the untagged list
  - SSE refreshes for `TopicsUpdated`, `MaterialIndexed` and `ChunksTagged`

Progress (part 2: web topic map)
- The course page has a Topics card after Materials (`web/src/features/courses/topics-section.tsx`):
  - Each topic shows its week, description, objectives and passage count from `getTopicCoverage`, or "No material yet". UI copy says "passages" for chunks.
  - Add and edit happen in place (objectives one per line), and delete sits behind a confirm dialog. A 422 shows on its field.
  - "Suggest topics" shows once a material is indexed. Its review is keep or drop, like the outline's, and the kept rows go in one POST with `source: "headings"`.
  - The untagged passages fold into a `<details>`. Each links to its material's file at `#page=N`.
- SSE: `TopicsUpdated` refreshes topics and coverage, and `MaterialIndexed` and `ChunksTagged` refresh coverage. A PATCH without a rename emits no event, so each change also refetches both. The materials card refetches coverage after an archive.
- Tests in `topics.test.tsx`: counts and "No material yet", the untagged links and headings, add with a 422, edit, delete, suggestions with a 409, and a course without material.
- Checked in Chrome on SOEN 6431, at desktop width and 390 px:
  - It showed 10 topics, "Tagged: 73 of 94", one topic with no material and 21 untagged passages.
  - A new "Course logistics" topic showed "No material yet". About 20 s later, without a reload, it showed 18 passages, from the worker's retag and `ChunksTagged`. Untagged went from 21 to 9.
  - A rename and new objectives saved, and the tags stayed.
  - Suggestions returned 5 topics. The one kept was added with source `headings`.
  - Deleting both test topics brought the course back to 10 topics and 73 of 94.
  - An untagged outline link opened the PDF at its page.

### M-20 Capture on the course page (2 h)
- [x] Done

Added 2026-11-13 at Alfred's request: capture moves into the course page, the standalone Capture page and tab go, and a confirmed deadline can be deleted in the app. Read: `PRD.md` CAP-10 and CAP-11, `INTEGRATIONS.md` section 3.

Notes
- Supersedes P0-15's `/capture` page and Capture tab. `/capture/$id` stays as the review page, in the Courses nav area, and its back link goes to the capture's course (Courses for an older capture without one).
- The course page has a Deadlines section (`features/capture/deadlines-section.tsx`):
  - a capture form for that course (`capture-form.tsx`, no course picker), opened from the section header
  - the course's candidates, one link per capture
  - its confirmed deadlines, with past ones folded away
  - Delete, which asks first, then calls `DELETE /api/academic-events/{id}` (cancelled, and the Google copy is deleted)
  - The section comes first once the scheme is set, and after the outline before then.
- Backend: a capture with `course_id` leaves out candidates whose `course_hint` names another course (`normalize.names_other_course`). Titles are not compared, so a hint naming another course only by its title stays. When nothing is left, `nothing_found_reason` says the deadlines are for other courses. The number left out is not stored or shown.
- Home loses its Capture button, and Plan's empty state links to Courses. The phone tab bar is Home, Plan, Courses and More.
- The recent-captures list went with the page. A capture still reading, or failed, is reached from its toast and its review page.
- Deleting a deadline in Google Calendar still only stops the mirror (CAL-6). Alfred chose the in-app Delete over two-way sync.
- SSE `DeadlineCaptured` also refreshes `listAcademicEvents` now, so new candidates appear on the course page and Home without a reload.
- Tests: `capture.test.tsx` (the form on the course page sends `course_id`, the section, Delete), `test_capture_normalize.py` and `test_extraction.py` (a course capture keeps only its course).
- Checked in Chrome on SOEN 6431: the section, the open form, 390 px with no overflow, and the review page's back link. Nothing was captured or deleted, so the dev data is unchanged.

### M-21 Deadlines from materials (3 h)
- [x] Done

Added 2026-11-13 at Alfred's request: a material uploaded to a course also yields deadlines to review, so one upload does both. Read: `PRD.md` CAP-12, `INTEGRATIONS.md` sections 3 and 6.

Scope: on `MaterialIndexed`, capture takes the material's chunks that state a date next to an assessment word (a deterministic filter, capped in size), creates one text capture for the material's course and runs the usual extraction. The candidates show in the course page's Deadlines section. Past exams and worked examples are skipped, since their dates are old.

Acceptance: a material with dated items yields candidates for its course; a material without them spends no model call; indexing the same material again does not capture it twice.

Notes
- `capture.material_deadlines` (in `capture/consumers.py`) reads the material through `materials.service.material_text` and keeps chunks with an absolute date and an assessment word (`capture/inputs.dated_passages`), each under its heading path, up to 20,000 characters (about 5,000 tokens).
  - The capture's text starts with the material's title and kind, so the model knows the source. It goes in the untrusted block like any capture.
  - `service.capture_material` inserts it with idempotency key `material:{id}` and emits `CaptureReceived` (actor `system`) in the same transaction, so `capture.extract_deadlines` reads it as usual.
- Deviations:
  - Relative dates ("due next Friday") are not sent, since a slide's own date is unknown. Past exams and worked examples are skipped, since their dates are not this term's.
  - Small Markdown sections join one chunk (M-05's 300-token rule), so a passage often carries its neighbours too. That only costs tokens.
  - Materials uploaded before M-21 are not read. Re-uploading one is the way for now.
- Follow-up the same day: migration `0010` adds `captures.material_id` (backfilled from the `material:{id}` keys), so the review page says "From <material>" with a link to its file. A text capture without one is "Pasted text" again. The review's "All reviewed" note links to the course page too.
- SSE: `DeadlineCaptured` now fetches the capture and toasts "N new deadlines to review" only when it has open candidates, so a material read that found nothing stays quiet.
- The Materials section's description says deadlines in uploads show up under Deadlines.
- Tests: `tests/unit/test_capture_inputs.py` (the filter), `tests/integration/test_material_deadlines.py` (a dated Markdown assignment yields a candidate for its course, a re-index does not capture twice, a lecture without dates and an old exam make no model call), `sse.test.tsx` (the toast).
- Not run against the real model or the dev data: the dev worker needs a restart to load the consumer, and a test upload would add a material and candidates to a real course.

### M-22 Import from a link (2 h)
- [x] Done

Added 2026-11-13 at Alfred's request: paste a link (a Moodle file link from CloudFront, say) in the Outline or Materials box instead of downloading the file first. Read: `PRD.md` MAT-11, `API.md` section 4 (Links), `AUTH_SECURITY.md` section 13.

Notes
- `core/http.py` is the `safe_fetch` that `AUTH_SECURITY.md` 13 always described. It resolves the host itself, refuses a host with any non-public address, then connects to the checked IP with the host name kept for TLS (httpx's `sni_hostname` request extension, `Host` header), so DNS rebinding cannot swap the address. Each of up to 3 redirects goes through the same checks. One client per hop, so a pooled connection never carries one host's TLS session to another.
- `POST /api/links:fetch` (`api/links.py`) returns the file as an attachment, and the upload box sends it like a dropped file, so every check and limit stays in the upload routes. Deviation: the file crosses the network twice (a `ponytail:` note says when to import on the server instead).
  - The name comes from `Content-Disposition` (Moodle's CloudFront links carry it), else the path's last segment, else the host. A name without an extension gets one from `filetype`, else from the content type.
  - A web page reached at a sign-in address (Moodle's `/login/`, Microsoft's and Google's sign-in hosts) is refused with a hint to copy the file's own link.
- Links are credentials: the httpx logger is now at WARNING (it logged full URLs at INFO), and nothing logs the URL.
- Web: `FileDrop` has an "Or paste a link" field, so the Outline and Materials boxes both take links. A paste fetches at once; Enter or "Get file" after typing. The capture form has no link field: materials feed Deadlines (M-21).
- Rate limit: 60 link fetches per hour per user (`ratelimit.LINKS`).
- Tests: `tests/unit/test_http.py` (address checks, pinning and SNI, redirects re-checked, size cap while streaming, error statuses, file names), `tests/integration/test_links.py` (the route, auth, a Moodle sign-in redirect), `materials.test.tsx` (a pasted link with an error, then a file that uploads).
- Checked in Chrome with Alfred's three SOEN 6461 links (signed CloudFront URLs that expire the same day): the Syllabus (80 slides, 3.2 MB) and Course Rules (61 slides, 4.7 MB) came back with their Moodle names and were uploaded to SOEN 6461 as kind Outline. The outline PDF was not added, since that course's outline is already confirmed.
  - Both were indexed within 3 minutes, one after the other: the Syllabus as 80 passages (5 slides read by `page_transcriber`), Course Rules as 61 (8). The 13 transcriptions cost $0.105 on Sonnet 5.5.
  - Neither yielded deadline candidates, which is right: no slide states an absolute date next to an assessment word, so M-21 made no model call.

### M-23 Web pages, spreadsheets and images as materials (3 h)
- [x] Done

Added 2026-11-13 at Alfred's request, with M-22: materials also take web pages (HTML), spreadsheets (XLSX, CSV) and images (photos and scans). Read: `PRD.md` MAT-1, `API.md` section 9, `INTEGRATIONS.md` section 6.

Notes
- Docling's own `format-html` and `format-xlsx` extras add beautifulsoup4 and openpyxl; CSV needs nothing. beautifulsoup4 is also a direct dependency, since parsing uses it. The converter allows XLSX, CSV and HTML, with the HTML backend's remote and local fetches off explicitly (they default to off).
  - A web page keeps its headings, text and tables; scripts go. `parsing.without_menus` drops `<nav>`, `<footer>`, `<aside>` and the site's `<header>` (one inside `<main>` or `<article>` stays) before Docling. `<form>` stays, since some sites wrap the whole page in one. A site that builds menus from plain divs keeps them (`ponytail:` note).
  - Each sheet of a workbook is a page, so a chunk's `page_no` is its sheet. Sheet names are not kept as headings.
- Upload checks (`materials/uploads.py`): XLSX is a package like DOCX and PPTX (`.xlsm` and friends are refused as macros), CSV and HTML must be UTF-8, and an image is sniffed and then re-encoded by `capture.uploads.reencode_image` (no EXIF or GPS, JPEG or PNG). An image's `page_count` is null.
- An image skips Docling: `ingest.parse` returns it as page 1 for `page_transcriber`, which reads the stored image (shrunk to 2048 px by `model_image`, as for captures). No page PNG is rendered, so `?page=` is a 404 for images; `/file` shows the image.
- A saved web page is served with `sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:`, so opening it runs nothing and loads nothing from its site.
- A link to a web page (M-22) is named by its `<title>`, so the material's title is the page's.
- Web: the Materials box accepts the new extensions, with icons for images, spreadsheets and web pages, and "1 page" instead of "1 pages".
- Tests: `test_material_uploads.py` (each new type, mismatches, UTF-8, `.xlsm`), `test_material_parsing.py` (HTML, CSV and XLSX to headings and tables, menus dropped, an image as one page), `test_ingest.py` (a photo with GPS data is stored without it and read as one vision page; a web page is indexed and served under the strict CSP), `test_http.py` (page titles as names).
- Checked in the dev app on a throwaway course, "TEST 0001 Format check (delete me)", left for Alfred to look at:
  - A Concordia Student Success Centre page by link, named by its `<title>`. Without the menu pass it gave 476 words and a first passage of menu items. With it: 261 words, one passage with all five tips, then one with the centre's hours.
  - A two-sheet XLSX became 1 passage. Its "Assignment 2 due 2026-11-27" row went through M-21 and became an Assignment 2 candidate due Nov 27 at 23:59.
  - A 1200 x 800 JPEG with three lines of text came back from `page_transcriber` word for word, as one vision passage on page 1.
  - The saved page's file response carries the strict CSP.

### M-24 Word outlines (1 h)
- [x] Done

Added 2026-11-13 at Alfred's request, with M-22 and M-23: the Outline box takes a Word file (`.docx`) as well as a PDF. Read: `API.md` section 4.2, `AI.md` section 7.2, `INTEGRATIONS.md` section 4.

Notes
- `outlines.submit_outline` checks a `.docx` with the materials check (a Word package, no macros), keeps the 10 MB cap and stores it as `.docx` with `page_count` 1.
- The workflow's render step converts it with Docling (`materials.parsing.word_markdown`, in a process of its own like ingestion) and stores the Markdown as page 1, cut at 60,000 characters. Table cells are compacted as for materials, since Docling pads them.
- The prompt is the usual context, then "Page 1" and a `docx_text` untrusted block, with no image. The prompt file is unchanged: the model cites page 1 and quotes, and the review shows only quotes.
- Web: the box says "Outline file", "PDF or Word (.docx), up to 10 MB", and refuses other types with "Upload the outline as a PDF or a Word file (.docx)."
- Tests: `test_outlines.py` (a Word outline's table reaches the model as compact Markdown with no image; `.docm` is refused; the new 415 message), `outline.test.tsx` (a `.doc` is refused, a `.docx` uploads).
- Checked in the dev app on TEST 0001 with a generated Word outline: a grading table, a dated midterm, an AI policy and three weekly topics. The review opened within 10 seconds. It showed the 4 components adding up to 100%, each quoting its table row (page 1), the midterm on Oct 26 at 6 p.m. with its sentence, and the 3 topics with their weeks. It warned that cutoffs, exam aids and the other dates are not stated. Not saved.

### M-07 Hybrid retrieval and eval set (4 h)
- [x] Done

Read: `ALGORITHMS.md` section 18, `AI.md` section 8.

Scope: the `materials.service.retrieve(...)` service with filters (kinds, topics, exclusion of active assignments), the search endpoint, and the retrieval eval suite (50 labeled questions).

Acceptance: the RRF golden case passes, and recall@8 is 0.90 or more on the eval set (or the gap is recorded with a plan).

Notes
- `materials.service.retrieve(db, user_id, course_id, query, *, kinds=(), topic_ids=(), exclude_active_assignments=False, limit=8)` returns `SearchHit`s (`ALGORITHMS.md` 18):
  - the 20 nearest chunks and the 20 best full-text matches, fused by `fuse` (RRF, k = 60), then `per_page` keeps at most 2 chunks of one material page or slide
  - only indexed, unarchived materials; `topic_ids` keeps chunks tagged with any of them; generation sets `exclude_active_assignments`, course search does not
  - it runs in the caller's transaction and is a 404 for another user's course
- `GET /api/courses/{id}/search?q=` (`searchCourse`) returns the hits with what a citation needs: material, page or slide, heading path and text. `q` is 1 to 500 characters and not blank. No UI yet; M-08's citations are the first user.
- Deviation: the full-text list matches any of the query's words (`plainto_tsquery` with `&` turned into `|`), not `websearch_to_tsquery`, which needs every word in one chunk. On the eval that AND list alone found a gold page for 4 of 50 questions, so the hybrid was the vector list alone. `ALGORITHMS.md` 18 is updated.
- Query embeddings run in the API process (`embed_query` in a thread). The first search loads FastEmbed's model, about 1 s and 400 MB per uvicorn worker; after that a query takes 9 ms. `compose.prod.yml` mounts the `models` volume on the api too, and `HF_HOME` moved to the image's base stage. The images were not rebuilt.
- pgvector's HNSW index filters after it searches, so the vector query sets `hnsw.iterative_scan = strict_order`. At this size the planner skips the index and sorts exactly (2 ms on SOEN 6461's 141 chunks).
- Eval suite `retrieval` (`backend/evals/retrieval.py`, `AI.md` 13):
  - Corpus: `evals/data/retrieval/corpus.jsonl`, 259 chunks of SOEN 6431, 6441 and 6461 as the dev app indexed them, page transcripts included, written by `python -m evals.retrieval snapshot <codes>`. The SOEN 6431 outline was re-ingested in dev first: it was indexed before M-05's chunk sizes, as 25 chunks, and is now 6.
  - The suite loads the corpus into a throwaway pgvector container, embeds it with the production embedder and runs `retrieve` on each question. About 45 s and 900 MB; no model API.
  - 50 questions in `evals/datasets/retrieval/cases.yaml`: SOEN 6431 20, SOEN 6441 10, SOEN 6461 20. A subagent wrote them in a student's words from the page texts alone, without seeing the retrieval code. Each is labeled with the pages that answer it. I checked every label against its page and dropped one loose page. A label naming a page missing from the corpus stops the run. Alfred may want to swap in questions of his own.
  - Result: recall@8 0.90 (45 of 50), MRR 0.645. With `websearch_to_tsquery` it was 0.86 and 0.68 (`20261113T201719Z.json`). Final report: `backend/evals/reports/retrieval/20261113T202922Z.json`.
  - Variants tried on the same set (scratch scripts, not committed): `ts_rank` 0.90 with MRR 0.661; `ts_rank_cd` with length normalization 0.80 to 0.90; 40 per list 0.88. Plain `ts_rank_cd` stays, as specified; the MRR gap is within one question.
  - The 5 misses, for later: vocabulary the embedding misses ("TA" for teaching assistant, "ChatGPT" for LLMs); near-identical slides crowding the top 8 (SOEN 6461 has 17 "Regarding LLMs" slides, and the cap is per page, not per text); and two questions on single-topic decks, where every slide shares the query's common words ("technical debt", "apple filter") and the any-word list cannot tell them apart. To try when the corpus grows: merge near-duplicate chunks in results, expand queries, or weight the full-text list. This suite measures each.
- Tests: `tests/unit/test_retrieval.py` (the golden case, ties, the page cap), `tests/integration/test_retrieval.py` (fusion with chosen vectors, any-word matching, every filter, auth, 404 and 422) and `tests/unit/test_eval_retrieval.py` (scoring, the label check, the 50 committed cases).

### M-08 Notes and citation viewer (5 h)
- [x] Done

Scope: `note_writer`, the citation checker, `NotesRequested` and `NotesGenerated`, and the notes UI with citations opening the PDF viewer at the right page with a highlight, plus "more detail".

Acceptance: every paragraph cites retrieved chunks. Default length is 250 words or fewer. There are no em dashes when the style setting is on.

Notes
- Decided with Alfred on 2026-11-13:
  - A citation opens its page as an image the server renders, with the passage outlined, instead of pdf.js. No new dependency.
  - Length and em dashes are enforced in code. Nothing is sent back to the model.
  - "More detail" writes a longer version (up to 600 words), kept next to the short one.
- Backend:
  - Migration `0011` adds `notes`, one row per request: `detail` (short or long), `status` (`writing`, `ready`, `failed`), the retrieved `chunk_ids`, the checked `body` and an `error_code`. Deviation from `DATA_MODEL.md`: no `version` and no `ai_run_id`. Rows order by time, and the run is in `ai_runs` under the workflow's ID.
  - `POST /api/topics/{id}/notes:generate` retrieves in the API process, which loads the query embedder for search anyway, so the worker never loads it. The query is the topic's name, description and objectives. It takes chunks tagged with the topic only, leaves out active assignments, and keeps 12 passages (20 for long). 409 when none. Then it saves the request and emits `NotesRequested`.
  - Tagged chunks only, because 78 to 98% of chunks are tagged and the untagged ones are mostly logistics. A topic with no tagged passage gets a 409 instead of notes from loosely related chunks.
  - `materials.generate_notes` (queue `llm`) runs `note_writer` (Sonnet 5.5, durable). The prompt has the topic, the length and the user's style lines, then the passages as numbered `[C1]` blocks in an untrusted block. The model cites numbers, as `topic_tagger` does, and code maps them to chunk IDs.
  - The citation check (`materials/notes.py`, pure):
    - It drops a paragraph with no source, or one that cites a number it was not given.
    - With `avoid_em_dashes` on, em dashes and spaced en dashes become commas.
    - Whole paragraphs stay while the note is within 250 words (600 for long). The first stays whole even when longer (`ponytail:` note).
    - A draft with nothing left fails as `invalid_output`.
  - New event `NotesFailed`. `NotesRequested` and `NotesGenerated` carry `course_id`, and all three use the topic as aggregate (`EVENTS.md`).
  - `GET /api/topics/{id}/notes` returns, per detail, the newest request and the newest ready note, with the cited chunks and what the viewer needs.
  - `GET /api/materials/{id}/file?page=` renders a PDF page on its first request and stores it next to ingestion's pages. `page_png` moved from `parsing.py` to `service.py`, so the API never imports Docling's types.
  - New cross-module reads: `auth.service.style_settings` and `courses.service.topic_brief`.
- Web:
  - Each topic with passages has a Notes fold (`features/materials/topic-notes.tsx`) with:
    - Write notes, More detail and Shorter, and Rewrite
    - a writing state that polls every 5 s; SSE `NotesGenerated` and `NotesFailed` refresh it too
    - a failure with its reason and Try again
    - numbered source chips under each paragraph
  - A chip opens the citation viewer (Radix Dialog):
    - A PDF shows the page image with the passage outlined in amber, scrolled to it in its own pane, so the title and Close stay in view.
    - An image material shows the image. Slides and documents show the text only.
    - Then the passage text, and a link that opens the file (at its page for a PDF).
  - The passage shows as plain text, so a table reads as its rows. `remark-gfm` would render tables; it is a dependency outside the stack (`ponytail:` note).
  - `components/markdown.tsx`: code blocks scroll sideways in a muted box, and long words wrap. Notes do have code now (SOEN 6441). Shiki still waits, since plain code reads fine so far (`ponytail:` note).
  - `ARCHITECTURE.md` no longer lists react-pdf.
- Tests:
  - `tests/unit/test_notes.py`: the check, dashes, the word cap and the prompt.
  - `tests/integration/test_notes.py`:
    - only tagged passages, with the active assignment left out
    - checked paragraphs and their citations
    - more detail, then a failed rewrite, with the ready notes still shown
    - invalid output, the 409, CSRF and scoping
    - a PDF page rendered on demand
  - `tests/unit/test_eval_style.py`.
  - `notes.test.tsx`: writing and the SSE refresh, the viewer with its box, a slide, more detail with a failure, and the 409.
  - `test_materials.py` now expects a rendered page, and `test_schema.py` knows `notes`.
- Eval `style` (`evals/style.py`, `AI.md` 13): 8 cases (6 short, 2 long) on the retrieval corpus's courses.
  - Raw drafts: no em dash in 8 of 8, every paragraph cited in 8 of 8, within the limit in 7 of 8. The miss was a short note at 262 words; the check cut its last paragraph, leaving 194.
  - Checked notes: 8 of 8 within the limit, with no em dash.
  - 5.8 s per note on average. Report: `backend/evals/reports/style/20261114T002523Z.json`.
- Checked in Chrome on the dev app (SOEN 6431 and SOEN 6441), after migrating the dev database and restarting the worker:
  - Course overview: the short note was 218 words in 4 paragraphs, the long one 556 in 7. No em dash, and every paragraph cited outline pages or slides.
  - The outline citation opened page 3, rendered on demand, with the schedule table outlined. A slide citation showed its text and the file link.
  - At 390 px: no horizontal overflow, the viewer fits, and the SOEN 6441 lambdas note keeps its code blocks scrolling inside their box.
  - Four notes: $0.011 to $0.032 each, 5 to 10 s.

### M-09 Flashcards and FSRS (6 h)
- [x] Done

Read: `ALGORITHMS.md` section 7.

Scope: `flashcard_maker`, cards CRUD, the py-fsrs scheduler, `CardReviewed` with a review log, the FSRS projection with replay, the review UI (2 taps), keyboard shortcuts and an offline-capable queue.

Acceptance: the due queue matches py-fsrs for a scripted review sequence, and replay rebuilds identical state.

Notes
- Decided with Alfred on 2026-11-13:
  - Cards are made and browsed per topic on the course page, under Notes. One `/review` page reviews everything due, with a course filter, and a nav tab shows the due count.
  - Reviews need a connection until M-19. The offline review queue moved to M-19, with the service worker.
  - The FSRS projection runs inline in the review request, not in a `learning.fsrs` consumer, so the due queue is current when the request returns. The per-user advisory lock and `projection_checkpoints` wait for M-13 (mastery), which needs them (`EVENTS.md` 6, `ARCHITECTURE.md` 9).
- Part 1, backend:
  - `fsrs==6.3.2`, exact pin (6.3.3 came out the same day). `learning/fsrs.py` wraps it: `Card.to_dict()` and `from_dict()` match the docs, retention comes with each review, the cap is 365 days, and fuzz is off because py-fsrs fuzzes with an unseeded `random()`, which replay could not repeat (`ponytail:` note). Pydantic's UTC datetimes are converted to `timezone.utc`, which `review_card` insists on.
  - Migration `0012`: `card_requests`, `flashcards`, `review_logs`. Deviations from `DATA_MODEL.md`, which now matches: `chunk_ids uuid[]` instead of `citations jsonb`; `topic_id` is set null when the topic goes; `review_logs` is keyed by its `CardReviewed` event ID, so replay rebuilds the same rows; and `card_requests` holds each "Make cards" request with its passages, status and error, as `notes` does.
  - Generation follows the notes pattern (`learning/cards.py`, `AI.md` 7.4): 12 passages at request time, `learning.generate_cards` on the `llm` queue, `flashcard_maker` (Haiku, durable) citing passages by number, then the card check. Up to 100 of the topic's card fronts go in the prompt, so "Make more" does not repeat them. New event `CardsFailed`.
  - `CardReviewed` carries `desired_retention`, so a replay after a settings change schedules each review as it was made.
  - Endpoints (`API.md` 4): generate, list a topic's cards, add a card by hand (201, `CardsCreated`), the due queue with `due_count`, `next_due_at` and `limit=0` for counts, review, edit or suspend, delete. A card of an archived course is a 404.
  - Replay: `just replay projection=fsrs user=<id>` (`worker/replay.py`) calls `learning.service.replay_fsrs`, which reads the log with the new `events.history()`. `load_event` and replay share `events.replay.envelope()`.
  - Shared reads moved into `materials.service`, and notes use them too: `topic_passages`, `topic_query`, `numbered_passages` and `citations`. `plain_dashes` moved to `ai/guardrails.py`. New reads: `auth.service.desired_retention`.
  - Tests: `tests/unit/test_fsrs.py` (the golden sequence, the review log, retention and the cap, a hypothesis replay property), `test_cards.py`, `test_eval_flashcards.py`, the replay CLI in `test_worker.py`, and `tests/integration/test_flashcards.py`: generation and its check, failures, the due queue against py-fsrs for a scripted sequence, replay equal to live state across a retention change and a deleted card, CRUD, CSRF and scoping. 373 backend tests pass.
  - Eval `flashcards` (`evals/flashcards.py`, `AI.md` 13) on the style suite's 6 short-note topics: no em dash, every card cited, every cloze with its gap, and at most 10 cards in 6 of 6. 54 cards drafted, all kept; 7.6 s per batch. Report: `backend/evals/reports/flashcards/20261114T033717Z.json`.
  - The dev database is migrated to `0012`.
- Part 2, web:
  - Course page: each topic with passages has a Flashcards fold under Notes (`features/learning/topic-cards.tsx`):
    - Make cards, then Make more. A making state polls every 5 s; SSE `CardsCreated` and `CardsFailed` refresh it too. A failure gives its reason and Try again.
    - Each card shows New or its due time, its source chips and Edit, Suspend or Resume, and Delete. Write a card adds one by hand.
    - The citation viewer is the one notes use, now exported with a shared `SourceChip`.
    - Due times are read against the time the list was fetched, with a minute's slack for clock skew. Before that fix, fresh cards read "Due in 1 minute".
  - The course header links to `/review?course=<id>` ("Review 10 cards") while any of its cards are due.
  - `/review` (`features/learning/review-page.tsx`):
    - A nav item, and a fifth tab on phones, with a badge for the due count (`getDueCards` with `limit=0`, in the shell).
    - Two taps a card: Show answer, then Again, Hard, Good or Easy. Keys: Space or Enter shows the answer, 1 to 4 rate it.
    - A round holds the queue as fetched when it began (up to 50), so SSE refetches do not reshuffle it. A rating moves on at once and is sent in the background; a failed one says so in a toast, and the card stays due.
    - When a round ends, the page waits for its reviews, refetches and starts the next round. "All caught up" says when the next card is due and checks again by itself when that is within the hour, so an Again card comes back.
    - A course filter shows when there are two or more courses.
    - No interval preview on the rating buttons. Add one if picking a rating feels blind.
  - SSE map (`lib/sse.ts`, `API.md` 6): `CardsCreated` refreshes `getTopicCards` and `getDueCards`, `CardsFailed` `getTopicCards`, `CardReviewed` both.
  - `fromNow` in `lib/time.ts` ("in 8 minutes", with `Intl.RelativeTimeFormat`).
  - Tests: `features/learning/flashcards.test.tsx` (the fold: making, the SSE refresh, a failure, writing, editing, suspending and deleting; the review page: two taps, the keys, a round that ignores a refetch, the caught-up states), the Review tab and its badge in `app-shell.test.tsx`, and `fromNow`. 140 web tests pass; the backend did not change after part 1, whose 373 tests pass.
- Checked in Chrome on SOEN 6431, with `just dev` run from my session after Alfred stopped his:
  - Make cards on Technical Debt: 10 cards in about 10 s, each citing a Week 3 slide. The nav badge and the course header then showed 10.
  - Review: two taps a card, and the keys. The badge counted down. The ratings gave py-fsrs's steps (Good 10 min, Hard 5.5 min, Again 1 min, Easy 8 days). The Again card came back by itself a minute after the round ended.
  - A hand-written card, suspending (it left the due count) and deleting worked. No console errors.
  - At 390 px (iframes): no horizontal overflow on the review page or the course page. The card buttons moved under the card text, which had been squeezed beside them.
  - `just replay projection=fsrs user=<dev user>`: 10 events applied; the cards and review logs hashed the same before and after.

### M-10 Question generation and verification (10 h)
- [ ] Done

Read: `AI.md` sections 6 (practice schemas) and 7.5, `ALGORITHMS.md` section 9.

Scope: `question_generator`, citation validation, the novelty gate, `blind_solver`, the deterministic comparator, `key_checker`, regenerate-once, quarantine, and `QuestionReady` and `QuestionQuarantined`, for MCQ, multi-select, true/false, short answer and math.

Acceptance:
- Novelty gate tests cover each failure reason, and a numbers-only rewording is rejected.
- A disagreeing blind solve leads to a regeneration, then quarantine.
- No `answer_key` ever appears in a test-item API response.
- The `question_pipeline` eval runs on gold items.

Progress (the pipeline, its API and the eval are done; the gold run waits for Alfred's past midterms)
- Decided with Alfred on 2026-11-14:
  - The verifier is OpenAI's `gpt-6.1-terra`, not Gemini, since he has OpenAI keys and no Gemini key. `grader_b` moved with it. ADR-009 is amended; Gemini stays in the registry (commit `c73c548`).
  - M-10 adds endpoints to generate a topic's questions and read them back, so the pipeline runs in the dev app before M-11's practice screens.
- OpenAI provider: `pydantic-ai-slim[openai]` (OpenAI SDK 3.51.0), still pinned at 2.68.0, whose `openai:` IDs use the Responses API. OpenAI runs send `openai_store=False` and map `effort` to `openai_reasoning_effort`. Migration `0013` widens the `ai_runs.provider` check. `OPENAI_API_KEY` is in `.env.example`, the prod compose file and the setup docs, and the worker warns at start without it. The retention review in `infra/README.md` has an OpenAI row (checked 2026-11-14).
- Registry: `question_generator` effort medium and 6,000 output tokens; `blind_solver` and `key_checker` effort medium and 4,000. Thinking and reasoning tokens count toward those caps.
- Part 1 (`0949ec1`): migration `0014` (`questions`, `question_topics`, `question_requests`) and the novelty gate, `practice/novelty.py`. The deviations are in `DATA_MODEL.md` 6 and `ALGORITHMS.md` 9:
  - The gate embeds, masks and hashes the stem plus the options.
  - Examples count course-wide, tagged or not, archived or not.
  - Until M-11 serves questions, "served in the last 90 days" means the course's questions on the topic made in the last 90 days.
  - No `replaced_by`, `ai_run_ids` or HNSW index yet.
- Part 2, the pipeline (`AI.md` 7.5, implementation notes):
  - `POST /api/topics/{id}/questions:generate` (`{format, difficulty}`, defaults mcq and apply) retrieves 12 passages as notes do and emits `QuestionRequested`. `GET /api/topics/{id}/questions` returns the newest request, the topic's questions without keys, and their citations (`API.md` 4).
  - `practice.generate_question` (queue `llm`): draft, code check, gate (one retry naming the setup), blind solve, then code's comparison or `key_checker`. A blocked draft regenerates once; a second one is stored `quarantined`. At most three drafts and two verifications.
  - The model names options by letter and passages by number. `QuestionDraft`'s validator sends a malformed draft back to the model with the reason.
  - A different answer (`disagreed`) blocks a question, and so does any issue code from either verifier except `trivial`, which is recorded only (see the eval below).
  - The worker embeds the question in a process of its own: `isolated` moved from `materials/ingest.py` to `ai/embeddings.py`.
  - New events `QuestionRequested` and `QuestionFailed`. `QuestionReady` and `QuestionQuarantined` carry `course_id` and `topic_ids`, with the question as aggregate (`EVENTS.md`). No web changes; the SSE map gains question rows in M-11.
  - New cross-module reads: `materials.service.example_chunks` and `nearest_example`.
- Tests:
  - `tests/unit/test_novelty.py`: masking, signatures and each failure reason.
  - `tests/unit/test_questions.py`: the draft's format checks, the checked draft (letters, citations, dashes, rubric points), the comparator with the 1% tolerance, the verdict and the prompts.
  - `tests/integration/test_questions.py`: each gate reason against pgvector, with scoping and the 90-day window. Then a verified question served without its key (response and OpenAPI schemas); a disagreeing solve regenerated, then quarantined; a short answer through `key_checker`, where an issue blocks the first draft; a numbers-only rewording retried once, then `not_novel`; `invalid_output`, `budget_exhausted`, the 409, the 422, CSRF and scoping.
  - `tests/unit/test_worker.py`: a fresh interpreter checks that importing the worker registers every module's consumers. A blanket `ruff check --fix` had dropped those side-effect imports once (ruff flags the shared `studypilot` binding on the last such line, so its `noqa: F401` must sit there).
  - `tests/unit/test_eval_questions.py`.
- Eval `question_pipeline` (`evals/question_pipeline.py`, cases in `evals/datasets/question_pipeline/cases.yaml`):
  - Six generated cases on the style suite's topics score the first draft as valid, novel and verified.
  - Gold cases are verified with their official key and with a wrong one. The totals are `key_correctness`, `quarantine_precision`, `novelty_pass_rate` and `verified_first_try`.
  - Four gold smoke cases are committed. Real midterms go in `evals/data/question_pipeline/gold.yaml` (private).
  - Run twice on 2026-11-14, in Anthropic-only mode, at about $0.35 a run:
    - First run: novelty pass rate 1.0, verified on the first draft 5 of 6, key correctness 1.0 (every wrong key caught), quarantine precision 0.67. The one generated failure was a real catch: a math key whose reference answer gave $\theta_1 = (1, 1)$, then worked out $(1, 1.5)$.
    - Of the two official keys rejected, one was the blind solver calling a correct recall question `trivial`. The other was `unsupported_by_source` on my smoke case: the corpus never states that definition. I replaced the case with one the lecture supports (behavior parameterization) and moved both verifier prompts to v2, which define `trivial` as a giveaway, not an easy question.
    - Second run (report `backend/evals/reports/question_pipeline/20261114T144254Z.json`): every gold case passed with its official key and caught its wrong one (key correctness and quarantine precision 1.0), and 4 of 6 drafts were verified first time. Of the two blocked, one was `trivial` again (a true statement restating the slide) and one `ambiguous_stem` (a short answer asking for "two specific bottlenecks" while its rubric accepts any two of three).
    - So `trivial` no longer blocks. Re-scored with that rule, both runs give 5 of 6 verified on the first draft, key correctness 1.0, and quarantine precision 0.8 and 1.0.
- Anthropic-only mode for now. Alfred added `OPENAI_API_KEY`, but OpenAI answered 429 `insufficient_quota` (no API credit), so the first two live requests failed `model_unavailable` as designed. On Alfred's choice, `roles.verifier` is `claude-sonnet-5-5` and `grader_b` `claude-haiku-5-5` until the account has credit (`config/models.yaml`, ADR-009). Tests read the verifier's model from the registry, so switching back breaks none.
- Checked live on the dev app with `just dev` run from my session (Alfred stopped his), through the API from Chrome, after migrating the dev database to `0014`:
  - Six requests, all `active` on the first draft: mcq, multi and tf on SOEN 6431 Technical Debt and Software Repositories, short on Source code analysis, and math and mcq on SOEN 6441 lambdas.
  - I checked each key by hand: the blind solver chose the keyed options (A; A, B, D), the tf truth value matched, and the math item (3 apples, 511 g) went to `key_checker` because it asks for two numbers. The checker also agreed on the short answer, whose four rubric points got 0.25 each.
  - The gate measured the tf item against the earlier mcq on its topic at 0.761, under the 0.85 bar. No response carried a key field.
  - Two requests on one topic ran at once, and neither gate saw the other: both lambda questions reuse one setup. A `ponytail:` note in `practice/consumers.py` hands this to M-11.
  - Costs: $0.016 a draft (Sonnet, up to 868 output tokens), $0.006 a blind solve, $0.01 a key check; about 10 to 15 s a question.
- To finish:
  - Put past midterms with official answers in `backend/evals/data/question_pipeline/gold.yaml`, in the cases' format, and run `just evals question_pipeline`. The target is a `key_correctness` of 0.98 or more.
  - Once the OpenAI account has credit, set `verifier` and `grader_b` back to `gpt-6.1-terra` and run the suite again.

### M-25 Course notes as an editable doc (10 h)
- [x] Done

Added 2026-11-14 at Alfred's request: each course's notes become one doc that he edits like a Google Doc. The AI drafts into it from the course's materials, the web and content Alfred gives it. Decided with Alfred: one doc per course with a section per topic, the Tiptap editor (ADR-016), and web research on every draft with the course's materials first. Read: `PRD.md` MAT-7, `AI.md` 7.4, `ARCHITECTURE.md` ADR-013 and ADR-016.

Scope:
- Part 1, backend:
  - A `course_notes` doc per course (Tiptap JSON), autosaved with a version so a stale save cannot overwrite a newer one, and seeded from the topics' existing notes.
  - Drafts: `note_writer` v2 with Anthropic web search and fetch, the student's request, the text they selected, and their own content (pasted text or links).
  - The citation check, extended to web pages.
- Part 2, web:
  - The doc page (`/courses/$id/notes`): Tiptap with headings, lists, math, code, tables, links and citation chips, plus autosave.
  - An AI panel that drafts into a suggestion the student inserts.
  - The course page links to the doc, and the topic Notes folds go.

Acceptance:
- The doc saves as you type. A save on a stale version gets 409 `version_conflict` and does not overwrite the doc.
- A draft never changes the doc by itself. It is a suggestion the student inserts or discards.
- Each kept paragraph cites a passage it was given, the student's own content, or a URL its run searched or fetched. A made-up URL drops the paragraph.
- Course passages come first: the prompt lists them first and keeps the course's terms where the web differs.
- A new doc opens with each topic's newest ready note under the topic's heading.
- No em dashes when the style setting is on, and the 250 and 600 word caps still apply.

Notes
- Part 1, backend:
  - Migration `0015` adds `course_notes` (one doc per course: Tiptap's JSON and a `version`) and `notes.ask` (`NoteAsk`, what the student gave a draft).
  - `GET /api/courses/{id}/notes` and `PUT` with the version the edits started from. A stale version gets 409 `version_conflict` (new `VersionConflict`). A body that is not a Tiptap `doc`, or is over 2 MB, gets 422. Until the first save, `seed` lists each topic with its newest ready topic note, the long one if any. Drafts made from the doc are left out of the seed.
  - `POST /api/topics/{id}/notes:generate` takes `instruction`, `selection`, `section` and `own_content`, and the instruction joins the retrieval query. A topic no material covers is no longer a 409: it is drafted from the web and the student's content. `GET /api/notes/{id}` returns one request with its citations.
  - `note_writer` v2 (the v1 file renamed) has Anthropic's web search (3) and fetch (2, 8,000 tokens a page) as native tools. `define_agent` attaches them from the registry's `web_search` and the new `web_fetch` entries, and `max_output_tokens` goes from 3000 to 4000. The request comes before the data blocks, which stay last (`AI.md` 9).
  - `ai.run.run_agent` and `run_agent_unmetered` return the whole run, and `web_pages` reads the URLs and titles that searches and fetches returned. The check keeps a link only to a page the run read, matched without a fragment or a trailing slash (`ponytail:` note), and keeps `from_student` only when the student gave content.
- Tests:
  - Unit: links, `from_student`, the prompt's order, blank asks, the doc's chips, `web_pages`.
  - Integration: the seed, versions, 409, 422, CSRF and scoping; a draft with the ask; a topic with no material; and the real agent on a FunctionModel that searches.
  - An `override()` does not reach a workflow's task, so the real-agent test calls `run_agent` directly.
- Eval `style` on v2:
  - Every paragraph cited in 8 of 8, with links checked against the pages read.
  - No em dash in 8 of 8 raw and checked drafts. Checked notes within the limit in 8 of 8.
  - Raw drafts within the limit in 5 of 8 (it was 7 of 8). The three over were 253, 266 and 619 words, cut to 187, 192 and 547.
  - 2 of 8 drafts searched (9 and 10 pages read). Kept paragraphs citing the course: 34; citing the web: 3. 9.3 s per draft on average (5.8 s before).
  - Report: `backend/evals/reports/style/20261114T153144Z.json`.
- Part 2, web:
  - `/courses/$id/notes` (`features/materials/course-notes.tsx`, with the schema and helpers in `notes-doc.ts`). Tiptap is pinned at exactly 3.32.2, the newest release more than two weeks old.
    - Extensions: StarterKit (headings 2 and 3, lists, code, links), tables, math and Markdown (to parse drafts).
    - The math extension declares KaTeX up to 0.18; the workspace override keeps the app's one KaTeX (0.19.1).
    - Tiptap ships in the route's own chunk (533 kB), so the course page does not load it.
  - Topic headings carry their topic's ID. A `citation` node (`kind`, `ref`, `label`, `title`) opens the citation viewer, or the web page (http and https only).
  - A new doc is built from the seed: each topic's heading, then its note. It is saved on the first change.
  - Autosave:
    - It saves 1.5 s after the last change, one save at a time, and retries 5 s after a failure. It also saves when the tab is hidden and when leaving the page, and warns before a tab with unsaved changes closes.
    - On 409 it stops saving and offers Reload.
    - The doc loads once: no refetch on focus or SSE replaces it under the cursor.
  - The draft panel:
    - Where it shows: a right column on wide screens, sticky and scrolling inside itself. On a phone it opens above the doc and scrolls into view.
    - What it asks: the topic (the cursor's section by default), the request, your own content and the length. It sends the selection when it has text, and the topic's section.
    - Waiting: it polls every 3 s, and SSE `NotesGenerated` and `NotesFailed` refresh it (`getNote`).
    - The draft shows with chips for its passages, its web pages and "Your notes".
    - Insert puts it after the block the cursor is in when the cursor is in that topic's section. Otherwise it goes at the end of the section, or under a new heading at the end of the doc. Replace selection appears when text was selected.
  - A formula dialog (toolbar Σ, or a click on a formula) replaces a native prompt. Typing `$$x^2$$` works too.
  - The course page header links to the doc. Each topic's Notes fold became a link to its section (`?topic=`).
  - `topic-notes.tsx` and its tests are gone. The citation viewer moved to `citations.tsx`, and its label to `where.ts`.
  - `GET /api/topics/{id}/notes` stays, though the web no longer calls it. Remove it with its tests when nothing needs it.
- Found in the live check, fixed in the backend:
  - With web search on, Claude wrote its `<cite index="1">` tags inside the JSON. Older notes also repeated passage numbers, such as `(C4)`.
  - `ai.guardrails.no_cite_marks` strips both, in the check and in the seed. A bare `[3]` stays, since it can be code or math.
  - `note_writer` v3 says to write no citation marks and no sentences about its sources.
- Tests:
  - `course-notes.test.tsx`: the seed, chips, the viewer, a web link and the first save at version 0. A draft for the cursor's topic goes after its heading, with the SSE refresh and a save on the version. Then a 409 and a failed draft.
  - `topics.test.tsx` renders in a router, for the Notes link.
- Eval `style` on v3:
  - Every paragraph cited in 8 of 8, and no citation marks in 8 of 8 raw drafts.
  - No em dash in 8 of 8, and checked notes within the limit in 8 of 8.
  - Raw drafts within the limit in 6 of 8. The two over were 258 and 257 words.
  - 2 of 8 drafts searched (9 pages each). Kept paragraphs citing the course: 35; citing the web: 3.
  - The suite's topics are covered by their courses. Add a case the course does not cover when web research needs tuning.
  - Report: `backend/evals/reports/style/20261114T155922Z.json`.
- Checked in Chrome on the dev app (SOEN 6431), after migrating the dev database:
  - The doc opened from 4 topic notes, with their chips. An edit saved version 1.
  - "Explain Lehman's laws of software evolution, with an example" is a request the materials do not cover.
    - v2 left a `<cite>` tag (fixed above).
    - v3 drafted 3 paragraphs in 21 s for $0.058, with 1 search. Its web chips cite Wikipedia, microservices.io and Medium, next to the course's slides. It went in after the Week 1 heading and saved version 2.
  - Fixed during the check:
    - A sticky panel taller than the screen hid Insert.
    - The longest topic name in the select widened the panel.
    - A click on a chip counted as a selection.
    - A topic link scrolled its heading under the toolbar.
  - At 390 px: no horizontal overflow. The toolbar is two rows, with the buttons scrolling sideways.
  - Cost: $0.058 to $0.072 per researched draft. Notes without the web cost $0.011 to $0.032. The notes budget of $2 a month covers about 30 researched drafts.

### M-26 One note per topic (3 h)
- [x] Done

Added 2026-11-14 at Alfred's request, after M-25: each topic (so each week of the outline) gets its own note instead of a section of one course doc, so a test can cover one topic, one week or the whole course. Read: M-25's notes, `PRD.md` MAT-7, `API.md` 4 (Notes doc rows), `DATA_MODEL.md` 5 (`topic_notes`).

Scope:
- `topic_notes` (one Tiptap doc per topic) replaces `course_notes`, and migration `0016` splits each course doc at its topic headings.
- `GET` and `PUT /api/topics/{id}/notes` replace the course's, with the same versions, 409 and 422.
- `/courses/$id/notes?topic=` opens one topic's note, with a topic picker. Drafts are for the open note's topic.

Acceptance:
- Each topic has its own doc and version: saving one leaves the others as they were.
- The dev SOEN 6431 doc moves to its topics with nothing lost.
- Switching topics saves the open note at once, and a note opened again starts from its last saved version.

Notes
- Backend:
  - Migration `0016` creates `topic_notes` (unique per user and topic, cascading from the topic), copies each course doc's sections into it at version 1 and drops `course_notes`. Each heading that carries one of the course's topics starts, or continues, that topic's note and goes, since the note's title is its topic. Text before the first topic heading joins the first note. A heading for a deleted topic stays as a plain heading. A course doc with text and no topic to put it under stops the migration rather than lose it. Downgrade is lossy, as 0015's is. `split` is tested in `tests/unit/test_notes.py`.
  - `GET /api/topics/{id}/notes` is now the doc, `{doc, version, updated_at, seed, citations}`, where `seed` is the topic's newest ready topic note (the long one if any). It replaces the old list of a topic's drafts, which the web had stopped calling. `GET /api/notes/{id}` reads a draft, as before.
  - The draft request is unchanged: `section` now carries the whole note's text.
- Web:
  - The notes page has a topic picker ("Week 3: Program slicing"); the course header opens the first topic, and each topic's Notes link opens its own note. A course with no topics says to add them first.
  - A note is fetched each time it opens (`gcTime: 0`). Before, a doc opened again within 5 minutes came from the cache with its old version, so its first save got 409.
  - Leaving a note (another topic, or another page) saves it at once.
  - The draft panel lost its topic select and the sections logic. A draft goes after the block the cursor is in, and the cursor starts at the end of the note, so a draft asked for before any click goes at the end.
  - The topic heading extension went: notes have no topic headings now.
- Tests: the integration notes tests read drafts through `GET /api/notes/{id}` and check that two topics keep separate docs. The web tests run through the app's router: the seed, chips, the first save, a draft after the cursor's block, a switch that saves at once and fetches the other note, then refetches the first, and a 409.
- Checked in Chrome on the dev app (SOEN 6431), after migrating the dev database to `0016`:
  - The course doc became 10 notes: Week 1 (14 blocks, opening with the Lehman's laws draft), Week 2 (5), Week 4 Technical Debt (6) and seven empty ones (an empty paragraph each). The Technical Debt note matched its old section block for block.
  - The picker lists "Week N: name" in outline order. Picking a topic sets `?topic=` and opens that note.
  - A line typed in Week 4 saved. Week 3 opened empty. Back in Week 4 the line was there, and removing it saved version 5 with no conflict.
  - A short draft asked from the empty Week 3 note replaced its empty paragraph and saved version 2. No course passage is tagged with Program slicing, so it came from the web alone (7 web chips, $0.067).
  - At 390 px: no horizontal overflow. The picker fills the width and truncates long topic names.
- For M-11: `POST /api/tests` already takes `topic_ids`, so a topic's test is its ID, a week's is its topics' IDs, and the whole course is all of them. Put "Practice this topic" on each note and the week and course choices on the course page.

### M-27 Notes as a question source (2 h)
- [x] Done

Added 2026-11-14 at Alfred's request, after M-26: questions are written from the student's notes on the topic too, the web-researched parts included, not only from the course's files. Read: `AI.md` 7.5 (item 8), `PRD.md` PRA-4, `API.md` 4 (Questions rows), `DATA_MODEL.md` 6 (`questions`).

Scope:
- `question_generator` gets the topic's notes after the passages and can cite them (`from_notes`); the verifiers see the notes only when the question cites them.
- A topic with notes and no tagged passage can get questions; the 409 needs neither.
- The question keeps the notes' text it saw, and the API says when a question cites them.

Acceptance:
- A draft that cites only the notes is valid when it was given notes, and invalid when it was not.
- A question that cites only a passage is verified without the notes.
- `just evals question_pipeline` scores as M-10's last run did.

Notes
- `materials.service.topic_note_text` reads the doc as text (`doc_text`: blocks a blank line apart, list items and table rows a line each, formulas as LaTeX, chips and marks dropped), 20,000 characters at most, as a draft's `section`. Before the doc's first save it reads the seed, the topic note the page shows: `note_seed` moved from `notes.py` to `service.py`, which `notes.py` imports. An empty doc counts as no notes.
- `claim` reads the notes in the workflow's first step, so a replay builds the same prompts. `QuestionJob.notes` and `Candidate.notes` default to empty, so the eval's jobs build as before. `numbered_passages` returns nothing for no chunks.
- The notes are an untrusted `student_notes` block, after the passages. Prompts: `question_generator` v2, `blind_solver` and `key_checker` v3. The passages win where the notes differ; a question resting on a wrong claim in the notes is `unsupported_by_source`, which blocks it.
- Migration `0017` adds `questions.source_note_text`; `QuestionOut` gains `from_notes`. `chunk_ids` can be empty when a question cites only the notes. No event changed.
- Tests: `doc_text` (unit, `test_notes.py`); the notes in the prompts and a draft citing them (unit, `test_questions.py`); and in `tests/integration/test_questions.py` the 409 with neither source, the seed, a notes-only question served with `from_notes` and no citations, and a passage-only question on a topic with notes whose blind solve does not see them.
- Eval `question_pipeline` on the new prompts (report `backend/evals/reports/question_pipeline/20261114T214202Z.json`): novelty pass rate 1.0, verified on the first draft 6 of 6 (4 of 6 in M-10's last run), key correctness 1.0, quarantine precision 1.0. The cases have no notes, so this checks that the passages-only path did not regress.
- Checked live on the dev app (SOEN 6431), after migrating the dev database to `0017`, through the API from Chrome:
  - Week 9 Software Migration (no passage, an empty note) got the new 409.
  - Week 3 Program slicing (1 passage retrieved; the web-researched note from M-26's check, 1,341 characters as text): an mcq at the apply level, `active` on the first draft, citing only the notes. A backward slice on a new loop program. I checked the key by hand (lines 1, 2, 4, 5, 6, 7, 9a, 10), and the blind solver chose the same option at 0.96. Served with `from_notes: true` and no citations. $0.018.
  - Week 4 Technical Debt (12 passages and the note): a short answer at the analyze level citing 5 passages and not the notes, `active` through `key_checker`. $0.035.

### M-11 Tests, attempts and the hint ladder (8 h)
- [ ] Done

Read: `ALGORITHMS.md` sections 10 and 13 (topic split only), PRD PRA-8 to PRA-12.

Scope: test assembly (weak areas, topics, focus, interleaving), attempts with first answer, "I'm stuck", confidence, hints L1 to L4 with gating, submit and solution access rules, and the practice UI (KaTeX, Shiki, hint ladder, timer off by default).

Acceptance: a hint before an attempt gets 409 `attempt_required`. Skipping a level gets 409 `hint_sequence`. A weak-areas quiz has at least 60% of items on the 3 lowest-mastery topics. Interleaving covers at least 3 topics.

### M-12 Grading, objective and short answer (6 h)
- [ ] Done

Read: `ALGORITHMS.md` sections 11 and 3 (hint discount), `AI.md` section 7.6.

Scope: deterministic graders, `short_answer_grader` with judgments converted to points, tentative grades and their confirm endpoint, `ResponseGraded` and `GradeConfirmed`, and the feedback UI (120 words or fewer, "explain more").

Acceptance: objective golden cases pass. Low confidence produces a tentative grade that does not reach mastery until confirmed. The `short_answer_grading` eval reports QWK.

### M-13 Mastery projection and dashboard (5 h)
- [ ] Done

Read: `ALGORITHMS.md` sections 3 and 4, `EVENTS.md` section 6.

Scope: the Elo projection from `ResponseGraded`, `GradeConfirmed` and topic-mapped `ResultRecorded`; `MasteryChanged`; the replay command; priority scores; and the dashboard (mastery heatmap, projection, due reviews, today's sessions).

Acceptance: Elo golden cases pass, replay equals live state, and the dashboard loads in under 300 ms p95 on seeded data.

### M-14 Disputes, ConventionNotes, flags and mistakes (6 h)
- [ ] Done

Read: `AI.md` section 7.7, PRD PRA-7, PRA-20, PRA-21 and PRA-23.

Scope: flagging (retire plus avoid list), `dispute_resolver` with escalation, corrected items and regrades, ConventionNotes (courses consumer), re-checking items on `ConventionNoteAdded`, the quarantine review screen, and mistake review grouped by misconception with isomorphic retries.

Acceptance: an accepted dispute replaces the item in under 30 seconds and the new ConventionNote appears in the next generation prompt. A flagged item never reappears in assembly (regression test).

### M-15 Weekly planner and calendar sessions (10 h)
- [ ] Done

Read: `ALGORITHMS.md` section 5, `INTEGRATIONS.md` sections 2.4 and 2.5, PRD TIM-2 to TIM-4 and CAL-3 to CAL-4.

Scope: free/busy, busy-calendar settings (optional calendar list), planner inputs and hashing, the greedy placement, `plan_explainer`, plan propose, edit and approve UI (drag to adjust), `PlanApproved` driving the calendar session sync, session completion, and the debounced replan check on `MasteryChanged` (proposals only, never auto-approved).

Acceptance: the planner golden case passes, hypothesis properties hold, approved sessions appear in the Study calendar, and editing before approval works.

### M-16 Semester overview, settings and Concordia links (3 h)
- [ ] Done

Scope: a printable semester overview (term planner), settings for quiet hours, caps, session length and reminders, and the Concordia Student Success Centre links per feature (TIM-12).

Acceptance: the overview matches confirmed events, prints cleanly on letter paper, and each planner screen shows its link.

### M-17 Integrity guardrails (4 h)
- [ ] Done

Read: `AI.md` section 10, PRD INT-1 to INT-4.

Scope: the active-assignment similarity check, Socratic templates, the prohibited-policy refusal, guardrail flags in `ai_runs`, and the `integrity_redteam` eval suite (30 adversarial prompts).

Acceptance: 0 of 30 leaks, and flags appear on the usage page.

### M-18 Tracing, evals and routing (4 h)
- [ ] Done

Scope: Langfuse export with masking, the `style` suite, the downgrade map at 80%, and a CI job to run evals manually.

Acceptance: a trace for a generation run shows the agent, prompt version and cost, with masked answers. The downgrade is visible in `ai_runs.model` after a threshold in a test.

### M-19 PWA basics (2 h)
- [ ] Done

Scope: vite-plugin-pwa, an installable manifest, and offline caching of the flashcard due queue and today's plan.

Carry-over (2026-11-13, from M-09): the offline review queue. M-09's review page needs a connection (Alfred's choice). Offline reviews need `POST /api/flashcards/{id}/review` to take the client's `reviewed_at` (not after now, not before the card's last review) and a resend guard, so a review sent twice applies once.

Acceptance: installs on Android Chrome. Reviews work offline and sync when back online.

Carry-over (2026-11-13, from the frontend merge): the phone tab bar and main area pad for `env(safe-area-inset-bottom)`, which does nothing on iOS until `web/index.html` adds `viewport-fit=cover` to its viewport meta. That change also needs left and right safe-area padding for the sidebar in landscape.

## V1

Each task needs its own short design note (5 to 10 lines) in the task notes before coding, linking the doc sections. V1-01 and V1-02 (the Chrome extension) were dropped on 2026-11-12 (ADR-015).

- [ ] **V1-03** ICS feeds, change detection and notifications (6 h). Docs: `INTEGRATIONS.md` section 5, `ALGORITHMS.md` section 8.
- [ ] **V1-04** Calendar incremental sync, moved, missed and cancelled sessions, replan (6 h). Docs: `INTEGRATIONS.md` section 2.6, PRD TIM-11.
- [ ] **V1-05** Long-answer, essay, code-reading and UML formats: generation, rendering (Mermaid) and blind verification (8 h). Docs: `AI.md` sections 6 and 7.5.
- [ ] **V1-06** Rubrics, anchors, ensemble grading and the calibration report (10 h). Docs: `ALGORITHMS.md` section 12, `AI.md` section 7.6.
- [ ] **V1-07** Instructor notes, blueprints, blueprint assembly and mock exam mode (12 h). Docs: `ALGORITHMS.md` section 13, PRD CRS-8, PRA-18 and PRA-19.
- [ ] **V1-08** Graded exam extraction, confirmation and topic-mapped results (6 h). Docs: `AI.md` section 7.8.
- [ ] **V1-09** Practice cadence: user-set, recommender, adherence proposals and scheduling (6 h). Docs: `ALGORITHMS.md` section 6.
- [ ] **V1-10** Time management: milestones, focus timer, time audit, learned buffer, daily to-do, exam-period planner (12 h). Docs: `ALGORITHMS.md` sections 14 and 15, `PRD.md` section 11.
- [ ] **V1-11** Resource discovery, ranking, ratings and trusted domains (10 h). Docs: `INTEGRATIONS.md` section 8, `ALGORITHMS.md` section 16, `AI.md` section 7.9.
- [ ] **V1-12** Explain mode with quick checks (5 h). Docs: `AI.md` section 7.10.
- [ ] **V1-13** Tutor chat: Vercel AI adapter (`sdk_version=6`), tools with approval, server-side history, integrity mode (10 h). Docs: `AI.md` sections 4.4 and 7.10, `API.md` section 7.
- [ ] **V1-14** Export and delete, sessions page, calibration chart, Anki export, cheat sheet (8 h). Docs: `AUTH_SECURITY.md` section 15, PRD SET-5, LRN-6, MAT-8 and MAT-10.
- [ ] **V1-15** Eval expansion (rubric agreement, resource relevance) and a manual-trigger eval CI job (4 h). Docs: `AI.md` section 13.

## V2

- [ ] **V2-01** Multi-user mode: invite-code sign-up, row-level security, per-user budgets, Redis rate limits.
- [ ] **V2-02** In-house sign-in methods: passkeys, email magic links, optional Microsoft OIDC, account linking.
- [ ] **V2-03** Account security: new-device and sign-in alerts, session and device views, abuse controls with Turnstile.
- [ ] **V2-04** Google OAuth verification, privacy policy, terms and data-deletion page.
- [ ] **V2-05** Quebec Law 25 and PIPEDA program and a data residency option.
- [ ] **V2-06** Outbox relay to Redis Streams with FastStream, plus an optional Kafka demo.
- [ ] **V2-07** Code-writing questions in an isolated sandbox (Judge0 or Piston) with test-based grading.
- [ ] **V2-08** An optional Flutter companion app.
- [ ] **V2-09** FSRS parameter optimizer, and prompt tuning for grader calibration.
- [ ] **V2-10** OWASP ASVS Level 2 review before opening sign-ups.
