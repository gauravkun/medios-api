"""Documents made from the hub (ADR-030): the prescription that follows the lock, and the AI drafts.

The prescription routes belong to another module, so medicines are written straight to Mongo here. AI paths run the
router in-process with a fake model against the same database, because the test environment has no AI key.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
import pymupdf
import pytest
from fastapi import FastAPI, HTTPException
from hub_helpers import NEURO_RESULTS, doctors, mdb
from pymongo import AsyncMongoClient

from app.clinical import hub_documents, hub_documents_api, neuro_api
from app.clinical.access import ClinicalRepo
from app.clinical.encounter_api import build_router

pytestmark = pytest.mark.integration
REASON = {"reason": "Dose was wrong"}
WALK = {"bundle_key": "htn", "item_id": "walk", "text": "Walk 30 minutes a day"}


@pytest.fixture(scope="module")
def people():
    with doctors("Doctor", "Doctor", "admin") as trio:
        yield trio


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def prescribe(doc, eid: str, name: str, key: str | None = None, status: str = "active", **fields) -> str:
    """The next revision of one medicine, as the prescription routes store it."""
    key = key or uuid.uuid4().hex
    revision = mdb.encounter_prescription_items.count_documents({"encounter_id": eid, "item_key": key}) + 1
    mdb.encounter_prescription_items.insert_one(
        {
            "id": uuid.uuid4().hex,
            "owner_id": doc.uid,
            "encounter_id": eid,
            "item_key": key,
            "revision": revision,
            "status": status,
            "generic_name": name,
            "strength": None,
            "frequency": None,
            "duration": None,
            "time_of_day": [],
            "instructions": None,
            "source": "manual",
            "created_at": now(),
            "created_by": doc.uid,
            **fields,
        }
    )
    return key


def plan(eid: str, no_medicines: bool = False, instructions: tuple = ()) -> None:
    value = {"no_medicines": no_medicines, "general_instructions": list(instructions)}
    mdb.clinical_encounters.update_one({"id": eid}, {"$set": {"prescription": value}})


def listed(doc, eid: str) -> list[dict]:
    return doc.ok("GET", f"/clinical/encounters/{eid}/documents")["documents"]


def rx_of(eid: str) -> list[dict]:
    return list(mdb.documents.find({"encounter_id": eid, "type": "prescription", "source": "hub"}, {"_id": 0}))


@pytest.fixture
def prescribed(people):
    """A completed encounter with one medicine and one general instruction."""
    doc = people[0]
    eid = doc.encounter(doc.patient())
    key = prescribe(
        doc, eid, "Amlodipine", strength="5 mg", frequency="Once a day", duration="30 days", time_of_day=["morning"]
    )
    plan(eid, instructions=(WALK,))
    doc.complete(eid)
    return {"doc": doc, "eid": eid, "key": key, "e": f"/clinical/encounters/{eid}"}


def addendum(who, e: str) -> str:
    return who.ok("POST", f"{e}/reopen", json=REASON)["addendum"]["id"]


# ---------------- the prescription document ----------------
def test_completion_creates_one_read_only_prescription(prescribed):
    d, eid = prescribed["doc"], prescribed["eid"]
    (row,) = listed(d, eid)
    assert (row["type"], row["title"], row["version"], row["source"]) == ("prescription", "Prescription", 1, "hub")
    assert (row["read_only"], row["ai_generated"], row["amendments"], row["amendments_count"]) == (True, False, [], 0)
    assert "content" not in row and "medications" not in row and row["created_at"] and row["updated_at"]

    full = d.ok("GET", f"/documents/{row['id']}")
    assert full["content"].split("\n") == [
        "1. Amlodipine 5 mg",
        "   Frequency: Once a day",
        "   Duration: 30 days",
        "   Time of day: Morning",
        "",
        "General instructions",
        "- Walk 30 minutes a day",
    ]
    assert [m["generic_name"] for m in full["medications"]] == ["Amlodipine"]
    assert full["general_instructions"] == [WALK] and full["no_medicines"] is False
    assert full["patient_name"] == "Synthia Testcase" and full["lock"]["locked"] is True
    assert d.call("PATCH", f"/documents/{row['id']}", json={"content": "x"}).status_code == 409
    assert d.ok("GET", prescribed["e"])["counts"]["documents"] == 1

    pdf = d.call("GET", f"/documents/{row['id']}/pdf")
    with pymupdf.open(stream=pdf.content, filetype="pdf") as f:
        text = " ".join(f[0].get_text().split())
    assert "1 Amlodipine 5 mg Once a day 30 days Morning -" in text and "Walk 30 minutes a day" in text


def test_no_medicines(people):
    d = people[0]
    eid = d.encounter(d.patient())
    plan(eid, no_medicines=True)
    d.complete(eid)
    (row,) = rx_of(eid)
    assert row["content"] == "No medicines prescribed." and row["medications"] == [] and row["no_medicines"] is True


def test_addendum_updates_the_document_in_place(prescribed):
    d, eid, e, key = (prescribed[k] for k in ("doc", "eid", "e", "key"))
    before = rx_of(eid)[0]
    a = addendum(d, e)
    prescribe(d, eid, "Amlodipine", key=key, strength="10 mg", addendum_id=a)
    prescribe(d, eid, "Aspirin", strength="75 mg", addendum_id=a)
    assert rx_of(eid)[0]["content"] == before["content"]  # nothing changes until the addendum is finalised
    d.ok("POST", f"{e}/addenda/{a}/finalise")
    d.ok("POST", f"{e}/addenda/{a}/finalise")  # repeating it is safe
    d.ok("GET", e)

    (after,) = rx_of(eid)
    assert after["id"] == before["id"] and after["version"] == 2 and after["created_at"] == before["created_at"]
    assert after["content"].startswith("1. Amlodipine 10 mg\n2. Aspirin 75 mg")
    (mark,) = after["amendments"]
    assert (mark["addendum_id"], mark["seq"], mark["version"]) == (a, 1, 2)
    assert (mark["by"], mark["by_name"]) == (d.uid, d.name) and mark["at"]
    assert listed(d, eid)[0]["amendments_count"] == 1
    log = d.ok("GET", f"{e}/addenda/{a}")["changes"]
    change = next(c for c in log if c["kind"] == "document")
    assert "5 mg" in change["from"] and "10 mg" in change["to"]

    b = addendum(d, e)
    prescribe(d, eid, "Aspirin", key=after["medications"][1]["item_key"], status="removed", addendum_id=b)
    d.ok("POST", f"{e}/addenda/{b}/finalise")
    (last,) = rx_of(eid)
    assert last["version"] == 3 and [m["seq"] for m in last["amendments"]] == [1, 2]
    assert "Aspirin" not in last["content"]


def test_an_addendum_that_leaves_the_prescription_alone_changes_nothing(prescribed):
    d, eid, e = (prescribed[k] for k in ("doc", "eid", "e"))
    before = rx_of(eid)[0]
    a = addendum(d, e)
    d.ok("PATCH", e, json={"context": "Seen with son"})
    d.ok("POST", f"{e}/addenda/{a}/finalise")
    assert rx_of(eid) == [before]


def test_an_admin_who_finalises_is_named(prescribed, people):
    d, eid, e = (prescribed[k] for k in ("doc", "eid", "e"))
    admin = people[2]
    a = addendum(d, e)
    plan(eid, instructions=(WALK, {"text": "Drink water"}))
    admin.ok("POST", f"{e}/addenda/{a}/finalise")
    (row,) = rx_of(eid)
    assert row["owner_id"] == d.uid and row["amendments"][0]["by"] == admin.uid
    events = {x["action"]: x for x in mdb.audit_events.find({"entity_id": row["id"]}, {"_id": 0})}
    assert events["prescription_document_updated"]["actor_id"] == admin.uid
    assert "Amlodipine" not in str(events) and "water" not in str(events)


@asynccontextmanager
async def database():
    client = AsyncMongoClient(os.environ["MONGO_URL"])
    try:
        yield client[os.environ["DB_NAME"]]
    finally:
        await client.close()


def test_runs_at_the_same_time_make_one_document_and_one_amendment(people):
    d = people[0]
    eid = d.encounter(d.patient())
    prescribe(d, eid, "Amlodipine", strength="5 mg")

    async def refresh_many(mark):
        async with database() as db:
            repo = ClinicalRepo(db, {"user_id": d.uid, "name": d.name})
            enc = await repo.require_encounter(eid)
            await asyncio.gather(*(db.command("ping") for _ in range(12)))  # connect first, or the runs queue up
            await asyncio.gather(
                *(hub_documents.refresh_prescription_document(repo, enc, mark) for _ in range(12)),
            )

    asyncio.run(refresh_many(None))
    (row,) = rx_of(eid)
    assert row["version"] == 1 and row["amendments"] == []
    prescribe(d, eid, "Aspirin", strength="75 mg")
    asyncio.run(refresh_many({"id": "a1", "seq": 1}))
    (row,) = rx_of(eid)
    assert row["version"] == 2 and [m["addendum_id"] for m in row["amendments"]] == ["a1"]
    # a change that lands after the lock is picked up by the retry, still with one entry for that addendum
    prescribe(d, eid, "Statin")
    asyncio.run(refresh_many({"id": "a1", "seq": 1}))
    (row,) = rx_of(eid)
    assert row["version"] == 3 and [(m["addendum_id"], m["version"]) for m in row["amendments"]] == [("a1", 3)]


def test_a_slower_run_never_writes_an_older_list(people, monkeypatch):
    d = people[0]
    eid = d.encounter(d.patient())
    prescribe(d, eid, "Amlodipine")
    read, refresh = hub_documents.prescription.active_items, hub_documents.refresh_prescription_document

    async def go():
        async with database() as db:
            repo = ClinicalRepo(db, {"user_id": d.uid, "name": d.name})
            enc = await repo.require_encounter(eid)
            await refresh(repo, enc, None)
            prescribe(d, eid, "Aspirin")

            async def overtaken(repo, eid):
                items = await read(repo, eid)
                monkeypatch.setattr(hub_documents.prescription, "active_items", read)
                prescribe(d, eid, "Statin")
                await refresh(repo, enc, None)  # another run finishes first, with a newer list
                return items

            monkeypatch.setattr(hub_documents.prescription, "active_items", overtaken)
            await refresh(repo, enc, None)

    asyncio.run(go())
    (row,) = rx_of(eid)
    assert row["version"] == 2 and "Statin" in row["content"]


# ---------------- list ----------------
def test_list_holds_hub_and_heart_documents_newest_first(prescribed, people):
    d, eid, e = (prescribed[k] for k in ("doc", "eid", "e"))
    addendum(d, e)
    legacy = d.ok("POST", f"{e}/cardio-link")["encounter_id"]
    base = {"owner_id": d.uid, "title": "Heart", "type": "cardiovascular_history", "content": "secret", "version": 1}
    mdb.documents.insert_many(
        [
            {**base, "id": f"new_{eid}", "encounter_id": legacy, "deleted_at": None, "created_at": "2999"},
            {**base, "id": f"old_{eid}", "encounter_id": legacy, "deleted_at": None, "created_at": "2000"},
            {**base, "id": f"gone_{eid}", "encounter_id": legacy, "deleted_at": now(), "created_at": "2998"},
            {**base, "id": f"alien_{eid}", "encounter_id": eid, "deleted_at": None, "created_at": "2997"}
            | {"owner_id": people[1].uid},
        ]
    )
    rows = listed(d, eid)
    assert [r["id"] for r in rows] == [f"new_{eid}", rx_of(eid)[0]["id"], f"old_{eid}"]
    assert rows[0]["read_only"] is False and rows[0]["amendments_count"] == 0
    assert "secret" not in str(rows)


def test_access_and_validation(prescribed, people):
    path, other = f"{prescribed['e']}/documents", people[1]
    body = {"doc_type": "full_history"}
    other_token, other.token = other.token, "not-a-session"
    assert other.call("GET", path).status_code == 401 and other.call("POST", path, json=body).status_code == 401
    other.token = other_token
    assert other.call("GET", path).status_code == 404 and other.call("POST", path, json=body).status_code == 404
    d = prescribed["doc"]
    for bad in ({}, {"doc_type": "prescription"}, {"doc_type": "hopi"}, {**body, "content": "x"}):
        assert d.call("POST", path, json=bad).status_code == 422, bad
    locked = d.call("POST", path, json=body)
    assert locked.status_code == 409 and "Start an addendum" in locked.json()["detail"]


def test_an_empty_or_patientless_encounter_is_refused(people):
    d = people[0]
    blank, nobody = d.encounter(d.patient()), d.encounter(None, context="Seen at camp")
    for eid, reason in ((blank, "Nothing is recorded"), (nobody, "Link a patient")):
        r = d.call("POST", f"/clinical/encounters/{eid}/documents", json={"doc_type": "full_history"})
        assert r.status_code == 422 and reason in r.json()["detail"]


def test_without_an_ai_key_nothing_is_saved(people):
    d = people[0]
    eid = d.encounter(d.patient(), context="Seen at camp")
    r = d.call("POST", f"/clinical/encounters/{eid}/documents", json={"doc_type": "full_history"})
    if os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("this test is about a missing key")
    assert r.status_code == 503 and listed(d, eid) == []


# ---------------- AI drafts, with a fake model ----------------
class FakeModel:
    def __init__(self, reply="DRAFT TEXT", during=None):
        self.reply, self.during, self.calls = reply, during, []

    async def __call__(self, system: str, prompt: str) -> str:
        self.calls.append((system, prompt))
        if self.during:
            self.during()
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture
def draft(monkeypatch):
    usage = []

    async def record(user, feature, enforce=True):
        usage.append((user["user_id"], feature, enforce))
        return True

    monkeypatch.setattr(hub_documents_api, "check_and_increment_usage", record)

    def run(doc, eid: str, model: FakeModel, doc_type: str = "full_history") -> httpx.Response:
        async def go():
            async with database() as db:
                app = FastAPI()
                user = {"user_id": doc.uid, "name": doc.name}
                app.include_router(
                    hub_documents_api.build_hub_documents_router(db, lambda: user, lambda u: False, model)
                )
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    return await client.post(f"/clinical/encounters/{eid}/documents", json={"doc_type": doc_type})

        return asyncio.run(go())

    run.usage = usage
    return run


@pytest.fixture
def full(people):
    """An encounter with findings in every part of the form, and identifiers typed into the free text."""
    d = people[0]
    pid = d.patient(phone="9876501234", address="7 Lotus Lane, Kothrud", mrn="HOSP-7781")
    eid = d.encounter(pid, context="Synthia Testcase came from Kothrud, call 98765 01234")
    e = f"/clinical/encounters/{eid}"
    section = d.ok("GET", f"{e}/checklists")["checklists"][0]["template"]["sections"]
    items = [i for s in section for i in s["items"] if i["response_type"] == "state_only" and not i.get("show_if")]
    denied, unknown, unasked = items[:3]
    d.ok("PUT", f"{e}/responses/{denied['id']}", json={"state": "negative"})
    d.ok("PUT", f"{e}/responses/{unknown['id']}", json={"state": "unknown"})
    d.ok("POST", f"{e}/vitals", 201, json={"vitals": [{"name": "bp", "value": 150, "value_2": 95, "unit": "mmHg"}]})
    d.ok("POST", f"{e}/additional-history", 201, json={"domain": "allergies", "state": "negative"})
    neuro = {"case_text": "Synthia has a right facial droop.", "results": NEURO_RESULTS}
    d.ok("PUT", f"{e}/neuro", json=neuro)
    legacy = d.ok("POST", f"{e}/cardio-link")["encounter_id"]
    cardio = {"presentation": "chest_pain", "answers": {"onset": "Sudden", "site": "Retrosternal"}}
    d.ok("PATCH", f"/encounters/{legacy}", json={"cardio": cardio})
    ecg = {"owner_id": d.uid, "patient_id": pid, "encounter_id": legacy, "deleted_at": None}
    mdb.ecg_studies.insert_many(
        [
            {**ecg, "id": f"ok_{eid}", "review_status": "CLINICIAN_EDITED", "created_at": "2026-01-01"}
            | {"clinician_interpretation": "Sinus rhythm, no ST change"},
            {**ecg, "id": f"wait_{eid}", "review_status": "CLINICIAN_REVIEW_PENDING", "created_at": "2026-01-02"}
            | {"ai_interpretation": {"rapid_read": "Possible inferior STEMI"}},
            {**ecg, "id": f"no_{eid}", "review_status": "CLINICIAN_REJECTED", "created_at": "2026-01-03"}
            | {"clinician_interpretation": "Rejected read"},
        ]
    )
    prescribe(d, eid, "Aspirin", strength="75 mg", frequency="Once a day")
    plan(eid, instructions=(WALK,))
    asked = {"denied": denied["text"], "unknown": unknown["text"], "unasked": unasked["text"]}
    return {"doc": d, "eid": eid, "e": e, "pid": pid, **asked}


def test_history_draft_uses_redacted_facts_and_appends_the_engine_results(full, draft):
    d, eid, model = full["doc"], full["eid"], FakeModel(" HISTORY\nFacial droop. ")
    r = draft(d, eid, model)
    assert r.status_code == 201, r.text
    ((system, prompt),) = model.calls
    assert "Never invent" in system and "not assessed" in system
    for fact in (
        "Patient: 52 years, Female",
        f"{full['denied']}: No",
        f"{full['unknown']}: unknown",
        "Blood pressure: 150/95 mmHg",
        "Allergies:\n- absent",
        "[removed] has a right facial droop.",
        "Heart workup (Chest pain)",
        "Site: Retrosternal",
        "Sinus rhythm, no ST change",
    ):
        assert fact in prompt, fact
    for absent in (
        "Synthia",
        "Testcase",
        "98765",
        "Kothrud",
        "Lotus",
        "HOSP-7781",
        full["unasked"],
        "STEMI",
        "Rejected",
    ):
        assert absent not in prompt, absent
    for engine in ("Cerebrum", "cerebrum", "schaemic", "CT head", "decision support"):
        assert engine not in prompt, engine
    assert "Aspirin" not in prompt  # the history does not carry the prescription

    doc = r.json()
    recorded = "Neurology findings (as recorded)\nSynthia has a right facial droop."
    assert doc["content"].startswith(f"HISTORY\nFacial droop.\n\n{recorded}\n\n{hub_documents.NEURO_HEADING}\n")
    assert "Localisation: Cerebrum 70%" in doc["content"] and "Stroke type (low confidence)" in doc["content"]
    assert (doc["ai_generated"], doc["read_only"], doc["source"], doc["version"]) == (True, False, "hub", 1)
    assert doc["encounter_id"] == eid and doc["patient_id"] == full["pid"] and "_id" not in doc
    assert doc["provenance"]["generated_by"] == "AI_GENERATION" and doc["provenance"]["model"]
    assert draft.usage == [(d.uid, "ai_generation", False)]
    assert [x["id"] for x in listed(d, eid)] == [doc["id"]]
    # a draft can be edited until the encounter is completed
    assert d.ok("PATCH", f"/documents/{doc['id']}", json={"content": "Edited"})["version"] == 2
    event = mdb.audit_events.find_one({"entity_id": doc["id"]}, {"_id": 0})
    assert event["action"] == "document_generated" and "droop" not in str(event)


def test_discharge_summary_carries_the_exact_prescription(full, draft):
    model = FakeModel("SUMMARY")
    content = draft(full["doc"], full["eid"], model, "discharge_summary").json()["content"]
    exact = "1. Aspirin 75 mg\n   Frequency: Once a day\n\nGeneral instructions\n- Walk 30 minutes a day"
    assert "Aspirin" not in model.calls[0][1]  # a medicine named in the story could not follow a later correction
    assert content.startswith(f"SUMMARY\n\nPrescription\n{exact}\n\nNeurology findings (as recorded)\n")
    assert f"\n\n{hub_documents.NEURO_HEADING}\n" in content


def test_a_discharge_summary_follows_the_prescription_and_the_findings(full, draft):
    d, eid, e = full["doc"], full["eid"], full["e"]
    (item,) = d.ok("GET", f"{e}/prescription")["items"]
    did = draft(d, eid, FakeModel("SUMMARY"), "discharge_summary").json()["id"]
    d.ok("PATCH", f"/documents/{did}", json={"content": "Checked. " + d.ok("GET", f"/documents/{did}")["content"]})

    def weekly(item: dict, frequency: str) -> dict:
        body = {k: item[k] for k in ("generic_name", "strength", "source")}
        body |= {"frequency": frequency, "expected_revision": item["revision"]}
        return d.ok("PUT", f"{e}/prescription/items/{item['item_key']}", json=body)

    item = weekly(item, "Once a WEEK")  # before completing: a PDF may be shared at any time
    text = d.ok("GET", f"/documents/{did}")["content"]
    assert text.startswith("Checked. SUMMARY") and "Once a WEEK" in text and "Once a day" not in text
    d.ok("PUT", f"{e}/neuro", json={"case_text": "Left facial droop.", "expected_revision": 1})
    d.complete(eid)
    doc = d.ok("GET", f"/documents/{did}")
    assert "Left facial droop." in doc["content"] and "right facial droop" not in doc["content"]
    assert doc["amendments"] == []

    aid = addendum(d, e)
    weekly(item, "Twice a week")
    assert "Once a WEEK" in d.ok("GET", f"/documents/{did}")["content"]  # changes when the addendum is finalised
    d.ok("POST", f"{e}/addenda/{aid}/finalise")
    doc = d.ok("GET", f"/documents/{did}")
    assert "Twice a week" in doc["content"] and "Once a WEEK" not in doc["content"]
    assert [a["addendum_id"] for a in doc["amendments"]] == [aid]


def test_a_summary_with_an_older_dose_gets_the_recorded_one_when_it_is_locked(full, draft):
    """The summary can be open on a second device: its next save brings the text from before the change back."""
    d, eid, e = full["doc"], full["eid"], full["e"]
    (item,) = d.ok("GET", f"{e}/prescription")["items"]
    did = draft(d, eid, FakeModel("SUMMARY"), "discharge_summary").json()["id"]
    before = d.ok("GET", f"/documents/{did}")["content"]
    body = {k: item[k] for k in ("generic_name", "source")} | {"strength": "150 mg", "expected_revision": 1}
    d.ok("PUT", f"{e}/prescription/items/{item['item_key']}", json=body)
    d.ok("PATCH", f"/documents/{did}", json={"content": before})
    d.complete(eid)
    doc = d.ok("GET", f"/documents/{did}")
    assert doc["content"].startswith(before) and "Recorded in the encounter (replaces" in doc["content"]
    assert "Aspirin 150 mg" in doc["content"].split("Recorded in the encounter")[1]

    a = addendum(d, e)  # that leaves it alone
    d.ok("POST", f"{e}/addenda/{a}/finalise")
    assert d.ok("GET", f"/documents/{did}")["content"] == doc["content"]


def test_findings_saved_while_completing_are_in_the_locked_summary(full, draft, monkeypatch):
    d, eid, e = full["doc"], full["eid"], full["e"]
    did = draft(d, eid, FakeModel("SUMMARY"), "discharge_summary").json()["id"]
    insert, completed = ClinicalRepo.insert, []

    async def late(repo, coll, row):
        if coll == "encounter_observations" and not completed:
            completed.append(d.complete(eid))  # after the save has checked the lock
        return await insert(repo, coll, row)

    monkeypatch.setattr(ClinicalRepo, "insert", late)

    async def save():
        async with database() as db:
            app = FastAPI()
            app.include_router(neuro_api.build_neuro_router(db, lambda: {"user_id": d.uid}, lambda u: False))
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.put(f"{e}/neuro", json={"case_text": "Left arm drift."})

    assert asyncio.run(save()).status_code == 200 and completed
    assert "Left arm drift." in d.ok("GET", f"/documents/{did}")["content"]


def test_the_history_summary_sends_no_identifiers(people):
    d, model = people[0], FakeModel("Weak since 20/12/2026.")
    pid = d.patient(first_name="Sita", last_name="Verma", phone="98765 01234")
    eid = d.encounter(pid, [{"free_text": "Vermaji (सीता, 98765 01234) is weak since 20/12/2026\nVerma: MRN 5512"}])

    async def go():
        async with database() as db:
            app = FastAPI()
            app.include_router(build_router(db, lambda: {"user_id": d.uid, "name": d.name}, lambda u: False, model))
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.post(f"/clinical/encounters/{eid}/history-summary", json={"use_ai": True})

    mdb.patients.update_one({"id": pid}, {"$set": {"middle_name": "सीता"}})
    assert asyncio.run(go()).status_code == 201
    ((_, prompt),) = model.calls
    assert "is weak since 20/12/2026" in prompt
    for secret in ("Verma", "98765", "5512", "सीता", "\\u0938"):
        assert secret not in prompt

    model.during = lambda: (d.no_medicines(eid), d.complete(eid))  # completed while the model was writing
    model.calls.clear()
    assert asyncio.run(go()).status_code == 409
    assert mdb.history_summaries.count_documents({"encounter_id": eid}) == 1


def test_the_older_generator_cannot_add_a_second_prescription(prescribed):
    d, e = prescribed["doc"], prescribed["e"]
    addendum(d, e)
    legacy = d.ok("POST", f"{e}/cardio-link")["encounter_id"]
    body = {"encounter_id": legacy, "doc_type": "prescription"}
    assert d.call("POST", "/documents/generate", json=body).status_code == 409


@pytest.mark.parametrize(("status", "sent"), [("CLINICIAN_CONFIRMED", True), ("CLINICIAN_EDITED", False)])
def test_an_ai_ecg_reading_is_used_only_when_confirmed_as_it_was(people, draft, status, sent):
    d = people[0]
    eid, model = d.encounter(d.patient(), context="Seen at camp"), FakeModel()
    ecg = {"id": f"ai_{eid}", "owner_id": d.uid, "encounter_id": eid, "deleted_at": None, "created_at": "2026"}
    reading = {"clinician_interpretation": "", "ai_interpretation": {"rapid_read": "Atrial fibrillation"}}
    mdb.ecg_studies.insert_one({**ecg, **reading, "review_status": status})
    assert draft(d, eid, model).status_code == 201
    assert ("Atrial fibrillation" in model.calls[0][1]) is sent


def test_an_undecided_prescription_is_not_reported_as_none(people, draft):
    d = people[0]
    eid, model = d.encounter(d.patient(), context="Seen at camp"), FakeModel()
    content = draft(d, eid, model, "discharge_summary").json()["content"]
    assert content == "DRAFT TEXT" and "edicines prescribed" not in model.calls[0][1].split("DATA:")[1]
    plan(eid, no_medicines=True)
    assert "No medicines prescribed." in draft(d, eid, model, "discharge_summary").json()["content"]


def test_an_encounter_completed_during_the_model_call_gets_no_draft(full, draft):
    d, eid = full["doc"], full["eid"]
    r = draft(d, eid, FakeModel(during=lambda: d.complete(eid)))
    assert r.status_code == 409 and "Start an addendum" in r.json()["detail"]
    assert [x["type"] for x in listed(d, eid)] == ["prescription"]


def test_an_encounter_removed_during_the_model_call_gets_no_draft(full, draft):
    d, eid = full["doc"], full["eid"]

    def remove():
        mdb.clinical_encounters.update_one({"id": eid}, {"$set": {"deleted_at": now()}})

    assert draft(d, eid, FakeModel(during=remove)).status_code == 404
    assert mdb.documents.count_documents({"encounter_id": eid}) == 0


@pytest.mark.parametrize(
    ("reply", "status"), [(HTTPException(502, "AI service unavailable, please try again"), 502), ("  \n", 502)]
)
def test_a_failed_model_call_saves_nothing(full, draft, reply, status):
    r = draft(full["doc"], full["eid"], FakeModel(reply))
    assert r.status_code == status and r.json()["detail"]
    assert listed(full["doc"], full["eid"]) == []


def test_too_many_drafts_are_refused_before_the_model_is_called(full, draft, monkeypatch):
    monkeypatch.setattr(hub_documents_api, "burst_ok", lambda uid: False)
    model = FakeModel()
    assert draft(full["doc"], full["eid"], model).status_code == 429
    assert model.calls == [] and draft.usage == []


def test_a_draft_made_during_an_addendum_is_stamped_and_logged(prescribed, draft):
    d, eid, e = (prescribed[k] for k in ("doc", "eid", "e"))
    a = addendum(d, e)
    d.ok("PATCH", e, json={"context": "Seen again"})
    did = draft(d, eid, FakeModel()).json()["id"]
    assert mdb.documents.find_one({"id": did})["addendum_id"] == a
    d.ok("POST", f"{e}/addenda/{a}/finalise")
    changes = [c for c in d.ok("GET", f"{e}/addenda/{a}")["changes"] if c["kind"] == "document"]
    assert [(c["label"], c["action"]) for c in changes] == [("Full Clinical History", "added")]
    assert d.call("PATCH", f"/documents/{did}", json={"content": "late"}).status_code == 409


def test_a_first_draft_moves_the_encounter_on(people, draft):
    d = people[0]
    eid = d.encounter(d.patient(), context="Seen at camp")
    assert draft(d, eid, FakeModel()).status_code == 201
    enc = d.ok("GET", f"/clinical/encounters/{eid}")["encounter"]
    assert enc["status"] == "in_progress" and enc["history_status"] == "not_started"
