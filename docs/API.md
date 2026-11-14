# API

FastAPI under `/api`. JSON in and out unless noted. The OpenAPI schema is the contract. `just gen-client` regenerates `packages/api-client` with @hey-api/openapi-ts.

## 1. Conventions

- Auth
  - Web: the `__Host-sp_session` cookie. Unsafe methods (POST, PUT, PATCH, DELETE) need an `X-CSRF-Token` header and an `Origin` matching `SP_BASE_URL`.
  - Details: `AUTH_SECURITY.md`.
- IDs are UUIDv7 strings. Timestamps are ISO 8601 UTC with `Z`. Wall-clock context comes as a separate IANA `timezone` field.
- Decimals (weights, scores, money) are JSON strings (`"25.00"`), so no float drift.
- Pagination: `?limit=50&cursor=<opaque>`, with responses shaped `{"items": [...], "next_cursor": "..."}`.
- Async work returns `202 Accepted` with the resource ID and `status`. Progress arrives over SSE, and the client refetches.
- Idempotency: `POST /api/captures`, `POST /api/attempts` and `POST /api/attempts/{id}/submit` accept `Idempotency-Key` (up to 200 characters). The API stores the key with the response for 24 hours and replays it for repeats. Captures keep the key on the capture row, so a repeat returns the first capture whatever its age.
- Every query is scoped to the current user. Another user's resource returns 404.

## 2. Errors

RFC 9457 `application/problem+json`. The OpenAPI document declares this body as the `default` response of every route (schema `Problem`), replacing FastAPI's validation-error schema:

```json
{
  "type": "/problems/attempt_required",
  "title": "Attempt required",
  "status": 409,
  "detail": "Submit an answer or tap \"I'm stuck\" before requesting a hint.",
  "code": "attempt_required",
  "instance": "/api/attempts/0193.../hints/1",
  "errors": []
}
```

| Code | HTTP | When |
|---|---|---|
| `unauthenticated` | 401 | No or expired session or token |
| `reauth_required` | 401 | A sensitive action needs a sign-in within the last 10 minutes |
| `not_allowed` | 403 | Google account not on the allowlist |
| `csrf_failed` | 403 | Missing or wrong CSRF token, or bad Origin |
| `not_found` | 404 | Missing, or owned by someone else |
| `conflict` | 409 | Version or state conflict |
| `attempt_required` | 409 | Hint or solution before an attempt |
| `hint_sequence` | 409 | Requested hint level skips a level |
| `calendar_not_connected` | 409 | Calendar action without a connection |
| `payload_too_large` | 413 | Upload over the limit |
| `unsupported_media_type` | 415 | MIME sniff mismatch or unsupported type |
| `validation_error` | 422 | Schema or business validation; `errors[]` lists `{field, message}` |
| `budget_exhausted` | 402 | Monthly AI budget reached for that feature |
| `rate_limited` | 429 | Rate limit hit; `Retry-After` set |
| `upstream_unavailable` | 503 | Google or model provider down after retries |

## 3. Phase 0 endpoints (full detail)

### 3.1 Auth and account

| Method | Path | Notes |
|---|---|---|
| GET | `/api/auth/google/login?next=/capture` | 302 to Google. Sets the `__Host-sp_oauth` binding cookie. `next` must be a same-origin relative path (`/...`, never `//...` or a backslash), otherwise 422 `validation_error`. |
| GET | `/api/auth/google/callback?code=&state=` | Validates state, PKCE, nonce and ID token, then checks the allowlist, creates a session, sets the cookie and redirects (302) to `next`. On deny: 302 to `/login?error=not_allowed`. |
| POST | `/api/auth/logout` | 204. Revokes the current session. |
| POST | `/api/auth/logout-all` | 204. Revokes all of the user's sessions. |
| GET | `/api/auth/csrf` | `{"csrf_token": "..."}` |
| GET | `/api/me` | Current user, calendar status and CSRF token |
| GET, PATCH | `/api/settings` | Timezone, quiet hours, max daily minutes, session minutes, reminder minutes, style, desired retention. PATCH is partial: an omitted or null field stays as it is, and an unknown field is a 422. |

`GET /api/me`

```json
{
  "user": {"id": "0193a1...", "email": "alfred@example.com", "display_name": "Alfred", "timezone": "America/Toronto"},
  "calendar": {"status": "active", "study_calendar_id": "c_abc@group.calendar.google.com", "busy_calendar_ids": ["primary"]},
  "csrf_token": "q9...",
  "features": {"multi_user": false}
}
```

`calendar.status` is `not_connected`, `active`, `needs_reconnect` or `revoked`.

`GET /api/settings`

```json
{
  "timezone": "America/Toronto",
  "quiet_hours": {"start": "23:00", "end": "07:00"},
  "max_daily_minutes": 180,
  "session_minutes": 45,
  "reminder_minutes": 10,
  "style": {"concise": true, "avoid_em_dashes": true},
  "desired_retention": "0.90"
}
```

PATCH bounds: `timezone` is an IANA zone, `max_daily_minutes` 25 to 720, `session_minutes` 25 to 50, `reminder_minutes` 0 to 120, `desired_retention` 0.70 to 0.97, and quiet hours are `HH:MM`.

### 3.2 Calendar connection

