"""Material parsing and chunking (INTEGRATIONS.md 6). Offline: documents are built in code, and
Markdown and PPTX convert without Docling's models. Words stand in for tokens."""

import os
from concurrent.futures.process import BrokenProcessPool
from io import BytesIO

import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import pytest
from docling_core.types.doc.base import BoundingBox, CoordOrigin, Size
from docling_core.types.doc.common.reference import ProvenanceItem
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.labels import DocItemLabel
from openpyxl import Workbook
from pptx import Presentation  # pyright: ignore[reportMissingTypeStubs]
from pptx.util import Inches  # pyright: ignore[reportMissingTypeStubs]

from studypilot.materials import ingest
from studypilot.materials.parsing import (
    MAX_TOKENS,
    MIN_TOKENS,
    Piece,
    PieceKind,
    chunk,
    code_pieces,
    convert,
    is_slides,
    pages_to_transcribe,
    pieces,
    transcript_drafts,
)
from studypilot.materials.service import page_png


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
    assert [(p.text, p.heading_path, p.kind) for p in got] == [
        ("Week 3", ("Week 3",), "heading"),
        ("Slicing", ("Week 3", "Slicing"), "heading"),
        ("A slice keeps what matters.", ("Week 3", "Slicing"), "text"),
        ("Static", ("Week 3", "Slicing", "Static"), "heading"),
        ("int x = 1;", ("Week 3", "Slicing", "Static"), "code"),
    ]
    assert got[2].bbox == (0.1, 0.125, 0.9, 0.25)  # top-left origin, 0 to 1 of the page
    assert got[2].page_no == 1


def test_markdown_and_plain_text_convert_with_headings_and_tables() -> None:
    md = b"# Week 1\n\nIntro text.\n\n## Slicing\n\nSlice it.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    got = pieces(convert(md, "md"))
    assert ("Slice it.", ("Week 1", "Slicing")) in [(p.text, p.heading_path) for p in got]
    table = "| a | b |\n|---|---|\n| 1 | 2 |"  # without Docling's padding, which costs tokens
    assert (table, "table") in [(p.text, p.kind) for p in got]
    assert [p.text for p in pieces(convert(b"Just a note.", "txt"))] == ["Just a note."]


def test_web_pages_csv_and_spreadsheets_convert_to_headings_and_tables() -> None:
    page = b"""<html><head><title>T</title><script>steal()</script></head><body>
<h1>SOEN 6441</h1><h2>Assessments</h2><p>Assignment 1 is due November 20.</p>
<img src="https://tracker.example/x.png"><table><tr><th>Item</th><th>Weight</th></tr>
<tr><td>Quiz</td><td>10%</td></tr></table></body></html>"""
    got = [(p.text, p.heading_path, p.kind) for p in pieces(convert(page, "htm"))]
    path = ("SOEN 6441", "Assessments")
    assert ("Assignment 1 is due November 20.", path, "text") in got
    assert ("| Item | Weight |\n|---|---|\n| Quiz | 10% |", path, "table") in got
    assert not any("steal" in text for text, _, _ in got)  # scripts are not text

    csv = pieces(convert(b"week,topic\n1,Intro\n", "csv"))
    table = "| week | topic |\n|---|---|\n| 1 | Intro |"
    assert [(p.text, p.kind) for p in csv] == [(table, "table")]

    book = Workbook()
    book.active.append(["Week", "Topic"])  # pyright: ignore[reportOptionalMemberAccess]
    book.create_sheet("Grades").append(["Final", "40%"])
    out = BytesIO()
    book.save(out)
    sheets = pieces(convert(out.getvalue(), "xlsx"))
    assert [(p.page_no, p.kind) for p in sheets] == [(1, "table"), (2, "table")]  # page = sheet


def test_a_web_page_loses_its_menus_but_keeps_its_content() -> None:
    page = b"""<body><header>Site banner</header><nav>Home | Courses</nav>
<main><article><header><h1>Five tips</h1></header><p>Use a planner.</p></article></main>
<form><p>Content an ASP.NET site wraps in a form.</p></form>
<aside>Related links</aside><footer>Contact us</footer></body>"""
    got = [p.text for p in pieces(convert(page, "html"))]
    assert got == ["Five tips", "Use a planner.", "Content an ASP.NET site wraps in a form."]


def test_an_image_is_one_page_for_the_transcriber() -> None:
    assert ingest.parse(b"any image", "jpg") == ingest.Parsed([], [1], slides=False)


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


def piece(
    text: str, page: int | None = 1, path: tuple[str, ...] = ("A",), kind: PieceKind = "text"
) -> Piece:
    return Piece(text, page, path, None, kind)


