"""Removing an unfinished encounter, and the unfinished encounters on Home (ADR-031, spec section 5)."""

from __future__ import annotations

import asyncio
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
import requests
from hub_helpers import API, NEURO_RESULTS, doctors, mdb
from pymongo import AsyncMongoClient

from app.clinical import drafts
from app.clinical.access import ClinicalRepo

pytestmark = pytest.mark.integration
SECRET = "Synthetic private words"


@pytest.fixture(scope="module")
def people():
    with doctors("Doctor", "Doctor", "admin") as trio:
        yield trio


@pytest.fixture
def doc():
    """A doctor of their own, for tests that count what is on Home."""
    with doctors("Doctor") as (one,):
        yield one


def url(eid: str) -> str:
    return f"/clinical/encounters/{eid}"


def stored(eid: str) -> dict | None:
    return mdb.clinical_encounters.find_one({"id": eid})


def workup(d, eid: str) -> str:
    return d.ok("POST", f"{url(eid)}/cardio-link")["encounter_id"]


def audit(eid: str, action: str) -> dict | None:
    return mdb.audit_events.find_one({"entity_id": eid, "action": action})


# ---------------- who may remove what ----------------
def test_only_the_owner_can_remove(people):
    owner, other, admin = people
    eid = owner.encounter(owner.patient())
    assert requests.delete(API + url(eid), timeout=30).status_code == 401
    assert other.call("DELETE", url(eid)).status_code == 404
    assert admin.call("DELETE", url(eid)).status_code == 404
    assert owner.call("DELETE", url("no-such-encounter")).status_code == 404
    assert not stored(eid).get("deleted_at")
    owner.ok("GET", url(eid))


@pytest.mark.parametrize("state", ["completed", "closed", "addendum_open", "reopened_before_addenda"])
def test_an_encounter_that_was_ever_completed_cannot_be_removed(people, state):
    d = people[0]
    eid = d.encounter(d.patient())
    if state == "closed":
        d.no_medicines(eid)
        d.ok("PATCH", url(eid), json={"status": "closed"})
    elif state == "reopened_before_addenda":
        entry = {"status": "in_progress", "reopened_from": "completed"}
        mdb.clinical_encounters.update_one({"id": eid}, {"$push": {"status_history": entry}})
    else:
        d.no_medicines(eid)
        d.complete(eid)
        if state == "addendum_open":
            d.ok("POST", f"{url(eid)}/reopen", json={"reason": "Family gave more history"})
    r = d.call("DELETE", url(eid))
    assert r.status_code == 409 and "cannot be removed" in r.json()["detail"]
    assert not stored(eid).get("deleted_at")
    d.ok("GET", url(eid))


# ---------------- blank: erased ----------------
def test_a_blank_encounter_is_erased_with_its_unused_heart_workup(people):
    d = people[0]
    eid = d.encounter(d.patient())  # one chosen complaint, no answers
    lid = workup(d, eid)
    d.ok(
        "PATCH", f"/encounters/{lid}", json={"cardio": {"presentation": None, "answers": {}}}
    )  # opened, nothing chosen
    assert d.ok("DELETE", url(eid)) == {"id": eid, "removed": "erased"}
    assert stored(eid) is None and mdb.encounters.find_one({"id": lid}) is None
    assert d.call("DELETE", url(eid)).status_code == 404
    assert d.call("GET", f"/encounters/{lid}").status_code == 404
    assert audit(eid, "encounter_erased")["detail"] == {"heart_workups": 1}


# ---------------- anything entered: hidden and kept ----------------
def answer(d, eid):
    sections = d.ok("GET", f"{url(eid)}/checklists")["checklists"][0]["template"]["sections"]
    item = next(i["id"] for s in sections for i in s["items"] if i["response_type"] == "state_only")
    d.ok("PUT", f"{url(eid)}/responses/{item}", json={"state": "not_assessed"})


