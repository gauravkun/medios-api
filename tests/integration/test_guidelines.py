"""Guideline logic (ICMR chief + hospital overlay) tests. Synthetic data; AI not called (diff sets inserted directly).
Run: cd medios-api && python -m pytest tests/test_guidelines.py -q -n 0
"""

import os
import uuid

import requests
from pymongo import MongoClient

from app.clinical import guideline_logic as GL

BASE = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "http://localhost:8001") + "/api/clinical"
DEMO = {"Authorization": "Bearer medios-demo-session-token-2026"}
R1 = {"Authorization": "Bearer medios-test-reviewer1-token"}  # admin of the demo hospital
R2 = {"Authorization": "Bearer medios-test-reviewer2-token"}  # not in any hospital
db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


def test_quote_verification_rejects_fabrication():
    pages = {5: "Treatment duration of 7 to 10 days is adequate for most cases of sepsis."}
    assert GL.verify({"page": 5, "quote": "duration of 7 to 10 days is adequate"}, pages, [5])
    assert not GL.verify({"page": 5, "quote": "duration of 14 days is mandatory"}, pages, [5])
    assert not GL.verify({"page": 9, "quote": "duration of 7 to 10 days is adequate"}, pages, [5])
    assert not GL.verify({"page": 5, "quote": "7 days"}, pages, [5])  # too short to prove anything


def test_apply_overlays_only_accepted_and_keeps_icmr():
    chief = {f: [] for f in GL.FIELDS}
    chief["first_line"] = [{"text": "Drug A", "page": 37, "quote": "q"}]
    out = GL.apply(
        chief,
        [
            {
                "field": "first_line",
                "type": "replace",
                "icmr_index": 0,
                "icmr_text": "Drug A",
                "hospital_text": "Drug B",
                "page": 12,
                "quote": "hq",
            },
            {
                "field": "duration",
                "type": "add",
                "icmr_index": None,
                "hospital_text": "5 days",
                "page": 13,
                "quote": "hq2",
            },
        ],
        {"id": "doc1"},
    )
    assert out["first_line"][0]["text"] == "Drug B" and out["first_line"][0]["origin"] == "hospital"
    assert out["first_line"][0]["replaces_icmr"] == "Drug A"
    assert out["duration"][0]["origin"] == "hospital"
    assert chief["first_line"][0]["text"] == "Drug A"  # chief object untouched


def test_page_picker_respects_range():
    pages = {1: "dengue dengue", 2: "dengue", 50: "dengue dengue dengue"}
    assert GL.pick_pages(pages, ["dengue"], (1, 10)) == [1, 2]


def test_overview_permissions():
    d = requests.get(f"{BASE}/guidelines", headers=DEMO, timeout=30).json()
    assert d["can_review"] is False
    for it in d["items"]:  # non-reviewers only ever see approved chief logic
        assert it["chief"] is None or it["chief"]["status"] == "approved"
    r = requests.get(f"{BASE}/guidelines", headers=R1, timeout=30).json()
    assert r["can_review"] and r["icmr_document"]
    assert requests.post(f"{BASE}/guidelines/chief/generate", headers=DEMO, json={}, timeout=30).status_code == 403
    assert requests.post(f"{BASE}/guidelines/chief/bootstrap", headers=DEMO, timeout=30).status_code == 403


def test_hospital_docs_scoped_to_hospital():
    mine = requests.get(f"{BASE}/guidelines/hospital/documents", headers=R1, timeout=30).json()["items"]
    assert mine and all("storage_path" not in x for x in mine)
    assert requests.get(f"{BASE}/guidelines/hospital/documents", headers=R2, timeout=30).json()["items"] == []
    did = mine[0]["id"]
    assert requests.get(f"{BASE}/knowledge/documents/{did}", headers=R2, timeout=30).status_code == 404
    lst = requests.get(f"{BASE}/knowledge/documents", headers=R2, timeout=30).json()["items"]
    assert all(x["id"] != did for x in lst)
    files = {"file": ("x.txt", b"synthetic hospital guideline text for testing only")}
    assert (
        requests.post(f"{BASE}/guidelines/hospital/documents", headers=R2, files=files, timeout=30).status_code == 403
    )


