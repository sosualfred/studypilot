# Data model

PostgreSQL 17 with extensions `vector`, `citext`, `pg_trgm`. SQLAlchemy 2 typed models per module, with Alembic migrations.

## 1. Conventions

- Primary keys: `id uuid` holding UUIDv7, generated in the app by `core.ids.new_id()`.
- Every user-owned table has `user_id uuid not null references users(id) on delete cascade`, and composite indexes start with `user_id`. Tables where `user_id` may be null (`oauth_states`, `audit_log`, `institution_profiles`, `events`) keep the same foreign key with cascade, so deleting a user removes all of their rows. Repositories always filter by `user_id`. In V2, row-level security policies use `current_setting('app.user_id')`.
- Timestamps: `created_at timestamptz not null default now()`, `updated_at timestamptz not null default now()` (updated by the ORM). Wall-clock context is stored separately as an IANA `timezone text`.
- Enumerations: `text` with a `CHECK` constraint, mapped to Python `StrEnum`. Values are listed inline below.
- JSONB columns hold value objects validated by a named Pydantic model. Never store free-form dicts.
- Money: `numeric(12,6)` USD. Weights and percentages: `numeric(5,2)`. Scores: `numeric(8,3)`.
- Encrypted columns are suffixed `_ct` (ciphertext `bytea`) with `_nonce bytea` and `key_id text` (see `AUTH_SECURITY.md` section 8).
- Phase tags in comments: `-- Ph0`, `-- MVP`, `-- V1`. Create tables in the phase that needs them.

## 2. Auth and settings (module `auth`)

```sql
users -- Ph0
  id uuid pk
  email citext not null unique
  display_name text
  timezone text not null default 'America/Toronto'
  status text not null default 'active' check (status in ('active','disabled','deleted'))
  created_at, updated_at

identities -- Ph0
  id uuid pk
  user_id uuid fk users
  provider text not null check (provider in ('google'))      -- V2 adds 'microsoft','passkey','email'
  subject text not null                                       -- OIDC sub; never key by email
  email citext
  email_verified boolean not null default false
  last_login_at timestamptz
  created_at
  unique (provider, subject)

sessions -- Ph0
  id uuid pk
  user_id uuid fk users
  token_hash bytea not null unique                            -- sha256 of the opaque cookie value
  csrf_token_hash bytea not null
  created_at timestamptz not null
  last_seen_at timestamptz not null
  idle_expires_at timestamptz not null                        -- now + 14 days, slides on use
  absolute_expires_at timestamptz not null                    -- created + 30 days
  ip inet, user_agent text
  revoked_at timestamptz, revoked_reason text
  index (user_id, revoked_at)

oauth_states -- Ph0, short-lived login and connect handshakes
  state text pk                                               -- 32 random bytes, base64url
  purpose text not null check (purpose in ('login','calendar'))
  nonce text not null
  code_verifier text not null                                 -- PKCE
  browser_binding_hash bytea not null                         -- sha256 of the __Host-sp_oauth cookie
  user_id uuid null fk users                                  -- set for 'calendar'
  next_path text not null default '/'
  created_at timestamptz not null
  expires_at timestamptz not null                             -- created + 10 minutes
  used_at timestamptz

oauth_credentials -- Ph0
  id uuid pk
  user_id uuid fk users
  provider text not null check (provider in ('google'))
  purpose text not null check (purpose in ('calendar'))
  scopes text[] not null
  refresh_token_ct bytea not null, refresh_token_nonce bytea not null
  access_token_ct bytea, access_token_nonce bytea, access_token_expires_at timestamptz
  key_id text not null
  status text not null default 'active' check (status in ('active','needs_reconnect','revoked'))
  created_at, updated_at, revoked_at
  unique (user_id, provider, purpose)

audit_log -- Ph0
  id uuid pk
  user_id uuid null fk users
  kind text not null      -- 'sign_in','sign_in_denied','sign_out','sign_out_all','calendar_connected',
                          -- 'calendar_disconnected','export','delete'
  ip inet, user_agent text
  data jsonb not null default '{}'
  created_at
  index (user_id, created_at)

user_settings -- Ph0 (fields grow by phase)
  user_id uuid pk fk users
  quiet_hours jsonb not null default '{"start":"23:00","end":"07:00"}'
  max_daily_minutes int not null default 180
  session_minutes int not null default 45 check (session_minutes between 25 and 50)
  reminder_minutes int not null default 10
  style jsonb not null default '{"concise":true,"avoid_em_dashes":true}'
  desired_retention numeric(3,2) not null default 0.90
  ics_auto_confirm boolean not null default true
  updated_at
```

