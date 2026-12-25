"""The document reader: provider choice, the MedGemma client and one call per page. No network, no API keys."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.services import medgemma as M  # noqa: E402
from app.services import vision as V  # noqa: E402
from app.services.pages import Document, PageImage  # noqa: E402

pytestmark = pytest.mark.unit
IMAGE = PageImage(1, "image/jpeg", "QUJD")
SECRET_TEXT = "Synthia Testcase takes warfarin"


def answer(content, finish="stop") -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": finish}]}


@pytest.fixture
def medgemma(monkeypatch):
    """MedGemma reads lab reports; `handler` decides what the server answers."""
    state = SimpleNamespace(requests=[], handler=lambda request: httpx.Response(200, json=answer("{}")))

    def serve(request: httpx.Request) -> httpx.Response:
        state.requests.append(request)
        return state.handler(request)

    monkeypatch.setattr(
        V, "VISION_PROVIDERS", {"prescription": "anthropic", "lab_report": "medgemma", "ecg": "anthropic"}
    )
    monkeypatch.setattr(M, "MEDGEMMA_BASE_URL", "https://reader.test/v1")
    monkeypatch.setattr(M, "MEDGEMMA_IMAGE_TOKENS", None)
    monkeypatch.setattr(M, "_client", httpx.AsyncClient(transport=httpx.MockTransport(serve)))
    return state


def read(task="lab_report", **kw) -> str:
    return asyncio.run(V.read_image(task, "SYSTEM", "PROMPT", IMAGE, **kw))


# --- MedGemma ------------------------------------------------------------------------------------------------
def test_request_shape(medgemma):
    medgemma.handler = lambda request: httpx.Response(200, json=answer("the text"))
    assert read() == "the text"
    request = medgemma.requests[0]
    body = json.loads(request.content)
    assert str(request.url) == "https://reader.test/v1/chat/completions"
    assert body["model"] == M.MEDGEMMA_MODEL and body["temperature"] == 0 and body["max_tokens"] == M.LLM_MAX_TOKENS
    assert "mm_processor_kwargs" not in body  # servers other than vLLM may reject it
    assert body["messages"] == [
        {"role": "system", "content": "SYSTEM"},
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}},
                {"type": "text", "text": "PROMPT"},
            ],
        },
    ]


def test_image_tokens_are_sent_when_set(medgemma, monkeypatch):
    monkeypatch.setattr(M, "MEDGEMMA_IMAGE_TOKENS", 1120)
    read()
    assert json.loads(medgemma.requests[0].content)["mm_processor_kwargs"] == {"max_soft_tokens": 1120}


def test_repeated_readings_are_not_forced_to_be_identical(medgemma):
    read(vary=True)
    assert "temperature" not in json.loads(medgemma.requests[0].content)


def test_api_key_is_a_bearer_token(monkeypatch):
    monkeypatch.setattr(M, "_client", None)
    monkeypatch.setattr(M, "MEDGEMMA_API_KEY", "test-key")
    assert M._get_client().headers["authorization"] == "Bearer test-key"
    monkeypatch.setattr(M, "_client", None)
    monkeypatch.setattr(M, "MEDGEMMA_API_KEY", None)
    assert "authorization" not in M._get_client().headers


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text=SECRET_TEXT),
        httpx.Response(401, text=SECRET_TEXT),
        httpx.Response(302, headers={"location": "https://elsewhere.test"}),
        httpx.Response(200, text=SECRET_TEXT),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [None]}),
        httpx.Response(200, json=answer(None)),
        httpx.Response(200, json=answer('{"results": [', finish="length")),  # cut off: would look like a shorter list
        httpx.Response(200, json=answer('{"results": []}', finish="abort")),  # vLLM: the server gave up half way
        httpx.Response(200, json=answer(" \n")),
    ],
)
def test_bad_answers_are_502_and_never_logged(medgemma, caplog, response):
    medgemma.handler = lambda request: response
    with caplog.at_level(logging.DEBUG), pytest.raises(HTTPException) as err:
        read()
    assert (err.value.status_code, err.value.detail) == (502, M.UNAVAILABLE)
    assert "Synthia" not in caplog.text and "QUJD" not in caplog.text


@pytest.mark.parametrize(
    ("error", "status"), [(httpx.ReadTimeout, 504), (httpx.ConnectTimeout, 504), (httpx.ConnectError, 502)]
)
def test_network_errors(medgemma, error, status):
    def fail(request):
        raise error(SECRET_TEXT)

    medgemma.handler = fail
    with pytest.raises(HTTPException) as err:
        read()
    assert err.value.status_code == status and "Synthia" not in err.value.detail


# --- provider choice -----------------------------------------------------------------------------------------
def test_each_task_uses_its_own_provider_and_model(medgemma, monkeypatch):
    calls = []
    monkeypatch.setattr(V, "VISION_MODELS", {"prescription": "rx-model", "lab_report": "lab-model", "ecg": "ecg-model"})

    async def fake_ai(system, prompt, **kw):
        calls.append((system, prompt, kw))
        return "from claude"

    monkeypatch.setattr(V, "ai_generate", fake_ai)
    assert read("prescription") == "from claude" and read("ecg", vary=True) == "from claude"
    # no temperature: the Anthropic SDK no longer takes one and the call would fail
    assert calls == [("SYSTEM", "PROMPT", {"image_b64": "QUJD", "model": m}) for m in ("rx-model", "ecg-model")]
    assert not medgemma.requests
    assert V.reader_for("lab_report") == {"provider": "medgemma", "model": V.MEDGEMMA_MODEL}
    assert V.reader_for("prescription") == {"provider": "anthropic", "model": "rx-model"}


# --- one call per page ---------------------------------------------------------------------------------------
def document(drawn: list[int], total: int) -> Document:
    return Document(total, [PageImage(n, "image/jpeg", str(n)) for n in drawn])


def read_all(monkeypatch, doc: Document, generate, parse=lambda raw: raw):
    async def fake(task, system, prompt, image, vary=False):
        return await generate(image.number)

    monkeypatch.setattr(V, "read_image", fake)
    return asyncio.run(V.read_pages("lab_report", "s", "p", doc, parse))


def test_failed_pages_are_listed_never_silently_missing(monkeypatch):
    async def generate(n):
        if n == 2:
            raise HTTPException(504, "slow")
        return None if n == 4 else f"page {n}"

    # page 2 timed out, page 3 could not be drawn, page 4 gave an unusable answer
    read_pages, failed = read_all(monkeypatch, document([1, 2, 4, 5], total=5), generate)
    assert read_pages == {1: "page 1", 5: "page 5"} and failed == [2, 3, 4]


def test_a_page_with_nothing_on_it_is_not_a_failure(monkeypatch):
    async def generate(n):
        return ""

    assert read_all(monkeypatch, document([1], 1), generate, parse=lambda raw: []) == ({1: []}, [])


def test_no_page_read_is_502_or_the_providers_503(monkeypatch):
    async def slow(n):
        raise HTTPException(504, "slow")

    async def not_configured(n):
        raise HTTPException(503, "AI service is not configured")

    async def unusable(n):
        return None

    for generate, status in ((slow, 502), (unusable, 502), (not_configured, 503)):
        with pytest.raises(HTTPException) as err:
            read_all(monkeypatch, document([1, 2], 2), generate)
        assert err.value.status_code == status


def test_at_most_three_calls_at_a_time(monkeypatch):
    running = peak = 0

    async def generate(n):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        return str(n)

    read_pages, failed = read_all(monkeypatch, document(list(range(1, 11)), 10), generate)
    assert len(read_pages) == 10 and not failed and peak == V.MAX_PARALLEL == 3