| Method | Path | Notes |
|---|---|---|
| GET | `/api/calendar/connect` | Needs a session. 302 to Google with calendar scopes (incremental consent); `prompt=consent` only when no active credential exists |
| GET | `/api/calendar/callback` | Stores the encrypted tokens, emits `CalendarConnected`, then 302 to `/settings?calendar=connected`. Otherwise 302 to `/settings?calendar=missing_scopes` (a calendar scope was not granted) or `/settings?calendar=failed` |
| POST | `/api/calendar/disconnect` | 204. Revokes at Google, wipes the stored tokens, marks the credential `revoked` and emits `CalendarDisconnected`. 409 `calendar_not_connected` without a credential; 503 `upstream_unavailable` when Google's revoke fails |
| GET | `/api/calendar/status` | `{status, study_calendar_id, busy_calendar_ids, last_synced_at}`; `status` is `not_connected`, `active`, `needs_reconnect` or `revoked`. `/api/me` embeds the same object |

### 3.3 Courses (basic)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/courses` | Active courses, newest term first |
| POST | `/api/courses` | `{code, term, title?, credits?, target_letter?}`, returns 201 and emits `CourseCreated`. 409 `conflict` when the user already has that code and term (case-insensitive, archived courses included) |
| PATCH | `/api/courses/{id}` | Partial update of the same fields; null clears `title`, `credits` or `target_letter`. Emits `CourseUpdated` from MVP |
| DELETE | `/api/courses/{id}` | Archives, 204 |

Course fields: `code` is normalized to single spaces and upper case ("SOEN 6441"); `term` is `YYYY-winter`, `YYYY-summer` or `YYYY-fall`; `credits` is a decimal string from 0.1 to 20.0; `target_letter` must be a letter of the institution's scale (Concordia by default). Responses: `{id, code, term, title, credits, target_letter, ai_policy, created_at}`.

### 3.4 Captures and academic events

| Method | Path | Notes |
|---|---|---|
| POST | `/api/captures` | `multipart/form-data`: `file` or `text`, optional `course_id`. Returns 202 and emits `CaptureReceived`. 413 past a size, page or pixel limit (section 9; the body stops being read at the limit), 415 when the sniffed type is not allowed or disagrees with the file extension, or the PDF is damaged or password-protected, 422 for neither or both of `file` and `text`, empty text or text over 50,000 characters, 404 for a `course_id` that is not the user's. With `course_id`, only that course's deadlines become candidates (`INTEGRATIONS.md` section 3) |
| GET | `/api/captures` | Recent captures, newest first: `?limit=20&cursor=` (limit 1 to 100), `{items, next_cursor}` |
| GET | `/api/captures/{id}` | Capture with its candidates |
| GET | `/api/captures/{id}/file` | Streams the stored file from storage (same origin, see `AUTH_SECURITY.md` section 11) with `Content-Disposition: inline`, `Content-Security-Policy: sandbox` and `Cache-Control: private, max-age=300`. Images are the re-encoded copy without EXIF; text captures have no file (404) |
| GET | `/api/captures/{id}/pages/{n}` | Streams the page image (PNG) rendered during extraction (PDFs), with the file headers above. 404 past the page count or before rendering |
| POST | `/api/captures/{id}/retry` | Re-runs extraction for a failed capture: status back to `received`, a new `CaptureReceived`, returns 202. 409 `conflict` unless the capture failed |
| POST | `/api/captures/{id}/confirm` | Applies decisions per candidate, all or none: one invalid decision is a 422 (or 404 or 409) and nothing changes. 409 for a candidate that was already reviewed |
| GET | `/api/academic-events?from=&to=&course_id=&status=confirmed&type=` | List by due date, else start time, in `[from, to)`; `status` defaults to `confirmed`; at most 500 |
| POST | `/api/academic-events` | Manual entry, confirmed immediately, emits `DeadlineConfirmed`. Body: `type`, `title`, at least one of `due_at` and `start_at`, optional `end_at` (after the start), `all_day`, `timezone` (IANA, default `America/Toronto`), `location`, `weight_pct` (0 to 100), `course_id`. Times are UTC with an offset |
| PATCH | `/api/academic-events/{id}` | Edits a candidate (no event), or a confirmed event (`version` plus 1, `DeadlineChanged` with the diff). 409 for rejected or cancelled events |
| DELETE | `/api/academic-events/{id}` | Cancels a confirmed event (`version` plus 1, `DeadlineCancelled`) or rejects a candidate. 204, idempotent |
| GET | `/api/semester-overview?term=2027-winter` | Confirmed events grouped by week (Monday start, user timezone; week 1 holds the term start) and course, with stated weights and per-course totals. Term dates come from the institution profile, else the season's months (winter January to April, summer May to August, fall September to December) |

`POST /api/captures` returns `202`:

```json
{"id": "0193b2...", "status": "received", "kind": "image", "course_id": null, "created_at": "2026-11-12T02:10:00Z"}
```

`GET /api/captures/{id}`:

```json
{
  "id": "0193b2...",
  "status": "extracted",
  "kind": "pdf",
  "page_count": 3,
  "candidates": [
    {
      "id": "0193b3...",
      "type": "midterm",
      "title": "Midterm exam",
      "course_id": "0193a9...",
      "start_at": "2027-02-20T23:00:00Z",
      "end_at": "2027-02-21T01:00:00Z",
      "due_at": null,
      "all_day": false,
      "timezone": "America/Toronto",
      "location": "H-110",
      "weight_pct": "25.00",
      "source": {"kind": "pdf", "page": 2, "bbox": [0.12, 0.40, 0.88, 0.47], "quote": "Midterm Feb 20, 6-8pm, H-110 (25%)"},
      "field_confidence": {"type": 0.98, "start": 0.93, "end": 0.9, "weight_pct": 0.81},
      "ambiguity": null,
      "possible_duplicate_of": null,
      "supersedes_id": null
    }
  ],
  "nothing_found_reason": null
}
```

