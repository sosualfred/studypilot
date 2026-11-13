"""Hybrid retrieval's fusion and page cap (ALGORITHMS.md 18)."""

from uuid import UUID, uuid4

from studypilot.materials.models import ChunkKind
from studypilot.materials.schemas import SearchHit
from studypilot.materials.service import fuse, per_page


def test_golden_case_first_by_vector_and_third_by_full_text() -> None:
    a, b, c, d = uuid4(), uuid4(), uuid4(), uuid4()
    scores = dict(fuse([a, b], [c, d, a]))
    assert round(scores[a], 6) == 0.032266  # 1/61 + 1/63


def test_both_lists_beat_one_and_ties_keep_first_appearance() -> None:
    a, b, c, d = uuid4(), uuid4(), uuid4(), uuid4()
    assert [i for i, _ in fuse([a, b, c], [d, c])] == [c, a, d, b]
    assert [i for i, _ in fuse([], [])] == []


def hit(material: UUID, page: int | None = None, slide: int | None = None) -> SearchHit:
    return SearchHit(
        chunk_id=uuid4(),
        material_id=material,
        material_title="Deck",
        kind=ChunkKind.content,
        page_no=page,
        slide_no=slide,
        heading_path=[],
        text="",
        score=0.0,
    )


def test_at_most_two_chunks_of_one_page_and_pageless_chunks_are_not_capped() -> None:
    m, n = uuid4(), uuid4()
    hits = [
        hit(m, page=1),
        hit(m, page=1),
        hit(m, page=1),  # a third from page 1: dropped
        hit(n, page=1),  # another material's page 1
        hit(m, slide=4),
        hit(m, slide=4),
        hit(m, slide=4),  # a third from slide 4: dropped
        hit(n),
        hit(n),
        hit(n),  # no page or slide: each kept
    ]
    kept = per_page(hits, 8)
    assert kept == [hits[i] for i in (0, 1, 3, 4, 5, 7, 8, 9)]
    assert per_page(hits, 3) == [hits[i] for i in (0, 1, 3)]
