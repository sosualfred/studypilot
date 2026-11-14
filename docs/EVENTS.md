# Events

StudyPilot is an event-driven modular monolith. The `events` table is both the transactional outbox and the append-only learning log. DBOS turns each event into exactly-once reactions. No broker runs in v1.

## 1. Rules

1. A state change that another module reacts to is written together with its event in one transaction, through `events.emit()`.
2. Event names are past-tense facts in PascalCase (`DeadlineConfirmed`). Requests for work are also facts (`TestRequested`).
3. Payloads are versioned Pydantic models. Never change the meaning of an existing version. Add a new version and an upcaster.
4. Payloads never contain secrets, tokens, raw uploaded files or long texts. Reference rows and storage keys by ID.
5. Payloads do contain every LLM output a projection needs (grades, criterion scores, model versions), so replay never calls a model.
6. Consumers are idempotent. DBOS workflow IDs give exactly-once starts, and writes use natural keys or upserts as a second guard.
7. Orchestrate inside a pipeline with one DBOS workflow. Choreograph between modules with events. Do not chain the steps of one pipeline through events.

## 2. Envelope

```python
# events/envelope.py
class Actor(StrEnum): user, system, ics, calendar

class EventEnvelope(BaseModel):
    event_id: UUID                 # UUIDv7, primary key
    global_seq: int | None = None  # assigned by the database on insert
    type: str                      # "DeadlineConfirmed"
    schema_version: int            # payload version
    user_id: UUID | None           # None only for system events
    aggregate_type: str            # "academic_event", "attempt", "plan", ...
    aggregate_id: UUID
    occurred_at: datetime          # UTC
    causation_id: UUID | None = None  # event that caused this one
    correlation_id: UUID           # shared by everything from one user action
    actor: Actor
    payload: SerializeAsAny[BaseModel]  # not generic, so envelopes pickle as DBOS step outputs

    def payload_as(self, model: type[M]) -> M: ...  # narrows the payload; TypeError if it is not one
```

Table: `events` in `DATA_MODEL.md`. `global_seq` is a bigint identity used for ordering, replay and SSE resume. Identity values are assigned at insert, not commit, so two concurrent transactions can commit out of order. The dispatcher therefore selects by `dispatched_at IS NULL`, never by a high-water mark.

## 3. Emitting

```python
# capture/events.py: the payload class carries the type, version and aggregate type
@event_payload("DeadlineConfirmed", aggregate="academic_event")  # version=1 by default
class DeadlineConfirmed(BaseModel):
    academic_event_id: UUID
    course_id: UUID | None
    ...

# capture/service.py: the state change and its event in one transaction
async with session.begin():
    ...
    await emit(session, new_event(DeadlineConfirmed(...), aggregate_id=ev.id, user_id=user_id))
```

- `emit(session, event)` validates the event, adds the `events` row and runs `pg_notify('sp_events', ...)` with `{event_id, type, user_id, aggregate_type, aggregate_id, course_id}`. `course_id` is the payload's `course_id` field, or null when it has none.
- Postgres delivers `NOTIFY` only when the transaction commits, so a rollback emits nothing.
- The NOTIFY payload stays under 8000 bytes and carries only IDs and the type.
- `new_event(payload, *, aggregate_id, user_id, actor=Actor.user, causation=None)` fills the ID and timestamp. The correlation ID comes from `causation` (a consumer passes the event it handles), else the `correlation_id` context variable that the API middleware sets per request, else a new ID.
- `emit` fails before writing anything: `UnknownEventType` when the payload class or type is not registered, `InvalidEventPayload` for an old version, the wrong payload class or invalid values.

## 4. Dispatching

The worker runs `events/dispatcher.py`:

1. Hold a LISTEN connection on `sp_events`. Wake on a notification or every 2 seconds.
2. In one transaction, select up to 100 rows `WHERE dispatched_at IS NULL ORDER BY global_seq FOR UPDATE SKIP LOCKED`.
3. For each row, start the `route_event` workflow with `SetWorkflowID(str(event_id))` on the `dispatch` queue, partition `user_id` (`"system"` for system events) and priority `global_seq`. Starting a workflow with an existing ID is a no-op, so a crash between steps 3 and 4 is safe.
4. Set `dispatched_at = now()` and commit.

