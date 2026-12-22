"""Draws uploaded photos and PDFs (ADR-032). Runs in a process of its own, see app/services/isolated.py.

Only PyMuPDF and the standard library are imported, so the process starts fast. Nothing is logged here: MuPDF's own
messages can quote the document.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field

import pymupdf

PDF = "application/pdf"
MAX_PAGES = 10
PDF_PAGE_SIDE = 2000  # pixels on the long side: small print stays readable, about 0.5 MB a page
MAX_PHOTO_SIDE = 4096
MAX_PHOTO_BYTES = 7_000_000  # the Claude API takes 10 MB of base64 per image
MAX_PIXELS = 65_000_000  # a 64 megapixel phone photo; more is refused before anything is decoded
JPEG_QUALITY = 90

BAD_IMAGE = "The image could not be opened. Please take the photo again."
BAD_PDF = "The PDF could not be opened. It may be damaged."
NO_PAGE = "No page of the PDF could be opened. It may be damaged, or scanned at too high a resolution."
TOO_LARGE = "The image is too large to read. Please upload a smaller one."

# MuPDF fills whatever it cannot load with blank space and carries on, so a page with missing results would pass for
# a whole one. These are its warnings for lost content; sloppy but complete files only give "unknown keyword".
_LOST = (
    "premature end",
    "padding truncated image",
    "treating as end of file",
    "non-page object",
    "not a stream",
    "cannot load",
    "no XObject subtype",
    "cannot find XObject",
    "ignoring rest of page",
)

pymupdf.TOOLS.mupdf_display_errors(False)


class Unreadable(ValueError):
    """The file cannot be used. The text is meant for the doctor."""


@dataclass(frozen=True)
class PageImage:
    number: int  # from 1
    media_type: str
    b64: str


@dataclass(frozen=True)
class Document:
    total: int
    pages: list[PageImage]  # a page that could not be drawn is missing here, so `total` can be higher
    problems: list[str] = field(default_factory=list)  # one error type per missing page, for the log


def split_pages(content: bytes, media_type: str) -> Document:
    return _pdf(content) if media_type == PDF else Document(1, [_photo(content, media_type)])


def _photo(content: bytes, media_type: str) -> PageImage:
    if media_type == "image/webp":  # PyMuPDF cannot open WebP, so it is only checked for size
        if len(content) > MAX_PHOTO_BYTES:
            raise Unreadable(TOO_LARGE)
        return PageImage(1, media_type, base64.b64encode(content).decode())
    try:
        with pymupdf.open(stream=content) as doc:
            page = doc[0]
            info = page.get_image_info()[0]  # reads the header only
            _refuse_huge(page)
            right, _, _, down, *_ = info["transform"]
            upright = right > 0 and down > 0  # else the camera left the rotation to EXIF, which models ignore
            side = max(info["width"], info["height"])
            pymupdf.TOOLS.reset_mupdf_warnings()
            if upright and side <= MAX_PHOTO_SIDE and len(content) <= MAX_PHOTO_BYTES:
                pymupdf.Pixmap(content)  # decoded only to notice an upload that was cut off
                image = PageImage(1, media_type, base64.b64encode(content).decode())
            else:
                image = _draw(page, 1, min(side, MAX_PHOTO_SIDE))
            _refuse_partial()
            return image
    except Unreadable:
        raise
    except Exception as ex:  # PyMuPDF raises many unrelated types for a damaged file
        raise Unreadable(BAD_IMAGE) from ex


def _pdf(content: bytes) -> Document:
    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
    except Exception as ex:
        raise Unreadable(BAD_PDF) from ex
    with doc:
        if doc.needs_pass:
            raise Unreadable("The PDF is password-protected. Remove the password and upload it again.")
        if not doc.page_count:
            raise Unreadable("The PDF has no pages")
        if doc.page_count > MAX_PAGES:
            raise Unreadable(
                f"The PDF has {doc.page_count} pages and at most {MAX_PAGES} can be read at once. Please split it."
            )
        pages, problems = [], []
        for number in range(1, doc.page_count + 1):
            try:
                pages.append(_pdf_page(doc, number))
            except Exception as ex:  # one damaged page must not lose the others; the caller reports it as unread
                problems.append(type(ex).__name__)
        if not pages:
            raise Unreadable(NO_PAGE)
        return Document(doc.page_count, pages, problems)


def _pdf_page(doc: pymupdf.Document, number: int) -> PageImage:
    pymupdf.TOOLS.reset_mupdf_warnings()  # before the page is opened: that can already report it missing
    page = doc[number - 1]
    _refuse_huge(page)
    image = _draw(page, number, PDF_PAGE_SIDE)
    _refuse_partial()
    return image


def _refuse_partial() -> None:
    warnings = pymupdf.TOOLS.mupdf_warnings()
    if any(sign in warnings for sign in _LOST):
        raise ValueError("part of the page is missing")


def _refuse_huge(page: pymupdf.Page) -> None:
    """A small file can unpack to gigabytes; the stated size is checked before anything is decoded."""
    if any(i["width"] * i["height"] > MAX_PIXELS for i in page.get_image_info()):
        raise Unreadable(TOO_LARGE)


def _draw(page: pymupdf.Page, number: int, side: int) -> PageImage:
    scale = side / max(page.rect.width, page.rect.height)
    picture = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    data = picture.tobytes("jpeg", jpg_quality=JPEG_QUALITY)
    return PageImage(number, "image/jpeg", base64.b64encode(data).decode())
