"""Turns an uploaded photo or PDF into page images a vision model can read (ADR-032).

The file type comes from the bytes, never from the upload header. Photos are passed through untouched unless they
are very large or stored sideways; PDF pages are drawn as JPEG images because MedGemma has no PDF input.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator
from concurrent.futures.process import BrokenProcessPool
from contextlib import asynccontextmanager
from weakref import WeakValueDictionary

from fastapi import HTTPException

from app.core.config import logger
from app.services.ai import image_media_type
from app.services.isolated import Busy, isolated
from app.services.render import MAX_PAGES, PDF, Document, PageImage, Unreadable, split_pages
from app.services.storage import StorageError, get_object

__all__ = ["MAX_PAGES", "Document", "PageImage", "file_type", "load_pages"]

READ_SECONDS = 60
WAIT_SECONDS = 75  # longer than READ_SECONDS, so the file behind one that runs out of time is still read
FAILED = "The file could not be opened. Please upload a photo of it instead."
TOO_SLOW = "The file takes too long to open. Please upload fewer pages, or a photo."
OWN_FILE_BUSY = "Your earlier file is still being opened. Please try again in a minute."
BUSY = "The server is busy opening other files. Please try again in a minute."
_slots = asyncio.Semaphore(2)  # guideline indexing has its own, so it never holds up a patient's document
_opening: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()  # an entry goes away with its last user


@asynccontextmanager
async def _one_at_a_time(storage_path: str) -> AsyncIterator[None]:
    """A doctor's files take turns, so one doctor's slow files cannot hold both slots and keep the others waiting."""
    doctor = storage_path.rpartition("/")[0]  # .../uploads/<user id>/<file>, see app/api/routers/files.py
    turn = _opening.setdefault(doctor, asyncio.Lock())
    try:
        await asyncio.wait_for(turn.acquire(), WAIT_SECONDS)
    except TimeoutError:
        raise HTTPException(429, OWN_FILE_BUSY) from None
    try:
        yield
    finally:
        turn.release()


async def load_pages(storage_path: str, allow_pdf: bool = True) -> Document:
    """The stored file as page images. 400 with a plain explanation when it cannot be read, 429 or 503 when its turn
    did not come in time."""
    async with _one_at_a_time(storage_path):  # before the file is loaded: files that wait take no memory
        try:
            content, _ = await asyncio.to_thread(get_object, storage_path)
        except StorageError as ex:
            raise HTTPException(502, "The file could not be loaded, please try again") from ex
        media_type = file_type(content, allow_pdf)
        try:
            doc = await isolated(_slots, READ_SECONDS, split_pages, content, media_type, wait=WAIT_SECONDS)
        except Unreadable as ex:
            raise HTTPException(400, str(ex)) from None  # the cause can quote the document
        except Busy:
            logger.warning("File had to wait too long to be opened")
            raise HTTPException(503, BUSY) from None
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
