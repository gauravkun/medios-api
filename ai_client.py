"""The only module that talks to an AI model.

- write_note:   written notes. Claude Haiku by default; any self-hosted model (e.g. MedGemma on Ollama, llama.cpp
                or vLLM) when AI_NOTES_BASE_URL is set.
- ask_clinical: ECGs, prescription photos, guidelines and scanned pages. Always Claude Sonnet by default.

Both return the text AND the model that actually answered, or raise an AIError whose .detail is safe to show a
clinician. A reply that was declined, cut off or empty is always an error: half a discharge summary must never be
saved as a finished one.

Settings are read on every call, so tests and the check script need no reload.
"""
from __future__ import annotations
import asyncio
import base64
import io
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import anthropic
import httpx
from PIL import Image, ImageOps

logger = logging.getLogger("medios.ai")

HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-6"
MEDGEMMA = "medgemma2"
EFFORT = "medium"
NOTE_TOKENS = 16000       # includes the model's own thinking
CLINICAL_TOKENS = 32000   # guideline extraction returns long JSON
NOTES_SERVER_TOKENS = 4000  # no thinking there; must fit beside the prompt in a 16K context window
TIMEOUT = 180.0           # seconds; also long enough for a small self-hosted model without a GPU
MAX_EDGE = 2576           # Claude shrinks anything larger, so sending more only costs time
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 100_000_000
IMAGE_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "GIF": "image/gif"}


@dataclass(frozen=True)
class AIReply:
    text: str
    model: str


class AIError(Exception):
    status = 502
    outage = False  # True when the next request would fail too, so a multi-page job should stop
    detail = "The AI service could not complete this request. Please try again."

    def __init__(self, detail: Optional[str] = None):
        self.detail = detail or self.detail
        super().__init__(self.detail)


class AINotConfigured(AIError):
    status = 503
    outage = True
    detail = "AI is not set up on this server. Add ANTHROPIC_API_KEY to the server settings."


class AIBusy(AIError):
    status = 503
    outage = True
    detail = "The AI service is busy. Please wait a moment and try again."


class AIUnavailable(AIError):
    outage = True
    detail = "The AI service could not be reached or returned an error. Please try again."


class AIDeclined(AIError):
    detail = "The AI declined to answer this request."


class AIIncomplete(AIError):
    detail = "The AI reply was cut off or empty. Please try again."


class BadImage(AIError):
    status = 400
    detail = "This photo could not be read. Please upload a JPG or PNG image."


# ---------------- settings ----------------
def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def notes_server() -> str:
    return _env("AI_NOTES_BASE_URL").rstrip("/")


def notes_model() -> str:
    return _env("AI_NOTES_MODEL") or (MEDGEMMA if notes_server() else HAIKU)


def clinical_model() -> str:
    return _env("AI_CLINICAL_MODEL") or SONNET


def clinical_ready() -> bool:
    return bool(_env("ANTHROPIC_API_KEY"))


def notes_ready() -> bool:
    return bool(notes_server()) or clinical_ready()


# ---------------- public calls ----------------
async def write_note(system: str, prompt: str) -> AIReply:
    if notes_server():
        return await _ask_notes_server(system, prompt)
    return await _ask_claude(notes_model(), system, prompt, NOTE_TOKENS)


async def ask_clinical(system: str, prompt: str, image: Optional[bytes] = None) -> AIReply:
    content: Any = prompt
    if image is not None:
        data, media_type = await asyncio.to_thread(prepare_image, image)
        content = [{"type": "image", "source": {"type": "base64", "media_type": media_type,
                                                "data": base64.b64encode(data).decode()}},
                   {"type": "text", "text": prompt}]
    return await _ask_claude(clinical_model(), system, content, CLINICAL_TOKENS)


# ---------------- Claude ----------------
def _claude_options() -> Dict[str, Any]:
    return {}


