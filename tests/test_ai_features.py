"""AI features end to end inside the app: real routes and a real MongoDB, with the model call replaced.
Skipped if no MongoDB is running. Uses its own throwaway database and never the server's .env values.
Run: uv run pytest tests/test_ai_features.py -n 0
"""
import importlib.util
import io
import json
import os
import sys
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pymongo import MongoClient
from pymongo.errors import PyMongoError

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import ai_client  # noqa: E402
from clinical import guideline_logic as GL  # noqa: E402

MONGO = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DEMO = {"Authorization": "Bearer medios-demo-session-token-2026"}
DOC = {"Authorization": "Bearer ai-test-doctor"}
SONNET, HAIKU = "claude-sonnet-5-6", "claude-haiku-5-5"


@pytest.fixture(scope="module")
def app():
    mongo = MongoClient(MONGO, serverSelectionTimeoutMS=1500)
    try:
        mongo.admin.command("ping")
    except PyMongoError:
        pytest.skip("no MongoDB running")
    name = f"test_ai_{uuid.uuid4().hex[:8]}"
    keep = {k: os.environ.get(k) for k in ("MONGO_URL", "DB_NAME", "EMERGENT_LLM_KEY")}
    os.environ.update(MONGO_URL=MONGO, DB_NAME=name, EMERGENT_LLM_KEY="")
    try:  # a private copy of the server module, so its database can never be the real one
        spec = importlib.util.spec_from_file_location("server_under_test", os.path.join(ROOT, "server.py"))
        server = importlib.util.module_from_spec(spec)
        sys.modules["server_under_test"] = server
        spec.loader.exec_module(server)
    finally:
        for k, v in keep.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    assert server.db.name == name
    db = mongo[name]
    db.users.insert_one({"user_id": "doc1", "email": "doc@example.com", "name": "Dr Test", "role": "Doctor"})
    db.user_sessions.insert_one({"session_token": "ai-test-doctor", "user_id": "doc1",
                                 "expires_at": "2099-01-01T00:00:00+00:00"})
    with TestClient(server.app) as client:
        yield client, server, db
    mongo.drop_database(name)
    sys.modules.pop("server_under_test", None)