def text(n: int, section: str) -> Piece:
    return piece(" ".join(["w"] * n), path=(section,))


def heading(section: str) -> Piece:
    return piece(section, path=(section,), kind="heading")


def test_chunks_fill_to_the_cap_and_a_big_enough_chunk_ends_at_a_section() -> None:
    drafts = chunk([text(200, "A")] * 4 + [text(1, "B")], words)
    assert [(d.token_count, d.heading_path) for d in drafts] == [
        (400, ["A"]),
        (400, ["A"]),
        (1, ["B"]),
    ]
    assert all(d.slide_no is None for d in drafts)
    assert MIN_TOKENS == 300


def test_small_sections_join_the_next_and_a_heading_stays_with_its_text() -> None:
    items = [
        heading("I"),
        text(100, "I"),
        heading("G"),
        text(300, "G"),
        heading("P"),
        text(50, "P"),
    ]
    drafts = chunk(items, words)  # the intro is under MIN_TOKENS, so grading joins it
    assert [(d.token_count, d.heading_path) for d in drafts] == [(402, ["I"]), (51, ["P"])]
    drafts = chunk([text(250, "A"), heading("B"), text(300, "B")], words)
    assert [(d.token_count, d.heading_path) for d in drafts] == [(250, ["A"]), (301, ["B"])]
    assert drafts[1].text.startswith("B\n\n")  # not left at the end of the first chunk


def test_a_long_table_is_cut_between_rows_and_each_part_repeats_the_header() -> None:
    head = "| a | b |\n|---|---|"
    rows = [f"| {i} | x |" for i in range(150)]  # 5 words a row
    drafts = chunk([piece("\n".join([head, *rows]), kind="table")], words)
    assert [d.token_count for d in drafts] == [496, 266]
    assert all(d.text.startswith(head + "\n") for d in drafts)
    assert sum(d.text.count("| x |") for d in drafts) == 150


def test_a_page_to_transcribe_gets_chunks_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = DoclingDocument(name="pdf")
    for n in (1, 2, 3):
        doc.add_page(page_no=n, size=Size(width=600, height=800))
        doc.add_text(
            DocItemLabel.TEXT, f"Page {n} says a little.", prov=prov(n, (0, 800, 600, 700))
        )
    doc.add_formula("", prov=prov(2, (0, 600, 600, 500)))
    monkeypatch.setattr(ingest, "convert", lambda data, ext: doc)
    monkeypatch.setattr(ingest, "count_tokens", words)
    parsed = ingest.parse(b"", "pdf")
    assert parsed.transcribe == [2]
    assert [d.page_no for d in parsed.drafts] == [1, 2, 3]  # small, but not merged across page 2


def test_a_long_piece_is_cut_at_sentences_and_code_stays_whole() -> None:
    sentence = " ".join(["w"] * 9) + "."
    long = " ".join([sentence] * 120)  # 1080 words
    drafts = chunk([piece(long)], words)
    assert [d.token_count for d in drafts] == [495, 495, 90]  # whole sentences, under 500
    assert MAX_TOKENS == 500
    run_on = " ".join(["w"] * 700)  # no sentence end: cut between words
    assert [d.token_count for d in chunk([piece(run_on)], words)] == [500, 200]
    code = " ".join(["x"] * 800)
    assert [d.token_count for d in chunk([piece(code, kind="code")], words)] == [800]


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


def test_a_transcript_keeps_its_latex_and_is_marked_vision() -> None:
    md = "# Limits\n\nThe slope is $a_1 + b_1$.\n\n$$\\int_0^1 x\\,dx = \\frac{1}{2}$$\n"
    [draft] = transcript_drafts(md, 4, ["Week 2"], words, slides=False)
    assert (
        draft.text == "# Limits\n\nThe slope is $a_1 + b_1$.\n\n$$\\int_0^1 x\\,dx = \\frac{1}{2}$$"
    )
    assert (draft.page_no, draft.slide_no, draft.heading_path, draft.vision) == (
        4,
        None,
        ["Week 2"],
        True,
    )


def test_one_page_renders_to_png() -> None:
    document = pdfium.PdfDocument.new()
    for _ in range(2):
        document.new_page(612, 792)
    out = BytesIO()
    document.save(out)
    document.close()
    png = page_png(out.getvalue(), 2)
    assert png.startswith(b"\x89PNG")


def test_parsing_runs_in_a_process_that_can_die_without_the_worker() -> None:
    assert ingest.isolated(os.getpid) != os.getpid()
    with pytest.raises(BrokenProcessPool):  # as when the kernel kills it for memory
        ingest.isolated(os._exit, 1)