def retracted_vital(d, eid):
    bp = {"name": "bp", "value": 120, "value_2": 80, "unit": "mmHg"}
    vid = d.ok("POST", f"{url(eid)}/vitals", 201, json={"vitals": [bp]})["saved"][0]["id"]
    d.ok("POST", f"{url(eid)}/vitals/{vid}/retract", json={"reason": "typo"})


def row(coll: str, on_workup: bool = False):
    """A record as another part of the app stores it, on the encounter or on its heart workup."""

    def add(d, eid):
        ref = workup(d, eid) if on_workup else eid
        mdb[coll].insert_one({"id": str(uuid.uuid4()), "owner_id": d.uid, "encounter_id": ref, "deleted_at": None})

    return add


def used_workup(d, eid):
    d.ok("PATCH", f"/encounters/{workup(d, eid)}", json={"cardio": {"presentation": "chest_pain", "answers": {}}})


def second_workup(d, eid):
    """A double tap on "heart workup" can leave one that the encounter does not point at."""
    lid = workup(d, eid)
    copy = {**mdb.encounters.find_one({"id": lid}, {"_id": 0}), "id": str(uuid.uuid4()), "assessment": SECRET}
    mdb.encounters.insert_one(copy)


def plan(d, eid):
    mdb.clinical_encounters.update_one({"id": eid}, {"$set": {"prescription": {"no_medicines": True}}})


ENTRIES = {
    "context": lambda d, eid: d.ok("PATCH", url(eid), json={"context": SECRET}),
    "free_text_complaints": lambda d, eid: d.ok("POST", f"{url(eid)}/complaints", 201, json={"free_text": SECRET}),
    "checklist_responses": answer,
    "encounter_vitals": retracted_vital,
    "encounter_findings": lambda d, eid: d.ok(
        "POST", f"{url(eid)}/findings", 201, json={"system": "general", "text": SECRET}
    ),
    "encounter_observations": lambda d, eid: d.ok("PUT", f"{url(eid)}/pulse-bp", json={"data": {"pulse_rate": 80}}),
    "encounter_history_entries": lambda d, eid: d.ok(
        "POST", f"{url(eid)}/additional-history", 201, json={"domain": "family", "text": SECRET}
    ),
    "history_summaries": lambda d, eid: d.ok("POST", f"{url(eid)}/history-summary", 201, json={"use_ai": False}),
    "encounter_prescription_items": lambda d, eid: mdb.encounter_prescription_items.insert_one(
        {"owner_id": d.uid, "encounter_id": eid, "item_key": "a", "revision": 1, "status": "removed", "created_at": "x"}
    ),
    "prescription_plan": plan,
    "lab_reports": row("lab_reports"),
    "documents": row("documents"),
    "attachments": row("attachments"),
    "ecg_studies": row("ecg_studies", on_workup=True),
    "patient_medications": row("patient_medications", on_workup=True),
    "heart_workups": used_workup,
}


@pytest.mark.parametrize("kind", ENTRIES)
def test_anything_entered_hides_instead_of_erasing(people, kind):
    d = people[0]
    eid = d.encounter(d.patient())
    ENTRIES[kind](d, eid)
    assert d.ok("DELETE", url(eid)) == {"id": eid, "removed": "hidden"}
    kept = stored(eid)
    assert kept["deleted_at"] and kept["deleted_by"] == d.uid
    detail = audit(eid, "encounter_hidden")["detail"]
    assert detail["entered"] == {kind: 1}  # counts only
    assert d.call("GET", url(eid)).status_code == 404
    assert d.call("DELETE", url(eid)).status_code == 404


def test_neurology_findings_are_kept_with_the_hidden_encounter(people):
    d = people[0]
    eid = d.encounter(d.patient())
    d.ok("PUT", f"{url(eid)}/neuro", json={"case_text": "Right facial droop.", "results": NEURO_RESULTS})
    assert d.ok("DELETE", url(eid))["removed"] == "hidden"
    assert d.call("GET", f"{url(eid)}/neuro").status_code == 404
    kept = mdb.encounter_observations.find_one({"encounter_id": eid, "kind": "neuro_case"})
    assert kept["case_text"] == "Right facial droop." and kept["results"]["localisation"]["sub"] == "mca_cortex"