async def _ask_claude(model: str, system: str, content: Any, max_tokens: int) -> AIReply:
    if not clinical_ready():
        raise AINotConfigured()
    extra: Dict[str, Any] = {}
    if model.startswith("claude-sonnet-5-"):
        # If Anthropic's safety filter wrongly declines, retry on the model it recommends. Haiku has no such option.
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    try:
        async with anthropic.AsyncAnthropic(**{"api_key": _env("ANTHROPIC_API_KEY"), "timeout": TIMEOUT,
                                               **_claude_options()}) as client:
            async with client.beta.messages.stream(
                    model=model, max_tokens=max_tokens, system=system, output_config={"effort": EFFORT},
                    messages=[{"role": "user", "content": content}], **extra) as stream:
                msg = await stream.get_final_message()
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as ex:
        logger.error("Claude rejected the API key (%s)", type(ex).__name__)
        raise AINotConfigured("The AI key was rejected. Check ANTHROPIC_API_KEY in the server settings.") from ex
    except anthropic.RateLimitError as ex:
        raise AIBusy() from ex
    except anthropic.APIStatusError as ex:
        logger.error("Claude error %s, request %s", ex.status_code, ex.request_id)
        if "credit balance" in str(ex.message).lower():
            raise AINotConfigured("The Anthropic account is out of credit. Add credit in the Claude Console.") from ex
        if ex.status_code in (503, 529) or "overloaded_error" in str(ex.body):  # can also arrive mid-reply
            raise AIBusy() from ex
        raise AIUnavailable() from ex
    except Exception as ex:  # connection, timeout, or a reply that is not from Claude (the SDK raises many types)
        logger.error("Claude request failed: %s", type(ex).__name__)
        raise AIUnavailable() from ex
    if msg.stop_reason == "refusal":
        logger.warning("Claude declined a request (%s)", getattr(msg.stop_details, "category", None))
        raise AIDeclined()
    if msg.stop_reason != "end_turn":
        logger.warning("Claude reply stopped early: %s", msg.stop_reason)
        raise AIIncomplete()
    return _reply("".join(b.text for b in msg.content if b.type == "text"), msg.model)


# ---------------- self-hosted notes model ----------------
def _notes_transport() -> Optional[httpx.AsyncBaseTransport]:
    return None


async def _ask_notes_server(system: str, prompt: str) -> AIReply:
    key = _env("AI_NOTES_API_KEY")
    model = notes_model()
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=_notes_transport()) as client:
            res = await client.post(
                f"{notes_server()}/chat/completions", headers={"Authorization": f"Bearer {key}"} if key else {},
                json={"model": model, "stream": False, "max_tokens": NOTES_SERVER_TOKENS,
                      # MedGemma 2 thinks before writing unless told not to: minutes per note without a GPU.
                      # Ollama and llama.cpp read the first switch, vLLM the second.
                      "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]})
        if res.status_code in (429, 503):
            raise AIBusy()
        res.raise_for_status()
        body = res.json()
        choice = body["choices"][0]
        text, finish = choice["message"]["content"], choice.get("finish_reason")
    except httpx.TimeoutException as ex:
        logger.error("notes server took longer than %.0f s", TIMEOUT)
        raise AIUnavailable("The notes AI server took too long to answer. It may need a faster computer or a "
                            "smaller model.") from ex
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as ex:
        status = getattr(getattr(ex, "response", None), "status_code", None)
        logger.error("notes server failed: %s%s", type(ex).__name__, f" {status}" if status else "")
        raise AIUnavailable("The notes AI server could not be reached or returned an error. "
                            "Check AI_NOTES_BASE_URL and AI_NOTES_MODEL.") from ex
    if finish != "stop":
        raise AIIncomplete()
    return _reply(text, body.get("model") or model)


def _reply(text: Optional[str], model: str) -> AIReply:
    text = (text or "").strip()
    if not text:
        raise AIIncomplete()
    return AIReply(text, model)


# ---------------- images ----------------
def prepare_image(data: bytes) -> Tuple[bytes, str]:
    """Return (bytes, media type) ready for Claude. The real format is detected from the bytes, because browsers and
    phones mislabel files. Photos stored sideways are turned upright; oversized ones are scaled down."""
    try:
        img = Image.open(io.BytesIO(data))
        fmt = "JPEG" if img.format == "MPO" else img.format or ""  # MPO: a phone JPEG that also holds a second picture
        if fmt not in IMAGE_TYPES or img.width * img.height > MAX_PIXELS:
            raise BadImage()
        img.load()
        upright = img.getexif().get(0x0112, 1) == 1
        plain = img.format != "MPO" and not img.has_transparency_data
        if upright and plain and max(img.size) <= MAX_EDGE and len(data) <= MAX_IMAGE_BYTES:
            return data, IMAGE_TYPES[fmt]
        img = _on_white(ImageOps.exif_transpose(img))
        img.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        if fmt == "PNG":
            img.save(out, "PNG")
            if out.tell() <= MAX_IMAGE_BYTES:
                return out.getvalue(), "image/png"
            out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=92)
        return out.getvalue(), "image/jpeg"
    except BadImage:
        raise
    except Exception as ex:  # Pillow raises many types for damaged files
        raise BadImage() from ex


def _on_white(img: Image.Image) -> Image.Image:
    """Plain greyscale or colour. Shrinking a 1-bit or palette scan directly drops thin lines such as an ECG trace,
    16-bit scans turn white, and dark ink on a transparent page turns into black on black."""
    if img.mode.startswith("I"):
        return img.convert("I").point(lambda v: v * (1 / 256)).convert("L")
    if img.has_transparency_data:
        img = img.convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")
    return img if img.mode in ("L", "RGB") else img.convert("L" if img.mode == "1" else "RGB")
