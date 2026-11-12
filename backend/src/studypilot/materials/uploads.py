"""Material upload checks (API.md 9, AUTH_SECURITY.md 12): the extension picks the type and the
contents must agree. Office files are checked as packages and rejected with macros; text and
code must be UTF-8. 50 MB, and 400 pages or slides."""

import re
import zipfile
from io import BytesIO
from pathlib import Path

import filetype  # pyright: ignore[reportMissingTypeStubs]

from studypilot.capture.uploads import MB, PDF, pdf_page_count
from studypilot.core.errors import PayloadTooLarge, UnsupportedMediaType

MATERIAL_MAX_BYTES = 50 * MB
MATERIAL_MAX_PAGES = 400
UNZIPPED_MAX_BYTES = 250 * MB  # a zip bomb's declared size is refused before anything parses it

PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
OFFICE = {  # extension -> (stored type, the main part's content type in [Content_Types].xml)
    "pptx": (
        PPTX,
        "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
    ),
    "docx": (
        DOCX,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    ),
}
TEXT = {  # extension -> stored type
    "md": "text/markdown",
    "txt": "text/plain",
    "java": "text/x-java",
    "py": "text/x-python",
    "ts": "text/x-typescript",
    "js": "text/javascript",
    "c": "text/x-c",
    "cpp": "text/x-c++",
}
SLIDE = re.compile(r"ppt/slides/slide\d+\.xml")

TYPES = "Upload a PDF, PPTX, DOCX, Markdown, text or code file (.java, .py, .ts, .js, .c, .cpp)."
MISMATCH = "The file extension does not match its contents."
MACROS = "Files with macros are not accepted. Save it as .docx or .pptx."


def _office_pages(data: bytes, ext: str) -> int | None:
    """The slide count of a PPTX; None for a DOCX, whose pages are only known once rendered."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as package:
            infos = package.infolist()
            if sum(i.file_size for i in infos) > UNZIPPED_MAX_BYTES:
                raise PayloadTooLarge("This file unpacks to more than 250 MB.")
            types = package.read("[Content_Types].xml").decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError):
        raise UnsupportedMediaType(MISMATCH) from None
    if "macroEnabled" in types or any(i.filename.lower().endswith("vbaproject.bin") for i in infos):
        raise UnsupportedMediaType(MACROS)
    if OFFICE[ext][1] not in types:
        raise UnsupportedMediaType(MISMATCH)
    return sum(bool(SLIDE.fullmatch(i.filename)) for i in infos) if ext == "pptx" else None


def check_material(data: bytes, filename: str | None) -> tuple[str, str, int | None]:
    """(stored type, extension, page or slide count). 415 for a wrong or mismatched type, 413
    past a size or page limit."""
    ext = Path(filename or "").suffix.lower().lstrip(".")
    if ext in {"docm", "pptm", "dotm", "potm", "ppsm"}:
        raise UnsupportedMediaType(MACROS)
    if ext != "pdf" and ext not in OFFICE and ext not in TEXT:
        raise UnsupportedMediaType(TYPES)
    if len(data) > MATERIAL_MAX_BYTES:
        raise PayloadTooLarge("Materials can be up to 50 MB.")
    if ext == "pdf":
        if filetype.guess_mime(data) != PDF:  # pyright: ignore[reportUnknownMemberType]
            raise UnsupportedMediaType(MISMATCH)
        pages: int | None = pdf_page_count(data)
        mime = PDF
    elif ext in OFFICE:
        pages, mime = _office_pages(data, ext), OFFICE[ext][0]
    else:
        if b"\x00" in data:
            raise UnsupportedMediaType("Text and code files must be UTF-8 text.")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise UnsupportedMediaType("Text and code files must be UTF-8 text.") from None
        pages, mime = None, TEXT[ext]
    if pages is not None and pages > MATERIAL_MAX_PAGES:
        raise PayloadTooLarge(f"Materials can have up to {MATERIAL_MAX_PAGES} pages or slides.")
    return mime, ext, pages
