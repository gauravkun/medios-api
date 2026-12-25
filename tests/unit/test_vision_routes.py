"""The three reading routes with a fake model: what a doctor gets back when pages, items or whole passes fail.
No network and no database."""

from __future__ import annotations

import json
import logging
import os
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.api.routers import ecg, medications  # noqa: E402
from app.clinical import encounter_common, lab_reports_api  # noqa: E402
from app.core.security import get_current_user  # noqa: E402
from app.services import vision  # noqa: E402
from app.services.pages import Document, PageImage  # noqa: E402

pytestmark = pytest.mark.unit
USER = {"user_id": "user_unit", "name": "Dr Unit"}


class FakeCollection:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def insert_one(self, row: dict) -> None:
        self.rows.append(row)

    async def find_one(self, *_a) -> dict:
        return {"_id": 1}


@pytest.fixture
def api(monkeypatch):
    """`answers[page]` is what the model says about a page (an exception is raised instead)."""
    state = SimpleNamespace(
        answers={},
        total=0,
        studies=FakeCollection(),
        patients=FakeCollection(),
        audit=FakeCollection(),
        calls=0,
        models=set(),
    )

    async def attachment(aid, uid):
        return {"id": aid, "storage_path": "p", "patient_id": None} if aid == "mine" else None

    async def load(path, allow_pdf=True):
        return Document(state.total or len(state.answers), [PageImage(n, "image/png", str(n)) for n in state.answers])

    async def model(system, prompt, image_b64=None, model=None):
        state.calls += 1
        state.models.add(model)
        said = state.answers[int(image_b64)]
        if callable(said):
            said = said(state.calls)
        if isinstance(said, Exception):
            raise said
        return said if isinstance(said, str) else json.dumps(said)

    async def nothing(*a, **kw):
        return None

    for module in (medications, ecg, lab_reports_api):
        monkeypatch.setattr(module, "_owned_attachment", attachment)
        monkeypatch.setattr(module, "load_pages", load)
        monkeypatch.setattr(module, "check_and_increment_usage", nothing)
    for module in (medications, ecg):
        monkeypatch.setattr(module, "log_audit", nothing)
    monkeypatch.setattr(ecg, "ensure_unlocked", nothing)
    monkeypatch.setattr(ecg, "db", SimpleNamespace(ecg_studies=state.studies, patients=state.patients))
    monkeypatch.setattr(vision, "ai_generate", model)
    monkeypatch.setattr(encounter_common, "_hits", {})
    app = FastAPI()
    app.include_router(medications.router)
    app.include_router(ecg.router)
    app.include_router(
        lab_reports_api.build_lab_reports_router({"audit_events": state.audit}, get_current_user, lambda user: False)
    )
    app.dependency_overrides[get_current_user] = lambda: USER
    state.post = TestClient(app).post
    return state


def test_prescription_pages_are_combined_and_gaps_are_reported(api):
    api.total = 4  # page 4 could not be drawn
    api.answers = {
        1: {"medications": [{"brand_name": "Dolo", "strength": "650"}, {"generic_name": None, "strength": "5 mg"}]},
        2: HTTPException(502, "down"),
        3: {"medications": [{"generic_name": "Metformin"}]},
    }
    body = api.post("/medications/extract", json={"attachment_id": "mine"}).json()
    assert [(m["page"], m["brand_name"], m["generic_name"], m["source"]) for m in body["medications"]] == [
        (1, "Dolo", None, "AI_OCR"),
        (3, None, "Metformin", "AI_OCR"),
    ]
    assert len({m["id"] for m in body["medications"]}) == 2 and "raw" not in body
    assert (body["pages"], body["pages_failed"], body["items_unread"]) == (4, [2, 4], 1)
    assert body["reader"] == {"provider": "anthropic", "model": "claude-sonnet-5-6"}
    assert api.models == {"claude-sonnet-5-6"}  # what is recorded is what was asked


