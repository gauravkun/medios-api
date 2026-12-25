"""Prescription of an encounter: medicines, plan, completion rule and the long-term list (ADR-029)."""

from __future__ import annotations

import asyncio
import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
import requests
from fastapi import FastAPI, HTTPException
from hub_helpers import API, doctors, mdb
from pymongo import AsyncMongoClient

from app.clinical import addenda, encounter_hooks, prescription_api
from app.clinical import prescription as rx
from app.clinical.access import ClinicalRepo
from app.clinical.prescription import sync_long_term_list

pytestmark = pytest.mark.integration
REASON = {"reason": "Typing error in the dose"}
METFORMIN = {"generic_name": "Metformin", "strength": "500 mg", "frequency": "Twice daily", "time_of_day": ["morning"]}
AMLODIPINE = {"generic_name": "Amlodipine", "strength": "5 mg", "frequency": "Once daily"}


@pytest.fixture(scope="module")
def people():
    with doctors("Doctor", "Doctor") as pair:
        yield pair


class Visit:
    """One encounter of one patient, seen through the API."""

    def __init__(self, doc, pid=None):
        self.doc, self.pid = doc, pid or doc.patient()
        self.eid = doc.encounter(self.pid)
        self.e = f"/clinical/encounters/{self.eid}"
        self.rx = f"{self.e}/prescription"

    def get(self) -> dict:
        return self.doc.ok("GET", self.rx)

    def add(self, *meds, status=201) -> dict:
        return self.doc.ok("POST", f"{self.rx}/items", status, json={"items": list(meds)})

    def edit(self, item: dict, status=200, **changes) -> dict:
        keep = {k: item[k] for k in ("generic_name", "strength", "frequency", "time_of_day", "source")}
        body = {**keep, "expected_revision": item["revision"], **changes}
        return self.doc.ok("PUT", f"{self.rx}/items/{item['item_key']}", status, json=body)

    def remove(self, item: dict, status=200) -> dict:
        body = {"expected_revision": item["revision"]}
        return self.doc.ok("POST", f"{self.rx}/items/{item['item_key']}/remove", status, json=body)

    def plan(self, no_medicines: bool, *texts, status=200) -> dict:
        body = {"no_medicines": no_medicines, "general_instructions": [{"text": t} for t in texts]}
        return self.doc.ok("PUT", f"{self.rx}/plan", status, json=body)

    def complete(self) -> None:
        self.doc.complete(self.eid)

    def reopen(self) -> str:
        return self.doc.ok("POST", f"{self.e}/reopen", json=REASON)["addendum"]["id"]

    def finalise(self, aid: str, status=200) -> dict:
        return self.doc.ok("POST", f"{self.e}/addenda/{aid}/finalise", status)

    def long_term(self) -> list:
        """(name, strength) of the patient's active long-term entries."""
        rows = mdb.patient_medications.find({"patient_id": self.pid, "deleted_at": None})
        return sorted((m["generic_name"], m["strength"]) for m in rows)


@pytest.fixture
def visit(people):
    return Visit(people[0])


# ---------------- access and validation ----------------
def routes(v: Visit) -> list:
    return [
        ("GET", v.rx, None),
        ("POST", f"{v.rx}/items", {"items": [METFORMIN]}),
        ("PUT", f"{v.rx}/items/m0001", {**METFORMIN, "expected_revision": 1}),
        ("POST", f"{v.rx}/items/m0001/remove", {"expected_revision": 1}),
        ("PUT", f"{v.rx}/plan", {"no_medicines": True, "general_instructions": []}),
    ]


def test_sign_in_and_ownership_are_required(visit, people):
    visit.add(METFORMIN)
    for method, path, body in [*routes(visit), ("GET", "/clinical/instruction-bundles", None)]:
        assert requests.request(method, API + path, json=body, timeout=30).status_code == 401, path
    for method, path, body in routes(visit):
        assert people[1].call(method, path, json=body).status_code == 404, path
    assert len(visit.get()["items"]) == 1


