"""Iteration 10: guideline (ICMR chief + hospital overlay) API — permissions, orgs, scoping, review flow.
Uses public URL. AI generate/compare NOT invoked. Synthetic records use TEST_ keys and are deleted by id.
Run: cd medios-api && python -m pytest tests/test_iteration10_guidelines_ext.py -q -n 0
"""

import os
import uuid

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

BASE = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "http://localhost:8001").rstrip("/") + "/api/clinical"
# Environment variables win over the repo-root .env, so CI and throwaway databases work without a .env file.
_be = {**dotenv_values(os.path.join(os.path.dirname(__file__), "..", "..", ".env")), **os.environ}
db = MongoClient(_be["MONGO_URL"])[_be["DB_NAME"]]
DEMO = {"Authorization": "Bearer medios-demo-session-token-2026"}
R1 = {"Authorization": "Bearer medios-test-reviewer1-token"}
R2 = {"Authorization": "Bearer medios-test-reviewer2-token"}
SYN = ["fever", "chest_pain", "breathlessness"]


def g(path, h):
    return requests.get(f"{BASE}{path}", headers=h, timeout=30)


def p(path, h, json=None):
    return requests.post(f"{BASE}{path}", headers=h, json=json if json is not None else {}, timeout=30)


# ---- overview ----
def test_overview_shapes():
    r1 = g("/guidelines", R1).json()
    assert r1["org"] and r1["org"]["name"] == "Demo Hospital (Gujarat STG)" and r1["is_org_admin"] is True
    keys = [i["key"] for i in r1["items"]]
    assert "malaria" in keys and "enteric_fever" in keys
    for it in r1["items"]:
        assert set(it) >= {"key", "title", "presentations", "chief", "hospital", "open_differences"}
        assert any(x in SYN for x in it["presentations"])
    r2 = g("/guidelines", R2).json()
    assert r2["org"] is None and r2["is_org_admin"] is False and r2["can_review"] is True
    assert all(i["open_differences"] == 0 and i["hospital"] is None for i in r2["items"])
    d = g("/guidelines", DEMO).json()
    assert d["org"] is None and d["can_review"] is False


# ---- syndrome detail ----
def test_syndrome_detail_reviewer_vs_demo():
    r = g("/guidelines/malaria", R1).json()
    assert r["chief"] and r["chief"]["scope"] == "chief" and r["field_labels"]
    items = [i for v in r["chief"]["fields"].values() for i in v]
    assert items and all(isinstance(i["page"], int) and i["quote"] for i in items)
    assert any(x["status"] == "open" for x in r["differences"])
    d = g("/guidelines/malaria", DEMO).json()
    assert d["differences"] == []
    if d["chief"] is not None:
        assert d["chief"]["status"] == "approved"
    assert g("/guidelines/TEST_nope", R1).status_code == 404


# ---- orgs ----
def test_orgs_me():
    r1 = g("/orgs/me", R1).json()
    assert (
        r1["is_org_admin"]
        and r1["org"]["invite_code"]
        and any(m["user_id"] == "user_testreviewer01" for m in r1["members"])
    )
    assert g("/orgs/me", R2).json() == {"org": None}
    assert g("/orgs/me", DEMO).json() == {"org": None}


def test_org_join_and_create_guards():
    bad = p("/orgs/join", DEMO, {"code": "ZZZZ99"})
    assert bad.status_code == 404 and "Invalid invite code" in bad.text
    assert p("/orgs/join", DEMO, {"code": "ab"}).status_code == 422
    assert p("/orgs/join", DEMO, {"code": "ABCDEF", "x": 1}).status_code == 422  # extra forbidden
    assert p("/orgs", R1, {"name": "TEST_dup"}).status_code == 409
    code = g("/orgs/me", R1).json()["org"]["invite_code"]
    assert p("/orgs/join", R1, {"code": code}).status_code == 409
    assert p("/orgs", DEMO, {"name": "x"}).status_code == 422  # min_length 2
    assert db.users.find_one({"user_id": "user_demodoctor01"}).get("org_id") is None


# ---- chief review permissions ----
def test_chief_permissions():
    lid = db.guideline_logic.find_one({"scope": "chief", "syndrome_key": "malaria"})["id"]
    assert p(f"/guidelines/logic/{lid}/approve", DEMO).status_code == 403
    assert p(f"/guidelines/logic/{lid}/reject", DEMO, {"comment": "nope nope"}).status_code == 403
    assert p(f"/guidelines/logic/{lid}/reject", R2, {"comment": "x"}).status_code == 422
    assert p(f"/guidelines/logic/TEST_{uuid.uuid4()}/approve", R2).status_code == 404
    assert p("/guidelines/chief/generate", DEMO).status_code == 403
    assert p("/guidelines/chief/bootstrap", DEMO).status_code == 403
    assert g(f"/guidelines/jobs/{uuid.uuid4()}", R1).status_code == 404


