"""POST /ecg/{eid}/compare sends two earlier AI readings; a name the reader copied from a tracing stays here (ADR-030).

The real route and the real `ai_generate` run here; only the provider's client and the database are stand-ins.
"""

from __future__ import annotations

import asyncio
import json
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.api.routers import ecg  # noqa: E402
from app.clinical.redact import REMOVED  # noqa: E402
from app.services import ai  # noqa: E402

pytestmark = pytest.mark.unit

PATIENT = {"first_name": "Synthia", "last_name": "Testcase", "mrn": "MRN000123", "phone": "+91 98765 43210"}
IDENTIFIERS = ("synthia", "testcase", "000123", "98765", "43210")


def study(eid: str, day: str, rhythm: str) -> dict:
    """A reading that copied the header of the tracing into its texts, one of them right after a line break."""
    reading = {
        "rhythm": rhythm,
        "intervals": {"pr_ms": 160, "summary": "PR 160 ms, QRS 90 ms\nSynthia Testcase"},
        "other_findings": ["LVH by voltage", "header: record MRN000123, 98765 43210"],
        "rapid_read": f"{rhythm} in Synthia Testcase. T wave inversion in V1-V4.",
    }
    return {
        "id": eid,
        "patient_id": "p1",
        "encounter_id": None,
        "created_at": f"{day}T08:00:00+00:00",
        "ai_interpretation": reading,
    }


CURRENT = study("now", "2026-12-23", "Atrial fibrillation")
PREVIOUS = study("before", "2026-03-12", "Sinus rhythm")
ANSWER = {"changes": [{"parameter": "rhythm", "status": "NEW", "detail": "AF"}], "summary": "New AF."}


@pytest.fixture
def compared(monkeypatch):
    """The route has run once: `call` is what the provider's client was given, `result` the answer, `saved` the update."""
    state = SimpleNamespace(call=None, result=None, saved=None)

    async def create(**kwargs):
        state.call = kwargs
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(ANSWER))])

    async def find_study(query, *args, **kwargs):
        return CURRENT if query.get("id") == "now" else PREVIOUS

    async def find_patient(query, *args, **kwargs):
        return PATIENT if query == {"id": "p1", "owner_id": "u1"} else None

    async def update_one(query, update):
        state.saved = update["$set"]["comparison"]

    async def nothing(*args, **kwargs):
        return None

    db = SimpleNamespace(
        ecg_studies=SimpleNamespace(find_one=find_study, update_one=update_one),
        patients=SimpleNamespace(find_one=find_patient),
    )
    monkeypatch.setattr(ai, "_get_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=create)))
    monkeypatch.setattr(ecg, "db", db)
    monkeypatch.setattr(ecg, "ensure_unlocked", nothing)
    monkeypatch.setattr(ecg, "log_audit", nothing)
    state.result = asyncio.run(ecg.ecg_compare("now", {"user_id": "u1"}))
    state.prompt = state.call["messages"][0]["content"][0]["text"]
    return state


def test_two_ecgs_are_compared_by_the_model_that_reads_ecgs(compared):
    assert compared.call["model"] == ecg.VISION_MODELS["ecg"] != ai.LLM_MODEL


def test_the_model_never_sees_who_the_patient_is(compared):
    text = compared.prompt.lower()
    assert [x for x in IDENTIFIERS if x in text] == []


def test_the_model_still_sees_both_readings_in_order(compared):
    before, now = compared.prompt.split("CURRENT ECG (2026-12-23T08:00):")
    assert before.startswith("PREVIOUS ECG (2026-03-12T08:00):")
    assert "Sinus rhythm" in before and "Atrial fibrillation" in now
    for finding in ('"pr_ms": 160', "PR 160 ms, QRS 90 ms", "LVH by voltage", "T wave inversion in V1-V4"):
        assert finding in before and finding in now, finding


def test_the_model_is_told_what_a_removed_identifier_means(compared):
    assert REMOVED in compared.call["system"]


def test_the_doctor_gets_the_same_answer_as_before(compared):
    assert compared.result == {**ANSWER, "available": True, "previous_date": PREVIOUS["created_at"]}
    assert compared.saved == compared.result
