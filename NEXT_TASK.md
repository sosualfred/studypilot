# Next task: M-11 Tests, attempts and the hint ladder (8 h)

Hand-off written 2026-11-14, after M-27 (questions from notes too; Alfred asked for M-25, M-26 and M-27 between M-10 and M-11). Every finished task overwrites this file. Read it first, then the M-11 section of `docs/IMPLEMENTATION_PLAN.md` and the M-10, M-25, M-26 and M-27 progress notes.

## Where things stand

- M-27 is done: questions are written from the student's notes on the topic too, web-researched parts included (Alfred's choice).
  - The topic's notes doc, as text, follows the passages in `question_generator`'s prompt. A draft sets `from_notes` when it relies on them, and may cite them alone. The verifiers see the notes only when the question cites them.
  - A topic with notes and no tagged passage can get questions. The 409 now means neither source exists.
  - Prompts: `question_generator` v2, `blind_solver` and `key_checker` v3. `just evals question_pipeline` re-ran on them: 6 of 6 drafts verified first time, key correctness and quarantine precision 1.0.
  - Migration `0017` adds `questions.source_note_text`; `QuestionOut` has `from_notes`, and `chunk_ids` can be empty.
- M-26 is done: each topic has its own notes doc (`topic_notes`), so a test can cover a topic, a week or the whole course.
  - `/courses/$id/notes?topic=` opens one topic's note, with a topic picker. The course header opens the first topic; each topic's Notes link opens its own.
  - `GET` and `PUT /api/topics/{id}/notes` are the doc (they replaced the course's routes and the old list of a topic's drafts).
