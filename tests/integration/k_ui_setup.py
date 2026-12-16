# Setup helper for iteration_9 UI testing: creates TEST_ source + documents (one approved, one draft). Run with arg "cleanup" to delete them.
import os, sys, json, time, io, requests

sys.path.insert(0, os.path.dirname(__file__))
from test_part4_knowledge import make_pdf  # noqa

BASE = os.environ["EXPO_PUBLIC_BACKEND_URL"].rstrip("/") + "/api/clinical/knowledge"
R1 = {"Authorization": "Bearer medios-test-reviewer1-token"}
R2 = {"Authorization": "Bearer medios-test-reviewer2-token"}
STATE = "/tmp/k_ui_setup.json"


def call(m, p, h=R1, **kw):
    return requests.request(m, BASE + p, headers=h, timeout=120, **kw)


def wait(did):
    for _ in range(100):
        s = call("GET", f"/documents/{did}/status").json()
        if s["processing_status"] in ("extracted", "failed", "indexed"):
            return s
        time.sleep(1.5)


def setup():
    import random, string

    run = "".join(random.choices(string.ascii_lowercase, k=6))
    key = f"test_ui_src_{run}"
    s = call(
        "POST",
        "/sources",
        json={
            "key": key,
            "title": f"TEST_ UI Fever Guideline {run}",
            "publisher": "TEST Society",
            "source_type": "professional_society",
            "published_date": "2025-01",
            "edition": "1",
            "jurisdiction": "India",
            "reference": "https://example.org/t",
            "licence": "test",
            "permitted_use": "Testing",
        },
    )
    assert s.status_code in (200, 201), s.text
    sid = s.json()["id"]
    assert call("POST", f"/sources/{sid}/submit-review", json={}).status_code == 200
    assert call("POST", f"/sources/{sid}/approve", R2, json={"comment": "TEST"}).status_code == 200
    docs = []
    for i, approve in enumerate((True, False)):
        pdf = make_pdf(
            [
                f"Quorbex fever protocol {run} doc{i}: give fluids and monitor platelet count every 12 hours in suspected quorbex.",
                f"Second page {run} doc{i}: warning signs of quorbex include abdominal pain and persistent vomiting.",
            ]
        )
        r = requests.post(
            BASE + "/documents",
            headers=R1,
            files={"file": (f"test_ui_{i}.pdf", io.BytesIO(pdf))},
            data={
                "source_key": key,
                "title": f"TEST_ UI doc {i} {run}",
                "presentations": "fever",
                "document_version": "v1",
            },
            timeout=120,
        )
        assert r.status_code == 201, r.text
        did = r.json()["id"]
        docs.append(did)
        print("doc", did, wait(did))
        if approve:
            assert call("POST", f"/documents/{did}/submit-review", json={}).status_code == 200
            a = call("POST", f"/documents/{did}/approve", R2, json={"comment": "TEST"})
            print("approve", a.status_code, a.text[:200])
    json.dump({"run": run, "source_id": sid, "source_key": key, "docs": docs}, open(STATE, "w"))
    print(json.dumps({"run": run, "source_id": sid, "docs": docs}))


def cleanup():
    from pymongo import MongoClient

    st = json.load(open(STATE))
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    for d in st["docs"] + st.get("extra_docs", []):
        db.knowledge_chunks.delete_many({"document_id": d})
        db.knowledge_documents.delete_one({"id": d})
        db.knowledge_reviews.delete_many({"record_id": d})
    for sid in [st["source_id"]] + st.get("extra_sources", []):
        db.knowledge_reviews.delete_many({"record_id": sid})
        db.evidence_sources.delete_one({"id": sid})
    print("cleaned", st)


if __name__ == "__main__":
    cleanup() if sys.argv[-1] == "cleanup" else setup()
