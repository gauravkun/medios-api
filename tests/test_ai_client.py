"""ai_client: what is sent to the models, and how every kind of failure is reported.
No network and no API key: the HTTP layer is replaced, the real SDK runs on top of it.
Run: uv run pytest tests/test_ai_client.py -n 0
"""
import asyncio
import base64
import io
import json
import os
import sys

import httpx
import httpx2
import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ai_client as ai  # noqa: E402


def sse(blocks, stop="end_turn", model="claude-haiku-5-5"):
    """A Claude streaming reply. blocks = [("thinking"|"text", str), ...]"""
    ev = [("message_start", {"message": {"id": "msg_1", "type": "message", "role": "assistant", "model": model,
                                         "content": [], "stop_reason": None, "stop_sequence": None,
                                         "usage": {"input_tokens": 1, "output_tokens": 1}}})]
    for i, (kind, text) in enumerate(blocks):
        start = {"type": "thinking", "thinking": "", "signature": ""} if kind == "thinking" else {"type": "text", "text": ""}
        delta = ({"type": "signature_delta", "signature": "sig"} if kind == "thinking"
                 else {"type": "text_delta", "text": text})
        ev += [("content_block_start", {"index": i, "content_block": start}),
               ("content_block_delta", {"index": i, "delta": delta}), ("content_block_stop", {"index": i})]
    ev += [("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}}),
           ("message_stop", {})]
    return "".join(f"event: {n}\ndata: {json.dumps({'type': n, **d})}\n\n" for n, d in ev)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "AI_NOTES_MODEL", "AI_CLINICAL_MODEL",
              "AI_NOTES_BASE_URL", "AI_NOTES_API_KEY"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def claude(monkeypatch):
    """Stand-in for api.anthropic.com. Set .reply to a body, or (status, body), or an exception."""
    class Fake:
        reply = sse([("text", "ok")])
        requests = []

    fake = Fake()
    fake.requests = []

    def handler(req):
        fake.requests.append((req, json.loads(req.content)))
        if isinstance(fake.reply, Exception):
            raise fake.reply
        if isinstance(fake.reply, tuple):
            return httpx2.Response(fake.reply[0], json=fake.reply[1])
        return httpx2.Response(200, text=fake.reply, headers={"content-type": "text/event-stream"})

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(ai, "_claude_options", lambda: {
        "max_retries": 0, "http_client": httpx2.AsyncClient(transport=httpx2.MockTransport(handler))})
    return fake


@pytest.fixture
def notes_server(monkeypatch):
    class Fake:
        reply = {"model": "medgemma2", "choices": [{"finish_reason": "stop", "message": {"content": "local note"}}]}
        status = 200
        requests = []

    fake = Fake()
    fake.requests = []

    def handler(req):
        fake.requests.append((req, json.loads(req.content)))
        if fake.status == "down":
            raise httpx.ConnectError("refused")
        if fake.status == "slow":
            raise httpx.ReadTimeout("too slow")
        return httpx.Response(fake.status, json=fake.reply)

    monkeypatch.setenv("AI_NOTES_BASE_URL", "http://notes.local:11434/v1/")
    monkeypatch.setattr(ai, "_notes_transport", lambda: httpx.MockTransport(handler))
    return fake


def run(coro):
    return asyncio.run(coro)


def png(size=(40, 20), color="white", fmt="PNG", **save):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt, **save)
    return buf.getvalue()


# ---------------- what gets sent ----------------
def test_notes_go_to_haiku(claude):
    claude.reply = sse([("thinking", ""), ("text", "Fever for "), ("text", "three days.")])
    r = run(ai.write_note("SYS", "PROMPT"))
    assert r.text == "Fever for three days." and r.model == "claude-haiku-5-5"
    _, body = claude.requests[0]
    assert body["model"] == "claude-haiku-5-5"
    assert body["system"] == "SYS" and body["messages"] == [{"role": "user", "content": "PROMPT"}]
    assert body["output_config"] == {"effort": "medium"}
    assert "fallbacks" not in body  # Haiku has no server-side fallback
    assert not {"temperature", "top_p", "top_k"} & set(body)


def test_clinical_goes_to_sonnet_with_fallback_and_reports_who_answered(claude):
    claude.reply = sse([("text", "{}")], model="claude-sonnet-5-5")
    r = run(ai.ask_clinical("SYS", "PROMPT"))
    assert r.model == "claude-sonnet-5-5"
    req, body = claude.requests[0]
    assert body["model"] == "claude-sonnet-5-6" and body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in req.headers["anthropic-beta"]
    assert not {"temperature", "top_p", "top_k"} & set(body)


def test_models_can_be_changed_by_setting(claude, monkeypatch):
    monkeypatch.setenv("AI_NOTES_MODEL", "claude-sonnet-5-6")
    monkeypatch.setenv("AI_CLINICAL_MODEL", "claude-haiku-5-5")
    run(ai.write_note("s", "p"))
    run(ai.ask_clinical("s", "p"))
    first, second = claude.requests[0][1], claude.requests[1][1]
    assert first["model"] == "claude-sonnet-5-6" and first["fallbacks"] == "default"
    assert second["model"] == "claude-haiku-5-5" and "fallbacks" not in second