def test_bad_input_is_rejected(visit):
    d, items = visit.doc, f"{visit.rx}/items"
    bad_lists = [
        [],
        [METFORMIN] * 31,
        [{"strength": "5 mg"}],
        [{**METFORMIN, "generic_name": " "}],
        [{**METFORMIN, "x": 1}],
        [{**METFORMIN, "source_medication_id": {"$ne": None}}],
    ]
    for bad in bad_lists:
        assert d.call("POST", items, json={"items": bad}).status_code == 422, bad
    bad_plans = [
        {"no_medicines": True},
        {"no_medicines": True, "general_instructions": [{"text": " "}]},
        {"no_medicines": True, "general_instructions": [{"text": "x" * 501}]},
        {"no_medicines": True, "general_instructions": [{"text": "x"}] * 41},
    ]
    for bad in bad_plans:
        assert d.call("PUT", f"{visit.rx}/plan", json=bad).status_code == 422, bad
    assert d.call("PUT", f"{items}/m0009", json={**METFORMIN, "expected_revision": 1}).status_code == 404
    assert d.call("PUT", f"{items}/m0009", json=METFORMIN).status_code == 422
    assert d.call("POST", f"{items}/m0009/remove", json={"expected_revision": 1}).status_code == 404
    assert visit.get()["items"] == []


# ---------------- medicines ----------------
def test_add_edit_and_remove_keep_every_revision(visit):
    assert visit.get() == {
        "items": [],
        "no_medicines": False,
        "general_instructions": [],
        "patient_medicines": [],
        "ready": False,
        "locked": False,
        "document": None,
    }
    one, two = visit.add(METFORMIN, AMLODIPINE)["items"]
    assert (one["generic_name"], one["revision"], one["status"], one["source"]) == ("Metformin", 1, "active", "manual")
    assert one["entered_by"] == visit.doc.uid and one["patient_id"] == visit.pid and "addendum_id" not in one
    hub = visit.doc.ok("GET", visit.e)
    assert hub["encounter"]["status"] == "in_progress" and hub["encounter"]["history_status"] == "not_started"
    assert hub["counts"]["prescription_items"] == 2 and visit.get()["ready"] is True

    changed = visit.edit(one, strength="850 mg")
    assert (changed["revision"], changed["supersedes"], changed["strength"]) == (2, one["id"], "850 mg")
    assert visit.edit(changed)["unchanged"] is True
    visit.edit(one, 409, strength="1 g")  # stale revision
    gone = visit.remove(two)
    assert (gone["status"], gone["revision"]) == ("removed", 2)
    visit.remove(two, 409)
    visit.edit(gone, 409, strength="10 mg")  # a removed medicine is added again, not edited
    again = visit.add(AMLODIPINE)["items"]
    assert [(i["generic_name"], i["revision"]) for i in again] == [("Metformin", 2), ("Amlodipine", 1)]
    assert again[1]["item_key"] != two["item_key"]
    assert mdb.encounter_prescription_items.count_documents({"encounter_id": visit.eid}) == 5


def test_an_exact_repeat_is_refused_and_a_list_is_all_or_nothing(visit):
    first = visit.add(METFORMIN)["items"][0]
    same = {**METFORMIN, "generic_name": " METFORMIN", "strength": "500mg", "instructions": "After food"}
    visit.add(same, status=409)
    visit.add(AMLODIPINE, {**AMLODIPINE, "generic_name": "amlodipine"}, status=409)  # repeated inside the request
    visit.add(AMLODIPINE, METFORMIN, status=409)
    assert len(visit.get()["items"]) == 1
    glargine = {"generic_name": "Insulin glargine", "strength": "100 IU/mL"}
    visit.add(
        {**glargine, "time_of_day": ["morning"], "instructions": "20 units"},
        {**glargine, "time_of_day": ["night"], "instructions": "10 units"},
    )
    visit.add({**METFORMIN, "strength": "1 g"})  # another dose is another medicine
    visit.edit(first, 409, strength="1 g")
    assert "Metformin" not in visit.doc.call("POST", f"{visit.rx}/items", json={"items": [METFORMIN]}).text


def test_a_double_tap_adds_a_medicine_once(visit):
    with ThreadPoolExecutor(6) as pool:
        body = {"items": [METFORMIN]}
        codes = list(pool.map(lambda _: visit.doc.call("POST", f"{visit.rx}/items", json=body).status_code, range(6)))
    assert sorted(codes) == [201] + [409] * 5
    item = visit.get()["items"]
    assert len(item) == 1
    with ThreadPoolExecutor(5) as pool:
        path, body = f"{visit.rx}/items/{item[0]['item_key']}", {**AMLODIPINE, "expected_revision": 1}
        codes = list(pool.map(lambda _: visit.doc.call("PUT", path, json=body).status_code, range(5)))
    assert sorted(codes) == [200] + [409] * 4


