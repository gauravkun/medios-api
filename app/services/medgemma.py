"""The MedGemma client, for any OpenAI-compatible server (vLLM, Ollama, llama.cpp). Reads images for
app/services/vision.py and writes notes for app/services/notes.py. Callers treat the returned text as untrusted input.
"""

from __future__ import annotations

from typing import Any, Optional

import httpx
from fastapi import HTTPException

from app.core.config import (
    LLM_MAX_TOKENS,
    MEDGEMMA_API_KEY,
    MEDGEMMA_BASE_URL,
    MEDGEMMA_IMAGE_TOKENS,
    MEDGEMMA_MODEL,
    MEDGEMMA_TIMEOUT_SECONDS,
    logger,
)
from app.services.pages import PageImage

UNAVAILABLE = "AI service unavailable, please try again"
# One wish, two names: Ollama and llama.cpp read the first, older vLLM only the second.
NO_THINKING = {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}

_client: Optional[httpx.AsyncClient] = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        headers = {"Authorization": f"Bearer {MEDGEMMA_API_KEY}"} if MEDGEMMA_API_KEY else {}
        _client = httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(MEDGEMMA_TIMEOUT_SECONDS, connect=10))
    return _client


async def ask(
    system: str, prompt: str, image: Optional[PageImage] = None, vary: bool = False, think: bool = True
) -> str:
    """`vary`: do not repeat the same answer. `think=False`: answer at once instead of reasoning first."""
    content: str | list[dict[str, Any]] = prompt
    if image:
        picture = {"type": "image_url", "image_url": {"url": f"data:{image.media_type};base64,{image.b64}"}}
        content = [picture, {"type": "text", "text": prompt}]  # model card: image first
    body: dict[str, Any] = {
        "model": MEDGEMMA_MODEL,
        "max_tokens": LLM_MAX_TOKENS,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
    }
    if not vary:
        body["temperature"] = 0
    if not think:
        body.update(NO_THINKING)
    if image and MEDGEMMA_IMAGE_TOKENS:
        body["mm_processor_kwargs"] = {"max_soft_tokens": MEDGEMMA_IMAGE_TOKENS}  # vLLM's name for it
    try:
        response = await _get_client().post(f"{MEDGEMMA_BASE_URL}/chat/completions", json=body)
        response.raise_for_status()
        choice = response.json()["choices"][0]
        text, finished = choice["message"]["content"], choice.get("finish_reason") == "stop"
    except httpx.TimeoutException as ex:
        logger.warning("MedGemma call failed: %s", type(ex).__name__)
        raise HTTPException(504, "The AI service took too long, please try again") from ex
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, LookupError, TypeError, AttributeError) as ex:
        # Type only: an error body can echo the request.
        logger.warning("MedGemma call failed: %s", type(ex).__name__)
        raise HTTPException(502, UNAVAILABLE) from ex
    if not isinstance(text, str) or not text.strip() or not finished:
        # a cut-off answer could look like a complete, shorter list or note
        logger.warning("MedGemma answer was empty or cut off")
        raise HTTPException(502, UNAVAILABLE)
    return text