Captures also carry `course_id`, and `material_id` when the capture was read from a course material rather than sent by the user (M-21).

`POST /api/captures/{id}/confirm`:

```json
{
  "decisions": [
    {"candidate_id": "0193b3...", "action": "confirm",
     "fields": {"title": "Midterm exam", "start_at": "2027-02-20T23:00:00Z", "end_at": "2027-02-21T01:00:00Z", "weight_pct": "25.00", "course_id": "0193a9..."}},
    {"candidate_id": "0193b4...", "action": "reject"},
    {"candidate_id": "0193b5...", "action": "merge", "target_event_id": "0193a0..."}
  ]
}
```

Response `200`: `{"confirmed": ["..."], "rejected": ["..."], "merged": [{"candidate_id": "...", "target_event_id": "..."}]}`. Confirm emits `DeadlineConfirmed` per new event. A merge that changes fields on a confirmed event emits `DeadlineChanged`.

- `fields` are review edits, applied before the confirm or merge.
- A merge copies the candidate's stated `start_at`, `end_at`, `due_at`, `location` and `weight_pct` (plus `fields`) onto the target. The target keeps its title. The target must be confirmed.
- Confirming a candidate that has `supersedes_id` merges it into that event.
- Merged candidates end as `rejected` with `possible_duplicate_of` set to the target.

`GET /api/semester-overview` returns `{term, starts_on, ends_on, timezone, weeks: [{number, starts_on, courses: [{course_id, code, weight_pct, events: [{id, type, title, when, all_day, weight_pct}]}]}], courses: [...term totals in the same shape]}`. Courseless events group under `course_id: null`.

### 3.5 Usage, streaming, health

| Method | Path | Notes |
|---|---|---|
| GET | `/api/usage?month=2026-11` | Budgets by feature, totals, spend by model, recent runs and the credit runway. Returns `{month, total: {feature: "_total", limit_usd, spent_usd}, features: [same shape, every configured feature in registry order], models: [{model, runs, cost_usd}], recent_runs: [{id, created_at, feature, agent, model, status, cost_usd}], credits: [{provider, starting_usd, as_of, expires_on, spent_usd, remaining_usd, burn_30d_usd, runway_months}]}`. `models` is the month's spend by model, largest first, and `recent_runs` its last 20 runs. `credits` (M-03) has one entry per provider with a balance, from its latest one, and does not depend on `month`; `runway_months` is null for more than 12 months. Limits and balances are to the cent, spend to the micro-dollar. `month` defaults to the current UTC month |
| GET | `/api/events/stream` | SSE (section 6). Supports `Last-Event-ID`. |
| GET | `/api/health` | 200 when the process is up |
| GET | `/api/ready` | 200 when the database is reachable and migrations are current |

## 4. MVP endpoints

