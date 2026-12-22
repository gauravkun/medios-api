"""Reading routes and saved lab reports (docs/specs/encounter-hub.md section 6). Synthetic data only.

The test API has no AI key, so a readable file ends in 503 here; the answers themselves are covered by the unit tests
with a fake model (tests/unit/test_vision*.py).
"""

from __future__ import annotations

import os
import uuid

import pymupdf
import pytest
import requests
from hub_helpers import API, doctors, mdb

pytestmark = pytest.mark.integration
without_ai_key = pytest.mark.skipif(bool(os.environ.get("ANTHROPIC_API_KEY")), reason="would call the real model")
READ = "/clinical/lab-reports/read"
REPORTS = "/clinical/lab-reports"
RESULT = {"panel": "CBC", "name": "Haemoglobin", "value": "9.10", "unit": "g/dL", "reference_range": "12.0 - 15.0"}


@pytest.fixture(scope="module")
def people():
    with doctors("Doctor", "Doctor") as pair:
        yield pair


@pytest.fixture
def doc():
    """A doctor of its own per test, because every reading route has a rate limit per doctor."""
    with doctors("Doctor") as (one,):
        yield one


def pdf(pages: int = 1, **save) -> bytes:
    made = pymupdf.open()
    for _ in range(pages):
        made.new_page().insert_text((72, 72), "Synthetic laboratory report")
    return made.tobytes(**save)


def png() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), False)
    pix.clear_with(255)
    return pix.tobytes("png")


def upload(who, content: bytes, name: str = "a.pdf", **params) -> str:
    return who.ok("POST", "/upload", params=params, files={"file": (name, content)})["id"]


def reading_calls(attachment_id: str) -> list[tuple[str, dict]]:
    body = {"attachment_id": attachment_id}
    return [("/medications/extract", body), (READ, body), ("/ecg/analyze", {**body, "patient_id": "p"})]


def report(pid: str, **extra) -> dict:
    return {"patient_id": pid, "title": "Complete blood count", "results": [RESULT], **extra}


# --- reading a file ------------------------------------------------------------------------------------------
def test_reading_needs_a_signed_in_doctor():
    for path, body in reading_calls("x"):
        assert requests.post(API + path, json=body, timeout=30).status_code == 401, path


def test_reading_another_doctors_or_a_deleted_file_is_404(people):
    mine, other = people
    foreign = upload(other, png(), "a.png")
    deleted = upload(mine, png(), "a.png")
    mdb.attachments.update_one({"id": deleted}, {"$set": {"deleted_at": "2026-12-01"}})
    for aid in (foreign, deleted, "nope"):
        for path, body in reading_calls(aid):
            assert mine.call("POST", path, json=body).status_code == 404, (path, aid)


def test_reading_rejects_bad_bodies(people):
    for path, body in reading_calls("x"):
        for bad in (
            {**body, "attachment_id": ""},
            {**body, "attachment_id": {"$ne": None}},
            {**body, "model": "x"},
            {},
        ):
            assert people[0].call("POST", path, json=bad).status_code == 422, (path, bad)