- M-25 is done, in two commits: part 1, the backend (`c418e16`), and part 2, the web and the v3 prompt.
  - Tiptap notes docs, autosaved by version; the topic Notes folds are gone.
  - Drafts come from the course's materials first, then the student's own content, then Anthropic web search. A draft is a suggestion the student inserts.
  - A researched draft costs $0.06 to $0.07, so the $2 notes budget covers about 30 a month. Raise `budgets.feature_usd.notes` in `config/models.yaml` if Alfred finds that tight (his call).
  - Dev data: migrations `0015` to `0017` are applied. SOEN 6431's course doc became its 10 topics' notes (Week 1 opens with the Lehman's laws draft). The M-26 check left Week 3 (Program slicing) with a web-only draft at version 2, and Week 4 Technical Debt at version 5 with its original text.
- Nothing runs from the last session. It stopped the `just dev` it had started. Alfred starts his own.
- Branch `phase-0`. M-10 is four commits: the OpenAI provider (`c73c548`), part 1 tables and the novelty gate (`0949ec1`), part 2 the pipeline, API and eval (`0a2df24`), and a closing commit with Anthropic-only mode, the v2 verifier prompts, the `trivial` rule, the eval runs and these notes.
- M-10's box stays unticked, as P0-16's does: the `question_pipeline` eval has not run on real gold items (Alfred's past midterms). Everything else is done and checked live.
- Verifier: Anthropic-only mode for now. Alfred's OpenAI key works, but the account had no API credit (`insufficient_quota`), so `roles.verifier` is `claude-sonnet-5-5` and `grader_b` is `claude-haiku-5-5` (`config/models.yaml`, ADR-009). Once the account has credit, switch both lines back to `gpt-6.1-terra` and re-run `just evals question_pipeline`.
- Dev data changed in M-10 and M-27:
  - Migrations `0013` (an `openai` provider in `ai_runs`) and `0014` (`questions`, `question_topics`, `question_requests`) are applied.
  - Eight verified questions, all `active`: SOEN 6431 Technical Debt (mcq, tf, and M-27's short), Software Repositories (multi), Source code analysis (short), Program slicing (M-27's mcq, from the notes alone); SOEN 6441 Functional Programming and Lambdas (math, mcq). Two earlier requests failed `model_unavailable` (OpenAI's 429).

## M-11 in short

- Scope: test assembly (weak areas, topics, focus, interleaving), attempts with a first answer, "I'm stuck", confidence, hints L1 to L4 with gating, submit and solution access rules, and the practice UI (KaTeX, Shiki, hint ladder, timer off by default).
- What Alfred asked for with M-26: tests on one topic, one week or the whole course. `POST /api/tests` already takes `topic_ids`: a topic's ID, a week's topics (`topics.week`), or all of the course's. Put "Practice this topic" on each note page (`features/materials/course-notes.tsx`) and the week and course choices on the course page.
- Acceptance:
  - A hint before an attempt gets 409 `attempt_required`; skipping a level gets 409 `hint_sequence`.
  - A weak-areas quiz has at least 60% of items on the 3 lowest-mastery topics.
  - Interleaving covers at least 3 topics.
- It is big (8 h). Split it as M-09 did: part 1 the backend (tables, assembly, attempts, hints), part 2 the practice UI.

Read first
- `ALGORITHMS.md` 10 (attempt-first gating and hints) and 13 (the topic split only).
- PRD PRA-8 to PRA-12; `API.md` 4 (Tests and Attempts rows); `DATA_MODEL.md` 6 (`tests`, `test_items`, `attempts`, `attempt_hints`); `EVENTS.md` 9 (`TestRequested`, `TestAssembled`, `HintUsed`, `AttemptSubmitted`).

## Waiting on Alfred

| Item | Why |
|---|---|
| OpenAI API credit | The verifier goes back to `gpt-6.1-terra` (two role lines), then `just evals question_pipeline` runs again |
| Past midterms with official solutions and marks | `backend/evals/data/question_pipeline/gold.yaml` (format at the top of `evals/datasets/question_pipeline/cases.yaml`), then `just evals question_pipeline`; that run finishes M-10. M-12 needs them too |
| P0-16 Extraction eval baseline | 10 real deadline sources in `backend/evals/data/deadline_extraction/` |
| P0-17 Deploy to Dokploy | Domain and DNS, two R2 buckets with tokens, an `age` key pair, the Dokploy app (`infra/README.md`) |
| M-05 Ingestion (last check) | One 400-page file run end to end with nothing else running; ask first, or run it on the VPS |

## What M-11 builds on

- Questions (`practice/`):
  - `questions.request_question(db, user_id, topic_id, fmt, difficulty)` saves a request and emits `QuestionRequested`. The workflow body is `consumers.make_question(job)`, a plain async function of steps, so an assembly workflow can call it for a short bucket (`ALGORITHMS.md` 13, step 4).
  - `service.question_out(row, topic_ids)` is the student's view, never the key. Test items should use it. Its `from_notes` says the question cites the student's notes: show "From your notes" next to its passage chips, linking to `/courses/$id/notes?topic=`. The no-key test in `tests/integration/test_questions.py` (`KEY_FIELDS`, `keys_in`) shows how to prove it for `GET /api/tests/{id}`.
  - Only `active` questions may be served. `quarantined` never is (PRA-5).
  - `request_question` gives 409 when a topic has neither tagged passages nor notes. A week or course test should skip those topics and say which, rather than fail.
- Gaps M-10 left for M-11:
  - Two generations on one topic that run at once cannot see each other in the novelty gate (seen live: two lambda questions on one setup). Generate a topic's questions one after another, or pass the batch's stems as `avoid` (`ponytail:` note in `practice/consumers.py`).
  - The gate's "served in the last 90 days" reads as "made in the last 90 days" (`novelty.neighbors`). Add the questions served recently through `test_items` once it exists.
  - `QuestionReady` (aggregate `question`) and `QuestionFailed` (aggregate `topic`) are not in the SSE map yet (`API.md` 6, `web/src/lib/sse.ts`).
  - `AnswerKey` has `hints` (L1 to L3) and `worked_steps` (L4) for the ladder, and `convention_check` for PRA-11.
  - Verification blocks on a different answer and on every issue code except `trivial`, which is recorded only (`questions.NOT_BLOCKING`, from the eval runs).
- Mastery does not exist until M-13. Weak areas need a topic rating: read one through a `learning.service` function that returns the default 1200 while there is no evidence, and keep the 60% test on seeded ratings.
- Web: `CitationDialog` and `SourceChip` (now `features/materials/citations.tsx`), `components/markdown.tsx` (KaTeX; Shiki still waits), the generated client in `packages/api-client` (already has the M-10 question endpoints).

First steps
1. Read the sections above.
2. Ask Alfred where practice lives: the course page hub (each topic, or a course "Practice" fold), or a top-level page like `/review`. The course page is the hub; ask before adding another top-level page.
3. Tests first for the gating rules and the topic split (golden case in `ALGORITHMS.md` 13).
4. Migration for `tests`, `test_items`, `attempts`, `attempt_hints`.
