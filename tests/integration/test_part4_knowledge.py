"""Part 4 — Knowledge engine & hybrid RAG foundation tests (synthetic content only).

Run: cd medios-api && python -m pytest tests/test_part4_knowledge.py -q -p no:xdist
Uses preview-only reviewer tokens (see the frontend repo memory/test_credentials.md). All TEST_ records are removed
in teardown (targeted deletes by id / key prefix).
"""

import io
import os
import time
import uuid

import pytest
import requests

BASE = os.environ.get(
    "KB_TEST_BASE", os.environ.get("EXPO_PUBLIC_BACKEND_URL", "http://localhost:8001") + "/api/clinical/knowledge"
)
DEMO = {"Authorization": "Bearer medios-demo-session-token-2026"}
R1 = {"Authorization": "Bearer medios-test-reviewer1-token"}
R2 = {"Authorization": "Bearer medios-test-reviewer2-token"}
RUN = uuid.uuid4().hex[:6]
SRC_IN, SRC_EU = f"test_src_in_{RUN}", f"test_src_eu_{RUN}"


def call(m, path, h=R1, **kw):
    return requests.request(m, BASE + path, headers=h, timeout=60, **kw)


def make_pdf(pages, table=False):
    import fitz

    doc = fitz.open()
    for i, text in enumerate(pages):
        p = doc.new_page()
        p.insert_text((50, 60), f"SECTION {i + 1} TEST HEADING", fontsize=16)
        p.insert_textbox(fitz.Rect(50, 90, 550, 500), text, fontsize=11)
        if table and i == 0:
            y = 520
            for row in (["Parameter", "Threshold"], ["Zorblax index", "above 42"], ["Quindle ratio", "below 3"]):
                for j, cell in enumerate(row):
                    p.draw_rect(fitz.Rect(50 + j * 200, y, 250 + j * 200, y + 22))
                    p.insert_text((55 + j * 200, y + 15), cell, fontsize=10)
                y += 22
    return doc.tobytes()


def make_scanned_pdf(text):
    import fitz

    img_doc = fitz.open()
    pg = img_doc.new_page()
    pg.insert_textbox(fitz.Rect(40, 40, 560, 400), text, fontsize=20)
    pix = pg.get_pixmap(dpi=110)
    out = fitz.open()
    p = out.new_page()
    p.insert_image(p.rect, pixmap=pix)
    return out.tobytes()


def upload(data, name, source_key, **form):
    return requests.post(
        BASE + "/documents",
        headers=R1,
        timeout=120,
        files={"file": (name, io.BytesIO(data))},
        data={
            "source_key": source_key,
            "title": form.get("title", f"TEST doc {RUN}"),
            "presentations": form.get("presentations", "fever"),
            "document_version": "v1",
        },
    )


def wait(did, h=R1, timeout=150):
    end = time.time() + timeout
    while time.time() < end:
        s = call("GET", f"/documents/{did}/status", h).json()
        if s["processing_status"] in ("extracted", "failed", "indexed"):
            return s
        time.sleep(1.5)
    raise AssertionError("processing timeout")