`route_event(event_id, event_type, partition, global_seq)` looks up the subscribers for the type and enqueues one child workflow per consumer:

- Workflow ID `{event_id}:{consumer_name}`
- The consumer's queue, plus partition key `user_id` and priority `global_seq` when the consumer is ordered. Partitioning by `aggregate_id` is not built; add it when a consumer needs it.

Consumers load the envelope with the `load_event(event_id)` step, which applies upcasters.

## 5. Consumers

```python
# capture/consumers.py (illustrative)
from studypilot.events import consumer, load_event  # the package API, never events.consumers

@consumer("CaptureReceived", name="capture.extract_deadlines", queue="llm")
@DBOS.workflow()
async def extract_deadlines(event_id: str) -> None:
    event = await load_event(event_id)        # step
    await run_deadline_extraction(event)       # steps and transactions inside
```

- One consumer name may subscribe to several event types (`calendar.mirror_deadline` takes all three Deadline events). Names are unique per event type, and child workflow IDs `{event_id}:{consumer}` stay unique.
- Domain modules import `consumer`, `load_event`, `emit`, `new_event`, `event_payload` and `Actor` from `studypilot.events`. The import-linter rule against other packages' `*.consumers` modules also matches `studypilot.events.consumers`.
- The handler receives only the event ID and loads the envelope inside a step.
- External calls are steps: LLM calls through durable agents, Google APIs, storage, HTTP.
- State changes happen in DBOS transactions or steps that open a DB session, and they emit follow-up events in the same transaction.
- A failed consumer retries per step policy. After the last retry the workflow ends in error, and `/usage` plus the logs show it. Never swallow errors silently.

Queues (see `ARCHITECTURE.md` section 8): `dispatch` (partition `user_id`), `default`, `llm`, `ingest`, `calendar` (partition `user_id`), `projections` (partition `user_id`). `@consumer` refuses an ordered consumer on an unpartitioned queue and an unordered one on a partitioned queue.

## 6. Ordering, debounce, replay

Ordering
- Only consumers marked `ordered=True` get per-user order. `route_event` runs one at a time per user, because the `dispatch` queue is partitioned by `user_id`. It enqueues ordered children with priority `global_seq` on a queue with partition concurrency 1, so they run in `global_seq` order. Projections and calendar sync are ordered per user.
- Exception: out-of-order commits (section 2). When two transactions emit for the same user at once, the lower `global_seq` can commit, and so be routed, after the higher one.
- Projection handlers also compare `global_seq` with `projection_checkpoints` and skip events at or below the checkpoint. A late lower-numbered event from an out-of-order commit would be skipped, and live state would then differ from replay. The mastery projection (M-13) must close this, for example by taking a per-user `pg_advisory_xact_lock` in `emit` so per-user commit order equals `global_seq` order.
- The FSRS projection has no such gap (M-09). It runs inline: `POST /api/flashcards/{id}/review` locks the card's row, then writes `CardReviewed`, the review log and the card's new schedule in one transaction. One card's reviews therefore commit in `global_seq` order, and cards do not affect each other.

Debounce
- `MasteryChanged` can fire many times in a quiz. The planning consumer enqueues `replan_check` with deduplication ID `replan:{user_id}:{10-minute window start}` and a delay until the window ends. One check runs per window.

Replay
- `just replay projection=<name> user=<id>` truncates that user's projection rows, resets the checkpoint and reapplies events in `global_seq` order using the same pure apply functions as the live consumer.
- `fsrs` (M-09, `learning.service.replay_fsrs`): with the user's cards locked, it deletes their review logs, resets each card to its first state (due at `created_at`), then applies every `CardReviewed` in order. Each event carries the `desired_retention` it was reviewed with, so a later settings change does not alter the replay. A deleted card's events are skipped. `events.history(db, user_id, types)` reads the log, upcast.
- A test asserts replay equals live state for the mastery and FSRS projections.

## 7. Versioning and upcasting

- Register each payload as `(type, version) -> model`.
- To change a payload, add version N+1 and an upcaster `vN -> vN+1`. `load_event` and replay always upcast to the latest version before handlers see the payload.
- Removing a field is a new version. Old rows are never rewritten.

## 8. SSE to the browser