| Area | Method and path | Notes and events |
|---|---|---|
| Credits | `GET, POST /api/credits` | POST `{provider: anthropic or google, starting_usd (over 0, to the cent), as_of (with an offset), expires_on?, note?}` returns 201. The runway uses each provider's latest balance by `as_of`; earlier ones stay listed. GET lists them newest first. No events |
| Outline | `POST /api/courses/{id}/outline` (multipart) | 202, `OutlineSubmitted` |
| | `GET /api/outline-extractions/{id}` | Extraction result |
| | `POST /api/outline-extractions/{id}/confirm` | Edited payload. `OutlineConfirmed`, `GradingSchemeSet`, `TopicsUpdated` |
| Grading | `GET, PUT /api/courses/{id}/grading-scheme` | Components. `GradingSchemeSet` |
| | `GET, POST /api/courses/{id}/results`; `PATCH, DELETE /api/results/{id}` | `ResultRecorded`; DELETE emits `ResultDeleted` |
| | `GET /api/courses/{id}/projection?target=A-&assume=current` | Deterministic projection with formula breakdown |
| Topics | `GET, POST /api/courses/{id}/topics`; `PATCH, DELETE /api/topics/{id}` | The topic map (section 4.3). POST, a rename and DELETE emit `TopicsUpdated` |
| | `POST /api/courses/{id}/topics:suggest` | Suggestions from the materials' headings; nothing is saved (section 4.3). Counts as an AI-triggering POST |
| | `GET /api/courses/{id}/topic-coverage` | Tagged chunk counts, chunks per topic and the untagged chunks (section 4.3) |
| Conventions | `GET, POST /api/courses/{id}/convention-notes`; `PATCH /api/convention-notes/{id}` | `ConventionNoteAdded` |
| Materials | `POST /api/courses/{id}/materials` (multipart) | `file`, `kind`, optional `assignment_status` and `title` (default: the file name). 202, `MaterialUploaded`, `status: uploaded`. 415 for a type outside section 9, a mismatch with the extension, or a macro format (`.docm`, `.pptm`, `.xlsm`, or a package with macros). An image is re-encoded without EXIF, as for captures; 413 past 50 MB, 400 pages or slides, or 250 MB unpacked; 422 for a missing or unknown `kind` or a status on a non-assignment |
| | `GET /api/courses/{id}/materials`; `GET, PATCH, DELETE /api/materials/{id}` | The list is newest first, without archived materials. PATCH sets `kind`, `assignment_status` and `title`: an assignment always has a status (active by default), other kinds none, and marking one `submitted` emits `AssignmentSubmitted`. DELETE archives (204): the file and its chunks stay so citations resolve |
| | `POST /api/materials/{id}/retry` | Ingests a failed material again: 202, `status: uploaded`, `MaterialUploaded`; 409 unless it failed. Counts as an AI-triggering POST |
| | `GET /api/materials/{id}/file?page=` | Streams the file inline and sandboxed (text as UTF-8; a web page also loads nothing from its site), or with `page` that page as a PNG: ingestion stores the pages it transcribes, and any other PDF page is rendered and stored on its first request (M-08, for citations). 404 past `page_count`, and for a page of a non-PDF that ingestion did not render |
| | `GET /api/courses/{id}/search?q=` | Hybrid retrieval (`ALGORITHMS.md` section 18) over the course's indexed, unarchived materials, active assignments included (M-07). Returns up to 8 chunks, best first: `[{chunk_id, material_id, material_title, kind, page_no, slide_no, heading_path, text, score}]`; `score` is the fusion score, for ordering only. A citation is the material and its page or slide. 422 when `q` is missing, blank or over 500 characters; 404 for another user's course. No events |
| Links | `POST /api/links:fetch` | `{url}`. The server fetches an https link (a Moodle file link, say) and returns the file as an attachment named in `Content-Disposition`, for an upload box to send like a dropped file (M-22). The name comes from `Content-Disposition`, else the link's last path segment, else its host, and gets an extension from the bytes or the content type when it has none. Up to 50 MB from a public address with 3 redirects, each re-checked (`AUTH_SECURITY.md` section 13). 422 (field `url`) for a link it cannot fetch, an error status or a sign-in page; 413 past 50 MB. Nothing is stored. No events |
| Notes | `POST /api/topics/{id}/notes:generate` | Optional body `{detail: short or long, instruction?, selection?, section?, own_content?}`, default `short` (250 words or fewer; `long` is "More detail", up to 600). From the notes doc (M-25): `instruction` is what the student asks (1,000 characters), `selection` the text they selected, `section` the topic's notes so far and `own_content` text or links they paste (20,000 characters each; blank is none). Retrieves the topic's passages (the instruction joins the query), then returns 202 with the request, `{id, topic_id, detail, status: writing, error_code, paragraphs: [], created_at}`, and emits `NotesRequested`; `NotesGenerated` or `NotesFailed` follows. The draft searches the web too, so a topic no material covers yet is drafted from the web and the student's content (M-25; it was a 409). Counts as an AI-triggering POST (M-08) |
| | `GET /api/notes/{id}` | `{note, citations}` for one request, as below (M-25). 404 for another user's. No events |
| Notes doc | `GET /api/topics/{id}/notes` | `{doc, version, updated_at, seed, citations}`: the topic's notes doc (M-25; one per topic since M-26, which replaced `GET /api/courses/{id}/notes` and the old list of a topic's drafts). `doc` is Tiptap's JSON, null with `version` 0 until the first save. Until then `seed` has the paragraphs of the topic's newest ready topic note (the long one if any), `[{text_md, chunk_ids, links: [{url, title}], from_student}]`, to start the doc from; drafts asked from a doc are left out. `citations`: every chunk the doc's chips or the seed cite, `{chunk_id, material_id, material_title, mime, page_no, slide_no, heading_path, bbox, text}`, for the citation viewer. 404 for another user's topic, or one whose course is archived. No events |
| | `PUT /api/topics/{id}/notes` | Body `{doc, version}`: the whole doc and the version the edits started from (0 for a new doc). Returns `{version, updated_at}`. 409 `version_conflict` when the doc has changed since, so a stale tab never overwrites it; 422 for a body that is not a Tiptap `doc` or is over 2 MB. No events: no module reacts to the doc |
| Flashcards | `POST /api/topics/{id}/flashcards:generate` | No body. Retrieves the topic's passages as notes do (tagged with the topic, active assignments left out, 12), then returns 202 with the request, `{id, topic_id, status: making, error_code, created_at}`, and emits `CardsRequested`; `CardsCreated` (up to 10 cards, each citing passages) or `CardsFailed` follows. 409 when no indexed material is tagged with the topic. Counts as an AI-triggering POST (M-09) |
| | `GET /api/topics/{id}/flashcards` | `{request, cards, citations}`: the newest request (`making`, `ready` or `failed` with `error_code`), the topic's cards oldest first, and every cited chunk as for notes. 404 for another user's topic. No events |
| | `POST /api/topics/{id}/flashcards` | `{front_md, back_md}`, 1 to 2,000 characters each: a card the user writes, due now. 201, `CardsCreated` |
| | `GET /api/flashcards/due?course_id=&limit=` | The due queue: unsuspended cards of active courses (or of `course_id`) with `due_at` up to now, most overdue first. `{cards, due_count, next_due_at, citations}`: `due_count` counts past `limit` (0 to 100, default 50, and 0 returns the counts only); `next_due_at` is when the next card falls due. 404 for another user's course. No events |
| | `POST /api/flashcards/{id}/review` | `{rating: 1..4, duration_ms?}`: Again, Hard, Good, Easy, and the time from front to rating (0 to 3,600,000). FSRS runs in the same transaction, so the response is the card with its next `due_at`. `CardReviewed` |
| | `PATCH /api/flashcards/{id}` | `{front_md?, back_md?, suspended?}`; omitted or null fields stay, and so does the schedule. A suspended card leaves the due queue. No events |
| | `DELETE /api/flashcards/{id}` | 204. The card and its review logs go; its events stay, and replay skips them. No events |

