# Next task: M-10 Question generation and verification (10 h)

Hand-off written 2026-11-13, after M-09. Every finished task overwrites this file. Read it first, then the M-10 section of `docs/IMPLEMENTATION_PLAN.md` and the M-08 and M-09 notes.

## Where things stand

- Branch `phase-0`. M-09 (flashcards, FSRS, `/review`) is the last commit.
- Nothing runs from the last session: it stopped the `just dev` it had started (Alfred had stopped his). Alfred starts his own.
- Dev data changed in M-09:
  - Migration `0012` (`card_requests`, `flashcards`, `review_logs`) is applied.
  - SOEN 6431's Technical Debt topic has 10 generated cards with 10 reviews. One card (rated Again) is due again.

## M-10 in short

- Scope: `question_generator`, citation validation, the novelty gate, `blind_solver`, the deterministic comparator, `key_checker`, regenerate once, quarantine, `QuestionReady` and `QuestionQuarantined`, for MCQ, multi-select, true/false, short answer and math.
- Acceptance:
  - Novelty gate tests cover each failure reason (`too_similar`, `same_structure`, `numbers_only`), and a numbers-only rewording is rejected.
  - A disagreeing blind solve leads to a regeneration, then quarantine.
  - No `answer_key` ever appears in a test-item API response.
  - The `question_pipeline` eval runs on gold items.
- It is big (10 h). Split it as M-05 did: for example, part 1 schemas, tables and the novelty gate (pure, tests first); part 2 the generate-verify workflow; part 3 the eval.

Read first
- `AI.md` 6 (practice schemas) and 7.5 (the pipeline), plus 5 (agent roles: `question_generator` strong, `blind_solver` and `key_checker` verifier).
- `ALGORITHMS.md` 9 (novelty gate and structural signature).
- `DATA_MODEL.md` 6 (`questions`, `question_topics`, `tests`, `test_items`).
- `EVENTS.md` 9, Practice (`QuestionReady`, `QuestionQuarantined`).
- `PRD.md` 10.7 (PRA rows).

## Waiting on Alfred

| Item | Why |
|---|---|
| `GEMINI_API_KEY` is empty in `.env` | `blind_solver` and `key_checker` use the `verifier` role (Gemini Flash). Without the key, either add it or switch the role to Anthropic-only mode (`models.yaml` notes `claude-sonnet-5-5`, weaker independence). Ask which. |
| Past midterms with official solutions and marks | The `question_pipeline` eval's gold items (`IMPLEMENTATION_PLAN.md` inputs table, M-10 and M-12). The code can land first; the eval run waits. |
| P0-16 Extraction eval baseline | 10 real deadline sources in `backend/evals/data/deadline_extraction/` |
| P0-17 Deploy to Dokploy | Domain and DNS, two R2 buckets with tokens, an `age` key pair, the Dokploy app (`infra/README.md`) |
| M-05 Ingestion (last check) | One 400-page file run end to end with nothing else running; ask first, or run it on the VPS |

## What M-10 builds on

- Generation pattern (M-08 notes, M-09 cards): retrieval at request time in the API process, a request row with chunk IDs and a `...Requested` event, then a workflow on the `llm` queue whose first step reads everything the prompt needs, so a replay builds the same prompt. The model cites passages by number; code maps them to chunk IDs.
  - `materials.service.topic_passages(db, user_id, topic_id, limit)`: the topic's passages, active assignments left out.
  - `materials.service.numbered_passages(user_id, chunk_ids)`: the `[C1]` untrusted block.
  - `materials.service.citations(db, user_id, chunk_ids)`: what the citation viewer shows.
  - `ai.guardrails.plain_dashes` for the style setting; `auth.service.style_settings`; `courses.service.topic_brief`.
- Novelty gate inputs: `chunks.embedding` (bge-base, 768) and `materials.kind` (`worked_example`, `past_exam`). The worker must not load the embedder (M-08 rule): embed in the API process, or decide with Alfred how the worker gets item embeddings.
- `events.history(db, user_id, types)` reads a user's log, upcast, if replay is needed.
- Web: `CitationDialog` and `SourceChip` are exported from `features/materials/topic-notes.tsx`.

First steps
1. Read the sections above. Ask Alfred about the verifier key (Gemini or Anthropic-only).
2. Write the novelty gate as pure code, tests first: masked-stem hash, structural signature normalization, the 0.85 cosine check, each failure reason.
3. Migration for `questions`, `question_topics` (and `tests`, `test_items` if this task needs them).
4. Then the agents, the workflow (generate, validate citations, gate, blind solve, compare, key check, regenerate once, quarantine) and the events.
