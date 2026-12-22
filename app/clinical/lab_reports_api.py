"""Previous lab reports of a patient: read a file into a draft, save what the doctor confirmed, list, retract (ADR-032)."""

from __future__ import annotations

from typing import Annotated, Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import StringConstraints

from app.api.routers.files import _owned_attachment
from app.schemas.request_bodies import ExtractBody
from app.services.pages import load_pages
from app.services.usage import check_and_increment_usage
from app.services.vision import read_pages, reader_for

from . import lab_reports as L
from . import schema as S
from .access import ClinicalRepo
from .encounter_common import (
    Strict,
    editable,
    get_enc,
    guard,
    iso,
    make_repo_dep,
    patient_brief,
    rate_limit,
    stamp,
    touch,
)


class RetractIn(Strict):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


async def _attachment(repo: ClinicalRepo, attachment_id: str) -> dict:
    att = await _owned_attachment(attachment_id, repo.uid)
    if not att:
        raise HTTPException(404, "Attachment not found")
    return att


async def _require_patient(repo: ClinicalRepo, patient_id: str) -> None:
    if not await patient_brief(repo, patient_id):
        raise HTTPException(404, "Patient not found")


def _same_patient(record: dict, patient_id: str, what: str) -> None:
    if record.get("patient_id") not in (None, patient_id):
        raise HTTPException(422, f"This {what} belongs to a different patient")


async def _report(repo: ClinicalRepo, report_id: str) -> dict:
    report = await repo.get(S.LAB_REPORTS, report_id)
    if not report:
        raise HTTPException(404, "Lab report not found")
    return report


def build_lab_reports_router(db: Any, get_current_user: Callable, is_admin: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    repo_dep = make_repo_dep(db, get_current_user, is_admin)

    @r.post("/lab-reports/read")
    @guard
    async def read_report(body: ExtractBody, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        """A draft for the doctor to check. Nothing is saved."""
        rate_limit(repo.uid, "lab_report_read", 10)
        att = await _attachment(repo, body.attachment_id)
        doc = await load_pages(att["storage_path"])
        reader = reader_for("lab_report")
        await check_and_increment_usage(repo.user, "lab_report_ocr", enforce=False)
        await repo.audit("lab_report_file_sent_to_reader", "attachments", att["id"], {**reader, "pages": doc.total})
        pages, failed = await read_pages("lab_report", L.SYSTEM, L.PROMPT, doc, L.parse_page)
        report, unread = L.merge(pages)
        return {
            "report": report,
            "pages": doc.total,
            "pages_failed": failed,
            "items_unread": unread,
            "reader": reader,
        }

    @r.post("/lab-reports", status_code=201)
    @guard
    async def save_report(body: L.LabReportIn, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        await _require_patient(repo, body.patient_id)
        enc = None
        if body.encounter_id:
            enc = await get_enc(repo, body.encounter_id)
            if not enc.get("patient_id"):  # it could still be linked to somebody else, with this report inside
                raise HTTPException(422, "Link the patient to the encounter first")
            _same_patient(enc, body.patient_id, "encounter")
            editable(enc)
        if body.attachment_id:
            _same_patient(await _attachment(repo, body.attachment_id), body.patient_id, "file")
        saved = await repo.insert(
            S.LAB_REPORTS,
            {
                **body.model_dump(mode="json"),
                "confirmed_at": iso(),
                "confirmed_by": repo.uid,
                "confirmed_by_name": repo.user.get("name"),
                "retracted_at": None,
                **stamp(enc or {}),
            },
        )
        await repo.audit(
            "lab_report_saved",
            S.LAB_REPORTS,
            saved["id"],
            {"patient_id": body.patient_id, "encounter_id": body.encounter_id, "results": len(body.results)},
        )
        if enc:
            await touch(repo, enc, history=False)
        return saved

    @r.get("/lab-reports")
    @guard
    async def list_reports(
        patient_id: str = Query(min_length=1, max_length=64),
        include_retracted: bool = False,
        limit: int = Query(50, ge=1, le=100),
        skip: int = Query(0, ge=0, le=100_000),
        repo: ClinicalRepo = Depends(repo_dep),
    ) -> dict:
        await _require_patient(repo, patient_id)
        query = {"patient_id": patient_id, **({} if include_retracted else {"retracted_at": None})}
        newest = [("report_date", -1), ("created_at", -1)]  # reports without a date come last
        return {
            "reports": await repo.find(S.LAB_REPORTS, query, limit, sort=newest, skip=skip),
            "total": await repo.count(S.LAB_REPORTS, query),
        }

    @r.get("/lab-reports/{report_id}")
    @guard
    async def get_report(report_id: str, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        return await _report(repo, report_id)

    @r.post("/lab-reports/{report_id}/retract")
    @guard
    async def retract_report(report_id: str, body: RetractIn, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        """Marks a report entered in error. It stays on record; repeating the call changes nothing."""
        report = await _report(repo, report_id)
        # repo.get, not get_enc: a report outlives the removed draft it was added from.
        enc = await repo.get(S.CLINICAL_ENCOUNTERS, report["encounter_id"]) if report.get("encounter_id") else None
        if enc:
            editable(enc)
        changes = {
            "retracted_at": iso(),
            "retracted_by": repo.uid,
            "retracted_by_name": repo.user.get("name"),
            "retracted_reason": body.reason,
        }
        if enc and enc.get("open_addendum_id"):
            changes["retracted_addendum_id"] = enc["open_addendum_id"]
        retracted = await repo.update_if(S.LAB_REPORTS, report_id, {"retracted_at": None}, changes)
        if not retracted:
            return await _report(repo, report_id)  # already retracted: keep the first reason, time and doctor
        await repo.audit("lab_report_retracted", S.LAB_REPORTS, report_id, {"encounter_id": report.get("encounter_id")})
        return retracted

    return r