A card is `{id, course_id, topic_id, card_type: qa or cloze, front_md, back_md, chunk_ids, state: new, learning, review or relearning, due_at, last_review_at, suspended, created_at}`. `topic_id` is null once its topic is deleted. A card of an archived course is a 404.
| Questions | `POST /api/topics/{id}/questions:generate` | Optional body `{format: mcq, multi, tf, short or math (default mcq), difficulty: recall, apply or analyze (default apply)}`. Retrieves the topic's passages as notes do (tagged with the topic, active assignments left out, 12), then returns 202 with the request, `{id, topic_id, format, difficulty, status: generating, error_code, question_id: null, created_at}`, and emits `QuestionRequested`. Then the request turns `ready` with its `question_id` and `QuestionReady` (verified, `active`) or `QuestionQuarantined` (it failed verification twice) follows, or it turns `failed` with `QuestionFailed`. 409 when no indexed material is tagged with the topic and the student has no notes on it (M-27: the notes doc is a source too); 422 for another format. Counts as an AI-triggering POST (M-10) |
| | `GET /api/topics/{id}/questions` | `{request, questions, citations}`: the newest request (`generating`, `ready`, or `failed` with `error_code`: `budget_exhausted`, `model_unavailable`, `invalid_output`, `not_novel` or `error`), the topic's questions newest first, and every cited chunk as for notes. A question is `{id, course_id, topic_ids, format, difficulty, stem_md, options, points, chunk_ids, from_notes, status, reason_codes, created_at}`, with `reason_codes` set while it is quarantined. `from_notes` is true when it cites the student's notes on its topic (M-27); `chunk_ids` can then be empty. Never a key, hint, worked step or verification. 404 for another user's topic. No events |
| Tests | `POST /api/tests` | `{course_id, mode, topic_ids?, formats?, difficulty_mix?, n_items}`, 202, `TestRequested` |
| | `GET /api/tests/{id}` | Items without keys |
| | `POST /api/tests/{id}/start`, `POST /api/tests/{id}/submit` | |
| Attempts | `POST /api/attempts` | `{test_id, question_id}` |
| | `PATCH /api/attempts/{id}` | `{first_answer?, final_answer?, confidence?}` |
| | `POST /api/attempts/{id}/stuck` | Records "I'm stuck" |
| | `POST /api/attempts/{id}/hints/{level}` | Gated (`ALGORITHMS.md` section 10), `HintUsed` |
| | `POST /api/attempts/{id}/submit` | 202, `AttemptSubmitted` |
| | `GET /api/attempts/{id}/grade` | Grade, feedback, criterion results |
| | `GET /api/attempts/{id}/solution` | Worked solution and Convention check; only after submit, or after L3 |
| | `POST /api/grades/{id}/confirm` | `{score?}`, `GradeConfirmed` |
| Quality | `POST /api/questions/{id}/flag` | `{reason}`, `QuestionFlagged` |
| | `GET /api/courses/{id}/quarantine`; `POST /api/questions/{id}/review` | `{action: approve or retire}` |
| | `POST /api/attempts/{id}/disputes` | `{claim, citation}`, 202, `DisputeOpened` |
| | `GET /api/disputes/{id}` | Resolution |
| | `GET /api/courses/{id}/mistakes?group_by=misconception` | Mistake review |
| Learning | `GET /api/courses/{id}/mastery`; `GET /api/courses/{id}/priorities`; `GET /api/dashboard` | |
| Planning | `POST /api/plans` | `{week_start}`, 202, `PlanRequested` |
| | `GET, PATCH /api/plans/{id}` | PATCH edits proposed sessions |
| | `POST /api/plans/{id}/approve` | `PlanApproved` |
| | `GET /api/study-sessions?from=&to=`; `PATCH /api/study-sessions/{id}` | `{status: done or missed, actual_minutes}`, `SessionCompleted` |
| Calendar | `PUT /api/calendar/busy-calendars` | `{calendar_ids}` |

### 4.1 Grading (M-01)

Operation IDs: `getGradingScheme`, `setGradingScheme`, `listResults`, `recordResult`, `updateResult`, `deleteResult` and `getProjection`. Weights come back with 2 decimals and scores with 3, as stored.

`PUT /api/courses/{id}/grading-scheme`
- Body: `{components: [{id?, name, kind, weight_pct, item_count, drop_lowest, is_bonus, notes?}]}`, in display order. The response is the saved scheme, the same shape as GET.
- It replaces the whole scheme. A component sent with its `id` is kept, with its results. One without an `id` is added. One left out is removed.
- 422 errors:
  - `components`: the non-bonus weights do not add up to 100. The message states the gap, for example "Weights add up to 90%, so 10% is missing."
  - `components.N.drop_lowest`: must be below the item count.
  - `components.N.id`: unknown or repeated.
  - `components.N.item_count`: an item above the new count has a result.
