"""Upload checks (AUTH_SECURITY.md 12, API.md 9): MIME sniffing, size and page limits, image
re-encoding that drops EXIF and GPS data, and PDF page counts. PDFs are never rendered here."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import filetype  # pyright: ignore[reportMissingTypeStubs]
import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener  # pyright: ignore[reportUnknownVariableType]

from studypilot.capture.models import CaptureKind
from studypilot.core.errors import PayloadTooLarge, UnsupportedMediaType

register_heif_opener()
MB = 1024 * 1024
IMAGE_MAX_BYTES = 15 * MB
PDF_MAX_BYTES = 25 * MB
PDF_MAX_PAGES = 20
TEXT_MAX_CHARS = 50_000
REQUEST_MAX_BYTES = PDF_MAX_BYTES + MB  # the largest file plus multipart overhead
MAX_PIXELS = 50_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

PDF = "application/pdf"
EXTENSIONS = {  # sniffed type -> file extensions that may carry it
    "image/jpeg": {"jpg", "jpeg"},
    "image/png": {"png"},
    "image/webp": {"webp"},
    "image/heic": {"heic", "heif"},
    PDF: {"pdf"},
}


@dataclass(frozen=True)
class CheckedFile:
    kind: CaptureKind
    data: bytes
    mime: str
    ext: str
    page_count: int | None = None


def sniff(data: bytes, filename: str | None) -> str:
    """The type from the magic numbers. It must be allowed and agree with the extension."""
    guess = filetype.guess(data)  # pyright: ignore[reportUnknownMemberType]
    mime: str | None = guess.mime if guess else None  # pyright: ignore[reportUnknownMemberType]
    if mime not in EXTENSIONS:
        raise UnsupportedMediaType("Upload a JPEG, PNG, WebP or HEIC image, or a PDF.")
    ext = Path(filename or "").suffix.lower().lstrip(".")
    if ext and ext not in EXTENSIONS[mime]:
        raise UnsupportedMediaType("The file extension does not match its contents.")
    return mime


def reencode_image(data: bytes, mime: str) -> tuple[bytes, str, str]:
    """Decode and encode again: no EXIF or GPS data survives, and polyglots are neutralized.
    PNG stays PNG; JPEG, WebP and HEIC become JPEG. Returns (bytes, mime, extension)."""
    with Image.open(BytesIO(data)) as source:
        if source.width * source.height > MAX_PIXELS:
            raise PayloadTooLarge("The image has too many pixels.")
        image = ImageOps.exif_transpose(source)  # keep the visible orientation once EXIF is gone
        out = BytesIO()
        if mime == "image/png":
            image.save(out, "PNG")
            return out.getvalue(), "image/png", "png"
        image.convert("RGB").save(out, "JPEG", quality=90)
        return out.getvalue(), "image/jpeg", "jpg"


def pdf_page_count(data: bytes) -> int:
    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        raise UnsupportedMediaType("The PDF is damaged or password-protected.") from None
    try:
        return len(document)
    finally:
        document.close()


def check_file(data: bytes, filename: str | None) -> CheckedFile:
    """Raises 415 for a wrong or mismatched type and 413 past a size or page limit."""
    mime = sniff(data, filename)
    if mime == PDF:
        if len(data) > PDF_MAX_BYTES:
            raise PayloadTooLarge("PDFs can be up to 25 MB.")
        pages = pdf_page_count(data)
        if pages > PDF_MAX_PAGES:
            raise PayloadTooLarge(f"PDFs can have up to {PDF_MAX_PAGES} pages.")
        return CheckedFile(CaptureKind.pdf, data, PDF, "pdf", pages)
    if len(data) > IMAGE_MAX_BYTES:
        raise PayloadTooLarge("Images can be up to 15 MB.")
    clean, mime, ext = reencode_image(data, mime)
    return CheckedFile(CaptureKind.image, clean, mime, ext)