@pytest.fixture
def model(monkeypatch):
    """Replaces the Claude call. .replies: a value or exception for every call, or a list used in turn."""
    class Fake:
        replies = "Generated text."
        calls = []

    fake = Fake()
    fake.calls = []

    async def ask(model, system, content, max_tokens):
        fake.calls.append((model, content))
        r = fake.replies.pop(0) if isinstance(fake.replies, list) else fake.replies
        if isinstance(r, Exception):
            raise r
        return ai_client.AIReply(r, model)

    for k in ("AI_NOTES_BASE_URL", "AI_NOTES_MODEL", "AI_CLINICAL_MODEL", "AI_ALLOW_DEMO"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(ai_client, "_ask_claude", ask)
    return fake


@pytest.fixture(autouse=True)
def fresh_limits(app):
    app[1]._burst_hits.clear()


def png():
    buf = io.BytesIO()
    Image.new("RGB", (80, 40), "white").save(buf, "PNG")
    return buf.getvalue()


def upload(client, data=None, name="ecg.png", mime="image/png", who=DOC):
    r = client.post("/api/upload", headers=who, files={"file": (name, data or png(), mime)})
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture
def encounter(app):
    client, _, _ = app
    p = client.post("/api/patients", headers=DOC, json={"first_name": "Asha", "last_name": "Rao", "age": 50, "sex": "Female"}).json()
    e = client.post("/api/encounters", headers=DOC, json={"patient_id": p["id"], "department": "General Medicine",
                                                          "encounter_type": "OPD"}).json()
    client.put(f"/api/encounters/{e['id']}", headers=DOC, json={"vitals": {"pulse": 90}})
    client.patch(f"/api/encounters/{e['id']}", headers=DOC, json={"vitals": {"pulse": 90}})
    return p["id"], e["id"]


ECG = {"rhythm": "Atrial fibrillation", "confidence": "MODERATE", "quality": {"grade": "GOOD"},
       "ischemia": {"st_elevation_leads": []}, "limitations": [], "urgent_flags": []}


# ---------------- files ----------------
def test_upload_and_download_without_emergent(app):
    client, _, _ = app
    data = png()
    r = client.get(f"/api/files/{upload(client, data)}", headers=DOC)
    assert r.status_code == 200 and r.content == data and r.headers["content-type"] == "image/png"


def test_file_that_is_gone_is_404(app):
    client, _, db = app
    aid = upload(client)
    db.attachments.update_one({"id": aid}, {"$set": {"storage_path": "medios/uploads/old.png"}})
    r = client.get(f"/api/files/{aid}", headers=DOC)
    assert r.status_code == 404 and "no longer available" in r.json()["detail"]


@pytest.mark.parametrize("answer,status,words", [(404, 404, "no longer available"), (500, 503, "try again later")])
def test_old_file_errors_are_told_apart(app, monkeypatch, answer, status, words):
    client, server, db = app

    class Reply:
        status_code = answer

        def raise_for_status(self):
            raise server.requests.HTTPError(str(answer))

    monkeypatch.setattr(server, "init_storage", lambda: "key")
    monkeypatch.setattr(server.requests, "get", lambda *a, **k: Reply())
    monkeypatch.setattr(server.files, "_legacy_get", server._emergent_get)
    aid = upload(client)
    db.attachments.update_one({"id": aid}, {"$set": {"storage_path": "medios/uploads/old.png"}})
    r = client.get(f"/api/files/{aid}", headers=DOC)
    assert r.status_code == status and words in r.json()["detail"]


# ---------------- notes ----------------
@pytest.mark.parametrize("kind", ["hopi", "full_history", "progress_note", "discharge_summary", "examination"])
def test_notes_use_the_notes_model(app, model, encounter, kind):
    client, _, _ = app
    r = client.post("/api/documents/generate", headers=DOC, json={"encounter_id": encounter[1], "doc_type": kind})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["content"] == "Generated text." and d["ai_generated"] is True
    assert d["provenance"]["model"] == HAIKU and d["provenance"]["generated_by"] == "AI_GENERATION"
    assert [c[0] for c in model.calls] == [HAIKU]


def test_note_without_ai_is_not_marked_ai(app, model, encounter):
    client, _, _ = app
    d = client.post("/api/documents/generate", headers=DOC,
                    json={"encounter_id": encounter[1], "doc_type": "chief_complaints"}).json()
    assert d["ai_generated"] is False and d["provenance"]["model"] is None and not model.calls


def test_cut_off_note_is_not_saved(app, model, encounter):
    client, _, db = app
    model.replies = ai_client.AIIncomplete()
    before = db.documents.count_documents({})
    r = client.post("/api/documents/generate", headers=DOC, json={"encounter_id": encounter[1], "doc_type": "discharge_summary"})
    assert r.status_code == 502 and "cut off" in r.json()["detail"]
    assert db.documents.count_documents({}) == before


def test_history_summary_falls_back_with_the_reason(app, model):
    client, _, _ = app
    p = client.post("/api/patients", headers=DOC, json={"first_name": "Asha", "age": 50, "sex": "Female"}).json()
    enc = client.post("/api/clinical/encounters", headers=DOC,
                      json={"patient_id": p["id"], "complaints": [{"free_text": "Headache"}]})
    assert enc.status_code in (200, 201), enc.text
    url = f"/api/clinical/encounters/{enc.json()['id']}/history-summary"
    ok = client.post(url, headers=DOC, json={"use_ai": True}).json()
    assert ok["hpi_ai_text"] == "Generated text." and ok["ai_model"] == HAIKU and ok["ai_error"] is None
    model.replies = ai_client.AIBusy()
    bad = client.post(url, headers=DOC, json={"use_ai": True}).json()
    assert bad["hpi_ai_text"] is None and bad["hpi_deterministic"] and bad["ai_model"] is None
    assert "deterministic summary shown" in bad["ai_error"] and "busy" in bad["ai_error"]


# ---------------- ECG and prescriptions ----------------
def analyse(client, who=DOC, **kw):
    return client.post("/api/ecg/analyze", headers=who, json={"attachment_id": upload(client, who=who, **kw), "patient_id": "p1"})


def test_ecg_is_read_three_times_by_sonnet(app, model):
    client, _, _ = app
    model.replies = json.dumps(ECG)
    s = analyse(client)
    assert s.status_code == 200, s.text
    s = s.json()
    assert [c[0] for c in model.calls] == [SONNET] * 3
    assert s["consensus"]["passes"] == 3 and s["ai_interpretation"]["rhythm"] == "Atrial fibrillation"
    assert s["model"] == SONNET and s["provenance"]["model"] == SONNET


def test_ecg_survives_one_failed_read(app, model):
    client, _, _ = app
    model.replies = [json.dumps(ECG), ai_client.AIBusy(), json.dumps(ECG)]
    assert analyse(client).json()["consensus"]["passes"] == 2


def test_ecg_outage_is_not_saved_as_a_bad_photo(app, model):
    client, _, db = app
    model.replies = ai_client.AIBusy()
    before = db.ecg_studies.count_documents({})
    r = analyse(client)
    assert r.status_code == 503 and "busy" in r.json()["detail"]
    assert db.ecg_studies.count_documents({}) == before


def test_ecg_with_unusable_answers_is_non_diagnostic(app, model):
    client, _, _ = app
    model.replies = "I cannot read this."
    s = analyse(client).json()
    assert s["ai_interpretation"]["quality"]["grade"] == "NON_DIAGNOSTIC" and s["consensus"]["passes"] == 0


def test_mislabelled_iphone_photo_is_explained(app, model):
    client, _, _ = app
    r = analyse(client, data=b"\x00\x00\x00\x18ftypheic" + b"\x00" * 100, name="ecg.jpg", mime="image/jpeg")
    assert r.status_code == 400 and "JPG or PNG" in r.json()["detail"] and not model.calls


def test_ecg_compare_uses_sonnet(app, model):
    client, _, _ = app
    model.replies = json.dumps(ECG)
    analyse(client)
    eid = analyse(client).json()["id"]
    model.replies = json.dumps({"changes": ["New AF"], "summary": "Changed"})
    r = client.post(f"/api/ecg/{eid}/compare", headers=DOC).json()
    assert r["available"] is True and r["summary"] == "Changed" and model.calls[-1][0] == SONNET


def test_prescription_photo(app, model):
    client, _, _ = app
    model.replies = '```json\n[{"generic_name": "Paracetamol", "strength": "500 mg"}]\n```'
    r = client.post("/api/medications/extract", headers=DOC, json={"attachment_id": upload(client)}).json()
    assert r["medications"][0]["generic_name"] == "Paracetamol" and r["medications"][0]["source"] == "AI_OCR"
    assert model.calls[0][0] == SONNET and model.calls[0][1][0]["type"] == "image"


@pytest.mark.parametrize("reply,names", [
    ('Here are the medicines I can read:\n\n[{"generic_name": "Warfarin"}]', ["Warfarin"]), ("[]", []),
    ('[{"generic_name": "A"}, {"generic_name": "B"}]\nPlease verify [handwriting].', ["A", "B"])])
def test_prescription_reply_with_extra_words(app, model, reply, names):
    client, _, _ = app
    model.replies = reply
    r = client.post("/api/medications/extract", headers=DOC, json={"attachment_id": upload(client)})
    assert r.status_code == 200 and [m["generic_name"] for m in r.json()["medications"]] == names


def test_unreadable_prescription_reply_is_not_shown_as_no_medicines(app, model, caplog):
    client, _, _ = app
    model.replies = "The prescription lists Warfarin 5 mg daily."
    r = client.post("/api/medications/extract", headers=DOC, json={"attachment_id": upload(client)})
    assert r.status_code == 502 and "medicines" in r.json()["detail"]
    assert "Warfarin" not in caplog.text


# ---------------- guidelines ----------------
def test_guideline_logic_reads_the_reply(model):
    import asyncio
    quote = "duration of 7 to 10 days is adequate"
    model.replies = json.dumps({"covered": True, "duration": [{"text": "7-10 days", "page": 5, "quote": quote}]})
    out = asyncio.run(GL.extract(ai_client.ask_clinical, next(iter(GL.SYNDROMES)), {5: f"Treatment {quote} for most."}, [5], "Doc"))
    assert out["fields"]["duration"][0]["quote"] == quote and model.calls[0][0] == SONNET


def scan(pages):
    import fitz
    pdf = fitz.open()
    for _ in range(pages):
        page = pdf.new_page()
        page.insert_image(page.rect, stream=png())
    return pdf.tobytes()


def test_interrupted_scan_is_not_saved_as_finished():
    import asyncio
    from clinical import knowledge_ingest as KI
    replies = ["Page one text", "Page two text", ai_client.AIBusy()]

    async def ocr(_png):
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    with pytest.raises(KI.IngestError, match="busy"):
        asyncio.run(KI.extract(".pdf", scan(5), ocr))
    assert not replies  # and it stops there instead of paying for the remaining pages


def test_one_unreadable_page_does_not_lose_the_document():
    import asyncio
    from clinical import knowledge_ingest as KI
    replies = ["Page one text", ai_client.AIDeclined(), "Page three text"]

    async def ocr(_png):
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    out = asyncio.run(KI.extract(".pdf", scan(3), ocr))
    assert out["ocr_pages"] == [1, 3] and out["ocr_failed_pages"] == [2]


def test_blank_pages_count_towards_the_page_limit():
    import asyncio
    from clinical import knowledge_ingest as KI
    calls = []

    async def ocr(_png):
        calls.append(1)
        return "[NO TEXT]"

    with pytest.raises(KI.IngestError):
        asyncio.run(KI.extract(".pdf", scan(KI.OCR_MAX_PAGES + 5), ocr))
    assert len(calls) == KI.OCR_MAX_PAGES


def test_unread_scanned_page_says_why():
    import asyncio
    from clinical import knowledge_ingest as KI

    async def no_credit(_png):
        raise ai_client.AINotConfigured("The Anthropic account is out of credit.")

    with pytest.raises(KI.IngestError, match="out of credit"):
        asyncio.run(KI.extract(".pdf", scan(1), no_credit))


# ---------------- who may spend the owner's credit ----------------
def ai_routes(client, who):
    aid = upload(client, who=who)
    enc = client.post("/api/encounters", headers=who, json={"patient_id": client.get("/api/patients", headers=who).json()[0]["id"]}).json()
    return [("/api/documents/generate", {"encounter_id": enc["id"], "doc_type": "hopi"}),
            ("/api/ecg/analyze", {"attachment_id": aid, "patient_id": "p"}), ("/api/ecg/none/compare", {}),
            ("/api/medications/extract", {"attachment_id": aid})]


def test_demo_account_cannot_use_ai(app, model, monkeypatch):
    client, server, _ = app
    for path, body in ai_routes(client, DEMO):
        r = client.post(path, headers=DEMO, json=body)
        assert r.status_code == 403 and "demo account" in r.json()["detail"], path
    assert not model.calls
    monkeypatch.setenv("AI_ALLOW_DEMO", "1")
    path, body = ai_routes(client, DEMO)[0]
    assert client.post(path, headers=DEMO, json=body).status_code == 200


def test_demo_account_cannot_spend_through_guidelines(app, model):
    client, server, db = app
    org = client.post("/api/clinical/orgs", headers=DEMO, json={"name": "Demo Hospital"})
    assert org.status_code == 201, org.text
    db.knowledge_documents.insert_one({"id": "kd1", "org_id": org.json()["id"], "processing_status": "extracted",
                                       "status": "draft", "title": "T"})
    r = client.post("/api/clinical/guidelines/hospital/compare", headers=DEMO, json={"document_id": "kd1"})
    assert r.status_code == 403 and "demo account" in r.json()["detail"]
    demo_id = client.get("/api/auth/me", headers=DEMO).json()["user_id"]
    assert client.portal.call(server.page_reader_for, demo_id) is None
    assert client.portal.call(server.page_reader_for, "doc1") is not None
    assert client.portal.call(server.page_reader_for, None) is None


def test_photo_reading_is_rate_limited(app, model):
    client, _, _ = app
    model.replies = "[]"
    aid = upload(client)
    codes = [client.post("/api/medications/extract", headers=DOC, json={"attachment_id": aid}).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]


def test_scanned_pages_are_limited_per_hour(app, model):
    client, server, _ = app
    read = client.portal.call(server.page_reader_for, "doc1")
    for _ in range(server._MAX_PAGES_PER_HOUR):
        client.portal.call(read, png())
    with pytest.raises(ai_client.AIError, match="last hour"):
        client.portal.call(read, png())
    assert len(model.calls) == server._MAX_PAGES_PER_HOUR


def hospital(client, db, who):
    org = client.get("/api/clinical/orgs/me", headers=who).json().get("org") or client.post(
        "/api/clinical/orgs", headers=who, json={"name": f"Hospital {uuid.uuid4().hex[:6]}"}).json()
    did = uuid.uuid4().hex
    db.knowledge_documents.insert_one({"id": did, "org_id": org["id"], "processing_status": "extracted",
                                       "status": "draft", "title": "T"})
    return did


def test_guideline_compare_cannot_be_multiplied(app, model):
    client, _, db = app
    did, key, url = hospital(client, db, DOC), next(iter(GL.SYNDROMES)), "/api/clinical/guidelines/hospital/compare"
    r = client.post(url, headers=DOC, json={"document_id": did, "syndromes": [key] * 500})
    assert r.status_code == 200 and r.json()["syndromes"] == [key]
    assert client.post(url, headers=DOC, json={"document_id": did, "syndromes": ["nope"]}).status_code == 422
    codes = [client.post(url, headers=DOC, json={"document_id": did, "syndromes": [key]}).status_code for _ in range(2)]
    assert codes == [200, 429]


def test_demo_reviewer_cannot_spend_by_reprocessing(app, model):
    """The check is on who presses the button, not on who uploaded the document."""
    client, server, db = app
    demo_id = client.get("/api/auth/me", headers=DEMO).json()["user_id"]
    path, did = f"medios/knowledge/{uuid.uuid4().hex}.pdf", uuid.uuid4().hex
    server.put_object(path, scan(1), "application/pdf")
    src = db.evidence_sources.find_one({})
    db.knowledge_documents.insert_one({"id": did, "source_id": src["id"], "source_key": src["key"], "title": "T", "ext": ".pdf",
                                       "storage_path": path, "status": "draft", "processing_status": "failed", "created_by": "doc1"})
    db.users.update_one({"user_id": demo_id}, {"$set": {"knowledge_reviewer": True}})
    try:
        assert client.post(f"/api/clinical/knowledge/documents/{did}/process", headers=DEMO).status_code == 200
        import time
        for _ in range(50):
            if db.knowledge_documents.find_one({"id": did})["processing_status"] != "processing":
                break
            time.sleep(0.1)
    finally:
        db.users.update_one({"user_id": demo_id}, {"$unset": {"knowledge_reviewer": ""}})
    assert db.knowledge_documents.find_one({"id": did})["processing_status"] == "failed" and not model.calls
