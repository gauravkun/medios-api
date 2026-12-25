"""LLM access through the Anthropic API, and tolerant JSON parsing of model output."""

import base64
import json
import math
from typing import Any, Optional

import anthropic
from fastapi import HTTPException

from app.core.config import ANTHROPIC_API_KEY, ANTHROPIC_OIDC, LLM_MAX_TOKENS, LLM_MODEL, logger

_client: Optional[anthropic.AsyncAnthropic] = None
# Enough for a model that thinks first to use all of LLM_MAX_TOKENS. A reading that runs out of time is asked, and
# paid for, again.
TIMEOUT_SECONDS = 180.0
# The provider refused this one request (malformed, too large); another request can still succeed.
_ABOUT_THE_REQUEST = (400, 413, 422)

# The API needs the real media type; sniff it from magic bytes instead of trusting the upload.
_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


class AIUnavailable(HTTPException):
    """The service itself failed (no key, refused sign-in, no credit, no connection), so the next request would fail as well: a job of
    many pages must stop instead of counting every remaining page as unreadable."""


def image_media_type(image_b64: str) -> str:
    head = base64.b64decode(image_b64[:32])
    for magic, media in _MAGIC:
        if head.startswith(magic):
            return media
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(status_code=400, detail="Image must be PNG, JPEG, GIF or WebP")


def _sign_in() -> dict[str, Any]:
    """Passed explicitly, so the SDK never picks up a profile or token that happens to be on the machine."""
    if ANTHROPIC_API_KEY:
        return {"api_key": ANTHROPIC_API_KEY}
    if ANTHROPIC_OIDC is None:
        raise AIUnavailable(status_code=503, detail="AI service is not configured")
    oidc = ANTHROPIC_OIDC
    return {
        "credentials": anthropic.WorkloadIdentityCredentials(
            identity_token_provider=anthropic.IdentityTokenFile(oidc.token_file),
            federation_rule_id=oidc.federation_rule_id,
            organization_id=oidc.organization_id,
            service_account_id=oidc.service_account_id,
            workspace_id=oidc.workspace_id,
        )
    }


def _get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(**_sign_in(), timeout=TIMEOUT_SECONDS, max_retries=2)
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
    except anthropic.AnthropicError as ex:  # also a refused OIDC sign-in, which is not an APIError
        # Type and status only: provider messages can echo prompt text, which may hold clinical content.
        logger.warning("AI call failed: %s (status %s)", type(ex).__name__, getattr(ex, "status_code", None))
        about_the_request = isinstance(ex, anthropic.APIStatusError) and ex.status_code in _ABOUT_THE_REQUEST
        error = HTTPException if about_the_request else AIUnavailable
        raise error(status_code=502, detail="AI service unavailable, please try again") from ex
    if resp.stop_reason != "end_turn":
        # Cut off or refused, although the call itself succeeded: half a clinical document must not look complete.
        logger.warning("AI answer unusable: %s", resp.stop_reason)
        raise HTTPException(status_code=502, detail="The AI answer was incomplete, please try again")
    return "".join(b.text for b in resp.content if b.type == "text")


def _finite(digits: str) -> Optional[float]:
    value = float(digits)
    return value if math.isfinite(value) else None


def _storable(digits: str) -> Optional[int]:
    return int(digits) if len(digits) < 19 else None  # MongoDB holds 64-bit integers


def parse_json(raw: str, as_printed: bool = False):
    """None when there is no JSON in the answer. NaN and numbers too large to store become null: they can be neither
    saved nor sent. `as_printed` keeps numbers as the text the model wrote, so 13.50 does not turn into 13.5."""

    def read(part: str) -> Any:
        real, whole = (str, str) if as_printed else (_finite, _storable)
        return json.loads(part, parse_float=real, parse_int=whole, parse_constant=lambda _: None)

    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
    try:
        return read(text)
    except Exception:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return read(text[start : end + 1])
            except Exception:
                return None
    return None