## 3. Courses (module `courses`)

```sql
institution_profiles -- Ph0 seed 'concordia'; reference data
  id uuid pk
  user_id uuid null fk users                                  -- null = built-in profile
  key text not null                                           -- 'concordia'
  name text not null
  grading_scale jsonb not null        -- GradingScale: [{letter:'A+', gpa:4.30}, ...]
  default_cutoffs jsonb not null      -- [{letter, min_pct}] placeholder, always flagged "assumed"
  time_management jsonb not null      -- TimeMgmtProfile: links and templates per feature
  default_timezone text not null
  terms jsonb not null default '[]'   -- optional [{key:'2027-winter', starts_on, ends_on, exams_from, exams_to}]
  unique nulls not distinct (user_id, key)                    -- one built-in row per key

courses -- Ph0 basic, MVP full
  id uuid pk
  user_id uuid fk users
  institution_profile_id uuid fk institution_profiles
  code citext not null                                        -- 'SOEN 6441'
  title text
  term text not null                                          -- '2027-winter'
  credits numeric(3,1)
  target_letter text
  ai_policy text not null default 'unknown' check (ai_policy in ('allowed','limited','prohibited','unknown'))
  ai_policy_text text
  letter_cutoffs jsonb                                        -- [{letter, min_pct}] from the outline
  rounding_rule text not null default 'none' check (rounding_rule in ('none','nearest_int','half_up_1dp'))
  allowed_aids text
  color text
  archived_at timestamptz
  created_at, updated_at
  unique (user_id, code, term)

grade_components -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  name text not null
  kind text not null check (kind in ('assignment','quiz','lab','midterm','final','project','participation','presentation','other'))
  weight_pct numeric(5,2) not null check (weight_pct >= 0)
  item_count int not null default 1 check (item_count >= 1)
  drop_lowest int not null default 0
  is_bonus boolean not null default false
  notes text
  position int not null default 0
  created_at, updated_at
  check (drop_lowest >= 0 and drop_lowest < item_count)

assessment_results -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  component_id uuid fk grade_components on delete cascade
  item_index int not null                                     -- 1..item_count
  item_label text                                             -- 'A2', 'Midterm'
  score numeric(8,3) not null check (score >= 0)
  max_score numeric(8,3) not null check (max_score > 0)
  per_question jsonb                                          -- [ExamQuestionMark] when known (V1, not created yet)
  source text not null check (source in ('manual','graded_exam','import'))
  academic_event_id uuid null                                 -- not created yet
  recorded_at timestamptz not null default now()
  created_at, updated_at
  unique (component_id, item_index)

topics -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  parent_id uuid null fk topics
  name text not null
  description text
  week int null
  position int not null default 0
  source text not null check (source in ('outline','headings','manual'))
  created_at, updated_at
  unique (course_id, lower(name))

learning_objectives -- MVP
  id uuid pk
  user_id uuid fk users
  topic_id uuid fk topics on delete cascade
  text text not null
  position int not null default 0

convention_notes -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  rule text not null                                          -- one sentence, imperative
  scope text not null check (scope in ('generation','grading','both'))
  topic_id uuid null
  source jsonb                                                -- SourceRef or the cited official solution text
  dispute_id uuid null
  active boolean not null default true
  created_at

outline_extractions -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  storage_key text not null
  page_count int not null
  status text not null check (status in ('received','extracting','extracted','failed','confirmed','rejected'))
  result jsonb                                                -- OutlineExtraction as returned, plus code's warnings
  error text                                                  -- a reason code, as for captures
  created_at, updated_at

instructor_notes -- V1
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  academic_event_id uuid null
  text text not null
  said_on date
  source jsonb                                                -- SourceRef
  directives jsonb not null                                   -- NoteDirectives
  confidence numeric(4,3) not null
  created_at

graded_exam_extractions -- V1
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses
  component_id uuid fk grade_components
  storage_key text not null
  status text not null check (status in ('received','extracting','extracted','failed','confirmed','rejected'))
  result jsonb                                                -- GradedExamExtraction
  created_at, updated_at
```

## 4. Capture (module `capture`)

