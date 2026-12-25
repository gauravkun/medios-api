"""AI document generation, editing and PDF export."""

import uuid
from typing import Any, Dict, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentUser
from app.clinical.redact import redact
from app.core.clock import iso
from app.core.config import NOTES_MODEL
from app.core.database import db
from app.data.seed_data import FORM_SCHEMAS
from app.schemas.request_bodies import DocEditBody, GenerateBody
from app.services.audit import log_audit
from app.services.encounter_lock import ensure_unlocked, lock_info
from app.services.documents import (
    CARDIO_SYSTEM,
    DOC_TITLES,
    EXAM_SYSTEM,
    HOPI_SYSTEM,
    REMOVED_RULE,
    build_structured_text,
    deterministic_chief_complaints,
    render_form,
)
from app.services.notes import write_note
from app.services.pdf import build_pdf
from app.services.signed_links import signed_link, user_from_signed_link
from app.services.usage import burst_ok, check_and_increment_usage

router = APIRouter()


async def _draft(system: str, task: str, data: str, patient: Optional[Dict[str, Any]]) -> str:
    """The only way to the model from here: `data` goes without the patient's identifiers (ADR-030)."""
    return await write_note(f"{system} {REMOVED_RULE}", f"{task}\n\n{redact(data, patient)}")


