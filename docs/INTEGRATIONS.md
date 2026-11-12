# Integrations

## 1. Google Cloud setup (one time)

1. Create a Google Cloud project named `studypilot` with billing enabled.
2. Enable the Google Calendar API, and for V1 the YouTube Data API v3.
3. Google Auth Platform:
   - Branding: app name "StudyPilot", support email, home page `https://study.<domain>`.
   - Audience: External. While testing, add your account as a test user.
   - Then publish to "In production". In Testing status, refresh tokens for calendar scopes expire after 7 days.
4. Data access: add `openid`, `email`, `profile`, `https://www.googleapis.com/auth/calendar.app.created`, `https://www.googleapis.com/auth/calendar.events.freebusy`, and optionally `https://www.googleapis.com/auth/calendar.calendarlist.readonly`. Do not add `calendar` or `calendar.events`.
5. Clients, Web application:
   - Authorized JavaScript origins: `https://study.<domain>`, `http://localhost:5173`
   - Authorized redirect URIs: `https://study.<domain>/api/auth/google/callback`, `https://study.<domain>/api/calendar/callback`, `http://localhost:5173/api/auth/google/callback`, `http://localhost:5173/api/calendar/callback`
6. Credentials: create an API key for YouTube restricted to YouTube Data API v3 (V1).
7. Create a Gemini API key on a billing-enabled project (paid tier only).
8. Put every secret in Dokploy environment settings and in the local `.env`. The dev server proxies `/api` from Vite (5173) to FastAPI (8000), so cookies stay same-origin.

## 2. Google Calendar

### 2.1 Study calendar
- On `CalendarConnected`, if `calendar_links.study_calendar_id` is empty or returns 404, call `calendars.insert` with `{summary: "Study (StudyPilot)", timeZone: <user tz>, description: "Managed by StudyPilot"}`. Store the ID.
- If the calendar disappears later (404), recreate it and re-mirror future confirmed deadlines and planned sessions.

### 2.2 Event IDs and ownership
- Google accepts client-chosen event IDs made of base32hex characters (lowercase `a` to `v` and digits), 5 to 1024 characters long.
- ID = kind prefix plus `base64.b32hexencode(uuid.bytes).decode().rstrip("=").lower()`. Prefixes: `d` deadline, `s` study session, `m` milestone. Every ID is 27 characters.
- Set `extendedProperties.private = {sp_kind, sp_id, sp_version}` on every event.
- Upsert: `events.insert` with the ID. On 409 (it exists, even if cancelled), call `events.update` with the full body and `status: "confirmed"`.

### 2.3 Deadline mirror (Ph0)
| AcademicEvent | Google event | Reminders (popup) |
|---|---|---|
| exam, midterm, quiz, lab, presentation with start | `[start, end]`, summary `"<Type>: <title> (<course>)"`, location, opaque | 1 day, 60 minutes |
| assignment, project, deadline with a due time | `[due - 30 min, due]`, summary `"Due: <title> (<course>)"`, transparent | 1 day, 2 hours |
| any type, all-day | all-day on the date, summary `"Due: <title> (<course>)"`, transparent | 1 day |

- The description holds the weight and a deep link `${SP_BASE_URL}/plan?event=<id>`.
- Use `reminders.useDefault=false` with explicit overrides.
- `DeadlineCancelled` deletes the Google event.
- If an update finds the event deleted (404 or `status: cancelled`) and StudyPilot did not delete it, the user removed it on purpose. Set `calendar_mirror = false` and stop mirroring that item (CAL-6).
- The app is the source of truth for deadlines. User edits to mirrored deadline events are overwritten on the next app change.
- `calendar.mirror_deadline` works from the deadline's current row, not the event payload, so repeats change nothing.
  - `academic_events.gcal_event_id` marks an item as mirrored.
  - An update first GETs the Google event: a 404 or `status: cancelled` stops mirroring (`calendar_mirror = false`), and an equal `sp_version` skips the PUT.
  - Cancelled or rejected rows are deleted from the calendar; 404 and 410 count as already gone.
  - With no Study calendar or no active credential, the consumer logs `deadline_not_mirrored` and exits.
