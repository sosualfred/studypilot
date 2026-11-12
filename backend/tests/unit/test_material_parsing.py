"""Material parsing and chunking (INTEGRATIONS.md 6). Offline: documents are built in code, and
Markdown and PPTX convert without Docling's models. Words stand in for tokens."""

import re
from io import BytesIO

from docling_core.types.doc.base import BoundingBox, CoordOrigin, Size
from docling_core.types.doc.common.reference import ProvenanceItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.labels import DocItemLabel
from pptx import Presentation  # pyright: ignore[reportMissingTypeStubs]
from pptx.util import Inches  # pyright: ignore[reportMissingTypeStubs]

from studypilot.materials.parsing import (
    MAX_TOKENS,
    Piece,
    chunk,
    code_pieces,
    convert,
    is_slides,
    pages_to_transcribe,
    pieces,
)


def words(text: str) -> int:
    return len(text.split())


def prov(page: int, box: tuple[float, float, float, float], chars: int = 1) -> ProvenanceItem:
    left, top, right, bottom = box
    bbox = BoundingBox(l=left, t=top, r=right, b=bottom, coord_origin=CoordOrigin.BOTTOMLEFT)
    return ProvenanceItem(page_no=page, bbox=bbox, charspan=(0, chars))


def test_pieces_keep_reading_order_heading_paths_and_normalized_boxes() -> None:
    doc = DoclingDocument(name="notes")
    doc.add_page(page_no=1, size=Size(width=600, height=800))
    doc.add_title("Week 3", prov=prov(1, (60, 780, 540, 760)))
    doc.add_heading("Slicing", level=1, prov=prov(1, (60, 740, 540, 720)))
    doc.add_text(
        DocItemLabel.TEXT, "A slice keeps what matters.", prov=prov(1, (60, 700, 540, 600))
    )
    doc.add_heading("Static", level=2, prov=prov(1, (60, 580, 540, 560)))
    doc.add_code("int x = 1;", prov=prov(1, (60, 540, 540, 500)))
    doc.add_formula("x^2", prov=prov(1, (60, 480, 540, 460)))  # page_transcriber reads it
    got = pieces(doc)
    assert [(p.text, p.heading_path, p.code) for p in got] == [
        ("Week 3", ("Week 3",), False),
        ("Slicing", ("Week 3", "Slicing"), False),
        ("A slice keeps what matters.", ("Week 3", "Slicing"), False),
        ("Static", ("Week 3", "Slicing", "Static"), False),
        ("int x = 1;", ("Week 3", "Slicing", "Static"), True),
    ]
    assert got[2].bbox == (0.1, 0.125, 0.9, 0.25)  # top-left origin, 0 to 1 of the page
    assert got[2].page_no == 1


def test_markdown_and_plain_text_convert_with_headings_and_tables() -> None:
    md = b"# Week 1\n\nIntro text.\n\n## Slicing\n\nSlice it.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    got = pieces(convert(md, "md"))
    assert ("Slice it.", ("Week 1", "Slicing")) in [(p.text, p.heading_path) for p in got]
    assert any(re.search(r"\|\s*1\s*\|\s*2\s*\|", p.text) for p in got)  # the table, as Markdown
    assert [p.text for p in pieces(convert(b"Just a note.", "txt"))] == ["Just a note."]


def test_a_pptx_becomes_one_chunk_per_slide_without_a_page() -> None:
    deck = Presentation()
    for title in ("Technical debt", "Refactoring"):
        slide = deck.slides.add_slide(deck.slide_layouts[6])  # blank
        box = slide.shapes.add_textbox(Inches(0), Inches(0), Inches(9), Inches(1))
        box.text_frame.text = f"{title} matters."
    out = BytesIO()
    deck.save(out)
    drafts = chunk(pieces(convert(out.getvalue(), "pptx")), words, pptx=True)
    assert [(d.slide_no, d.page_no) for d in drafts] == [(1, None), (2, None)]
    assert "Refactoring matters." in drafts[1].text


def piece(text: str, page: int | None = 1, path: tuple[str, ...] = ("A",), code: bool = False):
    return Piece(text, page, path, None, code)


def test_chunks_fill_per_heading_and_never_cross_one() -> None:
    hundred = " ".join(["word"] * 200)
    drafts = chunk([piece(hundred)] * 4 + [piece("short", path=("B",))], words)
    assert [d.token_count for d in drafts] == [400, 400, 1]
    assert [d.heading_path for d in drafts] == [["A"], ["A"], ["B"]]
    assert all(d.slide_no is None for d in drafts)


def test_a_long_piece_is_cut_at_sentences_and_code_stays_whole() -> None:
    sentence = " ".join(["w"] * 9) + "."
    long = " ".join([sentence] * 120)  # 1080 words
    drafts = chunk([piece(long)], words)
    assert [d.token_count for d in drafts] == [495, 495, 90]  # whole sentences, under 500
    assert MAX_TOKENS == 500
    run_on = " ".join(["w"] * 700)  # no sentence end: cut between words
    assert [d.token_count for d in chunk([piece(run_on)], words)] == [500, 200]
    code = " ".join(["x"] * 800)
    assert [d.token_count for d in chunk([piece(code, code=True)], words)] == [800]


def test_slides_group_by_page_and_the_box_covers_the_first_page() -> None:
    items = [
        Piece("Title", 1, (), (0.1, 0.1, 0.5, 0.2)),
        Piece("Point", 1, (), (0.2, 0.3, 0.9, 0.4)),
        Piece("Next", 2, (), (0.1, 0.1, 0.2, 0.2)),
    ]
    drafts = chunk(items, words, slides=True)
    assert [(d.page_no, d.slide_no, d.text) for d in drafts] == [
        (1, 1, "Title\n\nPoint"),
        (2, 2, "Next"),
    ]
    assert drafts[0].bbox == [0.1, 0.1, 0.9, 0.4]


def test_code_files_split_on_blank_lines() -> None:
    assert [p.text for p in code_pieces("a = 1\nb = 2\n\n\ndef f():\n    pass\n")] == [
        "a = 1\nb = 2",
        "def f():\n    pass\n",
    ]


def test_landscape_pages_are_slides() -> None:
    doc = DoclingDocument(name="deck")
    for n in (1, 2, 3):
        doc.add_page(
            page_no=n, size=Size(width=960, height=540) if n < 3 else Size(width=600, height=800)
        )
    assert is_slides(doc)
    doc.add_page(page_no=4, size=Size(width=600, height=800))
    assert not is_slides(doc)


def test_pages_with_formulas_or_little_text_over_a_picture_are_transcribed() -> None:
    doc = DoclingDocument(name="pdf")
    for n in range(1, 6):
        doc.add_page(page_no=n, size=Size(width=600, height=800))
    doc.add_text(DocItemLabel.TEXT, "x" * 500, prov=prov(1, (0, 800, 600, 0)))
    doc.add_text(DocItemLabel.TEXT, "x" * 500, prov=prov(2, (0, 800, 600, 400)))
    doc.add_formula("", prov=prov(2, (0, 300, 600, 200)))
    doc.add_text(DocItemLabel.TEXT, "Figure 3", prov=prov(3, (0, 50, 600, 0)))
    doc.add_picture(prov=prov(3, (0, 800, 600, 100)))  # most of the page
    doc.add_text(DocItemLabel.TEXT, "A sparse slide", prov=prov(4, (0, 800, 600, 700)))
    # page 5 has no text at all: a scan
    assert pages_to_transcribe(doc) == [2, 3, 5]