def test_image_is_sent_before_the_text(claude):
    data = png()
    run(ai.ask_clinical("s", "read it", image=data))
    img, txt = claude.requests[0][1]["messages"][0]["content"]
    assert img == {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                               "data": base64.b64encode(data).decode()}}
    assert txt == {"type": "text", "text": "read it"}


# ---------------- failures ----------------
def test_no_key(monkeypatch):
    assert not ai.clinical_ready() and not ai.notes_ready()
    for call in (ai.write_note("s", "p"), ai.ask_clinical("s", "p")):
        with pytest.raises(ai.AINotConfigured) as e:
            run(call)
        assert e.value.status == 503 and "not set up" in e.value.detail


@pytest.mark.parametrize("stop,exc", [("refusal", ai.AIDeclined), ("max_tokens", ai.AIIncomplete),
                                      ("model_context_window_exceeded", ai.AIIncomplete)])
def test_unfinished_replies_are_errors(claude, stop, exc):
    claude.reply = sse([("text", "Discharge summary: the patient was")], stop=stop)
    with pytest.raises(exc):
        run(ai.write_note("s", "p"))


def test_empty_reply_is_an_error(claude):
    claude.reply = sse([("thinking", "")])
    with pytest.raises(ai.AIIncomplete):
        run(ai.write_note("s", "p"))


@pytest.mark.parametrize("code,kind,exc,status", [
    (401, "authentication_error", ai.AINotConfigured, 503), (403, "permission_error", ai.AINotConfigured, 503),
    (429, "rate_limit_error", ai.AIBusy, 503), (529, "overloaded_error", ai.AIBusy, 503),
    (500, "api_error", ai.AIUnavailable, 502), (400, "invalid_request_error", ai.AIUnavailable, 502)])
def test_api_errors(claude, code, kind, exc, status):
    claude.reply = (code, {"type": "error", "error": {"type": kind, "message": "secret internals"}})
    with pytest.raises(exc) as e:
        run(ai.write_note("s", "p"))
    assert e.value.status == status and "secret internals" not in e.value.detail


def test_out_of_credit_says_so(claude):
    claude.reply = (400, {"type": "error", "error": {"type": "invalid_request_error",
                                                     "message": "Your credit balance is too low to access the Anthropic API."}})
    with pytest.raises(ai.AINotConfigured) as e:
        run(ai.write_note("s", "p"))
    assert "credit" in e.value.detail.lower()


def test_no_connection(claude):
    claude.reply = httpx2.ConnectError("nope")
    with pytest.raises(ai.AIUnavailable):
        run(ai.write_note("s", "p"))


def test_overload_after_the_reply_started_is_busy(claude):
    err = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    claude.reply = f"event: error\ndata: {json.dumps(err)}\n\n"
    with pytest.raises(ai.AIBusy):
        run(ai.write_note("s", "p"))


@pytest.mark.parametrize("reply", ["", "<html>login</html>", "event: message_start\ndata: {broken\n\n"])
def test_nonsense_from_the_ai_address_is_an_ai_error(claude, reply):
    claude.reply = reply
    with pytest.raises(ai.AIUnavailable):
        run(ai.write_note("s", "p"))


# ---------------- self-hosted notes model ----------------
def test_notes_server_needs_no_anthropic_key(notes_server, monkeypatch):
    monkeypatch.setenv("AI_NOTES_API_KEY", "local-key")
    assert ai.notes_ready() and not ai.clinical_ready()
    r = run(ai.write_note("SYS", "PROMPT"))
    assert r == ai.AIReply("local note", "medgemma2")
    req, body = notes_server.requests[0]
    assert str(req.url) == "http://notes.local:11434/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer local-key"
    assert body["model"] == "medgemma2" and body["stream"] is False
    assert body["messages"] == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "PROMPT"}]


def test_notes_server_is_told_not_to_think_first(notes_server):
    """MedGemma 2 thinks by default, which took minutes on a CPU for a one-line note."""
    run(ai.write_note("sys", "facts"))
    body = notes_server.requests[0][1]
    assert body["reasoning_effort"] == "none" and body["chat_template_kwargs"] == {"enable_thinking": False}


def test_notes_server_request_fits_a_16k_context(notes_server):
    """vLLM refuses a request whose prompt plus max_tokens is larger than the context window."""
    run(ai.write_note("sys", "facts"))
    assert notes_server.requests[0][1]["max_tokens"] <= 4000


def test_the_model_that_really_answered_is_reported(notes_server):
    notes_server.reply = {**notes_server.reply, "model": "llama-3.2-1b"}
    assert run(ai.write_note("s", "p")).model == "llama-3.2-1b"
    del notes_server.reply["model"]
    assert run(ai.write_note("s", "p")).model == "medgemma2"


def test_slow_notes_server_is_reported_as_slow(notes_server):
    notes_server.status = "slow"
    with pytest.raises(ai.AIUnavailable) as e:
        run(ai.write_note("sys", "facts"))
    assert "took too long" in e.value.detail