@router.post("/documents/generate")
async def generate_document(body: GenerateBody, user: CurrentUser):
    e = await db.encounters.find_one(
        {"id": body.encounter_id, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0}
    )
    if not e:
        raise HTTPException(status_code=404, detail="Encounter not found")
    await ensure_unlocked(user["user_id"], body.encounter_id)
    if body.doc_type == "prescription" and e.get("clinical_encounter_id"):
        raise HTTPException(status_code=409, detail="The prescription of this encounter is made on its own page")
    p = await db.patients.find_one({"id": e["patient_id"]}, {"_id": 0})

    ai_types = {"hopi", "full_history", "examination", "progress_note", "discharge_summary", "cardiovascular_history"}
    if body.doc_type in ai_types:
        # Unlimited document generation for all plans. We still record usage for admin
        # monitoring, and apply only a short-window burst guard to protect system resources.
        if not burst_ok(user["user_id"]):
            raise HTTPException(
                status_code=429, detail="Too many documents in a short time. Please wait a moment and retry."
            )
        await check_and_increment_usage(user, "ai_generation", enforce=False)

    structured = build_structured_text(e, p)
    ai_generated = False
    model = None
    med_docs = []
    if body.doc_type == "chief_complaints":
        content = deterministic_chief_complaints(e)
    elif body.doc_type == "hopi":
        task = (
            "Generate the HISTORY OF PRESENTING ILLNESS as flowing clinical prose from the "
            "following structured data. Begin with the earliest complaint chronologically."
        )
        content = await _draft(HOPI_SYSTEM, task, structured, p)
        ai_generated, model = True, NOTES_MODEL
    elif body.doc_type == "full_history":
        task = (
            "Generate a FULL CLINICAL HISTORY note (Chief Complaints, HOPI, and any documented "
            "past/personal history) from the structured data below. Only include sections for which "
            "data was provided."
        )
        content = await _draft(HOPI_SYSTEM, task, structured, p)
        ai_generated, model = True, NOTES_MODEL
    elif body.doc_type == "examination":
        exam = render_form(FORM_SCHEMAS["examination"], e.get("examination") or {})
        vitals = e.get("vitals") or {}
        vitals_txt = "\n".join(f"  - {k}: {v}" for k, v in vitals.items() if v)
        if not exam and not vitals_txt:
            raise HTTPException(status_code=400, detail="No examination findings documented yet.")
        findings = f"VITALS:\n{vitals_txt}\n\nEXAMINATION FINDINGS:\n{exam}"
        content = await _draft(EXAM_SYSTEM, "Generate a professional EXAMINATION note.", findings, p)
        ai_generated, model = True, NOTES_MODEL
    elif body.doc_type == "progress_note":
        task = "Generate a concise daily PROGRESS NOTE in SOAP style from the documented data only."
        content = await _draft(HOPI_SYSTEM, task, structured, p)
        ai_generated, model = True, NOTES_MODEL
    elif body.doc_type == "discharge_summary":
        task = (
            "Generate a DISCHARGE SUMMARY draft from the documented data only. Do not invent "
            "treatment given, investigations, or diagnoses."
        )
        content = await _draft(HOPI_SYSTEM, task, structured, p)
        ai_generated, model = True, NOTES_MODEL
    elif body.doc_type == "cardiovascular_history":
        cardio = e.get("cardio") or {}
        if not cardio.get("presentation"):
            raise HTTPException(
                status_code=400, detail="Select a cardiovascular presentation and document the history first."
            )
        ecg = await db.ecg_studies.find_one(
            {
                "encounter_id": body.encounter_id,
                "owner_id": user["user_id"],
                "deleted_at": None,
                "review_status": {"$in": ["CLINICIAN_CONFIRMED", "CLINICIAN_EDITED"]},
            },
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        ecg_txt = ""
        if ecg:
            read = ecg.get("clinician_interpretation")
            if not read and ecg["review_status"] == "CLINICIAN_CONFIRMED":  # agreed with the reading as it was
                read = (ecg.get("ai_interpretation") or {}).get("rapid_read")
            if read:
                ecg_txt = f"CLINICIAN-APPROVED ECG INTERPRETATION:\n{read}\n\n"
        task = "Generate a CARDIOVASCULAR HISTORY note from the structured data below."
        content = await _draft(CARDIO_SYSTEM, task, f"{ecg_txt}STRUCTURED DATA:\n{structured}", p)
        ai_generated, model = True, NOTES_MODEL
    elif body.doc_type == "prescription":
        med_docs = (
            await db.patient_medications.find(
                {"patient_id": e["patient_id"], "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0}
            )
            .sort("created_at", -1)
            .to_list(100)
        )
        if not med_docs:
            raise HTTPException(status_code=400, detail="No medications yet. Add or extract medications first.")
        lines = ["Rx"]
        for i, m in enumerate(med_docs, 1):
            name = m.get("brand_name") or m.get("generic_name") or "Medication"
            parts = [f"{i}. {name}"]
            if m.get("strength"):
                parts.append(m["strength"])
            detail = " · ".join([x for x in [m.get("route"), m.get("frequency"), m.get("duration")] if x])
            line = " ".join(parts)
            if detail:
                line += f"\n    {detail}"
            if m.get("indication"):
                line += f"  (for {m['indication']})"
            lines.append(line)
        content = "\n".join(lines)
    else:
        raise HTTPException(status_code=400, detail="Unknown document type")

    if ai_generated:  # the model call is slow; the encounter may have been completed or removed meanwhile
        await ensure_unlocked(user["user_id"], body.encounter_id)
    did = str(uuid.uuid4())
    doc = {
        "id": did,
        "owner_id": user["user_id"],
        "patient_id": e["patient_id"],
        "encounter_id": body.encounter_id,
        "type": body.doc_type,
        "title": DOC_TITLES.get(body.doc_type, "Document"),
        "content": content,
        "medications": med_docs,
        "ai_generated": ai_generated,
        "provenance": {
            "generated_by": "AI_GENERATION" if ai_generated else "SYSTEM",
            "model": model,
            "source_data_version": e.get("updated_at"),
        },
        "patient_name": (f"{p.get('first_name', '')} {p.get('last_name', '') or ''}".strip() if p else ""),
        "version": 1,
        "deleted_at": None,
        "created_at": iso(),
        "updated_at": iso(),
    }
    await db.documents.insert_one(dict(doc))
    await log_audit(user, "document_generated", e["patient_id"])
    doc.pop("_id", None)
    return doc


@router.get("/documents")
async def list_documents(user: CurrentUser, patient_id: Optional[str] = None, doc_type: Optional[str] = None):
    q: Dict[str, Any] = {"owner_id": user["user_id"], "deleted_at": None}
    if patient_id:
        q["patient_id"] = patient_id
    if doc_type and doc_type != "All":
        q["type"] = doc_type
    docs = await db.documents.find(q, {"_id": 0, "content": 0}).sort("created_at", -1).to_list(1000)
    return docs


@router.get("/documents/{did}")
async def get_document(did: str, user: CurrentUser):
    d = await db.documents.find_one({"id": did, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Document not found")
    return {**d, "lock": await lock_info(user["user_id"], d.get("encounter_id"))}


@router.patch("/documents/{did}")
async def edit_document(did: str, body: DocEditBody, user: CurrentUser):
    d = await db.documents.find_one({"id": did, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Document not found")
    if d.get("read_only"):
        raise HTTPException(status_code=409, detail="This document is made from the encounter; change it there")
    await ensure_unlocked(user["user_id"], d.get("encounter_id"))
    updates = {"content": body.content, "updated_at": iso(), "version": d.get("version", 1) + 1}
    if body.title:
        updates["title"] = body.title
    await db.documents.update_one({"id": did}, {"$set": updates})
    await log_audit(user, "document_edited", d["patient_id"])
    return await db.documents.find_one({"id": did}, {"_id": 0})


async def _pdf_response(did: str, user: dict) -> Response:
    d = await db.documents.find_one({"id": did, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Document not found")
    p = await db.patients.find_one({"id": d["patient_id"]}, {"_id": 0})
    pdf_bytes = await run_in_threadpool(build_pdf, d, p, user)
    await log_audit(user, "document_exported", d["patient_id"])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        # RFC 5987: a title may hold quotes or letters that a plain header cannot carry
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(d['title'], safe='')}.pdf",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.get("/documents/{did}/pdf")
async def document_pdf(did: str, user: CurrentUser):
    return await _pdf_response(did, user)


@router.post("/documents/{did}/pdf-link")
async def document_pdf_link(did: str, user: CurrentUser):
    """Short-lived link to the PDF, so the client never puts the session token in a URL."""
    if not await db.documents.find_one({"id": did, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 1}):
        raise HTTPException(status_code=404, detail="Document not found")
    return signed_link("document_pdf", f"documents/{did}/pdf", did, user["user_id"])


@router.get("/signed/documents/{did}/pdf")
async def signed_document_pdf(
    did: str,
    uid: Optional[str] = Query(None, max_length=64),
    exp: Optional[int] = Query(None),
    sig: Optional[str] = Query(None, max_length=64),
):
    user = await user_from_signed_link("document_pdf", did, uid, exp, sig)
    return await _pdf_response(did, user)
