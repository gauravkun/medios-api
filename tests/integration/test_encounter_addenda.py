"""Lock, addenda, change log and the neurology section of the encounter form (ADR-027, ADR-028)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from hub_helpers import NEURO_RESULTS, doctors, mdb

pytestmark = pytest.mark.integration
REASON = {"reason": "Family gave more history"}


@pytest.fixture(scope="module")
def people():
    with doctors("Doctor", "Doctor", "admin") as trio:
        yield trio


@pytest.fixture
def locked(people):
    """A completed encounter with one vital sign, a heart workup, an ECG and a document."""
    doc = people[0]
    pid = doc.patient()
    eid = doc.encounter(pid, context="Seen with daughter")
    doc.ok("POST", f"/clinical/encounters/{eid}/vitals", 201, json={"vitals": [bp(120, 80)]})
    legacy = doc.ok("POST", f"/clinical/encounters/{eid}/cardio-link")["encounter_id"]
    doc.ok("PATCH", f"/encounters/{legacy}", json={"cardio": {"presentation": "chest_pain", "answers": {"x": "1"}}})
    base = {"owner_id": doc.uid, "patient_id": pid, "encounter_id": legacy, "deleted_at": None}
    ecg, did = f"ecg_{eid}", f"doc_{eid}"
    mdb.ecg_studies.insert_one({"id": ecg, **base, "review_status": "CLINICIAN_REVIEW_PENDING", "created_at": "2026"})
    mdb.documents.insert_one({"id": did, **base, "title": "Cardio note", "type": "x", "content": "old", "version": 1})
    doc.no_medicines(eid)
    doc.complete(eid)
    return {"doc": doc, "pid": pid, "eid": eid, "legacy": legacy, "ecg": ecg, "did": did}


def bp(s: float, d: float) -> dict:
    return {"name": "bp", "value": s, "value_2": d, "unit": "mmHg"}


def start(who, eid: str) -> dict:
    return who.ok("POST", f"/clinical/encounters/{eid}/reopen", json=REASON)["addendum"]


def test_every_write_is_locked_after_completion(locked):
    d, e = locked["doc"], f"/clinical/encounters/{locked['eid']}"
    item = next(
        i["id"]
        for s in d.ok("GET", f"{e}/checklists")["checklists"][0]["template"]["sections"]
        for i in s["items"]
        if i["response_type"] == "state_only"
    )
    vital = d.ok("GET", f"{e}/vitals")["vitals"][0]["id"]
    writes = [
        ("PATCH", e, {"context": "changed"}),
        ("POST", f"{e}/complaints", {"free_text": "Cough"}),
        ("PUT", f"{e}/responses/{item}", {"state": "negative"}),
        ("POST", f"{e}/vitals", {"vitals": [bp(130, 85)]}),
        ("POST", f"{e}/vitals/{vital}/retract", {"reason": "typo"}),
        ("PUT", f"{e}/pulse-bp", {"data": {"pulse_rate": 80}}),
        ("POST", f"{e}/findings", {"system": "general", "text": "Pallor"}),
        ("POST", f"{e}/additional-history", {"domain": "family", "text": "Stroke"}),
        ("POST", f"{e}/history-summary", {"use_ai": False}),
        ("PUT", f"{e}/neuro", {"case_text": "Right facial droop."}),
        ("PATCH", f"/encounters/{locked['legacy']}", {"cardio": {}}),
        (
            "PATCH",
            f"/ecg/{locked['ecg']}/review",
            {"clinician_interpretation": "AF", "review_status": "CLINICIAN_EDITED"},
        ),
        ("PATCH", f"/ecg/{locked['ecg']}/structured", {"rate_bpm": 80}),
        ("POST", f"/ecg/{locked['ecg']}/compare", None),
        ("PATCH", f"/documents/{locked['did']}", {"content": "new"}),
        ("POST", "/documents/generate", {"encounter_id": locked["legacy"], "doc_type": "chief_complaints"}),
        (
            "POST",
            "/medications/confirm",
            {"patient_id": locked["pid"], "encounter_id": locked["eid"], "medications": []},
        ),
    ]
    for method, path, body in writes:
        r = d.call(method, path, json=body)
        assert r.status_code == 409, f"{method} {path} -> {r.status_code} {r.text[:200]}"
        assert "Start an addendum" in r.json()["detail"], path
    for enc_id in (locked["legacy"], locked["eid"]):
        up = d.call(
            "POST", f"/upload?patient_id={locked['pid']}&encounter_id={enc_id}", files={"file": ("a.png", b"x")}
        )
        assert up.status_code == 409
    for path in (f"/encounters/{locked['legacy']}", f"/ecg/{locked['ecg']}", f"/documents/{locked['did']}"):
        lock = d.ok("GET", path)["lock"]
        assert lock["locked"] is True and lock["encounter_id"] == locked["eid"], path
    assert d.ok("GET", e)["locked"] is True
    # reading and reopening an existing heart workup still works
    assert d.ok("POST", f"{e}/cardio-link")["encounter_id"] == locked["legacy"]


def test_addendum_unlocks_logs_changes_and_locks_again(locked):
    d, e = locked["doc"], f"/clinical/encounters/{locked['eid']}"
    assert d.call("POST", f"{e}/reopen", json={"reason": "x"}).status_code == 422
    assert d.call("POST", f"{e}/reopen", json={"reason": "      "}).status_code == 422
    a = start(d, locked["eid"])
    assert (a["seq"], a["reopened_from"], a["started_by"], a["by_admin"]) == (1, "completed", d.uid, False)
    hub = d.ok("GET", e)
    assert hub["locked"] is False and hub["open_addendum"]["id"] == a["id"]
    assert "addenda" not in hub["encounter"]
    assert d.call("POST", f"{e}/reopen", json=REASON).status_code == 409  # one at a time

    old = d.ok("GET", f"{e}/vitals")["vitals"][0]["id"]
    d.ok("POST", f"{e}/vitals/{old}/retract", json={"reason": "wrong arm"})
    d.ok("POST", f"{e}/vitals", 201, json={"vitals": [bp(150, 95)]})
    d.ok("PATCH", e, json={"context": "Seen with son"})
    d.ok(
        "PATCH",
        f"/encounters/{locked['legacy']}",
        json={"cardio": {"presentation": "chest_pain", "answers": {"x": "2"}}},
    )
    d.ok("PATCH", f"/ecg/{locked['ecg']}/structured", json={"rate_bpm": 80})
    d.ok("PATCH", f"/documents/{locked['did']}", json={"content": "new"})
    d.ok("PUT", f"{e}/neuro", json={"case_text": "Right facial droop.", "results": NEURO_RESULTS})

    done = d.ok("POST", f"{e}/addenda/{a['id']}/finalise")
    assert done["status"] == "completed" and done["addendum"]["finalised_by"] == d.uid
    assert d.ok("POST", f"{e}/addenda/{a['id']}/finalise")["addendum"] == done["addendum"]  # repeat is safe
    assert d.call("PATCH", e, json={"context": "late"}).status_code == 409

    log = d.ok("GET", f"{e}/addenda/{a['id']}")["changes"]
    seen = {(c["kind"], c["label"], c["action"], c["from"], c["to"]) for c in log}
    assert ("vital", "Blood pressure", "removed", "120/80 mmHg", None) in seen
    assert ("vital", "Blood pressure", "added", None, "150/95 mmHg") in seen
    assert ("encounter", "Context", "changed", "Seen with daughter", "Seen with son") in seen
    assert ("document", "Cardio note", "changed", "old", "new") in seen
    assert any(k == "heart_workup" and (b, t) == ("1", "2") for k, _, _, b, t in seen)
    assert any(k == "ecg" and "80" in (t or "") for k, _, _, _, t in seen)
    assert any(k == "neurology" and "Right facial droop." in (t or "") for k, _, _, _, t in seen)
    assert all(c["by_name"] == d.name and c["at"] for c in log)

    listed = d.ok("GET", f"{e}/addenda")["addenda"]
    assert [x["id"] for x in listed] == [a["id"]] and d.ok("GET", e)["counts"]["addenda"] == 1
    actions = {x["action"] for x in mdb.audit_events.find({"entity_id": locked["eid"]})}
    assert {"encounter_reopened", "encounter_addendum_finalised"} <= actions


def test_nothing_saved_in_an_addendum_is_missing_from_its_log(locked):
    d, e = locked["doc"], f"/clinical/encounters/{locked['eid']}"
    aid = start(d, locked["eid"])["id"]
    pulse = {"pulse_rate": 72, "sbp": 118, "dbp": 76}
    d.ok("PUT", f"{e}/pulse-bp", json={"data": pulse, "note_text": "Regular"})
    neuro = {"case_text": "Tremor.", "exam_done": ["Fundoscopy"]}
    d.ok("PUT", f"{e}/neuro", json=neuro)
    d.ok("POST", f"{e}/addenda/{aid}/finalise")

    aid = start(d, locked["eid"])["id"]
    d.ok("PUT", f"{e}/pulse-bp", json={"data": {**pulse, "pulse_rate": 128}, "note_text": "Regular"})  # same note
    d.ok("PUT", f"{e}/neuro", json={**neuro, "exam_done": ["Plantar reflex"]})
    where = f"patient_id={locked['pid']}&encounter_id={locked['eid']}"
    d.ok("POST", f"/upload?{where}", files={"file": ("old prescription.png", b"x")})
    body = {"patient_id": locked["pid"], "encounter_id": locked["eid"], "medications": []}
    refused = d.call("POST", "/medications/confirm", json=body)  # it would not be part of the prescription
    assert refused.status_code == 409 and "prescription" in refused.json()["detail"]
    d.ok("POST", f"{e}/addenda/{aid}/finalise")
    log = {c["label"]: c for c in d.ok("GET", f"{e}/addenda/{aid}")["changes"]}
    change = log["Pulse & blood pressure examination"]
    assert "Pulse rate: 72 /min" in change["from"] and "Pulse rate: 128 /min" in change["to"]
    change = log["Neurology findings"]
    assert "Fundoscopy" in change["from"] and "Plantar reflex" in change["to"]
    assert log["File"]["to"] == "old prescription.png" and log["File"]["by"] == d.uid


def test_a_patient_linked_in_an_addendum_is_in_the_log(people):
    d = people[0]
    pid, eid = d.patient(), d.encounter(None)
    e = f"/clinical/encounters/{eid}"
    d.no_medicines(eid)
    mdb.clinical_encounters.update_one({"id": eid}, {"$set": {"status": "completed"}})  # before the rule existed
    aid = start(d, eid)["id"]
    d.ok("PATCH", e, json={"patient_id": pid})
    d.ok("POST", f"{e}/addenda/{aid}/finalise")
    (change,) = [c for c in d.ok("GET", f"{e}/addenda/{aid}")["changes"] if c["label"] == "Patient"]
    assert change["action"] == "added" and change["from"] is None
    assert change["to"].startswith("Synthia Testcase · ") and pid not in change["to"]


def test_second_addendum_does_not_change_the_first_log(locked):
    d, e = locked["doc"], f"/clinical/encounters/{locked['eid']}"
    first = start(d, locked["eid"])
    d.ok("PATCH", e, json={"context": "one"})
    # an older app version finishes an addendum by completing the encounter
    assert d.ok("PATCH", e, json={"status": "completed"})["encounter"]["status"] == "completed"
    second = start(d, locked["eid"])
    d.ok("PATCH", e, json={"context": "two"})
    d.ok("POST", f"{e}/addenda/{second['id']}/finalise")
    assert second["seq"] == 2

    def ctx(a):
        return [
            (c["from"], c["to"]) for c in d.ok("GET", f"{e}/addenda/{a['id']}")["changes"] if c["label"] == "Context"
        ]

    assert ctx(first) == [("Seen with daughter", "one")]
    assert ctx(second) == [("one", "two")]


def test_only_one_of_many_simultaneous_starts_wins(locked):
    d, e = locked["doc"], f"/clinical/encounters/{locked['eid']}"
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: d.call("POST", f"{e}/reopen", json=REASON).status_code, range(6)))
    assert sorted(codes) == [200] + [409] * 5
    assert len(d.ok("GET", f"{e}/addenda")["addenda"]) == 1
    assert mdb.encounter_addendum_snapshots.count_documents({"encounter_id": locked["eid"]}) == 1


def test_admin_can_start_and_finalise_but_others_cannot(locked, people):
    owner, other, admin = people
    e = f"/clinical/encounters/{locked['eid']}"
    assert other.call("POST", f"{e}/reopen", json=REASON).status_code == 404
    assert other.call("GET", f"{e}/addenda").status_code == 404
    a = start(admin, locked["eid"])
    assert a["by_admin"] is True and a["started_by"] == admin.uid
    assert other.call("POST", f"{e}/addenda/{a['id']}/finalise").status_code == 404
    assert admin.call("PATCH", e, json={"context": "admin edit"}).status_code == 404  # content stays the owner's
    owner.ok("PATCH", e, json={"context": "owner edit"})
    admin.ok("POST", f"{e}/addenda/{a['id']}/finalise")
    ev = mdb.audit_events.find_one({"action": "encounter_reopened", "entity_id": locked["eid"]})
    assert ev["actor_id"] == admin.uid and "Family" not in str(ev)
    assert owner.call("POST", f"{e}/addenda/nope/finalise").status_code == 404


def test_reopenings_from_before_this_feature_are_listed(locked):
    d = locked["doc"]
    mdb.clinical_encounters.update_one(
        {"id": locked["eid"]},
        {
            "$push": {
                "status_history": {
                    "status": "in_progress",
                    "at": "2026-01-01",
                    "reopened_from": "completed",
                    "reason": "Old one",
                }
            }
        },
    )
    listed = d.ok("GET", f"/clinical/encounters/{locked['eid']}/addenda")["addenda"]
    assert [(x["legacy"], x["reason"]) for x in listed] == [(True, "Old one")]


# ---------------- neurology section ----------------
def test_neuro_is_saved_versioned_and_in_the_summary(people):
    d, other = people[0], people[1]
    eid = d.encounter(d.patient())
    e = f"/clinical/encounters/{eid}"
    assert d.ok("GET", f"{e}/neuro") == {"record": None}
    body = {
        "case_text": "Right facial droop. ",
        "manual_logics": {"stroke_type": True},
        "exam_done": ["b", "a", "a"],
        "results": NEURO_RESULTS,
    }
    one = d.ok("PUT", f"{e}/neuro", json={**body, "expected_revision": 0})
    assert one["revision"] == 1 and one["case_text"] == "Right facial droop." and one["exam_done"] == ["a", "b"]
    assert one["results"]["localisation"]["levels"][0]["level"] == "cerebrum"  # strongest first
    assert d.ok("PUT", f"{e}/neuro", json={**body, "expected_revision": 0})["unchanged"] is True  # retried save
    assert d.call("PUT", f"{e}/neuro", json={**body, "case_text": "Other", "expected_revision": 0}).status_code == 409
    hub = d.ok("GET", e)
    assert hub["encounter"]["status"] == "in_progress" and hub["encounter"]["history_status"] == "not_started"
    assert (hub["neuro"]["revision"], hub["neuro"]["top_level"], hub["neuro"]["has_findings"]) == (1, "cerebrum", True)
    st = d.ok("POST", f"{e}/history-summary", 201, json={"use_ai": False})["structured"]["neurology"]
    assert st["findings"] == "Right facial droop." and "Not a diagnosis" in st["support_note"]
    assert d.ok("PUT", f"{e}/neuro", json={"case_text": ""})["results"] is None  # cleared case keeps no results
    assert d.ok("GET", e)["neuro"] is None
    assert other.call("GET", f"{e}/neuro").status_code == 404
    assert other.call("PUT", f"{e}/neuro", json=body).status_code == 404


@pytest.mark.parametrize(
    "bad",
    [
        {"case_text": "x" * 20001},
        {"case_text": "x", "manual_logics": {"made_up": True}},
        {"case_text": "x", "results": {**NEURO_RESULTS, "diagnosis": "stroke"}},
        {
            "case_text": "x",
            "results": {
                **NEURO_RESULTS,
                "logics": [
                    {"id": "stroke_type", "title": "t", "low_confidence": False, "ranked": [{"dx": "a", "prob": 7}]}
                ],
            },
        },
        {"case_text": "x", "unknown": 1},
    ],
)
def test_neuro_rejects_bad_input(people, bad):
    d = people[0]
    eid = d.encounter(None)
    assert d.call("PUT", f"/clinical/encounters/{eid}/neuro", json=bad).status_code == 422


@pytest.mark.parametrize(
    ("before", "after"),
    [("CLINICIAN_REVIEW_PENDING",) * 2, ("CLINICIAN_REJECTED",) * 2, ("CLINICIAN_EDITED", "CLINICIAN_REVIEW_PENDING")],
)
def test_clearing_every_ecg_value_is_not_a_confirmation(people, before, after):
    d = people[0]
    ecg = {"id": f"clear_{d.uid}_{before}", "owner_id": d.uid, "patient_id": d.patient(), "encounter_id": None}
    mdb.ecg_studies.insert_one({**ecg, "deleted_at": None, "created_at": "2026", "review_status": before})
    url = f"/ecg/{ecg['id']}/structured"
    kept = d.ok("PATCH", url, json={"rate_bpm": 0, "st_grid": {"II": "ISO"}})
    assert (kept["review_status"], kept["clinician_structured"]["st_grid"]) == ("CLINICIAN_CONFIRMED", {"II": "ISO"})
    mdb.ecg_studies.update_one({"id": ecg["id"]}, {"$set": {"review_status": before}})
    for empty in ({}, {"st_grid": {}}, {"st_grid": {"II": "ISO"}, "rhythm": ""}):
        got = d.ok("PATCH", url, json=empty)
        assert (got["review_status"], got["clinician_structured"], got["clinician_interpretation"]) == (
            after,
            None,
            None,
        )
        mdb.ecg_studies.update_one({"id": ecg["id"]}, {"$set": {"review_status": before}})
