"""LLM access (Emergent integrations) and tolerant JSON parsing of model output."""

import json
import uuid
from typing import Any, Optional

from app.core.config import EMERGENT_LLM_KEY


async def ai_generate(
    system_message: str, prompt: str, image_b64: Optional[str] = None, temperature: Optional[float] = None
) -> str:
    from emergentintegrations.llm.chat import ImageContent, LlmChat, UserMessage

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY, session_id=f"medios-{uuid.uuid4().hex[:8]}", system_message=system_message
    ).with_model("anthropic", "claude-sonnet-4-6")
    if temperature is not None:
        chat = chat.with_params(temperature=temperature)
    kwargs: dict[str, Any] = {"text": prompt}
    if image_b64:
        kwargs["file_contents"] = [ImageContent(image_base64=image_b64)]
    resp = await chat.send_message(UserMessage(**kwargs))
    return resp if isinstance(resp, str) else str(resp)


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
