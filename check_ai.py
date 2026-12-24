"""Checks that this server's AI settings work, using one short note and one small made-up image (no patient data).
Costs well under one US cent on the default models.

    uv run python check_ai.py
"""
import asyncio
import io
import sys
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

import ai_client

CODE = "MEDIOS 42"


def picture() -> bytes:
    img = Image.new("RGB", (600, 200), "white")
    ImageDraw.Draw(img).text((60, 60), CODE, fill="black", font=ImageFont.load_default(72))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


async def check(label: str, call, good) -> bool:
    try:
        reply = await call
    except ai_client.AIError as ex:
        print(f"FAILED  {label}: {ex.detail}")
        return False
    if not good(reply.text):
        print(f"FAILED  {label}: {reply.model} answered, but not as expected: {reply.text[:120]!r}")
        return False
    print(f"OK      {label}: answered by {reply.model}")
    return True


async def main() -> int:
    where = ai_client.notes_server() or "Anthropic"
    print(f"Notes model:    {ai_client.notes_model()} ({where})\nClinical model: {ai_client.clinical_model()} (Anthropic)\n")
    results = [
        await check("Written notes", ai_client.write_note(
            "You write clinical notes using only the facts given. Plain text only.",
            "Write one sentence: adult patient, fever for 3 days."), lambda t: "fever" in t.lower()),
        await check("Photo reading", ai_client.ask_clinical(
            "You transcribe images.", "What text is in this image? Reply with the text only.", image=picture()),
            lambda t: CODE in t.upper()),
    ]
    return 0 if all(results) else 1


if __name__ == "__main__":
    load_dotenv(Path(__file__).parent / ".env")
    sys.exit(asyncio.run(main()))