- 409 when a removed component has results. Delete those results first.
- Emits `GradingSchemeSet` with the whole scheme.

Results
- `POST /api/courses/{id}/results` takes `{component_id, item_index (1 to item_count, default 1), item_label?, score, max_score}`. It returns 201 and emits `ResultRecorded`.
  - 422 errors: `score` above `max_score`, `item_index` out of range, `component_id` not in the course.
  - 409 when the item already has a result.
- `PATCH /api/results/{id}` takes any of `item_index`, `item_label`, `score` and `max_score`, and emits `ResultRecorded` again.
- `DELETE /api/results/{id}` returns 204 and emits `ResultDeleted`.

`GET /api/courses/{id}/projection?target=A-&assume=current&assume_pct=85&component_id=...` follows `ALGORITHMS.md` section 2. `assume` is `current`, `perfect` or `custom`, and `custom` needs `assume_pct`. The response holds:
- `cutoffs`, highest first, and `rounding_rule`. `cutoffs_assumed` is true when the course has no cutoffs of its own and the institution default applies; the UI labels them "assumed".
- `components`: each component's `graded` and `counted` items, `average_pct`, `points` (locked in) and `remaining_weight`.
- `locked_in` (L, without bonus), `bonus` (B), `graded_weight`, `current_average_pct`, `remaining_weight` and `max_total` (capped at 100).
- `projected_total` and `projected_letter`: the remaining work at the assumed averages. Both are null when `assume=current` and nothing is graded.
- `letters`: one entry per cutoff, with the average needed on all remaining work:
  - `status`: `secured`, `reachable` or `not_reachable`.
  - `needed_pct`: above 100 when not reachable, null when secured or nothing remains.
  - `formula`, for example `(80.00 - 38.00) / 50.00 = 84.00%`.
- `target`: the average `target` needs on `component_id`, with the other remaining work at `assume`.
  - `target` defaults to the course's target letter. `component_id` defaults to the first final with weight left.
  - Null when there is no target or no such component.
  - Its `status` is null when `assume=current` and nothing is graded.
  - The formula subtracts the assumed points too, for example `(80.00 - 38.00 - 8.50) / 40.00 = 83.75%`.
- 409 when the course has no grading scheme.
- 422 errors: `target` is not a cutoff letter, `assume_pct` is missing for `custom`, or `component_id` is unknown or has nothing left to grade.

### 4.2 Outlines (M-02)

Operation IDs: `uploadOutline`, `getOutline` and `confirmOutline`.

`POST /api/courses/{id}/outline`
- Takes multipart `file`: a PDF up to 10 MB and 20 pages, or a Word file (`.docx`, checked as a package without macros) up to 10 MB (M-24). A Word outline counts as one page: `page_count` is 1.
- Returns 202 with the outline, `status: received`, and emits `OutlineSubmitted`. Extraction runs in the background.
- Errors:
  - 415: the file is not a PDF or a `.docx`, its contents do not match, or it has macros.
  - 413: the file is over 10 MB or 20 pages. The body is read under a byte cap.
  - 422: no file.
  - 404: another user's course.

`GET /api/outline-extractions/{id}` returns `{id, course_id, status, page_count, error, created_at, review}`.
- `status` is `received`, `extracting`, `extracted`, `failed`, `confirmed` or `rejected`.
- `error` is a reason code, as for captures: `invalid_output`, `model_unavailable`, `budget_exhausted` or `error`.
- `review` is null until the outline is extracted. Then it holds:
  - `course_code`, `course_title` and `term`
  - `components`: name, kind, weight_pct, item_count, drop_lowest, is_bonus, notes and source
  - `events`: dated events only, in UTC, converted by code from the model's wall times, with `timezone` and `ambiguity`
  - `topics`: name, week, description and objectives
  - `ai_policy_level`, `ai_policy_text`, `letter_cutoffs` and `allowed_aids`
  - `warnings`: the model's, plus code's checks ("Weights add up to 95%, not 100%.", "No source quote for Final exam.")

`POST /api/outline-extractions/{id}/confirm`
- Body: `{components, events, topics, ai_policy, ai_policy_text?, letter_cutoffs?, allowed_aids?}`, the review as the user left it.
  - `components` takes the same items as `PUT /grading-scheme`.
  - `events` takes manual-entry events in UTC; their `course_id` is ignored.
  - `topics` takes `{name, week?, description?, objectives[]}`.
- Nothing is saved before this call. It writes everything in one transaction:
  - It replaces the grading scheme, with the scheme's guards and `GradingSchemeSet`.
  - It adds the topics that are new, matched by name case-insensitively, with their objectives, and emits `TopicsUpdated`. Existing topics are left as they are.
  - It sets the course's `ai_policy`, `ai_policy_text`, `letter_cutoffs` and `allowed_aids`, and emits `CourseUpdated` for the fields that changed. A null field keeps the course's value, so an outline without cutoffs does not clear them.
  - It marks the outline confirmed and emits `OutlineConfirmed` with the events.
- The capture module then creates each event as a confirmed deadline, with `DeadlineConfirmed` caused by `OutlineConfirmed`, and the mirror puts it in the Study calendar. An event whose fingerprint matches a confirmed deadline is skipped.
- Returns the outline, `status: confirmed`.
- Errors:
  - 422: the weights do not add up to 100 (`components`), or an event has no date (`events.N.due_at`).
  - 409: the outline is already confirmed or not extracted yet.
  - 404: another user's outline.

