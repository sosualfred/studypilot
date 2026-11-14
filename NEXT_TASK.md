# Next task: M-09 part 2, the flashcard UI

Hand-off written 2026-11-13, after M-09 part 1 (the backend). Every finished task overwrites this file. Read it first, then the M-09 notes in `docs/IMPLEMENTATION_PLAN.md`. Tick M-09 once part 2 is done.

## Where things stand

- Branch `phase-0`. The last commit is M-09 part 1: cards, FSRS, the review endpoint, replay, the `flashcards` eval.
- Alfred's own `just dev` was running. Its API reloaded with the new routes; its worker still runs the old code, so it has no `learning.generate_cards` consumer until it restarts. Ask Alfred to restart `just dev` (killing his processes is blocked).
- The dev database is migrated to `0012` (`card_requests`, `flashcards`, `review_logs`). No cards exist yet.

## Decided with Alfred (2026-11-13)

- Cards are made and browsed per topic on the course page, in a Flashcards fold under the Notes fold.
- One `/review` page reviews everything due, with a course filter. A nav tab shows the due count. The course page links to `/review` for its own due cards.
- Online only: no offline queue until M-19 (its plan entry has the carry-over).
- FSRS runs inside the review request, so the response already has the next `due_at`.

## Part 2 scope

- Topic fold (`web/src/features/...`, next to `TopicNotes` in `features/courses/topics-section.tsx`):
  - Make cards: `generateCards`, then a making state. SSE `CardsCreated` and `CardsFailed` refresh it; poll every 5 s as notes do.
  - The topic's cards (`getTopicCards`), each with its source chips (`CitationDialog` from `features/materials/topic-notes.tsx`, export it), edit, suspend and delete.
  - Add a card by hand (`addCard`).
  - A failure with its reason and Try again. A 409 means no material covers the topic.
- `/review` (new route, nav item with the due count from `getDueCards` with `limit=0`):
  - Two taps per card: Show answer, then Again, Hard, Good or Easy.
  - Keyboard: Space or Enter shows the answer, 1 to 4 rate.
  - `duration_ms` from front shown to rating, capped.
  - Hold the queue fetched at the start of a session in state, so SSE refetches do not reshuffle it. When it runs out, refetch, and show "All caught up" with `next_due_at`.
  - The card back shows its sources.
  - `?course=<id>` filters by course.
- SSE map (`web/src/lib/sse.ts`, `API.md` 6): `CardsCreated` to `getTopicCards` and `getDueCards`, `CardsFailed` to `getTopicCards`, `CardReviewed` to `getDueCards` and `getTopicCards`.
- Tests: vitest for the fold and the review page (2 taps, keys, the caught-up state, an SSE refresh).
- Check in Chrome on SOEN 6431: make cards from a topic, review them on `/review` and at 390 px (`chrome-phone-width-checks` memory). Dev data is dummy.

## Interfaces

- Generated client ops: `generateCards`, `getTopicCards`, `addCard`, `getDueCards`, `reviewCard`, `updateCard`, `deleteCard`.
- `FlashcardOut`: `{id, course_id, topic_id, card_type (qa or cloze), front_md, back_md, chunk_ids, state (new, learning, review, relearning), due_at, last_review_at, suspended, created_at}`.
- `TopicCardsOut`: `{request: {id, topic_id, status (making, ready, failed), error_code, created_at} | null, cards, citations}`.
- `DueCardsOut`: `{cards, due_count, next_due_at, citations}`.
- Error codes on `CardsFailed`: `budget_exhausted`, `model_unavailable`, `invalid_output`, `error`.

## Still blocked on Alfred

| Task | Waiting on |
|---|---|
| P0-16 Extraction eval baseline | 10 real deadline sources in `backend/evals/data/deadline_extraction/` with their expected events |
| P0-17 Deploy to Dokploy | Domain and DNS, two R2 buckets with tokens, an `age` key pair, the Dokploy app and its environment (`infra/README.md`) |
| M-05 Ingestion (last check) | One 400-page file run end to end with nothing else running (heavy on the 8 GB Mac: ask first, or run it on the VPS) |