def test_unusable_answer_is_an_error_and_never_an_empty_list(api, caplog):
    api.answers = {1: "Patient Synthia Testcase takes warfarin 5 mg"}
    with caplog.at_level(logging.DEBUG):
        for path in ("/medications/extract", "/clinical/lab-reports/read"):
            assert api.post(path, json={"attachment_id": "mine"}).status_code == 502, path
    assert "Synthia" not in caplog.text and "warfarin" not in caplog.text


def test_lab_report_draft(api):
    api.answers = {
        1: {"title": "CBC", "report_date": "2026-03-12", "results": [{"name": "Hb", "value": "9.1", "flag": "L"}]},
        2: {"results": [{"name": "TSH", "value": "2.1"}, {"name": None}]},
    }
    body = api.post("/clinical/lab-reports/read", json={"attachment_id": "mine"}).json()
    assert body["report"]["title"] == "CBC" and body["report"]["report_date"] == "2026-03-12"
    assert [(r["name"], r["flag"], r["page"]) for r in body["report"]["results"]] == [("Hb", "L", 1), ("TSH", None, 2)]
    assert (body["pages"], body["pages_failed"], body["items_unread"]) == (2, [], 1)
    assert [e["action"] for e in api.audit.rows] == ["lab_report_file_sent_to_reader"]
    assert "Hb" not in str(api.audit.rows)


@pytest.mark.parametrize("status", [409, 404])
def test_an_ecg_read_while_the_encounter_was_completed_or_removed_stays_on_the_patient(api, monkeypatch, status):
    async def locked_once_read(uid, eid, **kw):
        if api.calls:
            raise HTTPException(status, "Encounter is completed or gone")

    monkeypatch.setattr(ecg, "ensure_unlocked", locked_once_read)
    api.answers = {1: {"rhythm": "Sinus rhythm", "ischemia": {"st_elevation_leads": ["II", "III", "aVF"]}}}
    body = {"attachment_id": "mine", "patient_id": "p", "encounter_id": "e"}
    study = api.post("/ecg/analyze", json=body).json()
    assert study["encounter_id"] is None and study["ai_interpretation"]["urgent_flags"]  # an urgent one is never lost
    assert [(r["id"], r["patient_id"]) for r in api.studies.rows] == [(study["id"], "p")]


def test_ecg_uses_its_own_provider_for_all_three_passes(api, monkeypatch):
    readings = []

    async def fake_medgemma(system, prompt, image, vary):
        readings.append(vary)
        return json.dumps({"rhythm": "Sinus rhythm", "ischemia": None, "confidence": "LOW"})

    monkeypatch.setattr(vision, "VISION_PROVIDERS", {**vision.VISION_PROVIDERS, "ecg": "medgemma"})
    monkeypatch.setattr(vision.medgemma, "ask", fake_medgemma)
    api.answers = {1: ""}
    study = api.post("/ecg/analyze", json={"attachment_id": "mine", "patient_id": "p"}).json()
    assert readings == [True] * 3 and api.calls == 0
    assert study["model"] == vision.MEDGEMMA_MODEL and study["consensus"]["passes"] == 3
    assert study["provenance"] == {
        "generated_by": "AI_ECG_ANALYSIS",
        "provider": "medgemma",
        "model": vision.MEDGEMMA_MODEL,
        "passes": 3,
    }
    assert api.studies.rows[0]["provenance"] == study["provenance"]


def test_ecg_pass_that_fails_is_left_out_of_the_consensus_and_logged(api, caplog):
    api.answers = {1: lambda call: HTTPException(502, "down") if call == 2 else {"rhythm": "Sinus rhythm"}}
    study = api.post("/ecg/analyze", json={"attachment_id": "mine", "patient_id": "p"}).json()
    assert study["consensus"]["passes"] == 2 and "ECG reading pass failed: HTTPException" in caplog.text


def test_foreign_file_is_404_before_any_model_call(api):
    for path, extra in (
        ("/medications/extract", {}),
        ("/clinical/lab-reports/read", {}),
        ("/ecg/analyze", {"patient_id": "p"}),
    ):
        assert api.post(path, json={"attachment_id": "other", **extra}).status_code == 404
    assert api.calls == 0