### 4.3 Topics and tagging (M-06)

`GET /api/courses/{id}/topics` returns `[{id, course_id, name, week, description, source, objectives}]`, by week (none last), then in the order the topics were added. `source` is `outline`, `headings` or `manual`.

`POST /api/courses/{id}/topics`
- Body: `{topics: [{name, week?, description?, objectives[]}], source?}`, 1 to 100 topics. `source` is `manual` (default) or `headings`, for suggestions the user kept. Names are trimmed.
- Returns 201 with the created topics and emits `TopicsUpdated` with their names. The worker then tags the course's chunks with the new topics only (`materials.retag_new_topics`) and emits `ChunksTagged`.
- 422: a name the course has, or one the request repeats, ignoring case (`topics.N.name`).

`PATCH /api/topics/{id}`
- Body: any of `name`, `week`, `description`, `objectives`. Null clears `week` or `description`; `name` and `objectives` cannot be null, and `objectives` replaces the list.
- A rename emits `TopicsUpdated` with `renamed`. Chunks keep their tags, since the topic ID stays.
- 422: a name another topic of the course has (`name`).

`DELETE /api/topics/{id}` deletes the topic with its objectives and chunk tags, and emits `TopicsUpdated` with `removed`. 204.

`POST /api/courses/{id}/topics:suggest`
- `topic_proposer` reads the headings of the course's indexed materials (each chunk's heading path, or its opening words when it has none) and returns `{topics: [{name, week, description, objectives}]}`, in the shape POST takes. Nothing is saved.
- It runs while the user waits (a few seconds on the `fast` role). Names the course has are left out, as are repeats; at most 30.
- 409 before any material is indexed, 402 when the budget is spent, 503 when the model fails.

`GET /api/courses/{id}/topic-coverage`
- Counts the chunks of the course's indexed, unarchived materials: `{chunk_count, tagged_count, topics: [{topic_id, chunk_count}], untagged: [{id, material_id, material_title, page_no, slide_no, heading_path, preview}]}`.
- `topics` lists only topics with chunks, so a topic missing from it has no material yet (PRD CRS-6). `untagged` holds the first 100 untagged chunks in reading order, each previewed by its first 200 characters.

## 5. V1 endpoints

| Area | Method and path | Notes and events |
|---|---|---|
| ICS | `GET, POST /api/ics-feeds`; `DELETE /api/ics-feeds/{id}`; `POST /api/ics-feeds/{id}/sync` | `IcsFeedAdded` |
| Graded exams | `POST /api/courses/{id}/graded-exams` (multipart) | 202, `GradedExamSubmitted` |
| | `GET /api/graded-exam-extractions/{id}`; `POST .../confirm` | `ResultRecorded` per item |
| Instructor notes | `GET, POST /api/courses/{id}/instructor-notes`; `DELETE /api/instructor-notes/{id}` | `InstructorNoteAdded` |
| Blueprints | `POST /api/courses/{id}/blueprints:draft` | 202, `BlueprintDraftRequested` |
| | `GET, PUT /api/blueprints/{id}`; `POST /api/blueprints/{id}/tests` | `BlueprintCreated`, `TestRequested` |
| Rubrics | `GET, POST /api/courses/{id}/rubrics`; `GET, PUT, DELETE /api/rubrics/{id}` | |
| | `POST /api/rubrics/{id}/anchors`; `GET /api/rubrics/{id}/calibration` | `RubricAnchorAdded` |
| Cadence | `GET, PUT /api/courses/{id}/cadence`; `POST /api/courses/{id}/cadence:recommend` | `PracticeCadenceSet` |
| Time | `GET /api/academic-events/{id}/milestones`; `POST .../milestones:generate`; `PATCH /api/milestones/{id}` | `MilestonesCreated` |
| | `POST /api/focus-sessions`; `PATCH /api/focus-sessions/{id}` | Start and stop, `FocusSessionCompleted` |
| | `GET /api/time-audit?week=`; `GET /api/today` | |
| Resources | `POST /api/topics/{id}/resources:discover`; `GET /api/topics/{id}/resources` | 202, `ResourceDiscoveryRequested` |
| | `POST /api/resource-recommendations/{id}/rating` | `{value: 1 or -1}`, `ResourceRated` |
| | `GET, POST /api/resources`; `GET, POST, DELETE /api/courses/{id}/trusted-domains` | Save by URL, `ResourceSaved` |
| Explain | `POST /api/explain` | Vercel AI data stream; `{course_id, topic_id?, question}` |
| | `POST /api/explain/checks/{id}/answer` | Returns the check answer only after an answer is posted |
| Tutor | `POST /api/tutor/chat` | Vercel AI data stream (`sdk_version=6`), body from `useChat` with `id` as conversation ID |
| | `GET /api/tutor/conversations`; `GET, DELETE /api/tutor/conversations/{id}` | |
| Account | `GET /api/sessions`; `DELETE /api/sessions/{id}` | |
| | `POST /api/account/export`; `GET /api/account/exports/{id}` | 202, then a presigned download |
| | `POST /api/account/delete` | Needs `reauth_required` freshness; deletes everything |

## 6. Server-sent events

`GET /api/events/stream` (cookie auth). Each message:

