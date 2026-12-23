"""Iteration-5: unlimited docs, burst guard, admin usage gate, favourite complaints, subscription,
plus light regressions on seeded ECG timeline patient (read-only)."""

import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

BASE_URL = os.environ["EXPO_PUBLIC_BACKEND_URL"].rstrip("/")
AUTH = {"Authorization": "Bearer medios-demo-session-token-2026"}
JSON = {"Content-Type": "application/json", **AUTH}
TIMELINE_PID = "9375f1fa-95d4-4432-9660-d0c5462a1389"


@pytest.fixture(scope="module")
def s():
    return requests.Session()


@pytest.fixture(scope="module")
def rahul_id(s):
    r = s.get(f"{BASE_URL}/api/patients", headers=AUTH, timeout=30)
    assert r.status_code == 200
    for p in r.json():
        if p["first_name"] == "Rahul":
            return p["id"]
    pytest.skip("Rahul not seeded")


# ---- Usage / unlimited ----
def test_usage_unlimited_shape(s):
    r = s.get(f"{BASE_URL}/api/usage", headers=AUTH, timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["ai_limit"] is None
    assert d["unlimited"] is True
    assert isinstance(d["usage"], dict)
    assert "period" in d


@pytest.mark.ai
def test_generate_hopi_unlimited_and_usage_tracked(s, rahul_id):
    before = s.get(f"{BASE_URL}/api/usage", headers=AUTH, timeout=30).json()["usage"].get("ai_generation", 0)
    print("ai_generation before:", before)
    e = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": rahul_id, "department": "General Medicine", "encounter_type": "OPD"},
        timeout=30,
    ).json()
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": e["id"], "doc_type": "hopi"},
        timeout=180,
    )
    assert r.status_code != 402, r.text
    assert r.status_code == 200, r.text
    assert (r.json().get("content") or "").strip()
    after = s.get(f"{BASE_URL}/api/usage", headers=AUTH, timeout=30).json()["usage"].get("ai_generation", 0)
    print("ai_generation after:", after)
    assert after == before + 1


def test_burst_guard_unit():
    from app.services import usage

    usage._burst_hits.clear()
    uid = "TEST_burst_user"
    oks = [usage.burst_ok(uid) for _ in range(30)]
    assert all(oks)
    assert usage.burst_ok(uid) is False
    usage._burst_hits.pop(uid, None)


# ---- Admin ----
def test_admin_usage_forbidden_for_doctor(s):
    r = s.get(f"{BASE_URL}/api/admin/usage", headers=AUTH, timeout=30)
    assert r.status_code == 403
    assert "Admin" in r.json().get("detail", "")


def test_admin_usage_requires_auth(s):
    r = s.get(f"{BASE_URL}/api/admin/usage", timeout=30)
    assert r.status_code == 401


# ---- Favourites ----
def test_favourites_toggle_on_off(s):
    r0 = s.get(f"{BASE_URL}/api/complaints/favourites", headers=AUTH, timeout=30)
    assert r0.status_code == 200
    initial = r0.json()["complaint_ids"]
    assert isinstance(initial, list)
    was_fav = "fever" in initial
    r1 = s.post(f"{BASE_URL}/api/complaints/favourites", headers=JSON, json={"complaint_id": "fever"}, timeout=30)
    assert r1.status_code == 200
    assert ("fever" in r1.json()["complaint_ids"]) != was_fav
    g = s.get(f"{BASE_URL}/api/complaints/favourites", headers=AUTH, timeout=30).json()["complaint_ids"]
    assert ("fever" in g) != was_fav  # persisted
    r2 = s.post(f"{BASE_URL}/api/complaints/favourites", headers=JSON, json={"complaint_id": "fever"}, timeout=30)
    assert r2.status_code == 200
    assert ("fever" in r2.json()["complaint_ids"]) == was_fav
    g2 = s.get(f"{BASE_URL}/api/complaints/favourites", headers=AUTH, timeout=30).json()["complaint_ids"]
    assert sorted(g2) == sorted(initial)


def test_favourites_validation(s):
    r = s.post(f"{BASE_URL}/api/complaints/favourites", headers=JSON, json={}, timeout=30)
    assert r.status_code == 422


def test_favourites_unknown_complaint_id(s):
    """Report-only: does backend validate complaint existence?"""
    r = s.post(
        f"{BASE_URL}/api/complaints/favourites", headers=JSON, json={"complaint_id": "TEST_nonexistent_xyz"}, timeout=30
    )
    print("unknown complaint toggle status:", r.status_code, r.text[:200])
    if r.status_code == 200 and "TEST_nonexistent_xyz" in r.json()["complaint_ids"]:
        # revert
        s.post(
            f"{BASE_URL}/api/complaints/favourites",
            headers=JSON,
            json={"complaint_id": "TEST_nonexistent_xyz"},
            timeout=30,
        )


def test_complaints_route_not_shadowed(s):
    r = s.get(f"{BASE_URL}/api/complaints", headers=AUTH, timeout=30)
    assert r.status_code == 200
    ids = [c.get("id") for c in r.json()]
    assert "fever" in ids


# ---- Subscription ----
def test_subscription_free_unlimited(s):
    r = s.get(f"{BASE_URL}/api/subscription", headers=AUTH, timeout=30)
    assert r.status_code == 200
    free = [p for p in r.json()["plans"] if p["id"] == "FREE"][0]
    assert "Unlimited AI documents" in free["features"]
    assert not any("5 AI" in f for f in free["features"])


# ---- Timeline patient (read-only) ----
def test_timeline_patient_ecgs(s):
    r = s.get(f"{BASE_URL}/api/ecg", headers=AUTH, params={"patient_id": TIMELINE_PID}, timeout=30)
    assert r.status_code == 200, r.text
    studies = r.json()
    print("timeline studies:", len(studies), [x.get("created_at") for x in studies])
    assert len(studies) >= 2
    d = s.get(f"{BASE_URL}/api/ecg/{studies[0]['id']}", headers=AUTH, timeout=30)
    assert d.status_code == 200