- The API keeps one LISTEN connection per process and fans out to open `/api/events/stream` connections for the same `user_id`.
- Message format: `id: <global_seq>`, `event: domain`, `data: {"event_id","type","aggregate_type","aggregate_id","course_id"}`. A heartbeat comment goes out every 25 seconds.
- On reconnect, the browser sends `Last-Event-ID`. The API replays that user's events with a greater `global_seq` from the last 24 hours, then switches to live delivery. Out-of-order commits can still be missed, so the SPA also refetches active queries on reconnect.
- The mapping from event type to TanStack Query invalidation is in `API.md` section 6.
- Implementation (P0-14): `events/notifier.py` opens the LISTEN connection on the first subscription. Each stream has a bounded queue of 100 notices. A stream that falls that far behind is ended, and so is every stream when the LISTEN connection drops. The browser then reconnects with `Last-Event-ID` and replays. The route lives in `api/sse.py` because it needs `CurrentUser` from auth.
- The stream subscribes before it replays and skips live notices at or below the last replayed `global_seq`, so an event emitted during the replay is sent once. `emit` flushes before NOTIFY, so the notice carries `global_seq`.

## 9. Catalog

Phase is when the event first exists. Consumers listed as "UI" only drive SSE invalidation.

### Auth and calendar

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| CalendarConnected | auth (calendar callback) | calendar.ensure_study_calendar | scopes (granted, sorted) | Ph0 |
| CalendarDisconnected | auth (user, or invalid_grant on refresh) | calendar.stop_sync (V1), UI | reason (`user` or `invalid_grant`) | Ph0 |