def test_medicine_taken_from_the_patient_list(visit, people):
    d, other = people
    entry = {"generic_name": "Metformin", "strength": "500 mg", "frequency": "Twice daily", "brand_name": "Glycomet"}
    entry |= {"route": "oral", "indication": "diabetes"}
    body = {"patient_id": visit.pid, "medications": [entry]}
    old = d.ok("POST", "/medications/confirm", json=body)["saved"][0]["id"]
    listed = visit.get()["patient_medicines"]
    assert [(m["id"], m["brand_name"], m["time_of_day"], m["on_prescription"]) for m in listed] == [
        (old, "Glycomet", [], False)
    ]
    assert (listed[0]["route"], listed[0]["indication"]) == ("oral", "diabetes")
    from_list = {**METFORMIN, "time_of_day": [], "source": "patient_list", "source_medication_id": old}
    visit.add(from_list)
    assert visit.get()["patient_medicines"][0]["on_prescription"] is True
    visit.complete()
    assert visit.long_term() == [("Metformin", "500 mg")]  # already there, not repeated

    again = Visit(d, visit.pid)  # the way the app sends it: route and purpose under "how to take it"
    again.add({**from_list, "instructions": "Route: oral. For: diabetes"})
    assert again.get()["patient_medicines"][0]["on_prescription"] is True
    again.complete()
    assert visit.long_term() == [("Metformin", "500 mg")]

    elsewhere = Visit(d)  # another patient's entry, and another doctor's
    elsewhere.add(from_list, status=422)
    Visit(other).add(from_list, status=422)


# ---------------- plan ----------------
def test_no_medicines_and_instructions(visit):
    bundle = visit.doc.ok("GET", "/clinical/instruction-bundles")["bundles"][0]
    assert bundle["review_status"] == "draft" and {"id", "text", "basis"} == set(bundle["items"][0])
    chosen = {"bundle_key": bundle["key"], "item_id": bundle["items"][0]["id"], "text": " Walk daily "}
    body = {"no_medicines": True, "general_instructions": [chosen, {"text": "Come back in a week"}]}
    saved = visit.doc.ok("PUT", f"{visit.rx}/plan", json=body)
    first, second = saved["general_instructions"]
    assert (first["bundle_key"], first["text"], second["bundle_key"]) == (bundle["key"], "Walk daily", None)
    assert first["id"] and first["id"] != second["id"]
    now = visit.get()
    assert now["ready"] is True and now["no_medicines"] is True
    assert now["general_instructions"] == saved["general_instructions"]

    visit.add(METFORMIN)  # a medicine clears the mark and keeps the instructions
    now = visit.get()
    assert now["no_medicines"] is False and len(now["general_instructions"]) == 2
    visit.plan(True, status=422)
    visit.remove(now["items"][0])
    assert visit.get()["ready"] is False  # not silently back to "no medicines"
    stored = mdb.clinical_encounters.find_one({"id": visit.eid})["prescription"]
    assert stored["updated_by"] == visit.doc.uid and stored["updated_at"]


def test_the_prescription_document_is_named_and_other_documents_are_not(visit):
    base = {"owner_id": visit.doc.uid, "encounter_id": visit.eid, "deleted_at": None, "version": 2}
    mdb.documents.insert_one({"id": f"full_{visit.eid}", **base, "type": "full_history", "created_at": "2026-12-22"})
    assert visit.get()["document"] is None
    mdb.documents.insert_one({"id": f"rx_{visit.eid}", **base, "type": "prescription", "updated_at": "2026-12-23"})
    assert visit.get()["document"] == {"id": f"rx_{visit.eid}", "version": 2, "updated_at": "2026-12-23"}


# ---------------- completion and the long-term list ----------------
def test_completing_needs_a_patient_and_a_prescription(people, visit):
    d = people[0]
    d.ok("PATCH", visit.e, json={"status": "in_progress"})
    for status in ("completed", "closed"):
        r = d.call("PATCH", visit.e, json={"status": status})
        assert r.status_code == 422 and "Add the prescription first" in r.json()["detail"]
    nobody = d.encounter(None)
    d.no_medicines(nobody)
    r = d.call("PATCH", f"/clinical/encounters/{nobody}", json={"status": "completed"})
    assert r.status_code == 422 and "Link a patient" in r.json()["detail"]


def test_everything_is_locked_after_completion(visit):
    visit.add(METFORMIN)
    visit.complete()
    for method, path, body in routes(visit)[1:]:
        r = visit.doc.call(method, path, json=body)
        assert r.status_code == 409 and "Start an addendum" in r.json()["detail"], path
    now = visit.get()
    assert now["locked"] is True and len(now["items"]) == 1


