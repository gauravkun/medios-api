"""LLM access through the Anthropic API, and tolerant JSON parsing of model output."""

import base64
import json
from typing import Any, Optional

import anthropic
from fastapi import HTTPException

from app.core.config import ANTHROPIC_API_KEY, LLM_MAX_TOKENS, LLM_MODEL, logger

_client: Optional[anthropic.AsyncAnthropic] = None

# The API needs the real media type; sniff it from magic bytes instead of trusting the upload.
_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def image_media_type(image_b64: str) -> str:
    head = base64.b64decode(image_b64[:32])
    for magic, media in _MAGIC:
        if head.startswith(magic):
            return media
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(status_code=400, detail="Image must be PNG, JPEG, GIF or WebP")


def _get_client() -> anthropic.AsyncAnthropic:
    global _client
    if not ANTHROPIC_API_KEY:
        raise HTTPException(status_code=503, detail="AI service is not configured")
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY, timeout=90.0, max_retries=2)
    return _client


async def ai_generate(
    system_message: str,
    prompt: str,
    image_b64: Optional[str] = None,
    model: Optional[str] = None,
) -> str:
    content: list[dict[str, Any]] = []
    if image_b64:
        source = {"type": "base64", "media_type": image_media_type(image_b64), "data": image_b64}
        content.append({"type": "image", "source": source})
    content.append({"type": "text", "text": prompt})
    kwargs: dict[str, Any] = {
        "model": model or LLM_MODEL,
        "max_tokens": LLM_MAX_TOKENS,
        "system": system_message,
        "messages": [{"role": "user", "content": content}],
    }
    try:
        resp = await _get_client().messages.create(**kwargs)
    except anthropic.APIError as ex:
        # Log the type only: provider messages can echo prompt text, which may hold clinical content.
        logger.warning("AI call failed: %s", type(ex).__name__)
        raise HTTPException(status_code=502, detail="AI service unavailable, please try again") from ex
    if resp.stop_reason != "end_turn":
        # Cut off or refused, although the call itself succeeded: half a clinical document must not look complete.
        logger.warning("AI answer unusable: %s", resp.stop_reason)
        raise HTTPException(status_code=502, detail="The AI answer was incomplete, please try again")
    return "".join(b.text for b in resp.content if b.type == "text")


def parse_json(raw: str):
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
    try:
        return json.loads(text)
    except Exception:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except Exception:
                return None
    return None
