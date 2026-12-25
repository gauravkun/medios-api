"""The encounter hub as one form: the steps of a visit across every section, and what happens where sections meet."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from fastapi import HTTPException
from hub_helpers import NEURO_RESULTS, doctors, mdb
from pymongo import AsyncMongoClient

from app.clinical import addenda
from app.clinical.access import ClinicalRepo

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def pair():
    with doctors("Doctor", "Doctor") as people:
        yield people


def ecg(doc, pid: str, encounter_id: str) -> str:
    row = {
        "id": str(uuid.uuid4()),
        "owner_id": doc.uid,
        "patient_id": pid,
        "encounter_id": encounter_id,
        "ai_interpretation": {"rapid_read": "Synthetic"},
        "review_status": "CLINICIAN_REVIEW_PENDING",
        "deleted_at": None,
        "created_at": "2026-12-23T00:00:00+00:00",
    }
    mdb.ecg_studies.insert_one(row)
    return row["id"]


def test_a_whole_visit_from_start_to_addendum(pair):
    doc = pair[0]
    pid = doc.patient()
    eid = doc.encounter(pid)
    e = f"/clinical/encounters/{eid}"
    neuro = {
        "case_text": "Left facial droop since morning.",
        "manual_logics": {},
        "exam_done": [],
        "results": NEURO_RESULTS,
    }
    doc.ok("PUT", f"{e}/neuro", json={**neuro, "expected_revision": 0})
    doc.ok("PATCH", e, json={"status": "in_progress"})
    refused = doc.call("PATCH", e, json={"status": "completed"})
    assert refused.status_code == 422 and "prescription" in refused.json()["detail"]

    doc.ok("POST", f"{e}/prescription/items", 201, json={"items": [{"generic_name": "Aspirin", "strength": "75 mg"}]})
    doc.ok("PATCH", e, json={"status": "completed"})
    hub = doc.ok("GET", e)
    assert hub["locked"] and not hub["after_lock_pending"]
    assert (hub["counts"]["prescription_items"], hub["counts"]["documents"]) == (1, 1)
    assert hub["neuro"]["has_findings"]
    (rx,) = doc.ok("GET", f"{e}/documents")["documents"]
    assert rx["read_only"] and rx["type"] == "prescription" and rx["version"] == 1
    assert doc.ok("GET", f"{e}/prescription")["document"]["id"] == rx["id"]
    assert [m["generic_name"] for m in mdb.patient_medications.find({"patient_id": pid})] == ["Aspirin"]
    assert doc.call("PUT", f"{e}/neuro", json={**neuro, "expected_revision": 1}).status_code == 409

    aid = doc.ok("POST", f"{e}/reopen", json={"reason": "Weakness was missed"})["addendum"]["id"]
    doc.ok(
        "PUT", f"{e}/neuro", json={**neuro, "case_text": "Left facial droop, left arm weak.", "expected_revision": 1}
    )
    doc.ok("POST", f"{e}/prescription/items", 201, json={"items": [{"generic_name": "Atorvastatin"}]})
    report = {
        "patient_id": pid,
        "encounter_id": eid,
        "title": "Lipid profile",
        "report_date": "2026-12-20",
        "results": [
            {
                "panel": None,
                "name": "LDL",
                "value": "160",
                "unit": "mg/dL",
                "reference_range": "<100",
                "flag": "H",
                "page": 1,
            }
        ],
    }
    doc.ok("POST", "/clinical/lab-reports", 201, json=report)
    doc.ok("POST", f"{e}/addenda/{aid}/finalise")
    changes = doc.ok("GET", f"{e}/addenda/{aid}")["changes"]
    seen = {(c["kind"], c["label"], c["action"]) for c in changes}
    assert {
        ("neurology", "Neurology findings", "changed"),
        ("prescription", "Atorvastatin", "added"),
        ("lab_report", "Lipid profile", "added"),
    } <= seen
    assert next(c["to"] for c in changes if c["kind"] == "lab_report") == "LDL: 160 mg/dL H"
    (rx,) = doc.ok("GET", f"{e}/documents")["documents"]
    assert rx["version"] == 2 and [a["addendum_id"] for a in rx["amendments"]] == [aid]
    pdf = doc.call("GET", f"/documents/{rx['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_a_patient_is_linked_once_and_only_while_unlocked(pair):
    doc, other = pair
    pid, second = doc.patient(), doc.patient()
    eid = doc.encounter(None)
    e = f"/clinical/encounters/{eid}"
    assert doc.call("PATCH", e, json={"patient_id": other.patient()}).status_code == 404
    assert doc.call("PATCH", e, json={"patient_id": ""}).status_code == 422
    assert other.call("PATCH", e, json={"patient_id": pid}).status_code == 404
    doc.ok("PATCH", e, json={"patient_id": pid})
    assert doc.ok("GET", e)["patient"]["id"] == pid
    assert doc.ok("PATCH", e, json={"patient_id": pid})["unchanged"]
    assert doc.call("PATCH", e, json={"patient_id": second}).status_code == 409
    doc.no_medicines(eid)
    doc.complete(eid)
    old = doc.encounter(None)  # locked before a patient was required
    mdb.clinical_encounters.update_one({"id": old}, {"$set": {"status": "completed"}})
    assert doc.call("PATCH", f"/clinical/encounters/{old}", json={"patient_id": pid}).status_code == 409


def test_what_stays_and_what_goes_when_a_draft_is_removed(pair):
    doc = pair[0]
    pid = doc.patient()
    eid = doc.encounter(pid)
    e = f"/clinical/encounters/{eid}"
    lid = doc.ok("POST", f"{e}/cardio-link")["encounter_id"]
    study = ecg(doc, pid, lid)
    document = {
        "id": str(uuid.uuid4()),
        "owner_id": doc.uid,
        "patient_id": pid,
        "encounter_id": lid,
        "deleted_at": None,
    }
    mdb.documents.insert_one({**document, "title": "Synthetic", "type": "full_history", "content": "Synthetic"})
    assert doc.ok("DELETE", e)["removed"] == "hidden"

    assert doc.call("GET", f"/encounters/{lid}").status_code == 404
    assert doc.call("PATCH", f"/encounters/{lid}", json={"plan": "x"}).status_code == 404
    for method, path, body in (
        ("GET", "", None),
        ("PATCH", "", {"content": "x"}),
        ("GET", "/pdf", None),
        ("POST", "/pdf-link", None),
    ):
        assert doc.call(method, f"/documents/{document['id']}{path}", json=body).status_code == 404, (method, path)
    # An unreviewed ECG would never raise the ischaemia alert, so it must stay reviewable.
    assert doc.ok("GET", f"/ecg/{study}")["lock"] is None
    body = {"clinician_interpretation": "Sinus rhythm", "review_status": "CLINICIAN_CONFIRMED"}
    assert doc.ok("PATCH", f"/ecg/{study}/review", json=body)["review_status"] == "CLINICIAN_CONFIRMED"


def test_a_completion_cannot_land_on_a_removed_encounter(pair):
    doc = pair[0]
    eid = doc.encounter(doc.patient())
    doc.no_medicines(eid)

    async def complete_after_removal() -> int:
        db = AsyncMongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        repo = ClinicalRepo(db, {"user_id": doc.uid, "name": doc.name}, False)
        enc = await repo.require_encounter(eid)  # read just before the removal
        doc.ok("DELETE", f"/clinical/encounters/{eid}")
        with pytest.raises(HTTPException) as ex:
            await addenda.change_status(repo, enc, "completed")
        return ex.value.status_code

    assert asyncio.run(complete_after_removal()) == 409
    assert not mdb.clinical_encounters.find_one({"id": eid, "status": "completed"})


def test_records_cannot_point_at_another_doctors_patient(pair):
    doc, other = pair
    theirs = other.patient()
    body = {"patient_id": theirs, "encounter_id": None, "medications": [{"generic_name": "Aspirin"}]}
    assert doc.call("POST", "/medications/confirm", json=body).status_code == 404


@pytest.mark.parametrize("text", ["+91", "(", "a)b", "[", "*"])
def test_patient_search_treats_typed_text_as_text(pair, text):
    doc = pair[0]
    pid = doc.patient(phone=f"{text} 555 0100")
    found = doc.call("GET", "/patients", params={"search": text})
    assert found.status_code == 200 and pid in [p["id"] for p in found.json()]


def test_a_document_title_with_quotes_or_hindi_still_downloads(pair):
    doc = pair[0]
    row = {"id": str(uuid.uuid4()), "owner_id": doc.uid, "patient_id": doc.patient(), "encounter_id": None}
    mdb.documents.insert_one(
        {**row, "title": 'A "quoted" \u0928\u094b\u091f', "type": "hopi", "content": "x", "deleted_at": None}
    )
    pdf = doc.call("GET", f"/documents/{row['id']}/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-disposition"].startswith("inline; filename*=UTF-8''A%20%22")
