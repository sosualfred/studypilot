import type { Citation, FlashcardOut } from "@studypilot/api-client";

/** A card's sources, as the citation viewer knows them. */
export function cardSources(card: FlashcardOut, citations: Citation[]) {
  return card.chunk_ids.flatMap(
    (id) => citations.find((c) => c.chunk_id === id) ?? [],
  );
}