- Timed items without an end get 1 hour. Due items with a time are a 30-minute block ending at the due time.
- Deadlines confirmed before the calendar is connected are not back-filled yet.

### 2.4 Study sessions (MVP)
- `[start, end]`, summary `"<Activity>: <topics> (<course>)"`, opaque, a description with "why this" and a deep link, and a popup reminder at `user_settings.reminder_minutes`.
- `PlanApproved` upserts the new sessions and deletes superseded ones in a single DBOS workflow on the `calendar` queue (partitioned per user).

### 2.5 Free/busy (MVP)
- `POST https://www.googleapis.com/calendar/v3/freeBusy` with `{timeMin, timeMax, timeZone, items: [{id}...]}` for `busy_calendar_ids` (always including `primary`), excluding the Study calendar.
- Per-calendar errors (for example `notFound`) produce a warning in the plan, and the plan is still built.

### 2.6 Incremental sync of the Study calendar (V1)
- First sync: `events.list(calendarId, showDeleted=true, singleEvents=true, timeMin=now-30d)`, paging through `pageToken`, then store `nextSyncToken`.
- Every 15 minutes: `events.list(calendarId, syncToken=..., showDeleted=true)`. Never combine `syncToken` with `timeMin`.
- A 410 Gone response clears the token and runs a full sync.
- Session event moved: emit `SessionMoved` with the old and new times. Session event cancelled by the user: emit `SessionCancelled`. Deadline event deleted by the user: set `calendar_mirror = false`.

### 2.7 Errors and retries
- 401: refresh the access token once and retry.
- 403 `rateLimitExceeded` or `userRateLimitExceeded`, 429 and 5xx: retry as DBOS steps with exponential backoff and jitter, up to 5 attempts.
- `invalid_grant` on refresh: handled as in `AUTH_SECURITY.md` section 4.

## 3. Capture extraction (Ph0)

| Input | Preparation | Sent to the model |
|---|---|---|
| Image (JPEG, PNG, WebP, HEIC) | Re-encode with Pillow (strips EXIF), long edge 2048 px max, store the re-encoded file | The image |
| PDF (20 pages max) | Render each page with pypdfium2 at 150 DPI (long edge 2048 px or less) to `u/{user}/capture/{id}/pages/{n}.png`, and save the text layer with character boxes as `pages/{n}.json` | Page images plus per-page text, labeled `Page n` |
| Text (50,000 characters max) | Normalize whitespace | The text in an untrusted block |

- Context sent with every capture: today's date in the user's timezone, the timezone, the user's courses (code and title) and known term dates. It goes in the user prompt, not the instructions, so the instructions stay identical and cacheable.
- PDF bbox: locate the returned `quote` in that page's text layer (normalized whitespace, case-insensitive) and union the character boxes into a normalized bbox. If the quote is not found, use the model's bbox and lower the confidence of the source field.
- The pipeline is in `AI.md` section 7.1, and time conversion and dedupe are in `ALGORITHMS.md` sections 1 and 8.
- The confirm UI shows the image or page with the bbox highlighted, per-field confidence (amber under 0.8), duplicate hints, and editable fields.

## 4. Course outline extraction (MVP)

- Docling converts the outline (PDF or DOCX) to Markdown with tables. Pages that contain tables are also rendered to images, so the model can read complex grading tables.
  - Implementation (M-02): no Docling yet. Every page goes as an image plus its PDF text layer, as for captures, and only PDFs are accepted. See `AI.md` section 7.2.
- `outline_extractor` returns an `OutlineExtraction`. The review form shows components (weights must sum to 100 excluding bonus), dates, topics, the AI policy statement, letter cutoffs and allowed aids, each with its source.
- Confirm writes courses data and emits `OutlineConfirmed`. The capture module then creates the confirmed AcademicEvents.

## 5. ICS feeds (V1)

