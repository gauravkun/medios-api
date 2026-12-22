"""Draws uploaded photos and PDFs (ADR-032). Runs in a process of its own, see app/services/isolated.py.

Only PyMuPDF and the standard library are imported, so the process starts fast. Nothing is logged here: MuPDF's own
messages can quote the document.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field

import pymupdf

PDF = "application/pdf"
MAX_PAGES = 10
PDF_PAGE_SIDE = 2000  # pixels on the long side: small print stays readable, about 0.5 MB a page
MAX_PHOTO_SIDE = 4096
MAX_PHOTO_BYTES = 7_000_000  # the Claude API takes 10 MB of base64 per image
MAX_PIXELS = 65_000_000  # a 64 megapixel phone photo; more is refused before anything is decoded
JPEG_QUALITY = 90

# A file that somebody sent cannot be photographed again, but what the phone shows of it can be sent.
BAD_IMAGE = "The image could not be opened in full. Please take the photo again, or upload a screenshot of the picture."
BAD_PDF = "The PDF could not be opened. It may be damaged. Please upload photos or screenshots of its pages instead."
NO_PAGE = (
    "No page of the PDF could be opened in full. It may be damaged, or scanned at too high a resolution. "
    "Please upload photos or screenshots of its pages instead."
)
CUT_OFF = (
    "The end of the PDF is missing, so pages may be lost. "
    "Please upload it again, or upload photos or screenshots of its pages."
)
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
    "Ignoring error during interpretation",
    "cannot decode",
    "unknown colorspace",
    "error: image ",  # "syntax error: image width is zero (or less)", "limit error: image is too large"
    "ignoring XObject with unknown subtype",
    "cannot draw text",
)

_OBJECT = re.compile(rb"\d\s+obj\b")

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
                image = _jpeg(_draw(page, min(side, MAX_PHOTO_SIDE)), 1)
            _refuse_partial()
            return image
    except Unreadable:
        raise
    except Exception as ex:  # PyMuPDF raises many unrelated types for a damaged file
        raise Unreadable(BAD_IMAGE) from ex


def _pdf(content: bytes) -> Document:
    # Changes are added at the end of a PDF, each closed by its own "startxref". Objects after the last one belong to a
    # change that was cut off, and MuPDF would silently show the older version without the added pages.
    end = content.rfind(b"startxref")
    if end >= 0 and _OBJECT.search(content, end):
        raise Unreadable(CUT_OFF)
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
            pymupdf.TOOLS.store_shrink(100)  # else the decoded pictures of all pages pile up, to 256 MB
        if not pages:
            raise Unreadable(NO_PAGE)
        return Document(doc.page_count, pages, problems)


def _pdf_page(doc: pymupdf.Document, number: int) -> PageImage:
    pymupdf.TOOLS.reset_mupdf_warnings()  # before the page is opened: that can already report it missing
    page = doc[number - 1]
    _refuse_huge(page)
    picture = _draw(page, PDF_PAGE_SIDE)
    _refuse_partial()
    if page.get_images() and not page.get_image_info() and _one_colour(picture):
        raise ValueError("the picture on the page was not drawn")
    return _jpeg(picture, number)


def _refuse_partial() -> None:
    warnings = pymupdf.TOOLS.mupdf_warnings()
    if any(sign in warnings for sign in _LOST):
        raise ValueError("part of the page is missing")


def _refuse_huge(page: pymupdf.Page) -> None:
    """A small file can unpack to gigabytes; the stated size is checked before anything is decoded."""
    if any(i["width"] * i["height"] > MAX_PIXELS for i in page.get_image_info()):
        raise Unreadable(TOO_LARGE)


def _one_colour(picture: pymupdf.Pixmap) -> bool:
    pixels = picture.samples
    return pixels.count(pixels[:1]) == len(pixels)


def _draw(page: pymupdf.Page, side: int) -> pymupdf.Pixmap:
    scale = side / max(page.rect.width, page.rect.height)
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)


def _jpeg(picture: pymupdf.Pixmap, number: int) -> PageImage:
    data = picture.tobytes("jpeg", jpg_quality=JPEG_QUALITY)
    return PageImage(number, "image/jpeg", base64.b64encode(data).decode())
