# Next task: M-08 Notes and citation viewer (5 h)

Hand-off written 2026-11-13, after M-07. Every finished task overwrites this file. Read it first, then the M-08 section of `docs/IMPLEMENTATION_PLAN.md`.

## Where things stand

- Branch `phase-0`. M-07 (hybrid retrieval, course search endpoint, `retrieval` eval at recall@8 0.90) is the last commit.
- Nothing runs from the last session: the dev worker it started was stopped, and `just dev` was not running.
- Dev data change in M-07: the SOEN 6431 "Course outline" material was re-ingested, so it now has 6 chunks instead of 25.

## Skipped because they wait on Alfred

| Task | Waiting on |
|---|---|
| P0-16 Extraction eval baseline | 10 real deadline sources in `backend/evals/data/deadline_extraction/` with their expected events. The Anthropic key is already in `.env`. |
| P0-17 Deploy to Dokploy | Domain and DNS, two R2 buckets with tokens, an `age` key pair, the Dokploy app and its environment (`infra/README.md`) |
| M-05 Ingestion (last check) | One 400-page file run end to end with nothing else running. That is a heavy job on the 8 GB Mac, so ask first, or run it on the VPS. |

## M-08 in short

- Scope: `note_writer`, the citation checker, `NotesRequested` and `NotesGenerated`, and the notes UI. A citation opens the PDF viewer at the right page with a highlight, plus "more detail".
- Acceptance: every paragraph cites retrieved chunks. The default length is 250 words or fewer. There are no em dashes when the style setting is on.

Read first
- `AI.md` 7.4 (retrieve the top 12 chunks for the topic, run `note_writer`, drop paragraphs whose citations are not in the retrieved set, save, emit `NotesGenerated`), 6 (`NoteDraft`, `NoteParagraph`), 8 (grounding) and 9 (prompt layout, style block, untrusted block last).
- `EVENTS.md`: `NotesRequested` (materials API to `materials.generate_notes`) and `NotesGenerated` (workflow to UI, SSE key `['topics', aggregate_id, 'notes']`, `API.md` 6).
- `DATA_MODEL.md` 5: the `notes` table, which needs a migration.
- `API.md` 4: `POST /api/topics/{id}/notes:generate` (202, `NotesRequested`) and `GET /api/topics/{id}/notes`.
- `PRD.md` MAT-7.

What M-08 builds on
- `materials.service.retrieve(db, user_id, course_id, query, *, kinds=(), topic_ids=(), exclude_active_assignments=False, limit=8)` returns `SearchHit`s: `chunk_id`, `material_id`, `material_title`, `kind`, `page_no`, `slide_no`, `heading_path`, `text`, `score`. For notes, pass `limit=12` and `exclude_active_assignments=True`. Decide whether to also pass `topic_ids=[topic]`: 78 to 98% of chunks are tagged, so the filter can miss untagged passages.
- `note_writer` is registered in `backend/config/models.yaml` (role `strong`, feature `notes`, 3,000 output tokens). Define it in `materials/agents.py` with `durable=True`, like `topic_tagger` and `page_transcriber`, and write the prompt as `materials/prompts/note_writer.v1.md`.
- The style setting is `user_settings.style` (`StyleSettings` in `auth/schemas.py`: `concise`, `avoid_em_dashes`). `auth.service` has no reader for it yet, so add a public function there for the cross-module read.
- ConventionNotes arrive in M-14, so the prompt has none for now.
- Web: `components/markdown.tsx` renders model output (react-markdown, remark-math, rehype-katex). The topic map card (`web/src/features/courses/topics-section.tsx`) is the natural place for each topic's notes, since the course page is the hub.

Decide with Alfred before building
- The citation viewer and its highlight. Today a link opens `/api/materials/{id}/file#page=N` in the browser's own viewer, with no highlight. Page PNGs exist only for pages that went to `page_transcriber`, and Docling chunks carry a `bbox` (0 to 1, top-left). Options:
  1. pdf.js (`pdfjs-dist`) with a bbox overlay. This adds a dependency outside the stack, which needs his OK.
  2. Render the cited page to PNG on demand and draw the bbox over it.
  3. The native viewer at `#page=N`, with no highlight.
- Whether 250 words and no em dashes are enforced by an output validator that asks the model to retry, or by deterministic post-processing.

First steps
1. Read the sections above and the M-05, M-06 and M-07 notes in the plan.
2. Write the migration for `notes` (the schema test wants `user_id` on every table).
3. Write the citation checker as pure functions, tests first: drop paragraphs that cite unknown chunk IDs, count words, find em dashes.
4. Add the agent, prompt and workflow on `NotesRequested`, then the endpoints, then `just gen-client`.
5. Build the web notes view, then check it in Chrome on SOEN 6431. Dev data is dummy, so generate freely.
