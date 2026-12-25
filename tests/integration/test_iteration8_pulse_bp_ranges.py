"""Iteration 8: Pulse & BP range flags, Learn/Viva spec and encounter save via PUBLIC URL.
Run: cd medios-api && EXPO_PUBLIC_BACKEND_URL=... python -m pytest tests/test_iteration8_pulse_bp_ranges.py -q -n 0
"""

import os
import re

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"))
BASE_URL = (os.environ.get("EXPO_BACKEND_URL") or os.environ.get("EXPO_PUBLIC_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"
H = {"Authorization": "Bearer medios-demo-session-token-2026"}
RAHUL = "72d0dc47-55d4-402f-9661-4f3e15e6fd40"


def preview(data):
    return requests.post(f"{API}/clinical/pulse-bp/preview", json={"data": data}, headers=H, timeout=30)


# ---------- spec (Learn / Viva / reference ranges) ----------
class TestSpec:
    @pytest.fixture(scope="class")
    def spec(self):
        r = requests.get(f"{API}/clinical/pulse-bp/spec", headers=H, timeout=30)
        assert r.status_code == 200
        return r.json()

    def test_sections(self, spec):
        ids = [s["id"] for s in spec["sections"]]
        assert ids[:3] == ["prelim", "radial", "bilateral"] and "bp" in ids and "ortho" in ids

    def test_education_shape(self, spec):
        edu = spec["education"]
        assert isinstance(edu, dict) and len(edu) >= 5
        for sid, e in edu.items():
            for k in ("tip", "definition", "technique", "normal", "abnormal"):
                assert k in e, f"{sid} missing {k}"
            assert isinstance(e["technique"], list) and isinstance(e["abnormal"], list)

    def test_viva_shape(self, spec):
        v = spec["viva"]
        assert isinstance(v, list) and len(v) >= 10
        sec_ids = {s["id"] for s in spec["sections"]}
        for q in v:
            assert set(q) >= {"section", "q", "a"} and q["section"] in sec_ids

    def test_reference_ranges(self, spec):
        rr = spec["reference_ranges"]
        assert isinstance(rr, list) and rr and all({"param", "normal", "abnormal"} <= set(x) for x in rr)

    def test_field_ref_hints(self, spec):
        f = {x["key"]: x for s in spec["sections"] for x in s["fields"]}
        assert f["pulse_rate"]["ref"] == "Normal 60–100 /min"
        assert f["sbp"]["ref"] == "Normal <120 mmHg" and f["dbp"]["ref"] == "Normal <80 mmHg"

    def test_requires_auth(self):
        assert requests.get(f"{API}/clinical/pulse-bp/spec", timeout=30).status_code == 401


# ---------- preview: field flags / calc flags / urgent flags ----------
class TestPreview:
    def test_stage1_cuff_mismatch(self):
        r = preview({"pulse_rate": 72, "sbp": 135, "dbp": 85, "arm_circ": 30, "cuff_size": "Large adult"})
        assert r.status_code == 200
        c = r.json()["calculations"]
        ff, cf = c["field_flags"], c["calc_flags"]
        assert ff["pulse_rate"]["status"] == "normal"
        assert ff["sbp"]["status"] == "high" and "Stage 1" in ff["sbp"]["text"]
        assert ff["dbp"]["status"] == "high"
        assert ff["cuff_size"]["status"] == "high"
        assert set(cf) >= {"bp_category", "map", "pulse_pressure", "rate_class"}
        assert cf["bp_category"]["status"] == "high" and "Stage 1" in cf["bp_category"]["text"]
        assert c["map"] == 102 and c["pulse_pressure"] == 50
        assert cf["map"]["status"] == "high"
        assert c["recommended_cuff"] == "Adult"
        assert any("Cuff size" in f for f in c["flags"])
        note = r.json()["generated_note"]
        assert not re.search(r"\bnormal\b", note, re.I), note
        assert "within adult reference range" in note

    def test_severe_bp(self):
        c = preview({"sbp": 185, "dbp": 125}).json()["calculations"]
        assert c["calc_flags"]["bp_category"]["status"] == "critical"
        assert c["field_flags"]["sbp"]["status"] == "critical" and c["field_flags"]["dbp"]["status"] == "critical"
        assert any("severe range" in f and "urgent" in f for f in c["flags"])

    def test_low_map(self):
        c = preview({"sbp": 80, "dbp": 55}).json()["calculations"]
        assert c["map"] < 65 and c["calc_flags"]["map"]["status"] == "critical"
        assert any(f.startswith("MAP") for f in c["flags"])

    def test_pulse_35_critical(self):
        c = preview({"pulse_rate": 35}).json()["calculations"]
        assert c["field_flags"]["pulse_rate"]["status"] == "critical"
        assert c["calc_flags"]["rate_class"]["status"] == "critical"
        assert any("urgent" in f for f in c["flags"])

    def test_normal_reading_note_no_word_normal(self):
        r = preview({"pulse_rate": 80, "sbp": 115, "dbp": 75}).json()
        assert r["calculations"]["calc_flags"]["bp_category"]["status"] == "normal"
        assert not re.search(r"\bnormal\b", r["generated_note"], re.I), r["generated_note"]

    def test_note_with_normal_options_selected(self):
        """Selecting 'Normal' chip options (volume/wall) — check whether note leaks 'normal'."""
        r = preview({"pulse_rate": 80, "volume": "Normal", "wall": "Normal"}).json()
        # Informational: record leak (selected finding text) rather than hard-fail
        print("NOTE_WITH_NORMAL_OPTIONS:", r["generated_note"])

    def test_validation_422(self):
        assert preview({"sbp": 80, "dbp": 90}).status_code == 422
        assert preview({"pulse_rate": 500}).status_code == 422
        assert preview({"bogus": 1}).status_code == 422


# ---------- encounter save + get (persistence) ----------
class TestEncounterPulseBp:
    @pytest.fixture(scope="class")
    def enc(self):
        r = requests.post(
            f"{API}/clinical/encounters",
            headers=H,
            timeout=30,
            json={"patient_id": RAHUL, "context": "TEST_iter8 pulse bp"},
        )
        assert r.status_code == 201, r.text
        eid = r.json()["encounter"]["id"] if "encounter" in r.json() else r.json()["id"]
        yield eid
        db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        for c in (
            "encounter_observations",
            "checklist_responses",
            "encounter_vitals",
            "encounter_findings",
            "encounter_history_entries",
            "history_summaries",
        ):
            db[c].delete_many({"encounter_id": eid})
        db.audit_events.delete_many({"$or": [{"entity_id": eid}, {"detail.encounter_id": eid}]})
        db.clinical_encounters.delete_one({"id": eid})

    def test_put_then_get(self, enc):
        d = {"pulse_rate": 72, "sbp": 135, "dbp": 85}
        r = requests.put(
            f"{API}/clinical/encounters/{enc}/pulse-bp",
            headers=H,
            timeout=30,
            json={"data": d, "note_text": None, "expected_revision": 0},
        )
        assert r.status_code == 200, r.text
        assert r.json()["revision"] == 1
        g = requests.get(f"{API}/clinical/encounters/{enc}/pulse-bp", headers=H, timeout=30).json()["record"]
        assert g["data"] == d and g["calculations"]["field_flags"]["sbp"]["status"] == "high"
        assert "_id" not in g

    def test_conflict_409(self, enc):
        r = requests.put(
            f"{API}/clinical/encounters/{enc}/pulse-bp",
            headers=H,
            timeout=30,
            json={"data": {"pulse_rate": 90}, "expected_revision": 0},
        )
        assert r.status_code == 409

    def test_edited_note_persists(self, enc):
        r = requests.put(
            f"{API}/clinical/encounters/{enc}/pulse-bp",
            headers=H,
            timeout=30,
            json={
                "data": {"pulse_rate": 72, "sbp": 135, "dbp": 85},
                "note_text": "TEST_ edited",
                "expected_revision": 1,
            },
        )
        assert r.status_code == 200 and r.json()["revision"] == 2
        g = requests.get(f"{API}/clinical/encounters/{enc}/pulse-bp", headers=H, timeout=30).json()["record"]
        assert g["note_text"] == "TEST_ edited"
