"""Medication extraction (OCR) and confirmation."""

import base64
import uuid

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentUser
from app.core.clock import iso
from app.core.config import logger
from app.core.database import db
from app.schemas.request_bodies import ConfirmMedsBody, ExtractBody
from app.services.ai import ai_generate
from app.services.audit import log_audit
from app.services.encounter_lock import ensure_unlocked
from app.services.storage import get_object
from app.services.usage import check_and_increment_usage

router = APIRouter()


OCR_SYSTEM = (
    "You are a medical OCR assistant. Extract medications from the prescription image. "
    'Return ONLY a JSON array. Each item: {"generic_name": str, "brand_name": str|null, '
    '"strength": str|null, "route": str|null, "frequency": str|null, "duration": str|null, '
    '"indication": str|null}. Extract only what is clearly legible. Never invent drugs. '
    "If nothing legible, return []. Output raw JSON only, no markdown fences."
)


@router.post("/medications/extract")
async def extract_medications(body: ExtractBody, user: CurrentUser):
    att = await db.attachments.find_one({"id": body.attachment_id, "owner_id": user["user_id"]}, {"_id": 0})
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found")
    if not att.get("content_type", "").startswith("image/"):
        raise HTTPException(status_code=400, detail="OCR supports image attachments only")
    content, _ = await run_in_threadpool(get_object, att["storage_path"])
    b64 = base64.b64encode(content).decode()
    await check_and_increment_usage(user, "ocr", enforce=False)
    raw = await ai_generate(OCR_SYSTEM, "Extract all medications from this prescription image.", image_b64=b64)
    import json

    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
    try:
        meds = json.loads(text)
        if not isinstance(meds, list):
            meds = []
    except Exception:
        logger.warning("OCR parse failed: %s", raw[:200])
        meds = []
    for m in meds:
        m["source"] = "AI_OCR"
        m["id"] = str(uuid.uuid4())
    return {"medications": meds, "raw": raw}


@router.post("/medications/confirm")
async def confirm_medications(body: ConfirmMedsBody, user: CurrentUser):
    await ensure_unlocked(user["user_id"], body.encounter_id)
    saved = []
    for m in body.medications:
        rec = {
            "id": str(uuid.uuid4()),
            "owner_id": user["user_id"],
            "patient_id": body.patient_id,
            "encounter_id": body.encounter_id,
            "generic_name": m.generic_name,
            "brand_name": m.brand_name,
            "strength": m.strength,
            "route": m.route,
            "frequency": m.frequency,
            "duration": m.duration,
            "indication": m.indication,
            "source": m.source or "DOCTOR",
            "deleted_at": None,
            "created_at": iso(),
        }
        await db.patient_medications.insert_one(dict(rec))
        rec.pop("_id", None)
        saved.append(rec)
    await log_audit(user, "medication_added", body.patient_id)
    return {"saved": saved}
