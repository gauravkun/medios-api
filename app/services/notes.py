"""Writes clinical notes with the provider chosen in NOTES_PROVIDER: Claude, or MedGemma on the owner's own server.

Callers remove the patient's identifiers first (ADR-030), whoever writes, and store NOTES_MODEL with the note.
"""

from __future__ import annotations

from app.core.config import NOTES_PROVIDER
from app.services import medgemma
from app.services.ai import ai_generate


async def write_note(system: str, prompt: str) -> str:
    if NOTES_PROVIDER == "medgemma":
        # Thinking can take minutes and use up the answer's tokens; a note only rewords the facts it is given.
        return await medgemma.ask(system, prompt, think=False)
    return await ai_generate(system, prompt)