### Courses

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| CourseCreated | courses | UI | course_id, code, term | Ph0 |
| CourseUpdated | courses | practice (policy cache), planning, UI | course_id, changed_fields (emitted by outline confirm since M-02; course PATCH does not emit it yet) | MVP |
| OutlineSubmitted | courses | courses.extract_outline | extraction_id, course_id | MVP |
| OutlineExtracted | courses workflow | UI | extraction_id, course_id, components, events, topics (counts) | MVP |
| OutlineFailed | courses workflow | UI | extraction_id, course_id, reason (a reason code, as for CaptureFailed) | MVP |
| OutlineConfirmed | courses | capture.create_events_from_outline | extraction_id, course_id, events (type, title, start_at, end_at, due_at, all_day, timezone, location, weight_pct; UTC) | MVP |
| GradingSchemeSet | courses | planning (priority inputs), UI | course_id, components (id, kind, weight_pct, item_count, drop_lowest, is_bonus) | MVP |
| TopicsUpdated | courses (outline confirm, topic API) | materials.retag_new_topics (tags the course's chunks with the added topics only), UI | course_id, added (names), removed (names), renamed ([old, new] pairs) | MVP |
| ResultRecorded | courses | learning.mastery (when topic-mapped), planning, UI | result_id, course_id, component_id, item_index, score, max_score; per_question (label, points, max, topic_ids) arrives with graded exams (V1) as an optional field. An edit emits it again; consumers keep the latest per result_id | MVP |
| ResultDeleted | courses | learning.mastery, planning, UI | result_id, course_id, component_id | MVP |
| ConventionNoteAdded | courses (manual or from dispute) | practice.recheck_items_for_convention, UI | course_id, note_id, rule, scope | MVP |
| InstructorNoteAdded | courses | planning (priority), UI | note_id, course_id, academic_event_id, directives | V1 |
| GradedExamSubmitted | courses | courses.extract_graded_exam | extraction_id, course_id, component_id | V1 |
| GradedExamExtracted | courses workflow | UI | extraction_id, question_count | V1 |

### Capture

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| CaptureReceived | capture API, capture.material_deadlines | capture.extract_deadlines | capture_id, kind, course_id | Ph0 |
| DeadlineCaptured | capture workflow | UI | capture_id, candidate_ids, nothing_found_reason | Ph0 |
| CaptureFailed | capture workflow | UI | capture_id, reason_code (`budget_exhausted`, `model_unavailable`, `invalid_output`, `error`) | Ph0 |
| DeadlineConfirmed | capture API, capture.create_events_from_outline, ICS sync (auto-confirm) | calendar.mirror_deadline, planning, UI | academic_event_id, version, type, title, course_id, start_at, end_at, due_at, all_day, timezone, weight_pct | Ph0 |
| DeadlineChanged | capture API (edit), ICS sync, confirmed re-capture | calendar.mirror_deadline, planning, UI | academic_event_id, course_id, version, changes {field: [old, new]}, source (`user`, `capture` or `ics`) | Ph0 |
| DeadlineCancelled | capture API, ICS sync | calendar.mirror_deadline, planning, UI | academic_event_id, course_id, version, source | Ph0 |
| IcsFeedAdded | capture API | capture.sync_ics_feed | feed_id | V1 |
| IcsFeedSynced | capture workflow | UI | feed_id, added, changed, removed | V1 |

### Materials

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| MaterialUploaded | materials API | materials.ingest (queue `ingest`) | material_id, course_id, kind, mime | MVP |
| MaterialIndexed | materials workflow | capture.material_deadlines, UI | material_id, course_id, chunk_count, topic_ids (the topics its chunks are tagged with, M-06) | MVP |
| MaterialFailed | materials workflow | UI | material_id, course_id, reason_code (`parse_failed` or `error`) | MVP |
| AssignmentSubmitted | materials API | UI (integrity mode reads status directly) | material_id, course_id | MVP |
| ChunksTagged | materials.retag_new_topics | UI | course_id, topic_ids (the topics just added), chunk_count (chunks tagged with one of them) | MVP |
| NotesRequested | materials API | materials.generate_notes | request_id (the `notes` row, `writing`), topic_id, course_id; aggregate `topic`. Drafts from the notes doc (M-25) use it too; what the student gave is on the row (`notes.ask`), not in the event | MVP |
| NotesGenerated | materials workflow | UI | note_id, topic_id, course_id; aggregate `topic` | MVP |
| NotesFailed | materials workflow | UI | note_id, topic_id, course_id, reason_code (`budget_exhausted`, `model_unavailable`, `invalid_output`, `error`); aggregate `topic` | MVP |

### Practice

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| TestRequested | practice API, planning (cadence session start) | practice.assemble_test | test_id, course_id, mode, spec | MVP |
| TestAssembled | practice workflow | UI | test_id, item_count, total_points, shortfall | MVP |
| QuestionRequested | practice API | practice.generate_question (queue `llm`) | request_id (the `question_requests` row, `generating`), course_id, topic_id, format, difficulty; aggregate `topic` (M-10) | MVP |
| QuestionReady | practice workflow | UI | question_id, course_id, topic_ids, format, difficulty; aggregate `question` | MVP |
| QuestionQuarantined | practice workflow, user | UI | question_id, course_id, topic_ids, reason_codes (`disagreed` and the verifiers' issue codes), by (`verifier`, or `user` from M-14's review); aggregate `question` | MVP |
| QuestionFailed | practice workflow | UI | request_id, course_id, topic_id, reason_code (`budget_exhausted`, `model_unavailable`, `invalid_output`, `not_novel`, `error`); aggregate `topic` (M-10) | MVP |
| QuestionFlagged | practice API | UI (status change happens in the same transaction) | question_id, reason, attempt_id | MVP |
| AttemptSubmitted | practice API | practice.grade_attempt | attempt_id, test_id, question_id, format | MVP |
| HintUsed | practice API | UI | attempt_id, question_id, level | MVP |
| ResponseGraded | practice (deterministic grader or grading workflow) | learning.mastery, UI | attempt_id, question_id, course_id, topic_weights, score, max_score, credit_fraction, max_hint_level, status, confidence, misconception_tags, criterion_scores, graders, difficulty_rating, evidence_source | MVP |
| GradeConfirmed | practice API | learning.mastery, UI | grade_id, attempt_id, score, max_score, credit_fraction | MVP |
| DisputeOpened | practice API | practice.resolve_dispute | dispute_id, question_id, attempt_id | MVP |
| DisputeResolved | practice workflow | courses.add_convention_from_dispute, UI | dispute_id, question_id, outcome, new_question_id, regrade, convention_rule | MVP |
| BlueprintDraftRequested | practice API | practice.draft_blueprint | request_id, course_id, academic_event_id | V1 |
| BlueprintCreated | practice | UI | blueprint_id, course_id | V1 |
| RubricAnchorAdded | practice API | practice.recalibrate | rubric_id, anchor_id | V1 |

### Learning

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| CardsRequested | learning API | learning.generate_cards (queue `llm`) | request_id (the `card_requests` row, `making`), course_id, topic_id, count; aggregate `topic` | MVP |
| CardsCreated | learning workflow, or the API for a card the user writes (the first FSRS state is written in the same transaction) | UI | card_ids, topic_id, course_id, request_id (null for a written card); aggregate `topic` | MVP |
| CardsFailed | learning workflow | UI | request_id, topic_id, course_id, reason_code (`budget_exhausted`, `model_unavailable`, `invalid_output`, `error`); aggregate `topic` | MVP |
| CardReviewed | learning API (the FSRS projection is applied in the same transaction, section 6) | UI | card_id, course_id, rating, reviewed_at, duration_ms, desired_retention (the setting when reviewed, for replay); aggregate `flashcard` | MVP |
| MasteryChanged | learning.mastery | planning.schedule_replan_check (debounced), resources.auto_discover (V1, capped), UI | course_id, topic_id, rating_before, rating_after, n_evidence, cause_event_id | MVP |

### Planning and calendar

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| PlanRequested | planning API, replan check | planning.build_plan | plan_id, week_start, trigger | MVP |
| PlanProposed | planning workflow | UI | plan_id, week_start, session_count, unplaced_minutes | MVP |
| PlanApproved | planning API | calendar.sync_sessions | plan_id, session_ids, superseded_session_ids | MVP |
| SessionCompleted | planning API | planning (adherence, buffer), UI | session_id, actual_minutes | MVP |
| SessionMissed | planning nightly check | planning.replan_missed | session_id | V1 |
| SessionMoved | calendar sync, planning API (drag) | planning, UI | session_id, old_start, old_end, new_start, new_end, source | V1 |
| SessionCancelled | calendar sync, planning API | planning, UI | session_id, source | V1 |
| PracticeCadenceSet | planning API | planning.schedule_practice | course_id, cadence_id, mode, rules | V1 |
| PracticeSessionScheduled | planning workflow | calendar.sync_sessions | session_ids | V1 |
| MilestonesCreated | planning workflow | calendar.sync_sessions, UI | academic_event_id, milestone_ids | V1 |
| FocusSessionCompleted | planning API | planning (time audit, buffer), UI | focus_session_id, minutes, category, study_session_id | V1 |

### Resources

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| ResourceDiscoveryRequested | resources API, resources.auto_discover | resources.discover | request_id, topic_id, course_id, reason | V1 |
| ResourceRecommended | resources workflow | UI | topic_id, recommendation_ids | V1 |
| ResourceSaved | resources API | UI | resource_id, source | V1 |
| ResourceRated | resources API | UI (ranking reads ratings directly) | recommendation_id, resource_id, topic_id, rating | V1 |

### Cost

| Event | Producer | Consumers | Key payload | Phase |
|---|---|---|---|---|
| BudgetThresholdReached | ai.ledger (once per month and budget) | UI (router reads budget state directly) | month, feature (`_total` for the overall cap), pct | Ph0 |
| BudgetExhausted | ai.ledger (once per month and budget) | UI | month, feature | Ph0 |

## 10. Testing events

- `tests/integration/events_harness.py` provides `drain()`. With the `dbos_worker` fixture (DBOS launched in-process on the test loop), it dispatches until no event is left and no workflow is active, then fails if any workflow started during the drain ended in error.
- Assert helpers: `assert_emitted(type, **payload_subset)` returns the latest matching row; `assert_not_emitted(type, **payload_subset)`. The `events` table is shared by the whole test session, so tests put a unique marker in the payload.
- `tests/unit/test_events_registry.py` imports the worker, which imports every module, and asserts `registry.missing_upcasters() == []`.
- Required tests: rollback emits nothing; duplicate dispatch runs each consumer once; ordered consumers keep order; replay equals live state for mastery and FSRS; upcasters cover every old version.

## 11. Later: broker relay

Add a broker only when a second deployable consumer exists. Then run an outbox relay that publishes dispatched events to Redis Streams (already on the VPS) with FastStream, keeping `events` as the source of truth. Kafka in KRaft mode is for product scale or a portfolio demo, where DBOS's Kafka consumer gives exactly-once processing. Module code does not change: consumers stay subscribed by event type.