```sql
captures -- Ph0
  id uuid pk
  user_id uuid fk users
  course_id uuid null fk courses on delete set null
  material_id uuid null fk materials on delete set null        -- read from a course material (M-21)
  kind text not null check (kind in ('image','pdf','text'))
  storage_key text                                            -- null for text-only
  mime text
  size_bytes int
  page_count int
  text_content text check (length(text_content) <= 50000)
  source_url text
  status text not null check (status in ('received','extracting','extracted','failed'))
  error_code text
  nothing_found_reason text                                   -- set when extraction finds no events
  idempotency_key text
  created_at, updated_at
  unique (user_id, idempotency_key)                           -- where idempotency_key is not null

academic_events -- Ph0
  id uuid pk
  user_id uuid fk users
  course_id uuid null fk courses on delete set null
  capture_id uuid null fk captures on delete set null
  ics_feed_id uuid null
  grade_component_id uuid null                                -- MVP: link to grading
  type text not null check (type in ('exam','midterm','quiz','assignment','project','lab','presentation','deadline','other'))
  title text not null
  start_at timestamptz, end_at timestamptz, due_at timestamptz
  all_day boolean not null default false
  timezone text not null
  location text
  weight_pct numeric(5,2) check (weight_pct between 0 and 100)
  status text not null check (status in ('candidate','confirmed','rejected','cancelled'))
  version int not null default 1
  supersedes_id uuid null fk academic_events on delete set null   -- candidate proposing a change to a confirmed event
  possible_duplicate_of uuid null fk academic_events on delete set null   -- dedupe hint for the confirm UI
  fingerprint text not null
  source jsonb not null                                       -- SourceRef
  field_confidence jsonb not null default '{}'
  ambiguity text                                              -- "time not stated", from extraction
  ics_uid text
  calendar_mirror boolean not null default true               -- false after the user deletes the Google copy
  gcal_event_id text
  confirmed_at timestamptz
  created_at, updated_at
  check (due_at is not null or start_at is not null)
  index (user_id, status, coalesce(due_at, start_at))
  index (user_id, fingerprint)
  unique (user_id, ics_feed_id, ics_uid)                      -- where ics_uid is not null

ics_feeds -- V1
  id uuid pk
  user_id uuid fk users
  course_id uuid null fk courses
  label text not null
  url_ct bytea not null, url_nonce bytea not null, key_id text not null   -- ICS URLs embed secrets
  etag text, last_modified text
  last_synced_at timestamptz, last_status text, items_hash text
  auto_confirm boolean not null default true
  created_at, updated_at
```

## 5. Materials (module `materials`)

```sql
materials -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  kind text not null check (kind in ('lecture','notes','assignment','past_exam','worked_example','outline','reading','other'))
  assignment_status text null check (assignment_status in ('active','submitted'))
  title text not null
  storage_key text not null
  mime text not null
  size_bytes int not null
  page_count int
  status text not null check (status in ('uploaded','ingesting','indexed','failed'))
  error_code text
  parser_version text                                         -- docling version used
  archived_at timestamptz                                     -- hidden from lists; file and chunks stay
  created_at, updated_at
  check ((kind = 'assignment') = (assignment_status is not null))
  index (user_id, course_id, created_at)

chunks -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  material_id uuid fk materials on delete cascade
  ordinal int not null
  kind text not null check (kind in ('content','worked_example','past_exam','assignment','outline'))
  text text not null
  token_count int not null
  page_no int, slide_no int
  heading_path text[] not null default '{}'
  bbox jsonb                                                  -- [x0,y0,x1,y1] normalized
  parse_method text not null check (parse_method in ('docling','vision'))
  embedding vector(768) not null
  tsv tsvector generated always as (to_tsvector('english', text)) stored
  created_at
  index hnsw (embedding vector_cosine_ops)
  index gin (tsv)
  index (user_id, course_id, kind)
  unique (material_id, ordinal)

chunk_topics -- MVP (M-06)
  chunk_id uuid fk chunks on delete cascade
  topic_id uuid fk topics on delete cascade
  user_id uuid fk users                                       -- every table has one (section 1)
  score real not null                                         -- topic_tagger's fit: 1.0 main, 0.5 partial
  primary key (chunk_id, topic_id)
  index (topic_id)                                            -- topic filters and the cascade

notes -- MVP (M-08): one row per request; the newest ready one of each detail is shown
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  topic_id uuid fk topics on delete cascade
  detail text not null check (detail in ('short','long'))     -- long is "More detail"
  status text not null check (status in ('writing','ready','failed'))
  chunk_ids uuid[] not null                                   -- the passages retrieved for it, best first
  body jsonb                                                  -- NoteBody once ready: paragraphs, each with the chunk IDs it cites
  error_code text                                             -- once failed: budget_exhausted, model_unavailable, invalid_output, error
  ask jsonb                                                   -- M-25, NoteAsk for a draft from the doc: instruction, selection, section, own_content; null for a topic note
  created_at, updated_at
  index (topic_id, created_at)

topic_notes -- MVP (M-25, M-26): one notes doc per topic, edited by the student
  id uuid pk
  user_id uuid fk users
  topic_id uuid fk topics on delete cascade
  doc jsonb not null                                          -- Tiptap's JSON; `citation` nodes point at chunks or web pages
  version int not null                                        -- 1 on the first save, then one more per save
  created_at, updated_at
  unique (user_id, topic_id)
```