def test_neurology_case_that_was_cleared_again_still_counts(people):
    d = people[0]
    eid = d.encounter(None)
    d.ok("PUT", f"{url(eid)}/neuro", json={"case_text": "Right facial droop."})
    d.ok("PUT", f"{url(eid)}/neuro", json={"case_text": ""})
    assert d.ok("DELETE", url(eid))["removed"] == "hidden"


def test_a_second_heart_workup_is_not_missed(people):
    d = people[0]
    eid = d.encounter(d.patient())
    second_workup(d, eid)
    assert d.ok("DELETE", url(eid))["removed"] == "hidden"
    assert all(w["deleted_at"] for w in mdb.encounters.find({"clinical_encounter_id": eid}))


def test_hidden_encounter_disappears_everywhere_but_ecg_and_files_stay(doc):
    d, request_id = doc, f"req-{uuid.uuid4()}"
    pid = d.patient()
    eid = d.encounter(pid, client_request_id=request_id, context=SECRET)
    lid = workup(d, eid)
    base = {
        "owner_id": d.uid,
        "patient_id": pid,
        "deleted_at": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    for coll, ref in (("documents", eid), ("documents", lid), ("ecg_studies", lid), ("attachments", lid)):
        mdb[coll].insert_one({"id": f"{coll}_{ref}", "encounter_id": ref, "title": "Synthetic", "content": "x", **base})
    unrelated = {"id": f"documents_other_{eid}", "encounter_id": "another", "title": "Other", "content": "x", **base}
    mdb.documents.insert_one(unrelated)
    assert d.ok("DELETE", url(eid))["removed"] == "hidden"

    for params in ({}, {"patient_id": pid}, {"status": "pending"}):
        listed = d.ok("GET", "/clinical/encounters", params=params)
        assert (listed["items"], listed["total"]) == ([], 0)
    for path in ("", "/checklists", "/vitals", "/findings", "/neuro", "/addenda", "/history-summary", "/pulse-bp"):
        assert d.call("GET", url(eid) + path).status_code == 404, path
    assert d.call("PATCH", url(eid), json={"context": "late"}).status_code == 404
    assert d.call("PATCH", f"/encounters/{lid}", json={"plan": "late"}).status_code == 404
    again = {"patient_id": pid, "setting": "OPD", "client_request_id": request_id}
    assert d.call("POST", "/clinical/encounters", json=again).status_code == 409

    page = d.ok("GET", f"/patients/{pid}")
    assert page["encounters"] == [] and [x["id"] for x in page["documents"]] == [unrelated["id"]]
    assert [x["id"] for x in page["attachments"]] == [f"attachments_{lid}"]
    assert [x["id"] for x in d.ok("GET", f"/ecg?patient_id={pid}")] == [f"ecg_studies_{lid}"]
    assert [x["id"] for x in d.ok("GET", f"/documents?patient_id={pid}")] == [unrelated["id"]]
    home = d.ok("GET", "/dashboard")
    assert home["pending_encounters"] == {"items": [], "total": 0} and home["pending_documentation"] == []
    assert home["today_patients"] == [] and [x["id"] for x in home["recent_documents"]] == [unrelated["id"]]
    assert (home["stats"]["patients_today"], home["stats"]["documents_pending"]) == (0, 0)

    # app/api/routers/encounters.py still opens it by id, read-only; 404 once it filters `deleted_at`
    legacy = d.call("GET", f"/encounters/{lid}")
    assert legacy.status_code == 404 or legacy.json()["lock"]["locked"] is True


# ---------------- things happening at the same moment ----------------
def test_only_one_of_many_simultaneous_removals_answers(people):
    d = people[0]
    eid = d.encounter(d.patient(), context=SECRET)
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: d.call("DELETE", url(eid)).status_code, range(6)))
    assert sorted(codes) == [200] + [404] * 5