```
id: 18342
event: domain
data: {"event_id":"0193c...","type":"DeadlineConfirmed","aggregate_type":"academic_event","aggregate_id":"0193b3...","course_id":"0193a9..."}
```

A heartbeat comment `: ping` goes out every 25 seconds. On reconnect, `Last-Event-ID` replays up to 24 hours of the user's events (at most 1,000). The response sets `Cache-Control: no-store` and `X-Accel-Buffering: no`, so proxies do not buffer it. The server can end a stream (a slow reader, or a lost database listener); the browser's `EventSource` reconnects and replays.

Invalidation map (`web/src/lib/sse.ts`):

| Event types | Query keys to invalidate |
|---|---|
| DeadlineCaptured, CaptureFailed | `['captures', aggregate_id]`, `['captures']` |
| DeadlineConfirmed, DeadlineChanged, DeadlineCancelled | `['academic-events']`, `['semester-overview']`, `['dashboard']` |
| CalendarConnected, CalendarDisconnected | `['me']`, `['calendar-status']` |
| CourseCreated, CourseUpdated | `['courses']` |
| OutlineExtracted, OutlineFailed | `['outline-extractions', aggregate_id]` |
| GradingSchemeSet, ResultRecorded, ResultDeleted | `['courses', course_id, 'grading']`, `['courses', course_id, 'projection']`, `['dashboard']` |
| TopicsUpdated | `['courses', course_id, 'topics']`, `['courses', course_id, 'topic-coverage']` |
| MaterialIndexed, MaterialFailed | `['courses', course_id, 'materials']`; MaterialIndexed also `['courses', course_id, 'topic-coverage']` |
| ChunksTagged | `['courses', course_id, 'topic-coverage']` |
| NotesGenerated, NotesFailed | `['notes', note_id]`: the draft the notes doc is waiting for (M-25; the aggregate is the topic). The doc itself is never refetched, so a refetch cannot replace it under the cursor |
| CardsCreated, CardsFailed | `['topics', aggregate_id, 'flashcards']` (the aggregate is the topic); CardsCreated also `['flashcards', 'due']` |
| CardReviewed | `['flashcards', 'due']`, `['topics', topic_id, 'flashcards']` |
| TestAssembled | `['tests', aggregate_id]` |
| QuestionQuarantined | `['courses', course_id, 'quarantine']` |
| ResponseGraded, GradeConfirmed | `['attempts', aggregate_id]`, `['courses', course_id, 'mistakes']` |
| DisputeResolved | `['disputes', aggregate_id]`, `['attempts']` |
| MasteryChanged | `['courses', course_id, 'mastery']`, `['dashboard']` |
| PlanProposed | `['plans', aggregate_id]` |
| PlanApproved, SessionCompleted, SessionMissed, SessionMoved, SessionCancelled | `['study-sessions']`, `['dashboard']` |
| ResourceRecommended | `['topics', aggregate_id, 'resources']` |
| BudgetThresholdReached, BudgetExhausted | `['usage']`, plus a toast |

M-10 has no screen. `QuestionReady` (aggregate `question`) and `QuestionFailed` (aggregate `topic`) join the map with the practice UI in M-11.

## 7. Streaming chat (V1)

- `POST /api/tutor/chat` and `POST /api/explain` call `VercelAIAdapter.dispatch_request(request, agent=..., sdk_version=6)` after the endpoint has authenticated the session, checked CSRF, loaded the server-side history and applied integrity mode.
- The frontend uses AI SDK v6 `useChat` with a transport pointing at these endpoints, with `credentials: "include"` and the CSRF header.
- Tool approval: `propose_study_session` is an approval-required tool. The UI renders an approval card, and only an approved call writes through the planning service.

## 8. Rate limits

In-memory per process in v1 (one API instance). Redis-backed in V2.

| Class | Limit |
|---|---|
| `/api/auth/*` | 10 per minute per IP |
| Capture uploads | 60 per hour per user |
| AI-triggering POSTs (tests, notes, cards, disputes, discover, topic suggestions) | 120 per hour per user |
| Tutor and explain | 60 turns per hour per user |
| Link fetches (`POST /api/links:fetch`) | 60 per hour per user |

- The windows move. A refused call is not counted, and the 429 carries `Retry-After` in seconds until a slot frees.
- Capture uploads count `POST /api/captures`, except an `Idempotency-Key` replay. `POST /api/captures/{id}/retry` counts as an AI-triggering POST.
- Material uploads count as AI-triggering POSTs, since ingestion may transcribe pages with a vision model.
- Each new endpoint in a class above adds one `ratelimit.hit(...)` line (`core/ratelimit.py`). The tutor and explain limit arrives with those endpoints.

## 9. Upload limits

| Kind | Max size | Types (sniffed) |
|---|---|---|
| Capture image | 15 MB | JPEG, PNG, WebP, HEIC |
| Capture PDF | 25 MB, 20 pages | PDF |
| Capture text | 50,000 characters | text |
| Material | 50 MB, 400 pages | PDF, PPTX, DOCX, XLSX, CSV, HTML, MD, TXT, code files (.java, .py, .ts, .js, .c, .cpp), images (JPEG, PNG, WebP, HEIC) |
| Outline | 10 MB | PDF, DOCX |
| Graded exam | 25 MB, 20 pages | PDF, JPEG, PNG, HEIC |