M-08 deviation: no `version` or `ai_run_id`. Rows order by `created_at`, and the run is in `ai_runs` under the notes workflow's ID.

M-25: `body` paragraphs also carry `links` (`{url, title}` of pages the run searched or fetched) and `from_student`, so `chunk_ids` may be empty. `topic_notes.doc` is the one free-form JSON column: it is the student's document, and the API checks only that it is a Tiptap `doc` under 2 MB. A `citation` node is `{type: "citation", attrs: {kind: "chunk" or "web", ref: chunk ID or URL, title}}`.

M-26: `topic_notes` replaced M-25's `course_notes` (one doc per course, a section per topic), so a topic or a week can be practiced on its own. Migration `0016` split each course doc at its topic headings into one row per topic at version 1. The headings went, since a note's title is its topic. Text before the first topic heading joined the first section, and a heading for a deleted topic stayed as a plain heading.

## 6. Practice (module `practice`)

```sql
questions -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  format text not null check (format in ('mcq','multi','tf','short','math','long','essay','code_trace','code_write','uml'))
  difficulty text not null check (difficulty in ('recall','apply','analyze'))
  item jsonb not null                                         -- QuestionItem: stem_md, options, points
  answer_key jsonb not null                                   -- AnswerKey (never sent to the client before rules allow)
  structural_signature text not null                          -- normalized: lowercase, each list and the parts sorted
  stem_mask_hash text not null                                -- sha256 of the stem and options, numbers masked
  embedding vector(768) not null                              -- of the stem and options, as chunks are embedded
  status text not null check (status in ('draft','active','quarantined','flagged','retired'))
  verification jsonb not null                                 -- VerificationRecord
  verified_by text check (verified_by in ('verifier','user'))
  difficulty_rating int not null                              -- Elo item difficulty: recall 1100, apply 1250, analyze 1400
  source_chunk_ids uuid[] not null                            -- the passages it cites, in passage order
  source_note_text text                                       -- M-27: the student's notes it cites, as the generator saw them; null when it cites none
  created_at, updated_at
  index (user_id, course_id, status)
  index (user_id, stem_mask_hash)                             -- the gate's numbers-only check

question_topics -- MVP
  question_id uuid fk questions on delete cascade
  topic_id uuid fk topics on delete cascade
  user_id uuid fk users
  weight real not null                                        -- weights per question sum to 1
  primary key (question_id, topic_id)
  index (topic_id)

question_requests -- MVP (M-10): one row per request for a question on a topic
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  topic_id uuid fk topics on delete cascade
  format text not null, difficulty text not null              -- the checks of questions
  status text not null check (status in ('generating','ready','failed'))
  chunk_ids uuid[] not null                                   -- the passages retrieved for it, best first
  question_id uuid null fk questions on delete set null       -- once ready: the question, active or quarantined
  error_code text                                             -- once failed: budget_exhausted, model_unavailable, invalid_output, not_novel, error
  created_at, updated_at
  index (topic_id, created_at)

M-27: migration `0017` adds `questions.source_note_text`. A question can cite the student's notes on its topic as well as passages, or the notes alone, so `source_chunk_ids` can be empty; the column keeps the notes' text as the generator saw it, since the doc changes.

M-10 deviations: no `replaced_by` (M-14 adds it with disputes) and no `ai_run_ids`, since the runs are in `ai_runs` under the generating workflow's ID, as for notes. No HNSW index on `questions.embedding`: the novelty gate scans a course's recent questions exactly. `question_requests` is new, as `card_requests` is for flashcards.

tests -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses
  blueprint_id uuid null
  mode text not null check (mode in ('practice','weak_areas','focus','mock_exam'))
  status text not null check (status in ('assembling','ready','in_progress','submitted','graded','abandoned'))
  spec jsonb not null                                         -- TestSpec (request parameters)
  time_limit_min int
  shortfall jsonb                                             -- what could not be filled
  started_at, submitted_at timestamptz
  created_at, updated_at

test_items -- MVP
  test_id uuid fk tests on delete cascade
  position int not null
  question_id uuid fk questions
  points numeric(6,2) not null
  primary key (test_id, position)

attempts -- MVP
  id uuid pk
  user_id uuid fk users
  test_id uuid fk tests on delete cascade
  question_id uuid fk questions
  first_answer jsonb                                          -- AnswerPayload; required before any hint unless stuck
  stuck_declared_at timestamptz
  final_answer jsonb
  confidence smallint check (confidence between 1 and 5)
  max_hint_level smallint not null default 0 check (max_hint_level between 0 and 4)
  started_at timestamptz not null
  submitted_at timestamptz
  status text not null check (status in ('open','submitted','graded'))
  idempotency_key text
  unique (test_id, question_id)

attempt_hints -- MVP
  attempt_id uuid fk attempts on delete cascade
  level smallint not null check (level between 1 and 4)
  revealed_at timestamptz not null
  primary key (attempt_id, level)

grades -- MVP
  id uuid pk
  user_id uuid fk users
  attempt_id uuid not null unique fk attempts on delete cascade
  score numeric(6,2) not null
  max_score numeric(6,2) not null
  credit_fraction numeric(5,4) not null                       -- after the hint discount
  criterion_scores jsonb                                      -- [CriterionResult]
  misconception_tags text[] not null default '{}'
  feedback_md text not null
  confidence numeric(4,3) not null
  status text not null check (status in ('final','tentative','confirmed','overridden'))
  graders jsonb not null                                      -- [{model, ai_run_id}] or [{method:'deterministic'}]
  created_at, confirmed_at

disputes -- MVP
  id uuid pk
  user_id uuid fk users
  question_id uuid fk questions
  attempt_id uuid null fk attempts
  claim text not null
  citation jsonb not null                                     -- SourceRef or {official_solution_text}
  status text not null check (status in ('open','accepted','rejected','partial'))
  resolution jsonb                                            -- DisputeResolution
  convention_note_id uuid null
  created_at, resolved_at

rubrics -- V1
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  name text not null
  criteria jsonb not null                                     -- [RubricCriterion]
  version int not null default 1
  created_at, updated_at

rubric_anchors -- V1
  id uuid pk
  user_id uuid fk users
  rubric_id uuid fk rubrics on delete cascade
  question_id uuid null
  answer_text text not null
  levels jsonb not null                                       -- {criterion_id: level}
  notes text
  created_at

test_blueprints -- V1
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  academic_event_id uuid null
  name text not null
  time_limit_min int not null
  sections jsonb not null                                     -- [BlueprintSection]
  derived_from jsonb not null default '{}'                    -- material ids, note ids, grading component ids
  status text not null check (status in ('draft','active'))
  created_at, updated_at
```

