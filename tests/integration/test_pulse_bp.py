"""Pulse & BP module: calculation, interpretation and documentation tests (pure functions + live API).
Run: cd medios-api && python -m pytest tests/test_pulse_bp.py -q -n 0
"""

import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from app.clinical import pulse_bp as P  # noqa: E402

API = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "http://localhost:8001") + "/api"
H = {"Authorization": "Bearer medios-demo-session-token-2026"}


def calc(**d):
    return P.calculate(d)


def test_pulse_pressure_and_map():
    c = calc(sbp=120, dbp=80)
    assert c["pulse_pressure"] == 40 and c["map"] == 93 and "pulse_pressure_note" not in c
    assert calc(sbp=100, dbp=85)["pulse_pressure_note"].startswith("Narrow")
    assert calc(sbp=170, dbp=70)["pulse_pressure_note"].startswith("Wide")
    assert "pulse_pressure" not in calc(sbp=120)  # missing input -> no calculation


@pytest.mark.parametrize("rate,cls", [(48, "Bradycardia"), (60, "Normal"), (100, "Normal"), (101, "Tachycardia")])
def test_rate_class(rate, cls):
    assert calc(pulse_rate=rate)["rate_class"].startswith(cls)


def test_interarm():
    c = calc(r_sbp=128, r_dbp=80, l_sbp=144, l_dbp=84)
    assert c["interarm_sbp_diff"] == 16 and c["interarm_dbp_diff"] == 4 and c["higher_arm"] == "Left"
    assert "left arm" in c["use_arm"] and any("Inter-arm" in f for f in c["flags"])
    assert not calc(r_sbp=120, l_sbp=128)["flags"]


def test_orthostatic():
    c = calc(sup_sbp=130, sup_dbp=80, sup_hr=70, st1_sbp=118, st1_dbp=78, st1_hr=82, st3_sbp=110, st3_dbp=78)
    assert c["orthostatic"]["st1"] == {"sbp_change": -12, "dbp_change": -2, "hr_change": 12}
    assert c["orthostatic"]["st3"]["sbp_change"] == -20 and c["orthostatic_hypotension"] is True
    assert calc(sup_sbp=130, sup_dbp=80, st3_sbp=125, st3_dbp=70)["orthostatic_hypotension"] is True  # DBP -10
    assert calc(sup_sbp=130, sup_dbp=80, st3_sbp=125, st3_dbp=71)["orthostatic_hypotension"] is False  # -5 / -9


def test_paradoxus():
    assert calc(pp_insp_sbp=100, pp_exp_sbp=110)["paradoxus_positive"] is False
    c = calc(pp_insp_sbp=95, pp_exp_sbp=112)
    assert c["paradoxus_mmHg"] == 17 and c["paradoxus_positive"] and any("paradoxus" in f.lower() for f in c["flags"])


def test_associations_are_possible_not_diagnoses():
    c = calc(
        rhythm="Irregularly irregular",
        character=["Collapsing / Water-hammer", "Slow-rising / Plateau"],
        rf_delay="Present",
        rr_delay="Present",
        alternans="Present",
        volume="High volume / Bounding",
    )
    found = {a["finding"] for a in c["possible_associations"]}
    assert {
        "Irregularly irregular rhythm",
        "Collapsing pulse",
        "Slow-rising pulse",
        "Radio-femoral delay",
        "Radio-radial delay",
        "Pulsus alternans",
        "Bounding pulse",
    } <= found
    assert all("possible_association" in a for a in c["possible_associations"])
    assert calc(rf_delay="Absent", rr_delay="Absent")["possible_associations"] == []


def test_note_never_documents_blank_as_normal():
    d = {
        "pulse_rate": 76,
        "rhythm": "Regular",
        "sbp": 120,
        "dbp": 80,
        "bp_arm": "Right",
        "position": "Sitting",
        "method": "Auscultatory",
    }
    n = P.note(d, P.calculate(d))
    assert "76 beats/minute" in n and "120/80 mmHg (right upper limb, sitting position, auscultatory method)" in n
    assert "Pulse pressure 40 mmHg. MAP 93 mmHg." in n
    assert "volume" not in n.split("\n")[0]  # volume not examined -> not mentioned
    assert "Not examined / not recorded:" in n and "Peripheral pulses" in n
    assert "normal" not in n.lower()
    assert P.note({}, P.calculate({})).startswith("No pulse")


