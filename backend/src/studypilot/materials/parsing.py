"""Material parsing and chunking (INTEGRATIONS.md 6, AI.md 7.3). Docling converts PDF, PPTX,
DOCX, XLSX, CSV, HTML and Markdown with page provenance; everything after the conversion is plain
code."""

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cache
from importlib.metadata import version
from io import BytesIO
from typing import TYPE_CHECKING, Any, Literal, cast

import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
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
MIN_TOKENS = 300  # AI.md 7.3; a smaller heading section joins the next one
LOW_TEXT_CHARS = 200
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
CountTokens = Callable[[str], int]
PieceKind = Literal["text", "heading", "table", "code"]


@dataclass(frozen=True)
class Piece:
    """One document item in reading order."""

    text: str
    page_no: int | None
    heading_path: tuple[str, ...]
    bbox: tuple[float, float, float, float] | None  # 0 to 1 of the page, top-left origin
    kind: PieceKind = "text"


@dataclass(frozen=True)
class ChunkDraft:
    text: str
    token_count: int
    page_no: int | None
    slide_no: int | None
    heading_path: list[str]
    bbox: list[float] | None
    vision: bool = False  # page_transcriber's text rather than Docling's


def parser_version() -> str:
    return f"docling-slim {version('docling-slim')}"


@cache
def _converter() -> "DocumentConverter":
    """Built once per process: the PDF pipeline loads its layout and table models."""
    from docling.datamodel.backend_options import HTMLBackendOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, HTMLFormatOption, PdfFormatOption

    # No OCR: pages with little text go to page_transcriber, which also reads math. Each stage
    # queues up to 100 pages by default, each with its text layer and image, so a 400-page file
    # went over 3 GB. With 2, and the layout and table models a page at a time, a 100-page parse
    # peaks at 2.1 GB instead of 3.0, and takes 5% longer.
    options = PdfPipelineOptions(
        do_ocr=False,
        do_table_structure=True,
        queue_max_size=2,
        layout_batch_size=1,
        table_batch_size=1,
    )
    # A web page is data: nothing it links to (images, stylesheets) is fetched, here or anywhere.
    page = HTMLBackendOptions.model_validate(
        {"enable_remote_fetch": False, "enable_local_fetch": False}
    )
    return DocumentConverter(
        allowed_formats=[
            InputFormat.PDF,
            InputFormat.PPTX,
            InputFormat.DOCX,
            InputFormat.XLSX,
            InputFormat.CSV,
            InputFormat.HTML,
            InputFormat.MD,
        ],
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=options),
            InputFormat.HTML: HTMLFormatOption(backend_options=page),
        },
    )


def without_menus(page: bytes) -> bytes:
    """A web page without its menus, site banner, footer and sidebars, which read as noise. A
    header inside <main> or <article> is the content's own and stays."""
    from bs4 import BeautifulSoup

    # ponytail: tag names only; a site that builds menus from plain divs keeps them as text.
    soup = BeautifulSoup(page, "html.parser")
    for tag in soup(["nav", "footer", "aside", "header"]):
        if tag.name != "header" or not tag.find_parent(["main", "article"]):
            tag.decompose()
    return soup.encode()


def convert(data: bytes, ext: str) -> DoclingDocument:
    """A PDF, PPTX, DOCX, XLSX, CSV, web page, Markdown or plain-text file as a Docling document."""
    from docling.datamodel.base_models import DocumentStream

    name = f"material.{ {'txt': 'md', 'htm': 'html'}.get(ext, ext) }"  # plain text is Markdown
    if ext in {"html", "htm"}:
        data = without_menus(data)
    result = _converter().convert(DocumentStream(name=name, stream=BytesIO(data)))
    return result.document


def compact_table(markdown: str) -> str:
    """Docling pads table cells to the widest one; a run of dashes costs a token per few."""
    return re.sub(r" {2,}", " ", re.sub(r"-{4,}", "---", markdown))


def word_markdown(data: bytes) -> str:
    """A Word file as Markdown, tables included (a Word outline goes to the model this way)."""
    lines = convert(data, "docx").export_to_markdown().split("\n")
    return "\n".join(compact_table(line) if line.startswith("|") else line for line in lines)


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
        kind: PieceKind = "text"
        if isinstance(item, TableItem):
            text, kind = compact_table(item.export_to_markdown(doc)), "table"
        elif isinstance(item, TextItem) and not isinstance(item, FormulaItem):
            text = item.text  # formulas come back from page_transcriber instead
            if isinstance(item, TitleItem | SectionHeaderItem):
                kind = "heading"
            elif isinstance(item, CodeItem):
                kind = "code"
        else:
            continue
        if not text.strip():
            continue
        page_no, box = _bbox(doc, item)
        bbox = (box[0], box[1], box[2], box[3]) if box else None
        out.append(Piece(text, page_no, path, bbox, kind))
    return out


