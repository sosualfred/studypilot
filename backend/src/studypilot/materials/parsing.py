"""Material parsing and chunking (INTEGRATIONS.md 6, AI.md 7.3). Docling converts PDF, PPTX,
DOCX and Markdown with page provenance; everything after the conversion is plain code."""

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from importlib.metadata import version
from io import BytesIO
from typing import TYPE_CHECKING

from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.code import CodeItem
from docling_core.types.doc.items.picture.picture import PictureItem
from docling_core.types.doc.items.table.table import TableItem
from docling_core.types.doc.items.text import FormulaItem, SectionHeaderItem, TextItem, TitleItem

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter

# bge-base-en-v1.5 embeds 512 tokens and cuts the rest, so chunks stay under that instead of the
# 800 that INTEGRATIONS.md 6 allows. Code blocks stay whole even when longer.
MAX_TOKENS = 500
LOW_TEXT_CHARS = 200
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
CountTokens = Callable[[str], int]


@dataclass(frozen=True)
class Piece:
    """One document item in reading order."""

    text: str
    page_no: int | None
    heading_path: tuple[str, ...]
    bbox: tuple[float, float, float, float] | None  # 0 to 1 of the page, top-left origin
    code: bool = False


@dataclass(frozen=True)
class ChunkDraft:
    text: str
    token_count: int
    page_no: int | None
    slide_no: int | None
    heading_path: list[str]
    bbox: list[float] | None


def parser_version() -> str:
    return f"docling-slim {version('docling-slim')}"


