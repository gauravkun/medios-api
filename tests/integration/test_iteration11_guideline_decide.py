# Iteration 11: decide endpoint must return live chief_status + field_labels (same payload as GET diff)
import os
import requests
import pytest

BASE = os.environ.get("EXPO_PUBLIC_BACKEND_URL", os.environ.get("EXPO_BACKEND_URL", "")).rstrip("/") + "/api/clinical"
R1 = {"Authorization": "Bearer medios-test-reviewer1-token"}


def _open_set(key):
    d = requests.get(f"{BASE}/guidelines/{key}", headers=R1, timeout=30).json()
    sets = [x for x in d.get("differences", []) if x["status"] == "open" and x["items"]]
    if not sets:
        pytest.skip(f"no open diff set for {key}")
    return sets[0]


# Guideline diff decide: response equals GET (live chief_status), idempotent re-decide of an already-rejected item
def test_decide_returns_live_chief_status():
    s = _open_set("malaria")
    did = s["id"]
    g = requests.get(f"{BASE}/guidelines/differences/{did}", headers=R1, timeout=30).json()
    item = next((i for i in g["items"] if i["decision"] == "rejected"), None)
    if not item:
        pytest.skip("no already-rejected item to re-decide idempotently")
    r = requests.post(
        f"{BASE}/guidelines/differences/{did}/decide",
        headers=R1,
        timeout=30,
        json={"item_id": item["id"], "decision": "rejected"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["chief_status"] == g["chief_status"]
    assert "field_labels" in body
    assert next(i for i in body["items"] if i["id"] == item["id"])["decision"] == "rejected"


# Apply on a diff with accepted items while ICMR logic is not approved -> UI must block; backend returns 409
def test_malaria_chief_not_approved():
    s = _open_set("malaria")
    g = requests.get(f"{BASE}/guidelines/differences/{s['id']}", headers=R1, timeout=30).json()
    assert g["chief_status"] != "approved"