## 7. Learning (module `learning`)

```sql
card_requests -- MVP (M-09): one row per "Make cards" request
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  topic_id uuid fk topics on delete cascade
  status text not null check (status in ('making','ready','failed'))
  count int not null                                          -- cards asked for (10)
  chunk_ids uuid[] not null                                   -- passages retrieved, best first
  error_code text                                             -- once failed
  created_at, updated_at
  index (topic_id, created_at)

flashcards -- MVP
  id uuid pk
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  topic_id uuid null fk topics on delete set null             -- a deleted topic leaves its cards
  card_type text not null check (card_type in ('qa','cloze'))
  front_md text not null, back_md text not null
  chunk_ids uuid[] not null                                   -- cited passages; none for a written card
  fsrs_state jsonb not null                                   -- py-fsrs Card.to_dict() (CardDict)
  due_at timestamptz not null
  suspended boolean not null default false
  created_at, updated_at                                      -- created_at is the first state's due time
  index (user_id, due_at) where not suspended
  index (topic_id, created_at)

review_logs -- MVP
  event_id uuid pk                                            -- the CardReviewed event, so replay rebuilds the same rows
  user_id uuid fk users
  flashcard_id uuid fk flashcards on delete cascade
  rating smallint not null check (rating between 1 and 4)     -- Again, Hard, Good, Easy
  reviewed_at timestamptz not null
  duration_ms int
  fsrs_log jsonb not null                                     -- py-fsrs ReviewLog.to_dict()
  index (user_id, reviewed_at), index (flashcard_id)

mastery -- MVP projection
  user_id uuid fk users
  course_id uuid fk courses on delete cascade
  topic_id uuid fk topics on delete cascade
  rating numeric(7,2) not null default 1200
  n_evidence int not null default 0
  last_global_seq bigint not null default 0
  updated_at
  primary key (user_id, topic_id)
```

