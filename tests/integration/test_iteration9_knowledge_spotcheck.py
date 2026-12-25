# Iteration 9 spot-checks: knowledge search response contract + RBAC (403 for non-reviewer writes) + visibility rules.
import os
import requests
import pytest

BASE = (
    os.environ.get("EXPO_PUBLIC_BACKEND_URL", os.environ.get("EXPO_BACKEND_URL", "")).rstrip("/")
    + "/api/clinical/knowledge"
)
DEMO = {"Authorization": "Bearer medios-demo-session-token-2026"}
R1 = {"Authorization": "Bearer medios-test-reviewer1-token"}
RESULT_FIELDS = {
    "source_id",
    "source_key",
    "document_id",
    "chunk_id",
    "source_title",
    "document_title",
    "page",
    "page_end",
    "section",
    "kind",
    "text",
    "publication_date",
    "version",
    "document_version",
    "jurisdiction",
    "source_type",
    "review_status",
    "source_status",
    "ocr",
    "retrieval_method",
    "scores",
}


def call(m, p, h=DEMO, **kw):
    return requests.request(m, BASE + p, headers=h, timeout=60, **kw)


# --- search contract ---
def test_search_top_level_fields():
    d = call("POST", "/search", json={"query": "fever platelet"}).json()
    for k in (
        "results",
        "methods_used",
        "semantic",
        "active_only",
        "filters_applied",
        "jurisdictions_in_results",
        "note",
        "structured",
        "active_clinical_use",
    ):
        assert k in d, k
    assert d["active_only"] is True and d["active_clinical_use"] is True
    assert isinstance(d["semantic"]["semantic_available"], bool)


def test_search_results_fields_and_only_approved_for_demo():
    d = call("POST", "/search", json={"query": "fever platelet monitoring", "limit": 20}).json()
    for r in d["results"]:
        assert RESULT_FIELDS <= set(r), RESULT_FIELDS - set(r)
        assert r["review_status"] == "approved"
        assert r["retrieval_method"] in ("keyword", "semantic", "keyword+semantic")


def test_search_query_validation():
    assert call("POST", "/search", json={"query": ""}).status_code == 422


def test_search_unapproved_forbidden_for_demo():
    assert call("POST", "/search", json={"query": "dengue", "include_unapproved": True}).status_code == 403


def test_search_unapproved_allowed_for_reviewer():
    r = call("POST", "/search", R1, json={"query": "dengue", "include_unapproved": True})
    assert r.status_code == 200 and r.json()["active_clinical_use"] is False


# --- RBAC: non-reviewer writes ---
@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/sources", {"key": "test_x_rbac", "title": "TEST x"}),
        ("POST", "/diseases", {"key": "test_x_rbac", "name": "TEST x"}),
        ("PATCH", "/diseases/0c320561-e41c-4a10-b0c8-5bcb0d6da980", {"description": "x"}),
        ("POST", "/diseases/0c320561-e41c-4a10-b0c8-5bcb0d6da980/approve", {}),
        ("POST", "/diseases/0c320561-e41c-4a10-b0c8-5bcb0d6da980/reject", {"reason": "TEST reason"}),
    ],
)
def test_non_reviewer_writes_forbidden(method, path, body):
    r = call(method, path, json=body)
    assert r.status_code in (403, 404), (r.status_code, r.text)


def test_non_reviewer_upload_forbidden():
    r = requests.post(
        BASE + "/documents",
        headers=DEMO,
        timeout=60,
        files={"file": ("t.txt", b"TEST content")},
        data={"source_key": "who_dengue_2009"},
    )
    assert r.status_code == 403


def test_demo_lists_only_approved():
    for ent in ("diseases", "sources", "manifestations", "relationships"):
        items = call("GET", f"/{ent}").json()["items"]
        assert all(i["status"] == "approved" for i in items), ent
    assert all(d["status"] == "approved" for d in call("GET", "/documents").json()["items"])


def test_meta_can_review_flags():
    assert call("GET", "/meta").json()["can_review"] is False
    assert call("GET", "/meta", R1).json()["can_review"] is True
