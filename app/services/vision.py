"""Reads page images with the provider configured for each task (ADR-032).

`anthropic` goes through app/services/ai.py. `medgemma` is any OpenAI-compatible server (vLLM, Ollama), so moving a
task to MedGemma is a configuration change. Callers treat the returned text as untrusted input.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Literal, Optional

import httpx
from fastapi import HTTPException

from app.core.config import (
    LLM_MAX_TOKENS,
    LLM_MODEL,
    MEDGEMMA_API_KEY,
    MEDGEMMA_BASE_URL,
    MEDGEMMA_IMAGE_TOKENS,
    MEDGEMMA_MODEL,
    MEDGEMMA_TIMEOUT_SECONDS,
    VISION_PROVIDERS,
    logger,
)
from app.services.ai import ai_generate
from app.services.pages import Document, PageImage

Task = Literal["prescription", "lab_report", "ecg"]
MAX_PARALLEL = 3
UNAVAILABLE = "AI service unavailable, please try again"

_client: Optional[httpx.AsyncClient] = None


def reader_for(task: Task) -> dict[str, str]:
    """Stored with every reading, so a result can always be traced to the model that produced it."""
    provider = VISION_PROVIDERS[task]
    return {"provider": provider, "model": MEDGEMMA_MODEL if provider == "medgemma" else LLM_MODEL}


async def read_image(task: Task, system: str, prompt: str, image: PageImage, vary: bool = False) -> str:
    """`vary`: the caller compares several readings of one image, so MedGemma must not repeat the same answer.
    Claude has no such setting (its API no longer accepts a temperature) and always varies a little."""
    if VISION_PROVIDERS[task] == "medgemma":
        return await _medgemma(system, prompt, image, vary)
    return await ai_generate(system, prompt, image_b64=image.b64)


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


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        headers = {"Authorization": f"Bearer {MEDGEMMA_API_KEY}"} if MEDGEMMA_API_KEY else {}
        _client = httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(MEDGEMMA_TIMEOUT_SECONDS, connect=10))
    return _client


async def _medgemma(system: str, prompt: str, image: PageImage, vary: bool) -> str:
    picture = {"type": "image_url", "image_url": {"url": f"data:{image.media_type};base64,{image.b64}"}}
    body: dict[str, Any] = {
        "model": MEDGEMMA_MODEL,
        "max_tokens": LLM_MAX_TOKENS,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": [picture, {"type": "text", "text": prompt}]},  # model card: image first
        ],
    }
    if not vary:
        body["temperature"] = 0
    if MEDGEMMA_IMAGE_TOKENS:
        body["mm_processor_kwargs"] = {"max_soft_tokens": MEDGEMMA_IMAGE_TOKENS}  # vLLM's name for it
    try:
        response = await _get_client().post(f"{MEDGEMMA_BASE_URL}/chat/completions", json=body)
        response.raise_for_status()
        choice = response.json()["choices"][0]
        text, finished = choice["message"]["content"], choice.get("finish_reason") != "length"
    except httpx.TimeoutException as ex:
        logger.warning("MedGemma call failed: %s", type(ex).__name__)
        raise HTTPException(504, "The reader took too long, please try again") from ex
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, LookupError, TypeError, AttributeError) as ex:
        # Type only: an error body can echo the request.
        logger.warning("MedGemma call failed: %s", type(ex).__name__)
        raise HTTPException(502, UNAVAILABLE) from ex
    if not isinstance(text, str) or not finished:  # a cut-off answer could look like a complete, shorter list
        logger.warning("MedGemma answer was empty or cut off")
        raise HTTPException(502, UNAVAILABLE)
    return text