## 8. Planning and calendar (modules `planning`, `calendar`)

```sql
plans -- MVP
  id uuid pk
  user_id uuid fk users
  week_start date not null                                    -- Monday, local
  status text not null check (status in ('requested','proposed','approved','superseded','failed'))
  trigger text not null check (trigger in ('user','replan','cadence'))
  inputs_hash text, inputs_snapshot jsonb                     -- PlannerInputs
  unplaced jsonb not null default '[]'
  explanation text
  created_at, approved_at

study_sessions -- MVP
  id uuid pk
  user_id uuid fk users
  plan_id uuid null fk plans
  course_id uuid null fk courses
  topic_ids uuid[] not null default '{}'
  activity text not null check (activity in ('review','practice','mock_exam','milestone','reading','study'))
  start_at timestamptz not null, end_at timestamptz not null
  status text not null check (status in ('planned','done','missed','moved','cancelled'))
  reason jsonb not null default '{}'                          -- priority factors, cadence rule, milestone
  academic_event_id uuid null, milestone_id uuid null, cadence_id uuid null
  gcal_event_id text
  actual_minutes int
  created_at, updated_at
  index (user_id, start_at)
  check (end_at > start_at)

calendar_links -- Ph0
  user_id uuid pk fk users
  study_calendar_id text
  busy_calendar_ids text[] not null default '{primary}'
  sync_token text                                             -- V1
  last_synced_at timestamptz
  status text not null default 'active' check (status in ('active','needs_reconnect','disconnected'))
  updated_at

practice_cadences -- V1
  id uuid pk
  user_id uuid fk users
  course_id uuid not null unique fk courses on delete cascade
  mode text not null check (mode in ('user','recommended'))
  rules jsonb not null                                        -- [CadenceRule]
  inputs_snapshot jsonb
  explanation text
  active boolean not null default true
  created_at, updated_at

milestones -- V1
  id uuid pk
  user_id uuid fk users
  academic_event_id uuid not null
  title text not null
  position int not null
  due_at timestamptz not null
  estimate_min int not null
  status text not null check (status in ('todo','doing','done','skipped'))
  created_at, completed_at

focus_sessions -- V1
  id uuid pk
  user_id uuid fk users
  study_session_id uuid null, milestone_id uuid null
  category text not null                                      -- 'practice','reading','assignment','review','other'
  planned_min int not null
  started_at timestamptz not null, ended_at timestamptz
  actual_min int
  interruptions int not null default 0
```

## 9. Resources and tutor (modules `resources`, `tutor`)

```sql
resources -- V1
  id uuid pk
  user_id uuid fk users
  url text not null, canonical_url text not null
  kind text not null check (kind in ('video','article','textbook','docs','practice'))
  source_domain citext not null
  title text not null, description text
  length_min int, published_on date
  metadata jsonb not null default '{}'
  saved boolean not null default false
  created_at
  unique (user_id, canonical_url)

resource_recommendations -- V1
  id uuid pk
  user_id uuid fk users
  topic_id uuid fk topics on delete cascade
  resource_id uuid fk resources on delete cascade
  segment_start_s int, segment_end_s int
  scores jsonb not null                                       -- ResourceScores
  total_score numeric(5,4) not null
  why_this text not null
  trusted boolean not null
  user_rating smallint check (user_rating in (-1, 1))
  created_at

trusted_domains -- V1
  id uuid pk
  user_id uuid fk users
  course_id uuid null fk courses
  domain citext not null
  weight numeric(3,2) not null default 1.00
  created_at
  unique (user_id, course_id, domain)

tutor_conversations -- V1
  id uuid pk
  user_id uuid fk users
  course_id uuid null fk courses
  mode text not null check (mode in ('socratic','direct'))
  title text
  created_at, updated_at

tutor_messages -- V1
  id uuid pk
  user_id uuid fk users
  conversation_id uuid fk tutor_conversations on delete cascade
  ordinal int not null
  message jsonb not null                                      -- serialized Pydantic AI ModelMessage
  created_at
  unique (conversation_id, ordinal)
```