@pytest.mark.parametrize("target", ["clinical_encounters", "encounters"])
def test_a_save_that_lands_while_removing_is_not_erased(people, monkeypatch, target):
    d = people[0]
    eid = d.encounter(d.patient())
    saved_id = workup(d, eid) if target == "encounters" else eid
    look = drafts.content

    async def look_then_save(repo, enc, workups):
        entered = await look(repo, enc, workups)
        assert entered == {}  # it really was blank when we looked
        mdb[target].update_one({"id": saved_id}, {"$set": {"plan": SECRET, "updated_at": "later"}})
        return entered

    async def run():
        client = AsyncMongoClient(os.environ["MONGO_URL"])
        try:
            repo = ClinicalRepo(client[os.environ["DB_NAME"]], {"user_id": d.uid})
            return await drafts.remove(repo, eid)
        finally:
            await client.close()

    monkeypatch.setattr(drafts, "content", look_then_save)
    assert asyncio.run(run()) == {"id": eid, "removed": "hidden"}
    assert mdb[target].find_one({"id": saved_id})["plan"] == SECRET
    assert stored(eid)["deleted_at"]


# ---------------- Home ----------------
def at(days: int = 0, minutes: int = 0) -> str:
    """Counted back from noon, so a run just after midnight still falls on today."""
    noon = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    return (noon - timedelta(days=days, minutes=minutes)).isoformat()


def test_dashboard_needs_a_session():
    assert requests.get(f"{API}/dashboard", timeout=30).status_code == 401


def test_dashboard_counts_both_forms_once(doc, people):
    d, other = doc, people[1]
    other.encounter(other.patient())  # another doctor's work never shows
    ann, ben, old = d.patient(first_name="Ann"), d.patient(first_name="Ben"), d.patient(first_name="Old")
    eid = d.encounter(ann, encounter_at=at(minutes=5))
    lid = workup(d, eid)
    d.ok("PATCH", f"/encounters/{lid}", json={"status": "draft"})  # still part of its hub encounter
    unlinked = d.encounter(None, complaints=[], encounter_at=at(minutes=1))
    d.encounter(old, encounter_at=at(days=3))
    legacy = d.ok("POST", "/encounters", json={"patient_id": ben})["id"]  # the earlier form
    done = d.encounter(ann, encounter_at=at(minutes=9))
    d.no_medicines(done)
    d.complete(done)

    home = d.ok("GET", "/dashboard")
    assert {"today_patients", "pending_documentation", "recent_patients", "recent_documents", "stats"} <= set(home)
    assert {p["id"] for p in home["today_patients"]} == {ann, ben}
    assert [e["id"] for e in home["pending_documentation"]] == [legacy]
    assert home["stats"] == {
        "patients_today": 2,
        "documents_completed": home["stats"]["documents_completed"],  # completing may create a prescription document
        "documents_pending": 4,
        "total_patients": 3,
    }
    waiting = home["pending_encounters"]
    assert waiting["total"] == 3 and [e["id"] for e in waiting["items"]][:2] == [unlinked, eid]
    assert waiting["items"][0]["patient"] is None
    first = waiting["items"][1]
    assert set(first) == {
        "id",
        "status",
        "encounter_at",
        "setting",
        "presenting_complaint",
        "patient",
        "open_addendum",
    }
    assert first["patient"] == {"id": ann, "first_name": "Ann", "last_name": "Testcase"}
    assert (first["status"], first["setting"], first["open_addendum"]) == ("draft", "OPD", None)

    d.ok("POST", f"{url(done)}/reopen", json={"reason": "Family gave more history"})
    reopened = next(e for e in d.ok("GET", "/dashboard")["pending_encounters"]["items"] if e["id"] == done)
    assert reopened["open_addendum"]["seq"] == 1


def test_dashboard_lists_ten_but_counts_all(doc):
    pid = doc.patient()
    ids = [doc.encounter(pid, encounter_at=at(minutes=m)) for m in range(12)]
    waiting = doc.ok("GET", "/dashboard")["pending_encounters"]
    assert waiting["total"] == 12 and [e["id"] for e in waiting["items"]] == ids[:10]
