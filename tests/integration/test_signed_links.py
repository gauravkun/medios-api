"""Integration tests (live API + Mongo): signed download links for the PDF route.

Documents are inserted straight into Mongo, so no AI service is needed. The file route shares the
same helpers; its link endpoint and failure paths are covered here, the download itself needs object storage.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["EXPO_PUBLIC_BACKEND_URL"].rstrip("/")
AUTH = {"Authorization": "Bearer medios-demo-session-token-2026"}


@pytest.fixture(scope="module")
def mdb():
    c = MongoClient(os.environ["MONGO_URL"])
    yield c[os.environ["DB_NAME"]]
    c.close()


@pytest.fixture(scope="module")
def doc(mdb):
    pid = requests.get(f"{BASE_URL}/api/patients", headers=AUTH, timeout=30).json()[0]["id"]
    owner = mdb.users.find_one({"email": "demo@medios.app"})["user_id"]
    did = f"sl-{uuid.uuid4()}"
    mdb.documents.insert_one(
        {
            "id": did,
            "owner_id": owner,
            "patient_id": pid,
            "title": "Signed link test",
            "type": "note",
            "content": "hello",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    yield did
    mdb.documents.delete_one({"id": did})


@pytest.fixture(scope="module")
def other_headers(mdb):
    uid, tok = f"user_sl_{uuid.uuid4().hex[:8]}", f"sl-token-{uuid.uuid4()}"
    mdb.users.insert_one({"user_id": uid, "email": f"{uid}@example.test", "name": "Other", "role": "Doctor"})
    mdb.user_sessions.insert_one(
        {"session_token": tok, "user_id": uid, "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)}
    )
    yield {"Authorization": f"Bearer {tok}"}
    mdb.users.delete_one({"user_id": uid})
    mdb.user_sessions.delete_one({"session_token": tok})


def _link(doc, headers=AUTH):
    return requests.post(f"{BASE_URL}/api/documents/{doc}/pdf-link", headers=headers, timeout=30)


def _with(url, **changes):
    u = urlparse(url)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    q.update(changes)
    return f"{BASE_URL}{u.path}?" + "&".join(f"{k}={v}" for k, v in q.items())


def test_link_then_download_without_any_header(doc):
    r = _link(doc)
    assert r.status_code == 200
    body = r.json()
    assert body["url"].startswith(f"/api/signed/documents/{doc}/pdf?") and body["expires_in"] > 0
    assert "token" not in body["url"]
    d = requests.get(BASE_URL + body["url"], timeout=60)  # no Authorization header
    assert d.status_code == 200 and d.headers["content-type"].startswith("application/pdf")
    assert d.headers.get("referrer-policy") == "no-referrer"


def test_link_requires_sign_in(doc):
    assert requests.post(f"{BASE_URL}/api/documents/{doc}/pdf-link", timeout=30).status_code == 401


def test_other_user_cannot_get_a_link_for_my_document(doc, other_headers):
    assert _link(doc, other_headers).status_code == 404


@pytest.mark.parametrize("change", [{"sig": "A" * 43}, {"exp": "1"}, {"uid": "user_other"}])
def test_tampered_links_are_rejected_with_one_message(doc, change):
    url = _link(doc).json()["url"]
    r = requests.get(_with(url, **change), timeout=30)
    assert r.status_code == 401 and "request a new one" in r.json()["detail"]


def test_link_for_one_document_does_not_open_another_resource(doc):
    url = _link(doc).json()["url"]
    other = urlparse(url).path.replace(doc, "some-other-id")
    r = requests.get(f"{BASE_URL}{other}?{urlparse(url).query}", timeout=30)
    assert r.status_code == 401


def test_missing_parameters_are_rejected(doc):
    assert requests.get(f"{BASE_URL}/api/signed/documents/{doc}/pdf", timeout=30).status_code == 401


def test_file_link_for_unknown_file_is_404(other_headers):
    assert requests.post(f"{BASE_URL}/api/files/nope/link", headers=other_headers, timeout=30).status_code == 404


def test_session_token_in_the_url_no_longer_authenticates():
    token = AUTH["Authorization"].split(" ", 1)[1]
    assert requests.get(f"{BASE_URL}/api/auth/me?token={token}", timeout=30).status_code == 401
    assert requests.get(f"{BASE_URL}/api/auth/me", headers=AUTH, timeout=30).status_code == 200
