"""Material upload checks (API.md 9, AUTH_SECURITY.md 12)."""

import zipfile
from io import BytesIO

import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import pytest
from PIL import Image

from studypilot.core.errors import AppError, PayloadTooLarge, UnsupportedMediaType
from studypilot.materials import uploads
from studypilot.materials.uploads import (
    DOCX,
    MACROS,
    MISMATCH,
    PPTX,
    TYPES,
    XLSX,
    check_material,
)

MAIN = {
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    "pptm": "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
}


def package(main: str, parts: dict[str, bytes]) -> bytes:
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'<Types><Override ContentType="{main}"/></Types>')
        for name, data in parts.items():
            z.writestr(name, data)
    return out.getvalue()


def pdf(pages: int) -> bytes:
    document = pdfium.PdfDocument.new()
    for _ in range(pages):
        document.new_page(612, 792)
    out = BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()


def png() -> bytes:
    out = BytesIO()
    Image.new("RGB", (4, 3), "white").save(out, "PNG")
    return out.getvalue()


def refused(error: type[AppError], data: bytes, name: str) -> str:
    with pytest.raises(error) as caught:
        check_material(data, name)
    return caught.value.detail or ""


SLIDES = {"ppt/slides/slide1.xml": b"<p/>", "ppt/slides/slide2.xml": b"<p/>", "ppt/x.xml": b""}


def test_each_type_is_accepted_with_its_page_or_slide_count() -> None:
    assert check_material(pdf(3), "Lecture 1.PDF") == ("application/pdf", "pdf", 3)
    assert check_material(package(MAIN["pptx"], SLIDES), "deck.pptx") == (PPTX, "pptx", 2)
    assert check_material(package(MAIN["docx"], {}), "notes.docx") == (DOCX, "docx", None)
    assert check_material("# Week 1\nÉtat".encode(), "notes.md") == ("text/markdown", "md", None)
    assert check_material(b"int main() {}", "a.cpp") == ("text/x-c++", "cpp", None)
    assert check_material(package(MAIN["xlsx"], {}), "grades.xlsx") == (XLSX, "xlsx", None)
    assert check_material(b"week,topic\n1,Intro\n", "plan.csv") == ("text/csv", "csv", None)
    assert check_material(b"<h1>Week 1</h1>", "page.htm") == ("text/html", "htm", None)
    assert check_material(png(), "board.PNG") == ("image/png", "png", None)


def test_macro_formats_are_refused_however_they_are_named() -> None:
    assert refused(UnsupportedMediaType, package(MAIN["pptx"], SLIDES), "deck.pptm") == MACROS
    assert refused(UnsupportedMediaType, package(MAIN["pptm"], SLIDES), "deck.pptx") == MACROS
    hidden = package(MAIN["docx"], {"word/vbaProject.bin": b"macro"})
    assert refused(UnsupportedMediaType, hidden, "notes.docx") == MACROS


def test_contents_must_match_the_extension() -> None:
    assert refused(UnsupportedMediaType, package(MAIN["pptx"], SLIDES), "x.docx") == MISMATCH
    assert refused(UnsupportedMediaType, b"not a zip", "x.pptx") == MISMATCH
    assert refused(UnsupportedMediaType, b"plain text", "x.pdf") == MISMATCH
    assert "UTF-8" in refused(UnsupportedMediaType, pdf(1), "x.txt")
    assert "UTF-8" in refused(UnsupportedMediaType, "café".encode("latin-1"), "x.py")
    assert refused(UnsupportedMediaType, b"MZ", "setup.exe") == TYPES
    assert refused(UnsupportedMediaType, pdf(1), "photo.jpg") == MISMATCH
    assert refused(UnsupportedMediaType, png(), "photo.jpg") == MISMATCH
    assert "UTF-8" in refused(UnsupportedMediaType, "café".encode("latin-1"), "page.html")
    assert refused(UnsupportedMediaType, package(MAIN["xlsx"], {}), "grades.xlsm") == MACROS
    assert refused(UnsupportedMediaType, b"x", "no-extension") == TYPES


def test_size_page_and_unpacked_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    big = b"x" * (50 * 1024 * 1024 + 1)
    assert refused(PayloadTooLarge, big, "big.txt") == "Materials can be up to 50 MB."
    assert "400 pages" in refused(PayloadTooLarge, pdf(401), "long.pdf")
    monkeypatch.setattr(uploads, "UNZIPPED_MAX_BYTES", 1000)
    bomb = package(MAIN["docx"], {"word/document.xml": b"0" * 2000})
    assert "unpacks" in refused(PayloadTooLarge, bomb, "bomb.docx")