def test_medicines_join_the_long_term_list_once(visit):
    visit.add({**METFORMIN, "instructions": "After food"}, AMLODIPINE)
    visit.complete()
    entry = mdb.patient_medications.find_one({"patient_id": visit.pid, "generic_name": "Metformin"})
    assert (entry["owner_id"], entry["source"], entry["instructions"]) == (visit.doc.uid, "ENCOUNTER", "After food")
    assert (entry["source_encounter_id"], entry["source_item_key"], entry["time_of_day"]) == (
        visit.eid,
        "m0001",
        ["morning"],
    )
    listed = visit.doc.ok("GET", f"/patients/{visit.pid}")["medications"]
    assert len(listed) == 2 and all("_id" not in m for m in listed)

    # The step failed or never ran, and several screens open the encounter at the same moment.
    mdb.patient_medications.delete_many({"patient_id": visit.pid})
    mdb.clinical_encounters.update_one({"id": visit.eid}, {"$set": {"after_lock_pending": True}})
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: visit.doc.call("GET", visit.e).status_code, range(8)))
    assert codes == [200] * 8
    assert visit.long_term() == [("Amlodipine", "5 mg"), ("Metformin", "500 mg")]
    assert mdb.clinical_encounters.find_one({"id": visit.eid})["after_lock_pending"] is False

    later = Visit(visit.doc, visit.pid)  # the next visit: one repeat, one new dose
    later.add({**METFORMIN, "generic_name": "metformin", "strength": "500mg"}, {**AMLODIPINE, "strength": "10 mg"})
    later.complete()
    assert visit.long_term() == [("Amlodipine", "10 mg"), ("Amlodipine", "5 mg"), ("Metformin", "500 mg")] + [
        ("metformin", "500mg")  # "after food" is new: kept beside the entry of the first visit
    ]
    events = list(mdb.audit_events.find({"entity_type": "patient_medications", "actor_id": visit.doc.uid}))
    assert events and "etformin" not in str(events) and "mlodipine" not in str(events)


def test_a_dose_given_as_units_or_time_of_day_reaches_the_long_term_list(visit):
    glargine = {"generic_name": "Insulin glargine", "strength": "100 IU/mL", "time_of_day": ["night"]}
    visit.add({**glargine, "instructions": "10 units"}, METFORMIN)
    visit.complete()
    later = Visit(visit.doc, visit.pid)
    later.add({**glargine, "instructions": "22 units"}, METFORMIN)
    later.complete()
    rows = mdb.patient_medications.find({"patient_id": visit.pid, "deleted_at": None})
    assert sorted((m["generic_name"], m["instructions"] or "") for m in rows) == [
        ("Insulin glargine", "10 units"),
        ("Insulin glargine", "22 units"),
        ("Metformin", ""),
    ]


def test_a_visit_with_an_open_addendum_still_prescribes(visit):
    visit.add(METFORMIN, AMLODIPINE)
    visit.complete()
    later = Visit(visit.doc, visit.pid)
    later.add(METFORMIN)
    later.complete()
    later.reopen()  # and left open
    aid = visit.reopen()
    visit.remove(visit.get()["items"][0])
    visit.finalise(aid)
    assert visit.long_term() == [("Amlodipine", "5 mg"), ("Metformin", "500 mg")]


def in_process(doc, work):
    """Runs `work(repo, client)` against the same database, so a test can act between two steps of the API."""

    async def go():
        mongo = AsyncMongoClient(os.environ["MONGO_URL"])
        try:
            db = mongo[os.environ["DB_NAME"]]
            app = FastAPI()
            app.include_router(
                prescription_api.build_prescription_router(db, lambda: {"user_id": doc.uid}, lambda u: False)
            )
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await work(ClinicalRepo(db, {"user_id": doc.uid}), client)
        finally:
            await mongo.close()

    return asyncio.run(go())


