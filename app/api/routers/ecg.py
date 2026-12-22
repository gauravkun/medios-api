"""Cardiology presentations and ECG analysis / review routes."""

import asyncio
import base64
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentUser
from app.core.clock import iso
from app.core.config import LLM_MODEL
from app.core.database import db
from app.data import cardio_data
from app.schemas.request_bodies import EcgAnalyzeBody, EcgReviewBody, EcgStructuredBody
from app.services.ai import ai_generate, parse_json
from app.services.audit import log_audit
from app.services.encounter_lock import ensure_unlocked, lock_info
from app.services.storage import get_object
from app.services.usage import check_and_increment_usage

router = APIRouter()


@router.get("/cardio/presentations")
async def cardio_presentations(user: CurrentUser):
    return cardio_data.list_presentations()


@router.get("/cardio/schema/{pid}")
async def cardio_schema(pid: str, user: CurrentUser):
    s = cardio_data.get_presentation_schema(pid)
    if not s:
        raise HTTPException(status_code=404, detail="Unknown presentation")
    return s


@router.post("/ecg/analyze")
async def ecg_analyze(body: EcgAnalyzeBody, user: CurrentUser):
    att = await db.attachments.find_one({"id": body.attachment_id, "owner_id": user["user_id"]}, {"_id": 0})
    if not att:
        raise HTTPException(status_code=404, detail="ECG attachment not found")
    if not att.get("content_type", "").startswith("image/"):
        raise HTTPException(
            status_code=400, detail="ECG analysis supports image uploads (JPG/PNG). Convert PDF pages to images."
        )
    await ensure_unlocked(user["user_id"], body.encounter_id)
    content, _ = await run_in_threadpool(get_object, att["storage_path"])
    b64 = base64.b64encode(content).decode()
    await check_and_increment_usage(user, "ecg_analysis", enforce=False)

    async def _one_pass():
        raw = await ai_generate(cardio_data.ECG_SYSTEM, cardio_data.ECG_USER, image_b64=b64, temperature=0)
        return parse_json(raw)

    # Multi-pass consensus: a general vision model is unstable read-to-read, so run it
    # 3× concurrently and merge (majority-vote rhythm, union ST-elevation leads, flag disagreement).
    results = await asyncio.gather(*[_one_pass() for _ in range(3)], return_exceptions=True)
    good = [r for r in results if isinstance(r, dict) and r]
    parsed, consensus = cardio_data.merge_ecg_passes(good)
    if not parsed:
        parsed = {
            "quality": {"grade": "NON_DIAGNOSTIC", "issues": ["Could not parse analysis"]},
            "rapid_read": "ECG could not be analyzed reliably from the uploaded image.",
            "confidence": "LOW",
            "limitations": ["Automated analysis failed"],
            "urgent_flags": [],
        }
        consensus = {"passes": 0, "disagreement": False}
    parsed = cardio_data.enforce_ischemia_safety(parsed)
    eid = str(uuid.uuid4())
    study = {
        "id": eid,
        "owner_id": user["user_id"],
        "patient_id": body.patient_id,
        "encounter_id": body.encounter_id,
        "attachment_id": body.attachment_id,
        "ai_interpretation": parsed,
        "consensus": consensus,
        "suggested_history": cardio_data.suggested_history_from_ecg(parsed),
        "clinician_interpretation": None,
        "clinician_structured": None,
        "review_status": "CLINICIAN_REVIEW_PENDING",
        "model": LLM_MODEL,
        "analysis_version": "2.0-consensus",
        "provenance": {
            "generated_by": "AI_ECG_ANALYSIS",
            "model": LLM_MODEL,
            "passes": consensus.get("passes", 0),
        },
        "deleted_at": None,
        "created_at": iso(),
        "updated_at": iso(),
    }
    await db.ecg_studies.insert_one(dict(study))
    await log_audit(user, "ecg_analyzed", body.patient_id)
    study.pop("_id", None)
    return study


@router.get("/ecg")
async def ecg_list(user: CurrentUser, patient_id: Optional[str] = None):
    q: Dict[str, Any] = {"owner_id": user["user_id"], "deleted_at": None}
    if patient_id:
        q["patient_id"] = patient_id
    return await db.ecg_studies.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)


@router.get("/ecg/{eid}")
async def ecg_get(eid: str, user: CurrentUser):
    s = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="ECG not found")
    await log_audit(user, "ecg_viewed", s.get("patient_id"))
    return {**s, "lock": await lock_info(user["user_id"], s.get("encounter_id"))}


@router.post("/ecg/{eid}/compare")
async def ecg_compare(eid: str, user: CurrentUser):
    cur = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not cur:
        raise HTTPException(status_code=404, detail="ECG not found")
    await ensure_unlocked(user["user_id"], cur.get("encounter_id"))  # the comparison is saved on the study
    prev = await db.ecg_studies.find_one(
        {
            "owner_id": user["user_id"],
            "patient_id": cur["patient_id"],
            "deleted_at": None,
            "created_at": {"$lt": cur["created_at"]},
        },
        {"_id": 0},
        sort=[("created_at", -1)],
    )
    if not prev:
        return {"available": False}
    import json as jj

    prompt = (
        f"PREVIOUS ECG ({prev.get('created_at', '')[:16]}):\n{jj.dumps(prev.get('ai_interpretation') or {})}\n\n"
        f"CURRENT ECG ({cur.get('created_at', '')[:16]}):\n{jj.dumps(cur.get('ai_interpretation') or {})}"
    )
    raw = await ai_generate(cardio_data.ECG_COMPARE_SYSTEM, prompt, temperature=0)
    parsed = parse_json(raw) or {"changes": [], "summary": "Comparison could not be generated reliably."}
    parsed["available"] = True
    parsed["previous_date"] = prev.get("created_at")
    await db.ecg_studies.update_one({"id": eid}, {"$set": {"comparison": parsed, "updated_at": iso()}})
    await log_audit(user, "ecg_compared", cur.get("patient_id"))
    return parsed


@router.patch("/ecg/{eid}/review")
async def ecg_review(eid: str, body: EcgReviewBody, user: CurrentUser):
    s = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="ECG not found")
    await ensure_unlocked(user["user_id"], s.get("encounter_id"))
    await db.ecg_studies.update_one(
        {"id": eid},
        {
            "$set": {
                "clinician_interpretation": body.clinician_interpretation,
                "review_status": body.review_status,
                "reviewed_by": user.get("name"),
                "reviewed_at": iso(),
                "updated_at": iso(),
            }
        },
    )
    await log_audit(user, "ecg_reviewed", s.get("patient_id"))
    return await db.ecg_studies.find_one({"id": eid}, {"_id": 0})


@router.patch("/ecg/{eid}/structured")
async def ecg_structured(eid: str, body: EcgStructuredBody, user: CurrentUser):
    s = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="ECG not found")
    await ensure_unlocked(user["user_id"], s.get("encounter_id"))
    data = body.dict(exclude_none=True)
    note = cardio_data.render_structured_ecg_note(data)
    await db.ecg_studies.update_one(
        {"id": eid},
        {
            "$set": {
                "clinician_structured": data,
                "clinician_interpretation": note,
                "review_status": "CLINICIAN_CONFIRMED",
                "reviewed_by": user.get("name"),
                "reviewed_at": iso(),
                "updated_at": iso(),
            }
        },
    )
    await log_audit(user, "ecg_structured_entered", s.get("patient_id"))
    return await db.ecg_studies.find_one({"id": eid}, {"_id": 0})
