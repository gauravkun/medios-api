"""Reads page images with the provider configured for each task (ADR-032).

`anthropic` goes through app/services/ai.py, `medgemma` through app/services/medgemma.py, so moving a task to MedGemma
is a configuration change. Callers treat the returned text as untrusted input.
"""

from __future__ import annotations

import asyncio
from typing import Callable, Literal, Optional

from fastapi import HTTPException

from app.core.config import MEDGEMMA_MODEL, VISION_MODELS, VISION_PROVIDERS
from app.services import medgemma
from app.services.ai import ai_generate
from app.services.pages import Document, PageImage

Task = Literal["prescription", "lab_report", "ecg"]
MAX_PARALLEL = 3


def reader_for(task: Task) -> dict[str, str]:
    """Stored with every reading, so a result can always be traced to the model that produced it."""
    provider = VISION_PROVIDERS[task]
    return {"provider": provider, "model": MEDGEMMA_MODEL if provider == "medgemma" else VISION_MODELS[task]}


async def read_image(task: Task, system: str, prompt: str, image: PageImage, vary: bool = False) -> str:
    """`vary`: the caller compares several readings of one image, so MedGemma must not repeat the same answer.
    Claude has no such setting (its API no longer accepts a temperature) and always varies a little."""
    if VISION_PROVIDERS[task] == "medgemma":
        return await medgemma.ask(system, prompt, image, vary)
    return await ai_generate(system, prompt, image_b64=image.b64, model=VISION_MODELS[task])


async def read_pages[T](
    task: Task, system: str, prompt: str, doc: Document, parse: Callable[[str], Optional[T]]
) -> tuple[dict[int, T], list[int]]:
    """One call per page. Returns what was read by page number, and the pages that failed.

    `parse` returns None for an answer it cannot use. Raises when not a single page was read."""
    slots = asyncio.Semaphore(MAX_PARALLEL)

    async def one(page: PageImage) -> T | HTTPException | None:
        async with slots:
            try:
                return parse(await read_image(task, system, prompt, page))
            except HTTPException as ex:
                return ex

    results = await asyncio.gather(*(one(page) for page in doc.pages))
    read = {
        page.number: result
        for page, result in zip(doc.pages, results, strict=True)
        if result is not None and not isinstance(result, HTTPException)
    }
    if not read:
        for result in results:
            if isinstance(result, HTTPException) and result.status_code == 503:
                raise result  # not configured: trying again will not help
        raise HTTPException(502, "The document could not be read, please try again")
    return read, [number for number in range(1, doc.total + 1) if number not in read]