@pytest.mark.parametrize(
    ("content", "words"),
    [
        (b"", "empty"),
        (b"just text", "Use an image"),
        (b"%PDF-1.4 broken", "damaged"),
        (pdf(11), "11 pages"),
        (pdf(1, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y"), "password-protected"),
    ],
)
def test_unreadable_files_are_explained(doc, content, words):
    aid = upload(doc, content)
    for path in ("/medications/extract", READ):
        r = doc.call("POST", path, json={"attachment_id": aid})
        assert r.status_code == 400 and words in r.json()["detail"], (path, r.text)


@without_ai_key
def test_readable_files_reach_the_model(doc):
    """503 = the file was accepted and only the AI key is missing. The upload's name and type do not matter."""
    for content, name in ((pdf(2), "scan.jpg"), (png(), "photo.pdf")):
        aid = upload(doc, content, name)
        for path in ("/medications/extract", READ):
            r = doc.call("POST", path, json={"attachment_id": aid})
            assert r.status_code == 503 and r.json()["detail"] == "AI service is not configured", r.text
    assert not mdb.lab_reports.count_documents({"owner_id": doc.uid})  # reading never saves
    usage = {u["feature"]: u["usage_count"] for u in mdb.usage_records.find({"user_id": doc.uid})}
    assert usage == {"ocr": 2, "lab_report_ocr": 2}
    sent = mdb.audit_events.find({"actor_id": doc.uid, "action": "lab_report_file_sent_to_reader"})
    assert sorted((s["detail"]["provider"], s["detail"]["pages"]) for s in sent) == [("anthropic", 1), ("anthropic", 2)]


def test_reading_routes_are_rate_limited(doc):
    for path, body in reading_calls("nope"):
        codes = [doc.call("POST", path, json=body).status_code for _ in range(11)]
        assert codes == [404] * 10 + [429], path


@without_ai_key
def test_ecg_reading_records_who_read_it(doc):
    pid = doc.patient()
    study = doc.ok("POST", "/ecg/analyze", json={"attachment_id": upload(doc, png(), "e.png"), "patient_id": pid})
    # unchanged behaviour: the tracing is kept for the doctor's own reading even when the model could not read it
    assert study["consensus"]["passes"] == 0 and study["ai_interpretation"]["quality"]["grade"] == "NON_DIAGNOSTIC"
    assert study["provenance"]["provider"] == "anthropic" and study["provenance"]["model"] == study["model"]
    r = doc.call("POST", "/ecg/analyze", json={"attachment_id": upload(doc, pdf()), "patient_id": pid})
    assert r.status_code == 400 and "image" in r.json()["detail"]


# --- saved lab reports ---------------------------------------------------------------------------------------
def test_saved_reports_need_a_signed_in_doctor():
    for method, path in (
        ("POST", REPORTS),
        ("GET", REPORTS),
        ("GET", f"{REPORTS}/x"),
        ("POST", f"{REPORTS}/x/retract"),
    ):
        assert requests.request(method, API + path, json={}, timeout=30).status_code == 401, path


def test_save_and_read_back(people):
    d = people[0]
    pid = d.patient()
    eid = d.encounter(pid)
    aid = upload(d, pdf(), patient_id=pid, encounter_id=eid)
    result = {**RESULT, "flag": "L", "page": 1}
    body = report(
        pid,
        encounter_id=eid,
        attachment_id=aid,
        results=[result, {"name": "Potassium", "value": None}],
        lab_name="Synthetic Lab",
        report_date="2026-03-12",
        collected_date="2026-03-11",
        notes="Sample haemolysed",
        reader={"provider": "medgemma", "model": "google/medgemma-2-E4B-it"},
    )
    saved = d.ok("POST", REPORTS, 201, json=body)
    assert saved["results"][0] == result  # as printed, nothing converted
    assert saved["results"][1]["flag"] is None and saved["report_date"] == "2026-03-12"
    assert saved["confirmed_by"] == d.uid and saved["confirmed_by_name"] == d.name and saved["confirmed_at"]
    assert saved["reader"]["provider"] == "medgemma" and saved["owner_id"] == d.uid and "_id" not in saved
    assert d.ok("GET", f"{REPORTS}/{saved['id']}") == saved
    assert d.ok("GET", f"/clinical/encounters/{eid}")["encounter"]["status"] == "in_progress"  # first data entry
    events = list(mdb.audit_events.find({"entity_id": saved["id"]}))
    assert {"create", "lab_report_saved"} <= {e["action"] for e in events}
    assert "Haemoglobin" not in str(events) and "haemolysed" not in str(events)


def test_reports_belong_to_their_doctor(people):
    mine, other = people
    pid = mine.patient()
    rid = mine.ok("POST", REPORTS, 201, json=report(pid))["id"]
    assert other.call("GET", f"{REPORTS}/{rid}").status_code == 404
    assert other.call("POST", f"{REPORTS}/{rid}/retract", json={"reason": "not mine"}).status_code == 404
    assert other.call("GET", REPORTS, params={"patient_id": pid}).status_code == 404
    assert mine.ok("GET", f"{REPORTS}/{rid}")["retracted_at"] is None

    own = other.patient()
    for foreign in (
        report(pid),
        report(own, encounter_id=mine.encounter(pid)),
        report(own, attachment_id=upload(mine, pdf())),
        report("nope"),
    ):
        assert other.call("POST", REPORTS, json=foreign).status_code == 404, foreign
    assert not mdb.lab_reports.count_documents({"owner_id": other.uid})


def test_report_cannot_mix_two_patients(people):
    d = people[0]
    one, two = d.patient(), d.patient()
    for extra in ({"encounter_id": d.encounter(one)}, {"attachment_id": upload(d, pdf(), patient_id=one)}):
        r = d.call("POST", REPORTS, json=report(two, **extra))
        assert r.status_code == 422 and "different patient" in r.json()["detail"], r.text


def test_report_waits_until_the_encounter_has_a_patient(people):
    d = people[0]
    pid, eid = d.patient(), d.encounter(None)
    r = d.call("POST", REPORTS, json=report(pid, encounter_id=eid))  # the encounter may still go to another patient
    assert r.status_code == 422 and "Link the patient" in r.json()["detail"]
    d.ok("PATCH", f"/clinical/encounters/{eid}", json={"patient_id": pid})
    d.ok("POST", REPORTS, 201, json=report(pid, encounter_id=eid))


def test_validation(people):
    d = people[0]
    pid = d.patient()
    for bad in (
        {"results": []},
        {"results": [{**RESULT, "flag": "very low"}]},
        {"results": [{**RESULT, "interpretation": "anaemia"}]},
        {"results": [{**RESULT, "name": " "}]},
        {"report_date": "12/03/2026"},
        {"report_date": "2199-01-01"},
        {"owner_id": "someone"},
        {"patient_id": {"$ne": None}},
    ):
        assert d.call("POST", REPORTS, json={**report(pid), **bad}).status_code == 422, bad
    for query in ({}, {"patient_id": pid, "limit": 101}, {"patient_id": pid, "skip": -1}):
        assert d.call("GET", REPORTS, params=query).status_code == 422, query
    rid = d.ok("POST", REPORTS, 201, json=report(pid))["id"]
    for reason in ("", "ab", "      ", "x" * 301):
        assert d.call("POST", f"{REPORTS}/{rid}/retract", json={"reason": reason}).status_code == 422, reason


def test_list_is_newest_first_and_hides_retracted(people):
    d = people[0]
    pid = d.patient()
    ids = {
        day: d.ok("POST", REPORTS, 201, json=report(pid, report_date=day))["id"]
        for day in ("2025-05-01", None, "2026-02-01", "2026-01-15")
    }
    d.ok("POST", REPORTS, 201, json=report(d.patient(), report_date="2026-03-01"))  # someone else's results
    listed = d.ok("GET", REPORTS, params={"patient_id": pid})
    assert [x["report_date"] for x in listed["reports"]] == ["2026-02-01", "2026-01-15", "2025-05-01", None]
    assert listed["total"] == 4

    first = d.ok("POST", f"{REPORTS}/{ids['2026-02-01']}/retract", json={"reason": " Wrong patient's file "})
    assert first["retracted_reason"] == "Wrong patient's file" and first["retracted_by"] == d.uid
    assert first["retracted_at"] and first["retracted_by_name"] == d.name and first["results"]  # kept on record
    again = d.ok("POST", f"{REPORTS}/{ids['2026-02-01']}/retract", json={"reason": "second try"})
    assert again == first

    listed = d.ok("GET", REPORTS, params={"patient_id": pid, "limit": 2})
    assert [x["report_date"] for x in listed["reports"]] == ["2026-01-15", "2025-05-01"] and listed["total"] == 3
    rest = d.ok("GET", REPORTS, params={"patient_id": pid, "limit": 2, "skip": 2})
    assert [x["id"] for x in rest["reports"]] == [ids[None]]
    everything = d.ok("GET", REPORTS, params={"patient_id": pid, "include_retracted": True})
    assert everything["total"] == 4 and everything["reports"][0]["retracted_at"]


def test_locked_encounter_needs_an_addendum(people):
    d = people[0]
    pid = d.patient()
    eid = d.encounter(pid)
    before = d.ok("POST", REPORTS, 201, json=report(pid, encounter_id=eid))["id"]
    d.no_medicines(eid)
    d.complete(eid)
    for path, body in ((REPORTS, report(pid, encounter_id=eid)), (f"{REPORTS}/{before}/retract", {"reason": "typo"})):
        r = d.call("POST", path, json=body)
        assert r.status_code == 409 and "Start an addendum" in r.json()["detail"], path
    r = d.call("POST", "/ecg/analyze", json={"attachment_id": upload(d, png()), "patient_id": pid, "encounter_id": eid})
    assert r.status_code == 409
    d.ok("POST", REPORTS, 201, json=report(pid))  # the patient's list itself is never locked

    addendum = d.ok("POST", f"/clinical/encounters/{eid}/reopen", json={"reason": "Report was mistyped"})["addendum"]
    added = d.ok("POST", REPORTS, 201, json=report(pid, encounter_id=eid))
    assert added["addendum_id"] == addendum["id"]
    gone = d.ok("POST", f"{REPORTS}/{before}/retract", json={"reason": "typo"})
    assert gone["retracted_addendum_id"] == addendum["id"]


def test_removed_encounter_and_patient(people):
    d = people[0]
    pid = d.patient()
    eid = d.encounter(pid)
    rid = d.ok("POST", REPORTS, 201, json=report(pid, encounter_id=eid))["id"]
    mdb.clinical_encounters.update_one({"id": eid}, {"$set": {"deleted_at": "2026-12-01"}})
    assert d.call("POST", REPORTS, json=report(pid, encounter_id=eid)).status_code == 404
    d.ok("POST", f"{REPORTS}/{rid}/retract", json={"reason": "Entered in error"})  # still possible afterwards
    mdb.patients.update_one({"id": pid}, {"$set": {"deleted_at": "2026-12-01"}})
    assert d.call("POST", REPORTS, json=report(pid)).status_code == 404
    assert d.call("GET", REPORTS, params={"patient_id": pid}).status_code == 404
    assert d.call("GET", f"{REPORTS}/{uuid.uuid4()}").status_code == 404