- Moodle usually offers Calendar, then "Import or export calendars", then "Export calendar", then "Get calendar URL". Whether Concordia's Moodle allows this is an open question in `PRD.md`.
- The URL is a secret: store it encrypted (`ics_feeds.url_ct`) and fetch it through `safe_fetch` with `If-None-Match` and `If-Modified-Since`.
- Parse with `icalendar`. For each VEVENT read `UID`, `SUMMARY`, `DTSTART`, `DTEND` or `DUE`, `DESCRIPTION`, `CATEGORIES` and `LOCATION`. A Moodle due date often has `DTSTART == DTEND`, which maps to `due_at`.
- Type from keywords (deterministic): "quiz" is quiz, "midterm" is midterm, "final" or "exam" is exam, "assignment" or "is due" is assignment, "lab" is lab, otherwise deadline.
- Course from a code pattern (`[A-Z]{4}\s?\d{3,4}`) in the summary or categories, matched against the user's courses.
- Expand `RRULE` for the next 180 days.
- Diff by UID against events from that feed:
  - new: create it (confirmed when `auto_confirm`, otherwise a candidate)
  - changed: `DeadlineChanged`
  - gone from a feed whose window covers the event: `DeadlineCancelled`
- Skip processing when `items_hash` is unchanged. Poll every 6 hours, or on demand.

## 6. Material ingestion (MVP)

- Docling `DocumentConverter`: the PDF pipeline has table structure on and OCR off by default. Turn OCR on when most pages have under 200 characters of text. PPTX, DOCX and Markdown are handled natively. A code file becomes code blocks split on blank lines at about 800 tokens.
- Keep provenance: page number, bbox and heading path from Docling items. For PPTX the slide number is `slide_no`. For PDFs exported from slides, page equals slide.
- Chunking: Docling's hybrid chunker, with the tokenizer matched to the embedding model, and a 300 to 800 token target. Merge chunks under 300 tokens with neighbors under the same heading. Code blocks stay whole. Slides default to one chunk per slide.
- Pages with low text density or formula items go to `page_transcriber`. Their chunks are replaced by the Markdown plus LaTeX output, with `parse_method = 'vision'`.
- Topic tagging runs in batches of 20 chunks against the course topic list. If the course has no topics yet, `topic_proposer` suggests them from headings and the user confirms.
- Embeddings: FastEmbed `BAAI/bge-base-en-v1.5` (768 dims) on CPU, in batches of 64. Use FastEmbed's passage embedding for chunks and query embedding for searches (check the method names in the installed version). The model cache is a volume.
- One transaction inserts chunks, `chunk_topics` and the material status, then emits `MaterialIndexed`.
- Limits: 50 MB and 400 pages per file, the `ingest` queue at concurrency 1, and a 10-minute timeout per file.
- Re-ingesting a material that already has chunks is out of scope for MVP. Upload the new version and archive the old one. Its chunks stay so existing citations still resolve.

## 7. Chrome extension (V1, WXT + React, Manifest V3)

### 7.1 Layout
```
extension/
  wxt.config.ts                  # manifest config, permissions, key for a stable dev ID
  entrypoints/
    background.ts                # context menus, auth, queue flush, alarms
    sidepanel/index.html, main.tsx   # React UI: preview, course pick, confirm, save resource
    extract.content.ts           # injected on demand with scripting.executeScript
  lib/
    api.ts  auth.ts  queue.ts  crop.ts
```

### 7.2 Manifest essentials
- `permissions`: `contextMenus`, `sidePanel`, `storage`, `activeTab`, `scripting`, `identity`, `alarms`
- `host_permissions`: only `https://study.<domain>/*`
- No `<all_urls>`, no `tabs`, no persistent content scripts. Page access comes only from `activeTab` after a user gesture.

### 7.3 Actions
| Menu item or button | Context | What is sent |
|---|---|---|
| Send selection to StudyPilot | selection | `kind=ext_selection`, selected text, page URL and title |
| Capture this page | page | `kind=ext_page`, readable main text (up to 50,000 characters), URL, title, `<time>` elements and nearby date strings |
| Capture a screenshot area | page | `chrome.tabs.captureVisibleTab`, cropped in the side panel, `kind=ext_screenshot` PNG |
| Save as resource | page, link, video | URL, title and, for YouTube, the current timestamp |

