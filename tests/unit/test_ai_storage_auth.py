"""Hermetic tests for the Emergent replacement (docs/specs/remove-emergent.md): AI client, GridFS storage,
Google sign-in. No network, no database, no API keys."""

import asyncio
import base64
import inspect
import os
import pathlib
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from fastapi import HTTPException

pytestmark = pytest.mark.unit

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 20).decode()
WEBP = base64.b64encode(b"RIFF\x00\x00\x00\x00WEBP" + b"0" * 12).decode()
REPO = pathlib.Path(__file__).resolve().parents[2]


class FakeMessages:
    def __init__(self, error=None):
        self.calls, self.error, self.stop_reason = [], error, "end_turn"

    async def create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="text", text="draft "), SimpleNamespace(type="text", text="text")],
        )


@pytest.fixture
def ai(monkeypatch):
    from app.services import ai as mod

    fake = SimpleNamespace(messages=FakeMessages())
    monkeypatch.setattr(mod, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(mod, "_client", fake)
    return mod, fake.messages


# --- AI client ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("data", "media"), [(PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")])
def test_media_type_sniffed_from_bytes(ai, data, media):
    assert ai[0].image_media_type(data) == media


def test_unknown_image_is_rejected_before_any_call(ai):
    mod, msgs = ai
    with pytest.raises(HTTPException) as e:
        mod.image_media_type(base64.b64encode(b"%PDF-1.7" + b"0" * 20).decode())
    assert e.value.status_code == 400 and not msgs.calls


def test_missing_key_is_503_not_500(monkeypatch):
    async def go():
        from app.services import ai as mod

        monkeypatch.setattr(mod, "ANTHROPIC_API_KEY", None)
        monkeypatch.setattr(mod, "_client", None)
        with pytest.raises(HTTPException) as e:
            await mod.ai_generate("sys", "hi")
        assert e.value.status_code == 503 and e.value.detail == "AI service is not configured"
        assert isinstance(e.value, mod.AIUnavailable)

    asyncio.run(go())


def test_request_shape_and_text_joined(ai):
    async def go():
        mod, msgs = ai
        out = await mod.ai_generate("SYSTEM", "PROMPT", image_b64=PNG)
        assert out == "draft text"
        call = msgs.calls[0]
        assert call["model"] == mod.LLM_MODEL and call["system"] == "SYSTEM"
        assert call["max_tokens"] == mod.LLM_MAX_TOKENS
        blocks = call["messages"][0]["content"]
        assert blocks[0]["source"] == {"type": "base64", "media_type": "image/png", "data": PNG}
        assert blocks[1] == {"type": "text", "text": "PROMPT"}

    asyncio.run(go())


def test_the_installed_sdk_accepts_every_argument_and_model_override(ai):
    async def go():
        mod, msgs = ai
        await mod.ai_generate("s", "p", model="other-model")
        accepted = inspect.signature(anthropic.resources.messages.AsyncMessages.create).parameters
        assert set(msgs.calls[0]) <= set(accepted) and msgs.calls[0]["model"] == "other-model"

    asyncio.run(go())


def test_provider_error_becomes_502_without_provider_text(ai):
    async def go():
        mod, msgs = ai
        msgs.error = anthropic.APIConnectionError(request=httpx.Request("POST", "http://x"))
        with pytest.raises(HTTPException) as e:
            await mod.ai_generate("s", "patient John Doe has chest pain")
        assert e.value.status_code == 502 and "John" not in e.value.detail

    asyncio.run(go())


def failed(status: int) -> anthropic.APIStatusError:
    response = httpx.Response(status, request=httpx.Request("POST", "http://x"))
    return anthropic.APIStatusError("patient John Doe", response=response, body=None)


@pytest.mark.parametrize(
    ("error", "stops"),
    [
        (anthropic.APIConnectionError(request=httpx.Request("POST", "http://x")), True),
        *((failed(status), True) for status in (401, 402, 403, 404, 429, 500, 529)),
        *((failed(status), False) for status in (400, 413, 422)),  # about this request: the next one can succeed
    ],
)
def test_a_service_failure_is_told_apart_from_a_bad_request(ai, error, stops):
    """A job of many pages stops on the first kind and goes on after the second. The doctor sees the same message."""
    mod, msgs = ai
    msgs.error = error
    with pytest.raises(HTTPException) as e:
        asyncio.run(mod.ai_generate("s", "p"))
    assert isinstance(e.value, mod.AIUnavailable) is stops
    assert (e.value.status_code, e.value.detail) == (502, "AI service unavailable, please try again")


def test_a_reading_has_time_to_use_all_its_tokens(monkeypatch):
    """At 90 s a long Sonnet reading was given up on, then asked and paid for twice more."""
    from app.services import ai as mod

    monkeypatch.setattr(mod, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(mod, "_client", None)
    assert mod._get_client().timeout == 180


@pytest.mark.parametrize("reason", ["max_tokens", "refusal", "model_context_window_exceeded"])
def test_a_cut_off_or_refused_answer_is_never_returned_as_complete(ai, reason):
    mod, msgs = ai
    msgs.stop_reason = reason
    with pytest.raises(HTTPException) as e:
        asyncio.run(mod.ai_generate("s", "p"))
    assert e.value.status_code == 502 and not isinstance(e.value, mod.AIUnavailable)


def test_ocr_uses_the_injected_generator():
    async def go():
        from app.clinical.knowledge_ingest import make_ocr

        seen = {}

        async def gen(system, prompt, image_b64=None):
            seen.update(system=system, image=image_b64)
            return "page text"

        assert await make_ocr(gen)("PNGDATA") == "page text" and seen["image"] == "PNGDATA"

    asyncio.run(go())


# --- storage -----------------------------------------------------------------------------------------------
class FakeGridFS:
    def __init__(self):
        self.files = {}

    def put(self, data, filename, content_type):
        self.files[filename] = (data, content_type)

    def get_last_version(self, filename):
        from gridfs.errors import NoFile

        if filename not in self.files:
            raise NoFile(filename)
        data, ct = self.files[filename]
        return SimpleNamespace(read=lambda: data, content_type=ct)


@pytest.fixture
def storage(monkeypatch):
    from app.services import storage as mod

    monkeypatch.setattr(mod, "_fs", FakeGridFS())
    return mod


def test_storage_round_trip_keeps_bytes_and_type(storage):
    assert storage.put_object("medios/uploads/u/a.png", b"abc", "image/png") == {
        "path": "medios/uploads/u/a.png",
        "size": 3,
    }
    assert storage.get_object("medios/uploads/u/a.png") == (b"abc", "image/png")


def test_storage_missing_object_is_a_storage_error(storage):
    with pytest.raises(storage.StorageError):
        storage.get_object("nope")


# --- Google sign-in ----------------------------------------------------------------------------------------
@pytest.fixture
def client(monkeypatch):
    from starlette.testclient import TestClient

    from app.api.routers import auth
    from app.main import app

    monkeypatch.setattr(auth, "GOOGLE_CLIENT_IDS", ["client-id"])

    async def fake_sign_in(email, name, picture):
        return {"session_token": "tok", "user": {"email": email, "name": name}}

    monkeypatch.setattr(auth, "sign_in", fake_sign_in)
    return TestClient(app), auth


TOKEN = {"id_token": "x" * 40}


def test_sign_in_ok(client, monkeypatch):
    c, auth = client
    monkeypatch.setattr(
        auth, "verify_google_token", lambda t: {"email": "a@b.test", "email_verified": True, "name": "A"}
    )
    r = c.post("/api/auth/google", json=TOKEN)
    assert r.status_code == 200 and r.json()["session_token"] == "tok" and r.json()["user"]["email"] == "a@b.test"


def test_rejected_token_is_401(client, monkeypatch):
    c, auth = client

    def bad(t):
        raise auth.InvalidGoogleToken("x")

    monkeypatch.setattr(auth, "verify_google_token", bad)
    r = c.post("/api/auth/google", json=TOKEN)
    assert r.status_code == 401 and r.json()["detail"] == "Invalid Google sign-in"


def test_unverified_email_is_401(client, monkeypatch):
    c, auth = client
    monkeypatch.setattr(auth, "verify_google_token", lambda t: {"email": "a@b.test", "email_verified": False})
    assert c.post("/api/auth/google", json=TOKEN).status_code == 401


def test_not_configured_is_503(client, monkeypatch):
    c, auth = client
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_IDS", [])
    assert c.post("/api/auth/google", json=TOKEN).status_code == 503


def test_unknown_fields_and_short_tokens_are_422(client):
    c, _ = client
    assert c.post("/api/auth/google", json={**TOKEN, "admin": True}).status_code == 422
    assert c.post("/api/auth/google", json={"id_token": "short"}).status_code == 422


def test_old_emergent_session_route_is_gone(client):
    c, _ = client
    assert c.post("/api/auth/session", json={"session_id": "x" * 10}).status_code in (404, 405)


def test_the_verifier_checks_the_audience(monkeypatch):
    from app.services import google_auth

    seen = {}

    def fake_verify(token, request, audience=None):
        seen["aud"] = audience
        return {"email": "a@b.test"}

    monkeypatch.setattr(google_auth.id_token, "verify_oauth2_token", fake_verify)
    monkeypatch.setattr(google_auth, "GOOGLE_CLIENT_IDS", ["web", "ios"])
    assert google_auth.verify_google_token("t")["email"] == "a@b.test" and seen["aud"] == ["web", "ios"]


# --- Emergent is gone --------------------------------------------------------------------------------------
def test_no_emergent_left_in_code_or_config():
    files = [*REPO.glob("app/**/*.py"), REPO / "pyproject.toml", REPO / ".env.example", REPO / "Dockerfile"]
    files += [*REPO.glob(".github/workflows/*.yml")]
    hits = [str(f.relative_to(REPO)) for f in files if "emergent" in f.read_text(encoding="utf-8").lower()]
    assert hits == []