@pytest.mark.parametrize("addendum", [False, True])
def test_a_medicine_removed_while_completing_undoes_the_lock(visit, monkeypatch, addendum):
    visit.add(METFORMIN)
    aid = None
    if addendum:
        visit.complete()
        aid = visit.reopen()
    item, calls = visit.get()["items"][0], []
    real = encounter_hooks.BEFORE_LOCK[0]

    async def check(repo, enc):
        if calls:
            visit.doc.ok("GET", visit.e)  # opened before the lock is confirmed
        await real(repo, enc)
        if not calls:
            calls.append(visit.remove(item))  # lands between the check and the lock

    monkeypatch.setattr(encounter_hooks, "BEFORE_LOCK", (check,))

    async def lock(repo, _client):
        with pytest.raises(HTTPException) as ex:
            await addenda.change_status(repo, await repo.require_encounter(visit.eid), "completed")
        return ex.value.status_code

    assert in_process(visit.doc, lock) == 422 and calls
    hub = visit.doc.ok("GET", visit.e)
    assert hub["locked"] is False and (hub["open_addendum"] or {}).get("id") == aid
    assert mdb.documents.count_documents({"encounter_id": visit.eid, "content": "No medicines prescribed."}) == 0
    steps = [h["status"] for h in mdb.clinical_encounters.find_one({"id": visit.eid})["status_history"]]
    assert steps[-1] == "in_progress" and steps.count("completed") == (1 if addendum else 0)  # or it cannot be removed
    visit.add(AMLODIPINE)  # and it can be completed properly afterwards
    visit.finalise(aid) if aid else visit.complete()


@pytest.mark.parametrize(("only_medicine", "addendum"), [(True, False), (False, False), (True, True)])
def test_a_removal_that_lands_after_the_lock(visit, monkeypatch, only_medicine, addendum):
    visit.add(METFORMIN, *([] if only_medicine else [AMLODIPINE]))
    if addendum:
        visit.complete()
        aid = visit.reopen()
    item, real, calls = visit.get()["items"][0], rx.add_revision, []

    async def late(*args):
        if not calls:
            calls.append(visit.finalise(aid) if addendum else visit.complete())
        return await real(*args)

    monkeypatch.setattr(rx, "add_revision", late)

    async def remove(_repo, client):
        body = {"expected_revision": item["revision"]}
        return (await client.post(f"{visit.rx}/items/{item['item_key']}/remove", json=body)).status_code

    code = in_process(visit.doc, remove)
    now, left = visit.get(), "Metformin" if only_medicine else "Amlodipine"
    assert code == (409 if only_medicine else 200)
    assert now["locked"] and now["ready"] and [i["generic_name"] for i in now["items"]] == [left]
    assert [name for name, _ in visit.long_term()] == [left]
    doc = visit.doc.ok("GET", f"/documents/{now['document']['id']}")
    assert [m["generic_name"] for m in doc["medications"]] == [left]
    if addendum:  # the log must not end with the medicine removed, because it is still prescribed
        log = visit.doc.ok("GET", f"{visit.e}/addenda/{aid}")["changes"]
        assert [c["action"] for c in log if c["kind"] == "prescription"] == ["removed", "added"]


def test_the_sync_step_can_run_many_times_at_once(people):
    """Straight against the database: through the API the runs rarely overlap enough to show a duplicate."""
    uid = people[0].uid

    async def race() -> list:
        client = AsyncMongoClient(os.environ["MONGO_URL"])
        db = client[os.environ["DB_NAME"]]
        repo, counts = ClinicalRepo(db, {"user_id": uid}), []
        for _ in range(5):
            pid, eid = str(uuid.uuid4()), str(uuid.uuid4())
            row = {"id": str(uuid.uuid4()), "owner_id": uid, "encounter_id": eid, "item_key": "m0001", "revision": 1}
            await db.encounter_prescription_items.insert_one(
                {**row, "status": "active", "generic_name": "Metformin", "created_at": "2026"}
            )
            enc = {"id": eid, "patient_id": pid}
            await asyncio.gather(*(sync_long_term_list(repo, enc, None) for _ in range(16)))
            counts.append(await db.patient_medications.count_documents({"patient_id": pid}))
        await client.close()
        return counts

    assert asyncio.run(race()) == [1] * 5