def test_validation():
    assert P.validate({"pulse_rate": 900})
    assert P.validate({"sbp": 80, "dbp": 120})
    assert P.validate({"rhythm": "Chaotic"})
    assert P.validate({"made_up": 1})
    assert P.validate({"character": ["Normal", "Nope"]})
    assert not P.validate({"pulse_rate": 72, "character": ["Normal"], "prep": ["Rested ≥5 min"]})


def test_api_save_retrieve_and_revisions():
    pid = requests.get(f"{API}/patients", headers=H).json()[0]["id"]
    e = requests.post(f"{API}/clinical/encounters", headers=H, json={"patient_id": pid}).json()["id"]
    try:
        assert (
            requests.post(f"{API}/clinical/pulse-bp/preview", headers=H, json={"data": {"sbp": 120, "dbp": 80}}).json()[
                "calculations"
            ]["map"]
            == 93
        )
        assert (
            requests.put(
                f"{API}/clinical/encounters/{e}/pulse-bp", headers=H, json={"data": {"pulse_rate": 900}}
            ).status_code
            == 422
        )
        r1 = requests.put(
            f"{API}/clinical/encounters/{e}/pulse-bp",
            headers=H,
            json={"data": {"pulse_rate": 76, "sbp": 120, "dbp": 80, "volume": ""}},
        ).json()
        assert r1["revision"] == 1 and "volume" not in r1["data"] and r1["examiner_id"] and r1["created_at"]
        same = requests.put(
            f"{API}/clinical/encounters/{e}/pulse-bp",
            headers=H,
            json={"data": {"pulse_rate": 76, "sbp": 120, "dbp": 80}},
        ).json()
        assert same.get("unchanged")
        r2 = requests.put(
            f"{API}/clinical/encounters/{e}/pulse-bp",
            headers=H,
            json={"data": {"pulse_rate": 80}, "note_text": "Edited", "expected_revision": 1},
        ).json()
        assert r2["revision"] == 2 and r2["note_text"] == "Edited"
        assert (
            requests.put(
                f"{API}/clinical/encounters/{e}/pulse-bp",
                headers=H,
                json={"data": {"pulse_rate": 81}, "expected_revision": 1},
            ).status_code
            == 409
        )
        got = requests.get(f"{API}/clinical/encounters/{e}/pulse-bp", headers=H).json()["record"]
        assert got["revision"] == 2 and got["data"] == {"pulse_rate": 80}
    finally:
        from dotenv import load_dotenv
        from pymongo import MongoClient

        load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".env"))
        d = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        d.encounter_observations.delete_many({"encounter_id": e})
        d.clinical_encounters.delete_one({"id": e})
        d.audit_events.delete_many({"$or": [{"entity_id": e}, {"detail.encounter_id": e}]})


def test_paediatric_ranges_pals_and_aap():
    from app.clinical import pulse_bp as P

    c = P.calculate({"pulse_rate": 110, "sbp": 104, "dbp": 58}, 4, "Male")
    assert c["field_flags"]["pulse_rate"]["status"] == "normal"  # PALS 2–10 y: 60–140
    assert c["field_flags"]["sbp"]["status"] == "high"  # AAP boy 4 y screen SBP 102
    assert c["field_flags"]["dbp"]["status"] == "normal"  # DBP screen 60
    g = P.calculate({"sbp": 102, "dbp": 61}, 4, "Female")
    assert (
        g["field_flags"]["sbp"]["status"] == "normal" and g["field_flags"]["dbp"]["status"] == "normal"
    )  # girl 103/62
    low = P.calculate({"sbp": 70, "dbp": 40}, 5, "Male")  # PALS threshold 70+2*5 = 80
    assert low["field_flags"]["sbp"]["status"] == "low" and any("PALS hypotension" in f for f in low["flags"])
    assert "Tachycardia" not in P.note({"pulse_rate": 110}, P.calculate({"pulse_rate": 110}, 4, "Male"))
