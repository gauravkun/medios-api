"""POST /documents/generate hands the AI provider findings only, never who the patient is (ADR-030).

The real route and the real `ai_generate` run here; only the provider's client and the database are stand-ins.
"""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.api.routers import documents  # noqa: E402
from app.clinical.redact import REMOVED  # noqa: E402
from app.schemas.request_bodies import GenerateBody  # noqa: E402
from app.services import ai  # noqa: E402

pytestmark = pytest.mark.unit

PATIENT = {
    "id": "p1",
    "first_name": "Synthia",
    "last_name": "Testcase",
    "mrn": "MRN000123",
    "phone": "+91 98765 43210",
    "age": 52,
    "sex": "Female",
}
WHO = "Synthia Testcase, record MRN000123, call 98765 43210"
IDENTIFIERS = ("synthia", "testcase", "000123", "98765", "43210")
# The identifiers stand in every part of the record that a doctor can type into, each beside a finding.
ENCOUNTER = {
    "id": "e1",
    "patient_id": "p1",
    "encounter_type": "OPD",
    "department": "Cardiology",
    "updated_at": "2026-12-23T08:00:00+00:00",
    "complaints": [{"display_name": "Chest pain", "answers": {"notes": f"crushing at night. {WHO}"}}],
    "history": {"notes": f"stent 12-03-2021. {WHO}"},
    "vitals": {"bp": "150/90", "notes": f"taken sitting. {WHO}"},
    "examination": {"notes": f"basal crackles. {WHO}"},
    "specialty": {"notes": f"two pregnancies. {WHO}"},
    "cardio": {"presentation": "chest_pain", "answers": {"notes": f"radiates to the jaw. {WHO}"}},
}
ECG = {"review_status": "CLINICIAN_EDITED", "clinician_interpretation": f"Atrial fibrillation. {WHO}"}
ANSWER = "Chest pain, crushing at night."

EXAMINED = ("150/90", "taken sitting", "basal crackles")
TOLD = ("52 years", "Female", "crushing at night", "stent 12-03-2021", "two pregnancies", "radiates to the jaw")
WHOLE_RECORD = (*TOLD, *EXAMINED)
FINDINGS = {
    "hopi": WHOLE_RECORD,
    "full_history": WHOLE_RECORD,
    "progress_note": WHOLE_RECORD,
    "discharge_summary": WHOLE_RECORD,
    "cardiovascular_history": (*WHOLE_RECORD, "Atrial fibrillation"),
    "examination": EXAMINED,
}
AI_TYPES = sorted(FINDINGS)


@pytest.fixture
def route(monkeypatch):
    """`make(doc_type)` calls the route; `calls` holds what the provider's client was given, `saved` what was stored."""
    state = SimpleNamespace(calls=[], saved=[], patient=PATIENT)

    async def create(**kwargs):
        state.calls.append(kwargs)
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=ANSWER)])

    def found(row):
        async def find_one(*args, **kwargs):
            return row()

        return SimpleNamespace(find_one=find_one)

    async def insert_one(doc):
        state.saved.append(doc)

    async def nothing(*args, **kwargs):
        return None

    db = SimpleNamespace(
        encounters=found(lambda: ENCOUNTER),
        patients=found(lambda: state.patient),
        ecg_studies=found(lambda: ECG),
        documents=SimpleNamespace(insert_one=insert_one),
    )
    monkeypatch.setattr(ai, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    monkeypatch.setattr(documents, "db", db)
    monkeypatch.setattr(documents, "burst_ok", lambda *args, **kwargs: True)
    for name in ("ensure_unlocked", "check_and_increment_usage", "log_audit"):
        monkeypatch.setattr(documents, name, nothing)

    def make(doc_type: str) -> dict:
        body = GenerateBody(encounter_id="e1", doc_type=doc_type)
        return asyncio.run(documents.generate_document(body, {"user_id": "u1"}))

    def sent() -> str:
        (call,) = state.calls
        (message,) = call["messages"]
        return "\n".join([call["system"], *(block["text"] for block in message["content"])])

    state.make, state.sent = make, sent
    return state


@pytest.mark.parametrize("doc_type", AI_TYPES)
def test_the_model_never_sees_who_the_patient_is(route, doc_type):
    route.make(doc_type)
    text = route.sent().lower()
    assert [x for x in IDENTIFIERS if x in text] == []


@pytest.mark.parametrize("doc_type", AI_TYPES)
def test_the_model_still_sees_every_finding(route, doc_type):
    route.make(doc_type)
    text = route.sent()
    assert [x for x in FINDINGS[doc_type] if x not in text] == []


@pytest.mark.parametrize("doc_type", sorted(set(AI_TYPES) - {"examination"}))  # that one has no patient line
def test_a_name_that_is_also_a_word_is_not_on_the_patient_line(route, doc_type):
    """`redact` keeps "rose" when it stands alone, so the line must not hold the name in the first place."""
    route.patient = {**PATIENT, "first_name": "Rose", "last_name": None}
    route.make(doc_type)
    text = route.sent()
    assert "Rose" not in text
    assert "PATIENT: 52 years, Female" in text


@pytest.mark.parametrize("doc_type", AI_TYPES)
def test_the_model_is_told_what_a_removed_identifier_means(route, doc_type):
    """Otherwise "[removed]" is copied into the document the doctor reads."""
    route.make(doc_type)
    assert REMOVED in route.calls[0]["system"]


@pytest.mark.parametrize("doc_type", AI_TYPES)
def test_the_document_still_carries_the_real_name_beside_the_text(route, doc_type):
    doc = route.make(doc_type)
    assert (doc["patient_name"], doc["content"]) == ("Synthia Testcase", ANSWER)
    assert route.saved == [doc]


def test_a_document_made_without_the_model_keeps_the_doctors_words(route, monkeypatch):
    monkeypatch.setitem(ENCOUNTER, "complaints", [{"display_name": "Fall at Testcase Farm", "answers": {}}])
    assert route.make("chief_complaints")["content"] == "1. Fall at Testcase Farm."
    assert route.calls == []


@pytest.mark.parametrize("doc_type", AI_TYPES)
def test_notes_go_to_the_chosen_writer_without_identifiers_and_carry_its_name(route, monkeypatch, doc_type):
    """Switching NOTES_PROVIDER must move every kind of note, keep the redaction and record who really wrote it."""
    prompts = []

    async def writer(system, prompt):
        prompts.append(f"{system}\n{prompt}".lower())
        return ANSWER

    monkeypatch.setattr(documents, "write_note", writer)
    monkeypatch.setattr(documents, "NOTES_MODEL", "the-notes-model")
    route.make(doc_type)
    assert len(prompts) == 1 and not route.calls  # nothing went to Claude as well
    assert [x for x in IDENTIFIERS if x in prompts[0]] == []
    assert route.saved[0]["provenance"]["model"] == "the-notes-model"