def code_pieces(text: str) -> list[Piece]:
    """A code file as blocks split on blank lines; each block stays whole."""
    return [Piece(b, None, (), None, "code") for b in re.split(r"\n\s*\n", text) if b.strip()]


def page_png(data: bytes, page_no: int) -> bytes:
    """One PDF page as a PNG at 150 DPI, capped at 2048 pixels, for page_transcriber."""
    document: Any = cast(Any, pdfium).PdfDocument(data)  # partial type hints upstream
    try:
        page = document[page_no - 1]
        width, height = page.get_size()
        out = BytesIO()
        page.render(scale=min(150 / 72, 2048 / max(width, height))).to_pil().save(out, "PNG")
        return out.getvalue()
    finally:
        document.close()


def transcript_drafts(
    markdown: str, page_no: int, heading_path: list[str], count: CountTokens, *, slides: bool
) -> list[ChunkDraft]:
    """A page_transcriber page as chunks for that page. Blocks split on blank lines and keep
    their LaTeX verbatim: Markdown parsers read `a_1 + b_1` as emphasis."""
    blocks = [b.strip("\n") for b in re.split(r"\n\s*\n", markdown) if b.strip()]
    items = [Piece(b, page_no, tuple(heading_path), None) for b in blocks]
    return [replace(d, vision=True) for d in chunk(items, count, slides=slides)]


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


def _fill(units: list[str], count: CountTokens, sep: str = " ", head: str = "") -> list[str]:
    """Join units with `sep` while each result, `head` first, stays within MAX_TOKENS."""
    out: list[str] = []
    current = ""
    for unit in units:
        joined = f"{current}{sep}{unit}" if current else unit
        if current and count(head + joined) > MAX_TOKENS:
            out.append(head + current)
            joined = unit
        current = joined
    return [*out, head + current] if current else out


def _split(piece: Piece, count: CountTokens) -> list[Piece]:
    """A piece over MAX_TOKENS in parts: a table between rows, each part repeating the header
    row; text at sentence ends, or between words in a run-on sentence. Code stays whole."""
    if piece.kind in ("code", "heading") or count(piece.text) <= MAX_TOKENS:
        return [piece]
    lines = piece.text.split("\n")
    if piece.kind == "table" and len(lines) > 2:  # a header row, the |---| line, then rows
        texts = _fill(lines[2:], count, "\n", "\n".join(lines[:2]) + "\n")
    else:
        units: list[str] = []
        for sentence in SENTENCE_END.split(piece.text):
            fits = count(sentence) <= MAX_TOKENS
            units.extend([sentence] if fits else _fill(sentence.split(" "), count))
        texts = _fill(units, count)
    return [replace(piece, text=t) for t in texts]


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
    """Chunks filled in reading order up to MAX_TOKENS. A new one starts at each slide when
    `slides`, else at a heading section once the chunk has MIN_TOKENS, so small sections join
    the next. A heading moves on with the text below it, which can take a chunk a few tokens
    over MAX_TOKENS. A PowerPoint file (`pptx`) is slides with no rendered page, so its chunks
    carry only `slide_no`."""
    slides = slides or pptx
    drafts: list[ChunkDraft] = []
    current: list[tuple[Piece, int]] = []
    for part in (s for p in items for s in _split(p, count)):
        n = count(part.text)
        last, size = (current[-1][0], sum(m for _, m in current)) if current else (None, 0)
        keep = 0  # how many of the current parts close a chunk now
        if last and slides and part.page_no != last.page_no:
            keep = len(current)
        elif last and (
            size + n > MAX_TOKENS
            or (not slides and part.heading_path != last.heading_path and size >= MIN_TOKENS)
        ):
            keep = len(current)
            while keep and current[keep - 1][0].kind == "heading":
                keep -= 1
        if keep:
            drafts.append(_draft([p for p, _ in current[:keep]], count, slides, pptx))
            current = current[keep:]
        current.append((part, n))
    if current:
        drafts.append(_draft([p for p, _ in current], count, slides, pptx))
    return drafts