- The side panel previews exactly what will be sent and lets the user pick a course before uploading. It then shows the candidates and confirms them in place through `/api/ext/captures/{id}` and `/api/ext/captures/{id}/confirm`.
- Nothing is read or sent without an explicit action. Incognito stays disabled unless the user enables it.

### 7.4 Offline queue
- IndexedDB (via `idb`) stores pending items: `{id, idempotency_key, kind, blob, meta, attempts, created_at}`.
- Flush when the browser comes back online, on service worker start, and on an alarm every minute, with exponential backoff.
- Caps: 50 items or 20 MB. Older items are dropped with a visible warning.
- Every upload sends `Idempotency-Key`, so retries never duplicate captures.

### 7.5 Auth
- PKCE through `chrome.identity.launchWebAuthFlow`, as in `AUTH_SECURITY.md` section 7. On 401, refresh once. Logout calls `/api/ext/revoke` and clears storage.

### 7.6 Distribution
- Dev: `wxt dev`, or load the unpacked build. A manifest `key` keeps the extension ID stable, so the redirect URI and CORS allowlist stay valid.
- Personal use: an unlisted Chrome Web Store item, or keep it unpacked.
- Public (V2): a listed item with privacy disclosures and permission justifications.

## 8. Resource discovery (V1)

| Source | How | Limits and terms |
|---|---|---|
| Course materials | Hybrid retrieval first | none |
| Trusted domains | `resource_searcher` with Anthropic web search restricted by allowed domains (course list plus defaults) | $10 per 1,000 searches plus result tokens as input; `max_uses: 3` per run |
| Open web | Second pass without the allowed-domain filter (with a blocked list of content farms) if fewer than 8 candidates | Same pricing |
| YouTube | Data API v3 `search.list` (`type=video`, `videoEmbeddable=true`, `maxResults=10`), then `videos.list` for duration | `search.list` costs 100 units against a 10,000-unit daily quota, so cap at 50 searches a day and cache each query for 7 days |
| Video segments (optional) | Gemini video understanding of a public YouTube URL proposes a segment | Check support and pricing first; cap at $1 per month |
| Fallback search (optional) | Brave Search API, `GET https://api.search.brave.com/res/v1/web/search` with `X-Subscription-Token` | Check current pricing |

- Default trusted domains (editable per course): `openstax.org`, `ocw.mit.edu`, `khanacademy.org`, `freecodecamp.org`, `docs.oracle.com`, `docs.python.org`, `developer.mozilla.org`, `refactoring.guru`, `refactoring.com`, `martinfowler.com`, `uml-diagrams.org`, `pytorch.org`, `scikit-learn.org`.
- Never fetch or scrape third-party YouTube captions. `captions.download` works only for videos you own.
- Metadata comes through `safe_fetch`: title, description, Open Graph tags, published date and word count for reading time. Store a snippet of at most 2,000 characters, never full pages.
- Embed videos with `youtube-nocookie.com` and a `start` parameter for segments.

## 9. Object storage

- Production: a private Cloudflare R2 bucket `studypilot-prod` through the S3 API. Dev: a MinIO bucket `studypilot-dev` or the local disk adapter.
- Keys: `u/{user_id}/{kind}/{id}/{uuid}.{ext}`, plus `backups/` for database dumps (30-day lifecycle rule).
- No public access. Files reach the browser only through API streaming endpoints.
- Client: boto3 in a worker thread is enough for one user. aioboto3 is optional.

## 10. Langfuse

- A Langfuse Cloud project. Export OTLP to its OpenTelemetry endpoint (for example `https://cloud.langfuse.com/api/public/otel` for the EU region) with the header `Authorization=Basic <base64(public_key:secret_key)>`. Confirm the endpoint for your region in Langfuse's docs.
- Mask images and student answers before export (`AI.md` section 12).