## 10. AI ledger and budgets (module `ai`)

```sql
ai_runs -- Ph0
  id uuid pk
  user_id uuid fk users
  feature text not null                                       -- 'capture','outline','ingest','notes','cards','generation',
                                                              -- 'verification','grading','dispute','resources','explain','tutor','planner'
  agent text not null
  model text not null                                         -- registry key, e.g. 'claude-sonnet-5-5'
  provider text not null check (provider in ('anthropic','google','openai','local'))  -- openai since M-10 (0013)
  prompt_version text not null
  input_tokens int not null default 0                         -- uncached input only
  output_tokens int not null default 0
  cache_write_tokens int not null default 0                   -- 5-minute plus 1-hour writes
  cache_read_tokens int not null default 0
  web_search_requests int not null default 0
  batch boolean not null default false
  cost_usd numeric(12,6) not null
  latency_ms int
  status text not null check (status in ('ok','error','blocked_budget','validation_failed'))
  error_code text
  guardrail_flags text[] not null default '{}'
  workflow_id text, trace_id text
  created_at
  index (user_id, created_at)
  index (user_id, feature, created_at)

budgets -- Ph0
  user_id uuid fk users
  month date not null                                         -- first day of month, UTC
  feature text not null                                       -- '_total' for the overall cap
  limit_usd numeric(10,2) not null
  spent_usd numeric(12,6) not null default 0
  threshold_emitted_at timestamptz
  exhausted_at timestamptz
  primary key (user_id, month, feature)

credit_balances -- MVP
  id uuid pk
  user_id uuid fk users
  provider text not null check (provider in ('anthropic','google'))
  starting_usd numeric(10,2) not null                         -- entered by the user, e.g. 100.00
  as_of timestamptz not null                                  -- spend after this point is subtracted
  expires_on date
  note text
  created_at
```

## 11. Events (module `events`)

```sql
events -- Ph0
  event_id uuid pk
  global_seq bigint generated always as identity unique
  type text not null
  schema_version int not null
  user_id uuid null fk users                                  -- null only for system events
  aggregate_type text not null
  aggregate_id uuid not null
  occurred_at timestamptz not null
  causation_id uuid, correlation_id uuid not null
  actor text not null check (actor in ('user','system','ics','calendar'))
  payload jsonb not null
  dispatched_at timestamptz
  index (global_seq) where dispatched_at is null
  index (user_id, global_seq)
  index (aggregate_type, aggregate_id, global_seq)
  index (type, global_seq)

projection_checkpoints -- MVP (M-13, mastery; the FSRS projection runs inline and needs none)
  name text not null
  user_id uuid not null
  last_global_seq bigint not null
  updated_at
  primary key (name, user_id)
```

DBOS keeps its own tables in the `studypilot_dbos` database. Never read or write them directly; use the DBOS API.

## 12. Migrations policy

- One Alembic revision per task that changes the schema. Review autogenerate output by hand (it misses generated columns, partial indexes and HNSW options).
- Never edit an applied revision. Data migrations are separate revisions with idempotent SQL.
- Destructive changes (drop column or table) need two releases: stop using the column, then drop it.
- Changing the embedding model or dimension is a new column plus a re-embed workflow, then a swap.
- Integration tests run `alembic upgrade head` on a fresh pgvector container, then `downgrade base` in CI.

## 13. Retention

- `events`: kept forever in v1. Large values are referenced, not stored.
- `captures` files: kept until the user deletes them. V2 adds a configurable expiry.
- `sessions`, `oauth_states`: expired rows are purged hourly (`AUTH_SECURITY.md` section 5). Revoked sessions go once their idle expiry passes.
- `ai_runs`: 13 months, then aggregated monthly.
