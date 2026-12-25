"""Signing in to Anthropic with the host's identity token instead of a stored key (docs/specs/anthropic-oidc.md).

The real SDK runs here against a stand-in on this machine that answers both the token exchange and the AI call."""

import asyncio
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi import HTTPException

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")
from app.core.settings import OidcSignIn  # noqa: E402
from app.services import ai  # noqa: E402

pytestmark = pytest.mark.unit
UNAVAILABLE = (502, "AI service unavailable, please try again")


class Anthropic(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.seen.append((self.path, self.headers.get("authorization"), self.headers.get("x-api-key"), body))
        if self.path == "/v1/oauth/token":
            status = self.server.sign_in_status
            answer = {
                "access_token": f"short-lived-for-{body['assertion']}",
                "expires_in": 3600,
                "token_type": "Bearer",
            }
            if status != 200:
                answer = {"error": "invalid_grant", "error_description": f"refused {body['assertion']}"}
        else:
            status = 200
            answer = {
                "id": "m", "type": "message", "role": "assistant", "model": body["model"], "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "read"}], "usage": {"input_tokens": 1, "output_tokens": 1},
            }  # fmt: skip
        out = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


@pytest.fixture
def host(monkeypatch, tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Anthropic)
    server.seen, server.sign_in_status = [], 200
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.token_file = tmp_path / "anthropic.jwt"
    server.token_file.write_text("host-token\n", encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(ai, "ANTHROPIC_API_KEY", None)
    monkeypatch.setattr(
        ai, "ANTHROPIC_OIDC", OidcSignIn(str(server.token_file), "fdrl_1", "org-1", "svac_1", "wrkspc_1")
    )
    monkeypatch.setattr(ai, "_client", None)
    yield server
    server.shutdown()
    server.server_close()


def ask(times: int = 1) -> list[str]:
    async def go():
        return [await ai.ai_generate("s", "patient John Doe") for _ in range(times)]

    return asyncio.run(go())


def test_the_host_token_is_exchanged_once_and_used_for_every_call(host):
    assert ask(times=2) == ["read", "read"]
    paths = [path for path, *_ in host.seen]
    assert paths == ["/v1/oauth/token", "/v1/messages", "/v1/messages"]
    exchange = host.seen[0][3]
    assert exchange["assertion"] == "host-token"
    assert (exchange["federation_rule_id"], exchange["organization_id"]) == ("fdrl_1", "org-1")
    assert (exchange["service_account_id"], exchange["workspace_id"]) == ("svac_1", "wrkspc_1")
    assert {(bearer, key) for _, bearer, key, _ in host.seen[1:]} == {("Bearer short-lived-for-host-token", None)}


def test_a_stored_key_wins_and_no_token_is_exchanged(host, monkeypatch):
    monkeypatch.setattr(ai, "ANTHROPIC_API_KEY", "test-key")
    assert ask() == ["read"]
    assert [path for path, *_ in host.seen] == ["/v1/messages"]


@pytest.mark.parametrize("status", [400, 401, 403, 500])
def test_a_refused_sign_in_is_a_clear_error_and_stops_a_long_job(host, caplog, status):
    host.sign_in_status = status
    with pytest.raises(HTTPException) as e:
        ask()
    assert (e.value.status_code, e.value.detail) == UNAVAILABLE and isinstance(e.value, ai.AIUnavailable)
    assert "/v1/messages" not in [path for path, *_ in host.seen]  # nothing about the patient was sent
    assert f"WorkloadIdentityError (status {status})" in caplog.text  # tells the owner where to look
    assert "host-token" not in caplog.text and "John" not in caplog.text


@pytest.mark.parametrize("content", [None, ""])
def test_a_missing_or_empty_token_file_is_a_clear_error(host, caplog, content):
    host.token_file.unlink()
    if content is not None:
        host.token_file.write_text(content, encoding="utf-8")
    with pytest.raises(HTTPException) as e:
        ask()
    assert (e.value.status_code, e.value.detail) == UNAVAILABLE and isinstance(e.value, ai.AIUnavailable)
    assert "IdentityTokenFileError" in caplog.text and host.seen == []


def test_neither_a_key_nor_a_sign_in_is_not_configured(host, monkeypatch):
    monkeypatch.setattr(ai, "ANTHROPIC_OIDC", None)
    with pytest.raises(HTTPException) as e:
        ask()
    assert (e.value.status_code, e.value.detail) == (503, "AI service is not configured")