def test_decide_one_by_one_then_apply():
    org = db.organizations.find_one({"admins": "user_testreviewer01"})
    chief = {
        "id": str(uuid.uuid4()),
        "scope": "chief",
        "org_id": None,
        "syndrome_key": "test_syn",
        "version": 1,
        "status": "awaiting_review",
        "fields": {f: [] for f in GL.FIELDS},
        "created_by": "user_testreviewer01",
        "created_by_kind": "ai_extracted",
    }
    db.guideline_logic.insert_one(dict(chief))
    hdoc = db.knowledge_documents.find_one({"org_id": org["id"]})
    did = str(uuid.uuid4())
    items = [
        {
            "id": str(uuid.uuid4()),
            "field": "duration",
            "type": "add",
            "icmr_index": None,
            "icmr_text": None,
            "icmr_page": None,
            "hospital_text": "TEST synthetic duration",
            "page": 1,
            "quote": "TEST quote one",
            "decision": "pending",
        },
        {
            "id": str(uuid.uuid4()),
            "field": "notes",
            "type": "add",
            "icmr_index": None,
            "icmr_text": None,
            "icmr_page": None,
            "hospital_text": "TEST synthetic note",
            "page": 1,
            "quote": "TEST quote two",
            "decision": "pending",
        },
    ]
    db.guideline_diffs.insert_one(
        {
            "id": did,
            "org_id": org["id"],
            "syndrome_key": "test_syn",
            "title": "TEST",
            "document_id": hdoc["id"],
            "document_title": hdoc["title"],
            "chief_logic_id": chief["id"],
            "chief_version": chief["version"],
            "chief_status": chief["status"],
            "items": items,
            "covered": True,
            "pages_used": [1],
            "dropped_unverified": 0,
            "status": "open",
            "created_at": "2026-01-01",
        }
    )
    try:
        assert requests.get(f"{BASE}/guidelines/differences/{did}", headers=R2, timeout=30).status_code == 404
        assert (
            requests.post(
                f"{BASE}/guidelines/differences/{did}/decide",
                headers=DEMO,
                timeout=30,
                json={"item_id": items[0]["id"], "decision": "accepted"},
            ).status_code
            == 403
        )
        assert (
            requests.post(f"{BASE}/guidelines/differences/{did}/apply", headers=R1, timeout=30).status_code == 409
        )  # pending
        r = requests.post(
            f"{BASE}/guidelines/differences/{did}/decide",
            headers=R1,
            timeout=30,
            json={"item_id": items[0]["id"], "decision": "accepted"},
        )
        assert r.status_code == 200 and r.json()["items"][0]["decided_by"] == "user_testreviewer01"
        requests.post(
            f"{BASE}/guidelines/differences/{did}/decide",
            headers=R1,
            timeout=30,
            json={"item_id": items[1]["id"], "decision": "rejected"},
        )
        assert (
            requests.post(f"{BASE}/guidelines/differences/{did}/apply", headers=R1, timeout=30).status_code == 409
        )  # ICMR not approved
        assert (
            requests.post(f"{BASE}/guidelines/logic/{chief['id']}/approve", headers=R1, json={}, timeout=30).status_code
            == 403
        )  # own generation
        assert (
            requests.post(f"{BASE}/guidelines/logic/{chief['id']}/approve", headers=R2, json={}, timeout=30).status_code
            == 200
        )
        a = requests.post(f"{BASE}/guidelines/differences/{did}/apply", headers=R1, timeout=30).json()
        assert a["accepted"] == 1 and a["rejected"] == 1
        rec = db.guideline_logic.find_one({"id": a["hospital_logic_id"]})
        texts = [i["text"] for i in rec["fields"]["duration"]] + [i["text"] for i in rec["fields"]["notes"]]
        assert "TEST synthetic duration" in texts and "TEST synthetic note" not in texts
        assert db.guideline_logic.find_one({"id": chief["id"]})["fields"] == chief["fields"]  # ICMR never modified
        syn = requests.get(f"{BASE}/guidelines/test_syn", headers=R1, timeout=30)
        assert syn.status_code == 404  # synthetic key not a real syndrome; real flow covered via UI
        assert (
            requests.post(f"{BASE}/guidelines/differences/{did}/apply", headers=R1, timeout=30).status_code == 409
        )  # closed
    finally:
        db.guideline_diffs.delete_one({"id": did})
        db.guideline_logic.delete_many({"difference_set_id": did})
        db.guideline_logic.delete_one({"id": chief["id"]})
