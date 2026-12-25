"""Clinical notes: Claude by default, MedGemma when NOTES_PROVIDER says so. No network, no database, no API keys.

The real routes build the notes; only the provider's HTTP client and the database are stand-ins.
"""

from __future__ import annotations

import asyncio
import json
import os

import httpx
import pytest
from fastapi import HTTPException

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.services import medgemma, notes  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture
def server(monkeypatch):
    """A MedGemma server that answers `reply`; `requests` holds what it was sent."""

    class Server:
        requests: list[dict] = []
        reply = {"choices": [{"message": {"content": "The note."}, "finish_reason": "stop"}]}

    state = Server()
    state.requests = []

    def serve(request: httpx.Request) -> httpx.Response:
        state.requests.append(json.loads(request.content))
        return httpx.Response(200, json=state.reply)

    monkeypatch.setattr(notes, "NOTES_PROVIDER", "medgemma")
    monkeypatch.setattr(medgemma, "MEDGEMMA_BASE_URL", "https://notes.test/v1")
    monkeypatch.setattr(medgemma, "_client", httpx.AsyncClient(transport=httpx.MockTransport(serve)))
    return state


def write() -> str:
    return asyncio.run(notes.write_note("SYSTEM", "FACTS"))


def test_claude_writes_the_notes_by_default(monkeypatch):
    async def claude(system, prompt, **kw):
        return f"{system}/{prompt}/{kw}"

    monkeypatch.setattr(notes, "ai_generate", claude)
    assert notes.NOTES_PROVIDER == "anthropic" and write() == "SYSTEM/FACTS/{}"


def test_medgemma_gets_the_text_and_no_picture(server):
    assert write() == "The note."
    (body,) = server.requests
    assert body["messages"] == [{"role": "system", "content": "SYSTEM"}, {"role": "user", "content": "FACTS"}]
    assert body["model"] == medgemma.MEDGEMMA_MODEL and "mm_processor_kwargs" not in body


def test_medgemma_does_not_think_before_a_note(server):
    """Left on, it spends minutes and most of its tokens on reasoning that nobody reads. Servers use either name."""
    write()
    (body,) = server.requests
    assert body["reasoning_effort"] == "none" and body["chat_template_kwargs"] == {"enable_thinking": False}


@pytest.mark.parametrize(("content", "finish"), [("Half a no", "length"), ("Half a no", "abort"), ("", "stop")])
def test_an_unfinished_or_empty_note_is_an_error(server, content, finish):
    server.reply = {"choices": [{"message": {"content": content}, "finish_reason": finish}]}
    with pytest.raises(HTTPException) as err:
        write()
    assert err.value.status_code == 502