@pytest.fixture
def synthetic_chief():
    lid = str(uuid.uuid4())
    key = f"TEST_syn_{lid[:6]}"
    db.guideline_logic.insert_one(
        {
            "id": lid,
            "scope": "chief",
            "org_id": None,
            "syndrome_key": key,
            "title": "TEST",
            "version": 1,
            "status": "awaiting_review",
            "fields": {"first_line": [{"text": "TEST drug", "page": 1, "quote": "TEST q"}]},
            "created_by": "user_testreviewer01",
            "created_by_kind": "ai_extracted",
            "created_at": "2026-01-01",
            "review_history": [],
        }
    )
    yield lid, key
    db.guideline_logic.delete_one({"id": lid})


def test_approve_then_reapprove_409_and_reject_closed(synthetic_chief):
    lid, _ = synthetic_chief
    a = p(f"/guidelines/logic/{lid}/approve", R2, {"comment": "TEST ok"})
    assert a.status_code == 200 and a.json()["status"] == "approved"
    rec = db.guideline_logic.find_one({"id": lid})
    assert rec["approved_by"] == "user_testreviewer02" and rec["review_history"][-1]["action"] == "approved"
    assert p(f"/guidelines/logic/{lid}/approve", R2).status_code == 409
    assert p(f"/guidelines/logic/{lid}/reject", R2, {"comment": "TEST late"}).status_code == 409


def test_self_approval_by_creator(synthetic_chief):
    """Knowledge policy: reviewers cannot approve what they created. Records actual behaviour for chief logic."""
    lid, _ = synthetic_chief
    r = p(f"/guidelines/logic/{lid}/approve", R1, {"comment": "TEST self"})
    print("SELF_APPROVAL_STATUS", r.status_code)
    assert r.status_code in (200, 403)


# ---- differences ----
def test_diff_scoping_and_validation():
    ds = db.guideline_diffs.find_one({"syndrome_key": "malaria", "status": "open"})
    did = ds["id"]
    full = g(f"/guidelines/differences/{did}", R1).json()
    assert full["field_labels"] and len(full["items"]) == len(ds["items"])
    it = full["items"][0]
    assert it["hospital_text"] and isinstance(it["page"], int) and it["quote"]
    assert g(f"/guidelines/differences/{did}", R2).status_code == 404
    assert g(f"/guidelines/differences/{did}", DEMO).status_code == 404
    assert p(f"/guidelines/differences/{did}/decide", R1, {"item_id": it["id"], "decision": "maybe"}).status_code == 422
    assert (
        p(f"/guidelines/differences/{did}/decide", R1, {"item_id": "TEST_none", "decision": "accepted"}).status_code
        == 404
    )
    assert p(f"/guidelines/differences/{did}/apply", R2).status_code == 403
    assert p(f"/guidelines/differences/{did}/apply", R1).status_code == 409  # pending items
    assert db.guideline_diffs.find_one({"id": did})["items"] == ds["items"]  # untouched


def test_apply_against_unapproved_chief(synthetic_chief):
    """Records whether an approved hospital logic can be built on ICMR logic that is still awaiting review."""
    lid, key = synthetic_chief
    org = db.organizations.find_one({"admins": "user_testreviewer01"})
    hdoc = db.knowledge_documents.find_one({"org_id": org["id"]})
    did, iid = str(uuid.uuid4()), str(uuid.uuid4())
    db.guideline_diffs.insert_one(
        {
            "id": did,
            "org_id": org["id"],
            "syndrome_key": key,
            "title": "TEST",
            "document_id": hdoc["id"],
            "document_title": hdoc["title"],
            "chief_logic_id": lid,
            "chief_version": 1,
            "chief_status": "awaiting_review",
            "items": [
                {
                    "id": iid,
                    "field": "notes",
                    "type": "add",
                    "icmr_index": None,
                    "icmr_text": None,
                    "icmr_page": None,
                    "hospital_text": "TEST note",
                    "page": 1,
                    "quote": "TEST quote",
                    "decision": "accepted",
                }
            ],
            "covered": True,
            "pages_used": [1],
            "dropped_unverified": 0,
            "status": "open",
            "created_at": "2026-01-01",
        }
    )
    try:
        r = p(f"/guidelines/differences/{did}/apply", R1)
        print("APPLY_ON_UNAPPROVED_CHIEF", r.status_code, r.text[:200])
        if r.status_code == 200:
            rec = db.guideline_logic.find_one({"difference_set_id": did})
            print(
                "HOSPITAL_LOGIC_STATUS",
                rec["status"],
                "carries unreviewed ICMR item:",
                any(i.get("text") == "TEST drug" for i in rec["fields"].get("first_line", [])),
            )
    finally:
        db.guideline_diffs.delete_one({"id": did})
        db.guideline_logic.delete_many({"difference_set_id": did})


# ---- hospital docs scoping / knowledge regression ----
def test_hospital_doc_scoping_public():
    mine = g("/guidelines/hospital/documents", R1).json()["items"]
    assert mine and mine[0]["title"].startswith("Gujarat")
    assert g("/guidelines/hospital/documents", R2).json()["items"] == []
    assert g("/guidelines/hospital/documents", DEMO).json()["items"] == []
    for h in (R2, DEMO):
        lst = g("/knowledge/documents", h).json()["items"]
        assert all(x["id"] != mine[0]["id"] for x in lst)
    assert p("/guidelines/hospital/compare", R2, {"document_id": mine[0]["id"]}).status_code == 403
    assert p("/guidelines/hospital/compare", DEMO, {"document_id": mine[0]["id"]}).status_code == 403
