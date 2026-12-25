"""Iteration-6: admin dashboard endpoints (gating + success), /auth/me is_admin, favourites reorder,
patient-level ischemia alert, unlimited docs + light regression. Demo state is always restored."""

import os
import sys

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"))

BASE_URL = os.environ["EXPO_PUBLIC_BACKEND_URL"].rstrip("/")
AUTH = {"Authorization": "Bearer medios-demo-session-token-2026"}
JSON = {"Content-Type": "application/json", **AUTH}
STE_PID = "9375f1fa-95d4-4432-9660-d0c5462a1389"
DEMO_EMAIL = "demo@medios.app"


@pytest.fixture(scope="module")
def s():
    return requests.Session()


@pytest.fixture(scope="module")
def mdb():
    c = MongoClient(os.environ["MONGO_URL"])
    yield c[os.environ["DB_NAME"]]
    c.close()


# ---------------- Admin gating ----------------
class TestAdminGating:
    @pytest.mark.parametrize("ep", ["overview", "users", "usage"])
    def test_admin_403_for_doctor(self, s, ep):
        r = s.get(f"{BASE_URL}/api/admin/{ep}", headers=AUTH, timeout=30)
        assert r.status_code == 403, r.text
        assert "Admin" in r.json().get("detail", "")

    @pytest.mark.parametrize("ep", ["overview", "users", "usage"])
    def test_admin_401_without_token(self, s, ep):
        r = s.get(f"{BASE_URL}/api/admin/{ep}", timeout=30)
        assert r.status_code == 401

    def test_auth_me_is_admin_false(self, s):
        r = s.get(f"{BASE_URL}/api/auth/me", headers=AUTH, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["is_admin"] is False
        assert d["role"] == "Doctor"
        assert "_id" not in d


# ---------------- Admin success (temporarily promote demo, always revert) ----------------
class TestAdminSuccess:
    @pytest.fixture(scope="class", autouse=True)
    def promote(self, mdb):
        mdb.users.update_one({"email": DEMO_EMAIL}, {"$set": {"role": "admin"}})
        yield
        mdb.users.update_one({"email": DEMO_EMAIL}, {"$set": {"role": "Doctor"}})
        assert mdb.users.find_one({"email": DEMO_EMAIL})["role"] == "Doctor"

    def test_me_is_admin_true(self, s):
        r = s.get(f"{BASE_URL}/api/auth/me", headers=AUTH, timeout=30)
        assert r.status_code == 200 and r.json()["is_admin"] is True

    def test_overview_shape(self, s, mdb):
        r = s.get(f"{BASE_URL}/api/admin/overview", headers=AUTH, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ["users", "patients", "encounters", "documents", "ecgs"]:
            assert isinstance(d["totals"][k], int)
        for k in ["documents_generated", "ecgs_analyzed", "active_doctors"]:
            assert isinstance(d["this_month"][k], int)
        assert d["totals"]["users"] == mdb.users.count_documents({})
        assert d["totals"]["users"] >= 1 and d["totals"]["patients"] >= 3

    def test_users_shape(self, s):
        r = s.get(f"{BASE_URL}/api/admin/users", headers=AUTH, timeout=60)
        assert r.status_code == 200, r.text
        users = r.json()["users"]
        demo = next(u for u in users if u["email"] == DEMO_EMAIL)
        for k in ["name", "email", "role", "patients", "encounters", "documents_this_month", "ecgs_this_month"]:
            assert k in demo
        assert demo["patients"] >= 3
        assert isinstance(demo["documents_this_month"], int)
        assert all("_id" not in u for u in users)

    def test_usage_shape(self, s):
        r = s.get(f"{BASE_URL}/api/admin/usage", headers=AUTH, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert isinstance(d["total_documents"], int) and isinstance(d["by_user"], list)
        assert d["active_users"] == len(d["by_user"])


# ---------------- Favourites reorder (always revert to []) ----------------
class TestFavouritesReorder:
    IDS = ["fever", "cough", "chest_pain"]

    @pytest.fixture(scope="class", autouse=True)
    def restore(self, mdb):
        before = (mdb.user_prefs.find_one({"user_id": "user_demodoctor01"}) or {}).get("favourite_complaints", [])
        yield
        mdb.user_prefs.update_one(
            {"user_id": "user_demodoctor01"}, {"$set": {"favourite_complaints": before}}, upsert=True
        )

    def test_pin_and_reorder(self, s):
        assert s.get(f"{BASE_URL}/api/complaints/favourites", headers=AUTH, timeout=30).json()["complaint_ids"] == []
        for cid in self.IDS:
            r = s.post(f"{BASE_URL}/api/complaints/favourites", headers=JSON, json={"complaint_id": cid}, timeout=30)
            assert r.status_code == 200
        assert s.get(f"{BASE_URL}/api/complaints/favourites", headers=AUTH).json()["complaint_ids"] == self.IDS
        r = s.put(
            f"{BASE_URL}/api/complaints/favourites/order",
            headers=JSON,
            json={"complaint_ids": ["chest_pain", "fever", "cough"]},
            timeout=30,
        )
        assert r.status_code == 200
        assert r.json()["complaint_ids"] == ["chest_pain", "fever", "cough"]
        g = s.get(f"{BASE_URL}/api/complaints/favourites", headers=AUTH).json()["complaint_ids"]
        assert g == ["chest_pain", "fever", "cough"]

    def test_reorder_ignores_unpinned(self, s):
        r = s.put(
            f"{BASE_URL}/api/complaints/favourites/order",
            headers=JSON,
            json={"complaint_ids": ["cough", "TEST_not_pinned", "chest_pain", "fever"]},
            timeout=30,
        )
        assert r.status_code == 200
        assert r.json()["complaint_ids"] == ["cough", "chest_pain", "fever"]

    def test_reorder_dedupes_duplicates(self, s):
        r = s.put(
            f"{BASE_URL}/api/complaints/favourites/order",
            headers=JSON,
            json={"complaint_ids": ["fever", "fever", "cough", "chest_pain"]},
            timeout=30,
        )
        assert r.status_code == 200
        ids = r.json()["complaint_ids"]
        assert len(ids) == len(set(ids)), f"duplicates persisted: {ids}"

    def test_reorder_validation(self, s):
        r = s.put(f"{BASE_URL}/api/complaints/favourites/order", headers=JSON, json={}, timeout=30)
        assert r.status_code == 422
        r = s.put(f"{BASE_URL}/api/complaints/favourites/order", json={"complaint_ids": []}, timeout=30)
        assert r.status_code == 401

    def test_unpin_all(self, s):
        cur = s.get(f"{BASE_URL}/api/complaints/favourites", headers=AUTH).json()["complaint_ids"]
        for cid in set(cur):
            s.post(f"{BASE_URL}/api/complaints/favourites", headers=JSON, json={"complaint_id": cid}, timeout=30)
        assert s.get(f"{BASE_URL}/api/complaints/favourites", headers=AUTH).json()["complaint_ids"] == []


# ---------------- Ischemia alert + ECG/doc regression on a TEST_ patient ----------------
class TestIschemiaAndRegression:
    @pytest.fixture(scope="class")
    def ctx(self, s, mdb):
        p = s.post(
            f"{BASE_URL}/api/patients",
            headers=JSON,
            json={"first_name": "TEST_Ischemia", "last_name": "Iter6", "age": 60, "sex": "Male"},
            timeout=30,
        )
        assert p.status_code == 200
        pid = p.json()["id"]
        e = s.post(
            f"{BASE_URL}/api/encounters",
            headers=JSON,
            json={"patient_id": pid, "department": "Cardiology", "encounter_type": "OPD"},
            timeout=30,
        )
        assert e.status_code == 200
        c = {"pid": pid, "eid": e.json()["id"], "att_ids": [], "ecg_ids": [], "doc_ids": []}
        yield c
        mdb.ecg_studies.delete_many({"id": {"$in": c["ecg_ids"]}})
        mdb.documents.delete_many({"id": {"$in": c["doc_ids"]}})
        mdb.attachments.delete_many({"id": {"$in": c["att_ids"]}})
        mdb.encounters.delete_one({"id": c["eid"]})
        mdb.patients.delete_one({"id": pid})

    def test_seeded_patient_has_inferior_alert(self, s):
        r = s.get(f"{BASE_URL}/api/patients/{STE_PID}", headers=AUTH, timeout=30)
        assert r.status_code == 200
        a = r.json()["ischemia_alert"]
        assert a and a["ecg_id"]
        assert a["leads"] == ["II", "III", "aVF"]
        assert a["territory"] == "Inferior"

    def test_new_patient_alert_null(self, s, ctx):
        r = s.get(f"{BASE_URL}/api/patients/{ctx['pid']}", headers=AUTH, timeout=30)
        assert r.status_code == 200
        assert r.json()["ischemia_alert"] is None

    def test_ecg_analyze_structured_triggers_alert(self, s, ctx):
        from test_iteration4_ecg_consensus_structured import _ecg_png

        up = s.post(
            f"{BASE_URL}/api/upload",
            headers=AUTH,
            files={"file": ("TEST_ecg.png", _ecg_png(), "image/png")},
            timeout=60,
        )
        assert up.status_code == 200, up.text
        ctx["att_ids"].append(up.json()["id"])
        r = s.post(
            f"{BASE_URL}/api/ecg/analyze",
            headers=JSON,
            json={"attachment_id": up.json()["id"], "patient_id": ctx["pid"], "encounter_id": ctx["eid"]},
            timeout=240,
        )
        assert r.status_code == 200, r.text
        ecg = r.json()
        ctx["ecg_ids"].append(ecg["id"])
        # Unconfirmed ECG -> still no alert
        assert s.get(f"{BASE_URL}/api/patients/{ctx['pid']}", headers=AUTH).json()["ischemia_alert"] is None
        r = s.patch(
            f"{BASE_URL}/api/ecg/{ecg['id']}/structured",
            headers=JSON,
            json={
                "rate_bpm": 80,
                "rhythm": "Sinus rhythm",
                "st_grid": {"aVL": "STE", "V5": "STE", "V6": "STE", "II": "ISO"},
            },
            timeout=30,
        )
        assert r.status_code == 200 and r.json()["review_status"] == "CLINICIAN_CONFIRMED"
        a = s.get(f"{BASE_URL}/api/patients/{ctx['pid']}", headers=AUTH).json()["ischemia_alert"]
        assert a and a["ecg_id"] == ecg["id"]
        assert set(a["leads"]) == {"aVL", "V5", "V6"}
        assert "Lateral" in a["territory"]

    def test_rejected_review_clears_alert(self, s, ctx):
        eid = ctx["ecg_ids"][0]
        r = s.patch(
            f"{BASE_URL}/api/ecg/{eid}/review",
            headers=JSON,
            json={"clinician_interpretation": "TEST rejected", "review_status": "CLINICIAN_REJECTED"},
            timeout=30,
        )
        assert r.status_code == 200
        assert s.get(f"{BASE_URL}/api/patients/{ctx['pid']}", headers=AUTH).json()["ischemia_alert"] is None

    def test_compare_single_ecg_unavailable(self, s, ctx):
        r = s.post(f"{BASE_URL}/api/ecg/{ctx['ecg_ids'][0]}/compare", headers=AUTH, timeout=90)
        assert r.status_code == 200 and r.json()["available"] is False

    @pytest.mark.ai
    def test_documents_generate_hopi_unlimited(self, s, ctx):
        before = s.get(f"{BASE_URL}/api/usage", headers=AUTH).json()["usage"].get("ai_generation", 0)
        r = s.post(
            f"{BASE_URL}/api/documents/generate",
            headers=JSON,
            json={"encounter_id": ctx["eid"], "doc_type": "hopi"},
            timeout=120,
        )
        assert r.status_code == 200, r.text
        d = r.json()
        did = d.get("id") or (d.get("document") or {}).get("id")
        if did:
            ctx["doc_ids"].append(did)
        u = s.get(f"{BASE_URL}/api/usage", headers=AUTH).json()
        assert u["unlimited"] is True and u["ai_limit"] is None
        assert u["usage"].get("ai_generation", 0) == before + 1

    def test_subscription_and_lists(self, s):
        r = s.get(f"{BASE_URL}/api/subscription", headers=AUTH, timeout=30)
        assert r.status_code == 200 and r.json()["current_plan"]
        r = s.get(f"{BASE_URL}/api/patients", headers=AUTH, timeout=30)
        assert r.status_code == 200 and any(p["first_name"] == "Rahul" for p in r.json())