def test_notes_server_does_not_take_over_images(notes_server, claude):
    run(ai.ask_clinical("s", "p", image=png()))
    assert len(claude.requests) == 1 and not notes_server.requests


@pytest.mark.parametrize("status,reply,exc", [
    ("down", {}, ai.AIUnavailable), (404, {"error": "model not found"}, ai.AIUnavailable), (503, {}, ai.AIBusy),
    (200, {"choices": [{"finish_reason": "length", "message": {"content": "half a no"}}]}, ai.AIIncomplete),
    (200, {"choices": [{"finish_reason": None, "message": {"content": "the patient was"}}]}, ai.AIIncomplete),
    (200, {"choices": [{"finish_reason": "stop", "message": {"content": ""}}]}, ai.AIIncomplete),
    (200, {"unexpected": 1}, ai.AIUnavailable)])
def test_notes_server_failures(notes_server, status, reply, exc):
    notes_server.status, notes_server.reply = status, reply
    with pytest.raises(exc):
        run(ai.write_note("s", "p"))


# ---------------- images ----------------
def test_ordinary_image_is_untouched():
    data = png(fmt="JPEG")
    assert ai.prepare_image(data) == (data, "image/jpeg")


def test_sideways_phone_photo_is_turned_upright():
    img = Image.new("RGB", (60, 30), "white")
    img.paste("red", (0, 0, 10, 30))  # red edge on the left as stored
    exif = Image.Exif()
    exif[0x0112] = 6  # "rotate 90 clockwise to view"
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif, quality=95)
    out, mime = ai.prepare_image(buf.getvalue())
    turned = Image.open(io.BytesIO(out))
    assert mime == "image/jpeg" and turned.size == (30, 60)
    r, g, _ = turned.getpixel((15, 2))
    assert r > 200 and g < 80  # the red edge is now at the top


def test_large_photo_is_scaled_to_the_models_limit():
    out, _ = ai.prepare_image(png((6000, 3000), fmt="JPEG"))
    assert Image.open(io.BytesIO(out)).size == (2576, 1288)


def opened(data):
    out, mime = ai.prepare_image(data)
    return Image.open(io.BytesIO(out)).convert("L"), mime


def saved(img, fmt="PNG", **kw):
    buf = io.BytesIO()
    img.save(buf, fmt, **kw)
    return buf.getvalue()


@pytest.mark.parametrize("size", [(300, 100), (3000, 100)])
def test_dark_ink_on_a_transparent_page_stays_readable(size):
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.paste((0, 0, 0, 255), (0, 0, 50, 100))
    out, mime = opened(saved(img))
    assert mime == "image/png" and out.getpixel((10, 50)) == 0 and out.getpixel((out.width - 5, 50)) == 255


@pytest.mark.parametrize("mode", ["1", "P"])
def test_shrinking_a_black_and_white_scan_keeps_thin_lines(mode):
    img = Image.new("L", (3500, 200), 255)
    xs = range(20, 3500, 53)
    for x in xs:
        img.paste(0, (x, 0, x + 1, 200))  # one-pixel lines, like an ECG trace
    out, _ = opened(saved(img.convert(mode)))
    scale = out.width / 3500
    assert out.width == 2576
    for x in xs:
        at = int(x * scale)
        assert min(out.getpixel((min(max(at + d, 0), out.width - 1), 100)) for d in (-1, 0, 1)) < 200, x


def test_16_bit_scan_does_not_turn_white():
    row = (5000).to_bytes(2, "little") * 1500 + (60000).to_bytes(2, "little") * 1500  # dark half, light half
    img = Image.frombytes("I;16", (3000, 100), row * 100)
    out, _ = opened(saved(img))
    assert out.getpixel((100, 50)) < 40 and out.getpixel((2500, 50)) > 200


def test_phone_jpeg_holding_two_pictures_is_accepted():
    img = Image.new("RGB", (80, 40), "white")
    data = saved(img, "MPO", save_all=True, append_images=[img.resize((40, 20))])
    assert Image.open(io.BytesIO(data)).format == "MPO"
    out, mime = ai.prepare_image(data)
    assert mime == "image/jpeg" and Image.open(io.BytesIO(out)).format == "JPEG" and Image.open(io.BytesIO(out)).size == (80, 40)


def test_photos_are_prepared_off_the_event_loop(claude, monkeypatch):
    import threading
    seen = []
    real = ai.prepare_image
    monkeypatch.setattr(ai, "prepare_image", lambda d: (seen.append(threading.current_thread()), real(d))[1])
    run(ai.ask_clinical("s", "p", image=png()))
    assert seen and seen[0] is not threading.main_thread()


@pytest.mark.parametrize("data", [b"", b"not an image", b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64,
                                  png()[:60]])
def test_unreadable_images_are_the_users_error(data):
    with pytest.raises(ai.BadImage) as e:
        ai.prepare_image(data)
    assert e.value.status == 400 and "JPG or PNG" in e.value.detail
