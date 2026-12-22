"""Turns an uploaded photo or PDF into page images a vision model can read (ADR-032).

The file type comes from the bytes, never from the upload header. Photos are passed through untouched unless they
are very large or stored sideways; PDF pages are drawn as JPEG images because MedGemma has no PDF input.
"""

from __future__ import annotations

import asyncio
import base64
from concurrent.futures.process import BrokenProcessPool

from fastapi import HTTPException

from app.core.config import logger
from app.services.ai import image_media_type
from app.services.isolated import isolated
from app.services.render import MAX_PAGES, PDF, Document, PageImage, Unreadable, split_pages
from app.services.storage import StorageError, get_object

__all__ = ["MAX_PAGES", "Document", "PageImage", "file_type", "load_pages"]

READ_SECONDS = 60
FAILED = "The file could not be opened. Please upload a photo of it instead."
TOO_SLOW = "The file takes too long to open. Please upload fewer pages, or a photo."
_slots = asyncio.Semaphore(2)  # guideline indexing has its own, so it never holds up a patient's document


async def load_pages(storage_path: str, allow_pdf: bool = True) -> Document:
    """The stored file as page images. 400 with a plain explanation when it cannot be read."""
    try:
        content, _ = await asyncio.to_thread(get_object, storage_path)
    except StorageError as ex:
        raise HTTPException(502, "The file could not be loaded, please try again") from ex
    media_type = file_type(content, allow_pdf)
    try:
        doc = await isolated(_slots, READ_SECONDS, split_pages, content, media_type)
    except Unreadable as ex:
        raise HTTPException(400, str(ex)) from None  # the cause can quote the document
    except (TimeoutError, BrokenProcessPool) as ex:
        logger.warning("File could not be drawn: %s", type(ex).__name__)
        raise HTTPException(400, TOO_SLOW if isinstance(ex, TimeoutError) else FAILED) from None
    if doc.problems:
        logger.warning("PDF pages could not be drawn: %s", ", ".join(doc.problems))
    return doc


def file_type(content: bytes, allow_pdf: bool = True) -> str:
    if not content:
        raise HTTPException(400, "The file is empty")
    try:
        return image_media_type(base64.b64encode(content[:24]).decode())
    except HTTPException as ex:
        if allow_pdf and b"%PDF-" in content[:1024]:  # the PDF format allows bytes before the header
            return PDF
        also = " or a PDF" if allow_pdf else "; a PDF cannot be read here"
        raise HTTPException(400, f"Use an image (JPEG, PNG, WebP or GIF){also}") from ex
