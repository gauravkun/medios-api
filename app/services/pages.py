"""Turns an uploaded photo or PDF into page images a vision model can read (ADR-032).

The file type comes from the bytes, never from the upload header. Photos are passed through untouched unless they
are very large or stored sideways; PDF pages are drawn as JPEG images because MedGemma has no PDF input.
"""

from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pymupdf
from fastapi import HTTPException

from app.core.config import logger
from app.services.ai import image_media_type
from app.services.storage import StorageError, get_object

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

# PyMuPDF does not support use from several threads, so one worker does all the drawing. MuPDF's own messages are
# kept off stderr because they can quote the document.
render_thread = ThreadPoolExecutor(1, "pages", initializer=lambda: pymupdf.TOOLS.mupdf_display_errors(False))


@dataclass(frozen=True)
class PageImage:
    number: int  # from 1
    media_type: str
    b64: str


@dataclass(frozen=True)
class Document:
    total: int
    pages: list[PageImage]  # a page that could not be drawn is missing here, so `total` can be higher


async def load_pages(storage_path: str, allow_pdf: bool = True) -> Document:
    """The stored file as page images. 400 with a plain explanation when it cannot be read."""
    try:
        content, _ = await asyncio.to_thread(get_object, storage_path)
    except StorageError as ex:
        raise HTTPException(502, "The file could not be loaded, please try again") from ex
    return await asyncio.get_running_loop().run_in_executor(render_thread, split_pages, content, allow_pdf)


def split_pages(content: bytes, allow_pdf: bool = True) -> Document:
    if not content:
        raise HTTPException(400, "The file is empty")
    try:
        media_type = image_media_type(base64.b64encode(content[:24]).decode())
    except HTTPException as ex:
        if allow_pdf and b"%PDF-" in content[:1024]:  # the PDF format allows bytes before the header
            return _pdf(content)
        also = " or a PDF" if allow_pdf else "; a PDF cannot be read here"
        raise HTTPException(400, f"Use an image (JPEG, PNG, WebP or GIF){also}") from ex
    return Document(1, [_photo(content, media_type)])


def _photo(content: bytes, media_type: str) -> PageImage:
    if media_type == "image/webp":  # PyMuPDF cannot open WebP, so it is only checked for size
        if len(content) > MAX_PHOTO_BYTES:
            raise HTTPException(400, TOO_LARGE)
        return PageImage(1, media_type, base64.b64encode(content).decode())
    try:
        with pymupdf.open(stream=content) as doc:
            page = doc[0]
            info = page.get_image_info()[0]  # reads the header only
            _refuse_huge(page)
            right, _, _, down, *_ = info["transform"]
            upright = right > 0 and down > 0  # else the camera left the rotation to EXIF, which models ignore
            side = max(info["width"], info["height"])
            if upright and side <= MAX_PHOTO_SIDE and len(content) <= MAX_PHOTO_BYTES:
                return PageImage(1, media_type, base64.b64encode(content).decode())
            return _draw(page, 1, min(side, MAX_PHOTO_SIDE))
    except HTTPException:
        raise
    except Exception as ex:  # PyMuPDF raises many unrelated types for a damaged file
        raise HTTPException(400, BAD_IMAGE) from ex


def _pdf(content: bytes) -> Document:
    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
    except Exception as ex:
        raise HTTPException(400, BAD_PDF) from ex
    with doc:
        if doc.needs_pass:
            raise HTTPException(400, "The PDF is password-protected. Remove the password and upload it again.")
        if not doc.page_count:
            raise HTTPException(400, "The PDF has no pages")
        if doc.page_count > MAX_PAGES:
            raise HTTPException(
                400, f"The PDF has {doc.page_count} pages and at most {MAX_PAGES} can be read at once. Please split it."
            )
        pages = [image for number in range(1, doc.page_count + 1) if (image := _pdf_page(doc, number))]
        if not pages:
            raise HTTPException(400, NO_PAGE)
        return Document(doc.page_count, pages)


def _pdf_page(doc: pymupdf.Document, number: int) -> PageImage | None:
    """None when the page is damaged, so the caller reports it as unread instead of losing the other pages."""
    try:
        page = doc[number - 1]
        _refuse_huge(page)
        pymupdf.TOOLS.reset_mupdf_warnings()
        image = _draw(page, number, PDF_PAGE_SIDE)
        # MuPDF fills the missing part of a cut-off scan with blank space and carries on. Half a page must not
        # pass for a whole one.
        warnings = pymupdf.TOOLS.mupdf_warnings()
        if "padding truncated image" in warnings or "premature end of file" in warnings:
            raise ValueError("scan is cut off")
        return image
    except Exception as ex:
        logger.warning("PDF page could not be drawn: %s", type(ex).__name__)  # type only: it can quote the document
        return None


def _refuse_huge(page: pymupdf.Page) -> None:
    """A small file can unpack to gigabytes; the stated size is checked before anything is decoded."""
    if any(i["width"] * i["height"] > MAX_PIXELS for i in page.get_image_info()):
        raise HTTPException(400, TOO_LARGE)


def _draw(page: pymupdf.Page, number: int, side: int) -> PageImage:
    scale = side / max(page.rect.width, page.rect.height)
    picture = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    data = picture.tobytes("jpeg", jpg_quality=JPEG_QUALITY)
    return PageImage(number, "image/jpeg", base64.b64encode(data).decode())
