# Next task: M-09 Flashcards and FSRS (6 h)

Hand-off written 2026-11-13, after M-08. Every finished task overwrites this file. Read it first, then the M-09 section of `docs/IMPLEMENTATION_PLAN.md`.

## Where things stand

- Branch `phase-0`. M-08 (topic notes, the citation viewer, the `style` eval) is the last commit.
- The last session ran `just dev` from its own shell and stopped it at the end. Alfred starts his own.
- Dev data changes in M-08:
  - Migration `0011` (`notes`) is applied to the dev database.
  - Four notes exist: SOEN 6431 "Course overview" (short and long), one more SOEN 6431 topic, and SOEN 6441 "Functional Programming and Lambdas".
  - Page 3 of the SOEN 6431 outline was rendered on demand and stored next to the ingestion pages.

## Skipped because they wait on Alfred

| Task | Waiting on |
|---|---|
| P0-16 Extraction eval baseline | 10 real deadline sources in `backend/evals/data/deadline_extraction/` with their expected events. The Anthropic key is already in `.env`. |
| P0-17 Deploy to Dokploy | Domain and DNS, two R2 buckets with tokens, an `age` key pair, the Dokploy app and its environment (`infra/README.md`) |
| M-05 Ingestion (last check) | One 400-page file run end to end with nothing else running. That is a heavy job on the 8 GB Mac, so ask first, or run it on the VPS. |

## M-09 in short

- Scope: `flashcard_maker`, cards CRUD, the py-fsrs scheduler, `CardReviewed` with a review log, the FSRS projection with replay, the review UI (2 taps), keyboard shortcuts and an offline-capable queue.
- Acceptance: the due queue matches py-fsrs for a scripted review sequence, and replay rebuilds identical state.
- It is big. Split it like M-05 and M-06: part 1 backend (cards, scheduler, projection, replay), part 2 the review UI.

Read first
- `ALGORITHMS.md` 7 (FSRS: `Scheduler` with `desired_retention` from settings, maximum interval 365 days, `Card.to_dict()` and `from_dict()`, ratings Again 1 to Easy 4, replay from review logs).
- `DATA_MODEL.md` 7 (`flashcards`, `review_logs`) and the `projection_checkpoints` table at the end.
- `EVENTS.md`: `CardsRequested`, `CardsCreated` (initial FSRS state in the same transaction), `CardReviewed`, and section 6 (ordering, replay). Section 6 says the projection tasks must close the out-of-order commit gap, for example with a per-user `pg_advisory_xact_lock` in `emit`. M-09 builds the first event projection, so that lands here.
- `API.md` 4 (Flashcards rows) and 6 (`CardsCreated` and `CardReviewed` refresh `['flashcards', 'due']`).
- `AI.md` 5 and 6 (`flashcard_maker`, fast role, `FlashcardDraft`), `PRD.md` MAT-9.

What M-09 builds on
- py-fsrs is in the stack (`ARCHITECTURE.md`: 6.x) but not installed. Add `fsrs` with an exact pin, then check `Scheduler`, `Card` and `ReviewLog` against the installed version.
- `backend/src/studypilot/learning/` is empty. `config/models.yaml` already registers `flashcard_maker` (role `fast`, feature `cards`, 3,000 output tokens).
- M-08's notes pipeline is the pattern for card generation (`materials/notes.py`):
  - Retrieval runs at request time in the API process: `notes.query(topic)`, then `materials.service.retrieve(..., topic_ids=[topic], exclude_active_assignments=True)`. The worker never loads the embedder.
  - The request is a row with the retrieved chunk IDs, plus a `...Requested` event. The workflow reads the passages with `tagging.chunk_texts` and builds the prompt from step outputs, so a replay builds the same prompt.
  - The model cites passages by number (`[C3]`), and code maps them to chunk IDs. `notes.checked` drops paragraphs that cite a number the prompt did not give.
  - Style: `auth.service.style_settings`. Topic: `courses.service.topic_brief`.
- Cards live in `learning`, which reads `materials` and `courses` only through their `service.py` (rule 12). Expose what it needs there, such as a passages reader, rather than importing `materials.notes` or `materials.tagging`.
- The citation viewer is `CitationDialog` in `web/src/features/materials/topic-notes.tsx`. Export it if card backs show their sources.
- `just replay` already points at `studypilot.worker.replay`, which does not exist yet. The `projections` queue is partitioned by user, for ordered consumers.
- Web: there is no `/review` route yet. `ARCHITECTURE.md` 10 lists it.

Open choices to settle with Alfred
- Where cards are made and reviewed: per topic on the course page (like notes), plus one `/review` page for everything due?
- What "offline-capable queue" means before M-19 (PWA): reviews kept in `localStorage` and sent when back online, or wait for the service worker.

First steps
1. Read the sections above and the M-08 notes in the plan.
2. Add `fsrs`, then write the scheduler wrapper and the projection's apply function as pure code, tests first: a scripted review sequence must give the same due dates as py-fsrs.
3. Migration for `flashcards`, `review_logs` and `projection_checkpoints` (the schema test wants `user_id` on every table except `users`).
4. The per-user advisory lock in `emit`, then the `learning.fsrs` projection consumer and `worker/replay.py`, with a test that replay equals live state.
5. `flashcard_maker`, its prompt and `learning.generate_cards`, then the endpoints and `just gen-client`.
6. The review UI, then check it in Chrome on SOEN 6431. Dev data is dummy, so generate freely.