def test_an_addendum_corrects_only_the_entry_of_this_encounter(visit):
    visit.add(METFORMIN, AMLODIPINE)
    visit.complete()
    later = Visit(visit.doc, visit.pid)
    later.add({**METFORMIN, "strength": "5000 mg"}, {"generic_name": "Aspirin"})
    later.complete()

    aid = later.reopen()
    wrong, aspirin = later.get()["items"]
    fixed = later.edit(wrong, strength="850 mg")
    later.remove(aspirin)
    assert fixed["addendum_id"] == aid
    assert ("Metformin", "5000 mg") in later.long_term()  # follows only once the encounter is locked again
    later.finalise(aid)
    assert later.long_term() == [("Amlodipine", "5 mg"), ("Metformin", "500 mg"), ("Metformin", "850 mg")]
    hidden = mdb.patient_medications.find_one({"patient_id": visit.pid, "generic_name": "Aspirin"})
    assert hidden["deleted_at"] and hidden["source_encounter_id"] == later.eid
    log = later.doc.ok("GET", f"{later.e}/addenda/{aid}")["changes"]
    assert {(c["label"], c["action"]) for c in log if c["kind"] == "prescription"} == {
        ("Metformin", "changed"),
        ("Aspirin", "removed"),
    }

    # Corrected into what the patient already has: the own entry goes, the older one stays.
    aid = later.reopen()
    later.edit(later.get()["items"][0], strength="500 mg")
    later.finalise(aid)
    assert later.long_term() == [("Amlodipine", "5 mg"), ("Metformin", "500 mg")]
    # And back to a dose of its own.
    aid = later.reopen()
    later.edit(later.get()["items"][0], strength="1 g")
    later.finalise(aid)
    assert later.long_term() == [("Amlodipine", "5 mg"), ("Metformin", "1 g"), ("Metformin", "500 mg")]


def test_a_correction_never_takes_away_a_medicine_another_visit_still_prescribes(visit):
    visit.add(METFORMIN, AMLODIPINE)
    visit.complete()
    later = Visit(visit.doc, visit.pid)
    later.add(METFORMIN, AMLODIPINE)  # repeats: the entries of the first visit stand for both
    later.complete()
    assert later.long_term() == [("Amlodipine", "5 mg"), ("Metformin", "500 mg")]

    aid = visit.reopen()
    metformin, amlodipine = visit.get()["items"]
    visit.edit(metformin, strength="1 g")
    visit.remove(amlodipine)
    visit.finalise(aid)
    assert visit.long_term() == [("Amlodipine", "5 mg"), ("Metformin", "1 g"), ("Metformin", "500 mg")]
    kept = mdb.patient_medications.find_one({"patient_id": visit.pid, "strength": "5 mg", "deleted_at": None})
    assert kept["source_encounter_id"] == later.eid


def test_two_visits_whose_medicines_were_mixed_up_can_be_corrected(visit):
    """Both are reopened at once. What the other visit issued counts, not its unfinished edits."""
    visit.add(METFORMIN)
    visit.complete()
    other = Visit(visit.doc, visit.pid)
    other.add(AMLODIPINE)
    other.complete()
    first, second = visit.reopen(), other.reopen()
    visit.edit(visit.get()["items"][0], **{"time_of_day": [], **AMLODIPINE})
    other.edit(other.get()["items"][0], **METFORMIN)
    other.finalise(second)
    assert ("Metformin", "500 mg") in visit.long_term()
    visit.finalise(first)
    assert visit.long_term() == [("Amlodipine", "5 mg"), ("Metformin", "500 mg")]


def test_two_doses_can_be_swapped_in_one_addendum(visit):
    visit.add(METFORMIN, {**METFORMIN, "strength": "850 mg"})
    visit.complete()
    aid = visit.reopen()
    low, high = visit.get()["items"]
    visit.edit(high, strength="1 g")
    visit.edit(low, strength="850 mg")  # the dose the other entry still holds on the long-term list
    visit.finalise(aid)
    assert visit.long_term() == [("Metformin", "1 g"), ("Metformin", "850 mg")]


def test_an_entry_taken_off_the_list_is_not_added_back(visit):
    visit.add(METFORMIN)
    visit.complete()
    mdb.patient_medications.update_many({"patient_id": visit.pid}, {"$set": {"deleted_at": "2026-12-23"}})
    aid = visit.reopen()
    visit.doc.ok("PATCH", visit.e, json={"context": "Unrelated change"})
    visit.finalise(aid)
    assert visit.long_term() == []


def test_an_addendum_cannot_leave_the_prescription_empty(visit):
    visit.add(METFORMIN)
    visit.complete()
    aid = visit.reopen()
    visit.remove(visit.get()["items"][0])
    assert "Add the prescription first" in visit.finalise(aid, 422)["detail"]
    visit.plan(True, "Rest for two days")
    visit.finalise(aid)
    assert visit.long_term() == []
    log = visit.doc.ok("GET", f"{visit.e}/addenda/{aid}")["changes"]
    assert ("No medicines needed", None, "Yes") in {(c["label"], c["from"], c["to"]) for c in log}