def approve_source(sid):
    assert call("POST", f"/sources/{sid}/submit-review", R1, json={}).status_code == 200
    r = call("POST", f"/sources/{sid}/approve", R2, json={"comment": "verified TEST"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def ctx():
    c = {"docs": []}
    yield c
    from pymongo import MongoClient

    db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[
        os.environ.get("DB_NAME", "test_database")
    ]
    for d in c["docs"]:
        db.knowledge_chunks.delete_many({"document_id": d})
        db.knowledge_documents.delete_one({"id": d})
        db.knowledge_reviews.delete_many({"record_id": d})
    for coll in ("evidence_sources", "diseases", "red_flags", "manifestations"):
        ids = [x["id"] for x in db[coll].find({"key": {"$regex": f"^test_.*{RUN}"}}, {"id": 1})]
        db.knowledge_reviews.delete_many({"record_id": {"$in": ids}})
        db[coll].delete_many({"id": {"$in": ids}})


def src_body(key, jur, title):
    return {
        "key": key,
        "title": title,
        "publisher": "TEST Synthetic Society",
        "source_type": "professional_society",
        "published_date": "2025-01",
        "edition": "1",
        "jurisdiction": jur,
        "reference": "https://example.org/test-guideline",
        "licence": "Synthetic test content",
        "permitted_use": "Testing",
    }


def test_01_create_source_and_reject_invalid(ctx):
    r = call("POST", "/sources", json=src_body(SRC_IN, "India", "TEST Indian synthetic guideline"))
    assert r.status_code == 201, r.text
    ctx["src_in"] = r.json()
    assert r.json()["status"] == "draft" and r.json()["version"] == 1
    bad = call("POST", "/sources", json={**src_body("test_bad_" + RUN, "India", "x"), "published_date": "Jan 2025"})
    assert bad.status_code == 422
    bad2 = call(
        "POST", "/sources", json={**src_body("test_bad2_" + RUN, "India", "Valid title"), "source_type": "blog"}
    )
    assert bad2.status_code == 422
    assert call("POST", "/sources", json=src_body(SRC_IN, "India", "dup")).status_code == 409
    r = call("POST", "/sources", json=src_body(SRC_EU, "Europe", "TEST European synthetic guideline"))
    ctx["src_eu"] = r.json()


def test_02_unauthorised_user_cannot_write_or_approve(ctx):
    assert call("POST", "/sources", DEMO, json=src_body("test_x_" + RUN, "India", "x title")).status_code == 403
    sid = ctx["src_in"]["id"]
    assert call("POST", f"/sources/{sid}/submit-review", R1, json={}).status_code == 200
    assert call("POST", f"/sources/{sid}/approve", DEMO, json={}).status_code in (403, 404)
    assert call("POST", f"/sources/{sid}/approve", R1, json={}).status_code == 403  # creator cannot self-approve
    r = call("POST", f"/sources/{sid}/approve", R2, json={"comment": "ok"})
    assert r.status_code == 200 and r.json()["approved_by"] == "user_testreviewer02" and r.json()["approved_at"]
    approve_source(ctx["src_eu"]["id"])


def test_03_reject_unsupported_and_spoofed_files(ctx):
    assert upload(b"MZ\x90\x00binary", "evil.exe", SRC_IN).status_code == 415
    assert upload(b"not really a pdf", "fake.pdf", SRC_IN).status_code == 422
    assert upload(b"%PDF-1.4 /JavaScript (app.alert(1))", "js.pdf", SRC_IN).status_code == 422


def test_04_upload_extract_pages_tables_chunks(ctx):
    pages = [
        f"Synthetic fever guidance {RUN}. The zorblax fever sign appears in synthetic test disease alpha. " * 3,
        f"Page two content {RUN}. Quindle breathing is described for synthetic disease beta only. " * 3,
    ]
    ctx["pdf"] = make_pdf(pages, table=True)
    r = upload(ctx["pdf"], f"test_{RUN}.pdf", SRC_IN)
    assert r.status_code == 201, r.text
    d = r.json()
    ctx["docs"].append(d["id"])
    ctx["doc"] = d["id"]
    assert "storage_path" not in d
    s = wait(d["id"])
    assert s["processing_status"] == "extracted", s
    assert s["extraction"]["page_count"] == 2 and s["extraction"]["chunk_count"] >= 2
    ch = call("GET", f"/documents/{d['id']}/chunks").json()["items"]
    assert {c["page_start"] for c in ch} == {1, 2}
    assert any("zorblax" in c["text"].lower() and c["page_start"] == 1 for c in ch)
    assert any("quindle breathing" in c["text"].lower() and c["page_start"] == 2 for c in ch)
    assert all(c["document_id"] == d["id"] and c["source_id"] == ctx["src_in"]["id"] for c in ch)
    assert any(c["section_heading"].startswith("SECTION") for c in ch)


def test_05_duplicate_ingestion_prevented(ctx):
    r = upload(ctx["pdf"], "again.pdf", SRC_IN)
    assert r.status_code == 409 and "Duplicate" in r.text, r.text


def test_06_extraction_failure_reported(ctx):
    import fitz

    blank = fitz.open()
    blank.new_page()
    r = upload(blank.tobytes(), f"blank_{RUN}.pdf", SRC_IN)
    assert r.status_code == 201
    ctx["docs"].append(r.json()["id"])
    s = wait(r.json()["id"])
    assert s["processing_status"] == "failed" and s["extraction_error"]


def test_07_unapproved_not_in_active_retrieval(ctx):
    r = call("POST", "/search", DEMO, json={"query": f"zorblax fever sign {RUN}"}).json()
    assert all(x["document_id"] != ctx["doc"] for x in r["results"]) and r["active_clinical_use"]
    assert call("POST", "/search", DEMO, json={"query": "zorblax", "include_unapproved": True}).status_code == 403
    rv = call(
        "POST", "/search", R1, json={"query": f"zorblax {RUN}", "include_unapproved": True, "method": "keyword"}
    ).json()
    assert any(x["document_id"] == ctx["doc"] and x["review_status"] == "draft" for x in rv["results"])
    assert rv["active_clinical_use"] is False


def test_08_approve_document_and_search_with_citations(ctx):
    did = ctx["doc"]
    assert call("POST", f"/documents/{did}/submit-review", json={}).status_code == 200
    assert call("POST", f"/documents/{did}/approve", R1, json={}).status_code == 403  # uploader
    assert call("POST", f"/documents/{did}/approve", DEMO, json={}).status_code in (403, 404)
    a = call("POST", f"/documents/{did}/approve", R2, json={"comment": "TEST ok"})
    assert a.status_code == 200, a.text
    assert a.json()["index"]["keyword_indexed"] >= 2
    assert a.json()["index"]["embedded"] == a.json()["index"]["keyword_indexed"], a.json()["index"]
    for method in ("keyword", "semantic", "hybrid"):
        r = call("POST", "/search", DEMO, json={"query": f"zorblax fever sign {RUN}", "method": method}).json()
        hits = [x for x in r["results"] if x["document_id"] == did]
        if method == "semantic" and not r["semantic"]["semantic_available"]:
            continue
        assert hits, (method, r)
        h = hits[0]
        for k in (
            "source_id",
            "document_id",
            "chunk_id",
            "source_title",
            "page",
            "text",
            "publication_date",
            "version",
            "jurisdiction",
            "review_status",
            "retrieval_method",
        ):
            assert h.get(k) is not None, k
        assert h["review_status"] == "approved" and h["page"] == 1
        assert method == "hybrid" or method in h["retrieval_method"]
        assert "zorblax" in h["text"].lower()  # citation text genuinely from the document


def test_09_no_fabricated_results(ctx):
    r = call("POST", "/search", DEMO, json={"query": f"xylophonic quasar unicorn {RUN}qq", "method": "keyword"}).json()
    assert r["results"] == []
    real = {c["id"] for c in call("GET", f"/documents/{ctx['doc']}/chunks").json()["items"]}
    r = call("POST", "/search", DEMO, json={"query": "quindle breathing synthetic disease beta"}).json()
    for x in r["results"]:
        if x["document_id"] == ctx["doc"]:
            assert x["chunk_id"] in real


def test_10_source_and_jurisdiction_filters(ctx):
    r = call(
        "POST", "/search", DEMO, json={"query": f"zorblax {RUN}", "jurisdiction": ["Europe"], "method": "keyword"}
    ).json()
    assert all(x["jurisdiction"] == "Europe" for x in r["results"]) and not any(
        x["document_id"] == ctx["doc"] for x in r["results"]
    )
    r = call(
        "POST",
        "/search",
        DEMO,
        json={
            "query": f"zorblax {RUN}",
            "jurisdiction": ["India"],
            "source_type": ["professional_society"],
            "method": "keyword",
        },
    ).json()
    assert any(x["document_id"] == ctx["doc"] for x in r["results"])
    r = call(
        "POST", "/search", DEMO, json={"query": f"zorblax {RUN}", "presentation": "chest_pain", "method": "keyword"}
    ).json()
    assert not any(x["document_id"] == ctx["doc"] for x in r["results"])


def test_11_versions_preserved_and_conflicts_not_merged(ctx):
    body = {
        "key": f"test_dz_{RUN}",
        "name": "TEST synthetic disease alpha",
        "presentations": ["fever"],
        "evidence": [
            {"source_key": SRC_IN, "locator": "Section 1", "statement": "Threshold above 42"},
            {"source_key": SRC_EU, "locator": "Rec 3", "statement": "Threshold above 50"},
        ],
        "conflict": True,
        "conflict_note": "Indian and European synthetic sources disagree",
    }
    r = call("POST", "/diseases", json=body)
    assert r.status_code == 201, r.text
    v1 = r.json()
    assert [e["statement"] for e in v1["evidence"]] == ["Threshold above 42", "Threshold above 50"]
    assert {e["jurisdiction"] for e in v1["evidence"]} == {"India", "Europe"}
    call("POST", f"/diseases/{v1['id']}/submit-review", json={})
    assert call("POST", f"/diseases/{v1['id']}/approve", R2, json={}).status_code == 200
    v2 = call("PATCH", f"/diseases/{v1['id']}", json={"description": "Edited TEST description"}).json()
    assert v2["version"] == 2 and v2["status"] == "draft" and v2["previous_version_id"] == v1["id"]
    assert any(ch["field"] == "description" for ch in v2["change_summary"])
    assert call("GET", f"/diseases/{v1['id']}", DEMO).json()["status"] == "approved"  # still active until v2 approved
    call("POST", f"/diseases/{v2['id']}/submit-review", json={})
    assert call("POST", f"/diseases/{v2['id']}/approve", R2, json={}).status_code == 200
    vs = call("GET", f"/diseases/{v2['id']}/versions").json()["items"]
    assert [(v["version"], v["status"]) for v in vs] == [(2, "approved"), (1, "superseded")]
    conf = call("GET", "/conflicts", DEMO).json()["items"]
    mine = [c for c in conf if c["key"] == body["key"]]
    assert mine and len(mine[0]["statements"]) == 2


def test_12_reject_requires_reason(ctx):
    r = call(
        "POST",
        "/red-flags",
        json={
            "key": f"test_rf_{RUN}",
            "title": "TEST synthetic red flag",
            "presentation": "fever",
            "triggering_findings": ["zorblax"],
            "evidence": [{"source_key": SRC_IN}],
        },
    )
    assert r.status_code == 201
    rid = r.json()["id"]
    call("POST", f"/red-flags/{rid}/submit-review", json={})
    assert call("POST", f"/red-flags/{rid}/reject", R2, json={"reason": ""}).status_code == 422
    rj = call("POST", f"/red-flags/{rid}/reject", R2, json={"reason": "TEST not supported by source"}).json()
    assert rj["status"] == "rejected" and rj["rejection_reason"]
    assert call("GET", f"/red-flags/{rid}", DEMO).status_code == 404


def test_13_supersede_source_keeps_history(ctx):
    r = call("POST", f"/sources/{ctx['src_in']['id']}/supersede", R2, json={"by_source_key": SRC_EU})
    assert r.status_code == 200 and r.json()["status"] == "superseded"
    res = call("POST", "/search", DEMO, json={"query": f"zorblax {RUN}", "method": "keyword"}).json()
    assert not any(x["document_id"] == ctx["doc"] for x in res["results"])  # left active retrieval
    ch = call("GET", f"/documents/{ctx['doc']}/chunks", R1).json()["items"]
    assert ch and all(c["source_id"] == ctx["src_in"]["id"] for c in ch)  # historical references intact
    dz = call("GET", f"/diseases?q=TEST synthetic disease alpha", R1).json()["items"][0]
    assert any(e["source_id"] == ctx["src_in"]["id"] for e in dz["evidence"])


def test_14_seed_awaiting_review_and_not_active(ctx):
    # Seed is created awaiting_review; the owner bulk-approved it (Part 4 sign-off), so either state is valid here.
    rows = (
        call("GET", "/diseases?status=awaiting_review", R1).json()["items"]
        + call("GET", "/diseases?status=approved", R1).json()["items"]
    )
    keys = {d["key"] for d in rows}
    assert {"acute_coronary_syndrome", "dengue", "acute_heart_failure"} <= keys
    seed = [d for d in rows if d.get("created_by_kind") == "ai_compiled"]
    assert seed and all(d["evidence"] and all(e["source_id"] for e in d["evidence"]) for d in seed)
    demo_keys = {d["key"] for d in call("GET", "/diseases", DEMO).json()["items"]}
    assert (
        "dengue" not in demo_keys or call("GET", "/diseases?q=Dengue", DEMO).json()["items"][0]["status"] == "approved"
    )


def test_15_integrity_and_export(ctx):
    i = call("GET", "/integrity").json()
    assert i["ok"], i["problems"][:5]
    e = call("GET", "/export")
    assert e.status_code == 200 and "storage_path" not in e.text and '"embedding"' not in e.text
    assert call("GET", "/export", DEMO).status_code == 403


def test_16_encounters_still_work():
    h = {"Authorization": DEMO["Authorization"]}
    base = BASE.replace("/knowledge", "")
    assert requests.get(base + "/encounters", headers=h, timeout=30).status_code == 200
    assert requests.get(base + "/pulse-bp/spec", headers=h, timeout=30).status_code == 200


def test_17_scanned_pdf_ocr(ctx):
    meta = call("GET", "/meta").json()
    if not meta["ocr_available"]:
        pytest.skip("OCR not configured")
    r = upload(
        make_scanned_pdf(f"SYNTHETIC SCANNED PAGE {RUN}\nThe glimmerfox sign is a synthetic test finding."),
        f"scan_{RUN}.pdf",
        SRC_EU,
    )
    assert r.status_code == 201, r.text
    ctx["docs"].append(r.json()["id"])
    s = wait(r.json()["id"])
    assert s["processing_status"] == "extracted", s
    assert s["extraction"]["ocr_pages"] == [1]
    ch = call("GET", f"/documents/{r.json()['id']}/chunks").json()["items"]
    assert any("glimmerfox" in c["text"].lower() and c["ocr"] and c["page_start"] == 1 for c in ch)