@cache
def _converter() -> "DocumentConverter":
    """Built once per process: the PDF pipeline loads its layout and table models."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    # No OCR: pages with little text go to page_transcriber, which also reads math.
    options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.PPTX, InputFormat.DOCX, InputFormat.MD],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )


def convert(data: bytes, ext: str) -> DoclingDocument:
    """A PDF, PPTX, DOCX, Markdown or plain-text file as a Docling document."""
    from docling.datamodel.base_models import DocumentStream

    name = f"material.{'md' if ext == 'txt' else ext}"  # plain text parses as Markdown
    result = _converter().convert(DocumentStream(name=name, stream=BytesIO(data)))
    return result.document


def _bbox(
    doc: DoclingDocument, item: TextItem | TableItem
) -> tuple[int | None, tuple[float, ...] | None]:
    if not item.prov:
        return None, None
    prov = item.prov[0]
    page = doc.pages.get(prov.page_no)
    if page is None:
        return prov.page_no, None
    box = prov.bbox.to_top_left_origin(page.size.height).normalized(page.size)
    return prov.page_no, tuple(round(v, 4) for v in (box.l, box.t, box.r, box.b))


def pieces(doc: DoclingDocument) -> list[Piece]:
    """Body items with their heading path: the title, then the section headers by level. Page
    headers and footers are left out. Headings stay in the text, so a chunk reads like the
    source."""
    out: list[Piece] = []
    title: tuple[str, ...] = ()
    sections: tuple[str, ...] = ()
    for item, _ in doc.iterate_items():
        if isinstance(item, TitleItem):
            title, sections = (item.text.strip(),), ()
        elif isinstance(item, SectionHeaderItem):
            sections = (*sections[: item.level - 1], item.text.strip())
        path = title + sections
        if isinstance(item, TableItem):
            text = item.export_to_markdown(doc)
        elif isinstance(item, TextItem) and not isinstance(item, FormulaItem):
            text = item.text  # formulas come back from page_transcriber instead
        else:
            continue
        if not text.strip():
            continue
        page_no, box = _bbox(doc, item)
        bbox = (box[0], box[1], box[2], box[3]) if box else None
        out.append(Piece(text, page_no, path, bbox, code=isinstance(item, CodeItem)))
    return out


def code_pieces(text: str) -> list[Piece]:
    """A code file as blocks split on blank lines; each block stays whole."""
    return [Piece(b, None, (), None, code=True) for b in re.split(r"\n\s*\n", text) if b.strip()]


def is_slides(doc: DoclingDocument) -> bool:
    """A PDF exported from slides has landscape pages; then page equals slide."""
    sizes = [p.size for p in doc.pages.values()]
    return bool(sizes) and sum(s.width > s.height for s in sizes) * 2 > len(sizes)


def pages_to_transcribe(doc: DoclingDocument) -> list[int]:
    """PDF pages for page_transcriber: any with a formula, and any with under 200 characters of
    text that is blank or mostly picture (a scan, a photo, a diagram). A sparse slide whose text
    Docling read is left alone."""
    chars: dict[int, int] = defaultdict(int)
    covered: dict[int, float] = defaultdict(float)
    formulas: set[int] = set()
    for item, _ in doc.iterate_items():
        for prov in getattr(item, "prov", []):
            page = doc.pages.get(prov.page_no)
            if isinstance(item, FormulaItem):
                formulas.add(prov.page_no)
            elif isinstance(item, TextItem):
                chars[prov.page_no] += len(item.text.strip())
            elif isinstance(item, PictureItem) and page is not None:
                covered[prov.page_no] += prov.bbox.area() / (page.size.width * page.size.height)
    return sorted(
        n
        for n in doc.pages
        if n in formulas or (chars[n] < LOW_TEXT_CHARS and (chars[n] == 0 or covered[n] >= 0.5))
    )


def _fill(units: list[str], count: CountTokens) -> list[str]:
    """Join units with spaces while each result stays within MAX_TOKENS."""
    out: list[str] = []
    current = ""
    for unit in units:
        joined = f"{current} {unit}" if current else unit
        if current and count(joined) > MAX_TOKENS:
            out.append(current)
            joined = unit
        current = joined
    return [*out, current] if current else out


def _split(piece: Piece, count: CountTokens) -> list[Piece]:
    """A piece over MAX_TOKENS, cut at sentence ends, or between words in a run-on sentence.
    Code stays whole."""
    if piece.code or count(piece.text) <= MAX_TOKENS:
        return [piece]
    units: list[str] = []
    for sentence in SENTENCE_END.split(piece.text):
        fits = count(sentence) <= MAX_TOKENS
        units.extend([sentence] if fits else _fill(sentence.split(" "), count))
    return [Piece(t, piece.page_no, piece.heading_path, piece.bbox) for t in _fill(units, count)]


def _draft(group: list[Piece], count: CountTokens, slides: bool, pptx: bool) -> ChunkDraft:
    text = "\n\n".join(p.text for p in group)
    first = group[0]
    boxes = [p.bbox for p in group if p.bbox and p.page_no == first.page_no]
    bbox = (
        [
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        ]
        if boxes
        else None
    )
    return ChunkDraft(
        text=text,
        token_count=count(text),
        page_no=None if pptx else first.page_no,
        slide_no=first.page_no if slides else None,
        heading_path=list(first.heading_path),
        bbox=bbox,
    )


def chunk(
    items: list[Piece], count: CountTokens, *, slides: bool = False, pptx: bool = False
) -> list[ChunkDraft]:
    """One group per slide when `slides`, else per heading section; each group fills chunks up
    to MAX_TOKENS. A PowerPoint file (`pptx`) is slides with no rendered page, so its chunks
    carry only `slide_no`."""
    slides = slides or pptx
    groups: list[list[Piece]] = []
    for p in items:
        key = p.page_no if slides else p.heading_path
        if groups and (groups[-1][0].page_no if slides else groups[-1][0].heading_path) == key:
            groups[-1].append(p)
        else:
            groups.append([p])
    drafts: list[ChunkDraft] = []
    for group in groups:
        current: list[Piece] = []
        size = 0
        for part in (s for p in group for s in _split(p, count)):
            n = count(part.text)
            if current and size + n > MAX_TOKENS:
                drafts.append(_draft(current, count, slides, pptx))
                current, size = [], 0
            current.append(part)
            size += n
        if current:
            drafts.append(_draft(current, count, slides, pptx))
    return drafts
