"""Cardiology presentations and ECG analysis / review routes."""

import asyncio
import re
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser
from app.api.routers.files import _owned_attachment
from app.clinical.encounter_common import rate_limit
from app.core.clock import iso
from app.core.config import logger
from app.core.database import db
from app.data import cardio_data
from app.schemas.request_bodies import EcgAnalyzeBody, EcgReviewBody, EcgStructuredBody
from app.services.ai import ai_generate, parse_json
from app.services.audit import log_audit
from app.services.encounter_lock import ensure_unlocked, lock_info
from app.services.pages import load_pages
from app.services.usage import check_and_increment_usage
from app.services.vision import read_image, reader_for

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


_LEAD = re.compile(r"(?<![A-Za-z0-9])(?:V[1-6]|aV[RLF]|I{1,3})(?![A-Za-z0-9])", re.I)
_RANGE = re.compile(r"\s*(?:-|–|—|to|through)\s*", re.I)
_BARE_DIGIT = re.compile(r"(V[1-6]\s*(?:,|/|&|and|-|–|—|to|through)\s*)([1-6])(?![\w.]|\s*mm)", re.I)  # "V1-4", "V1, 2"
_NEGATIVE = re.compile(
    r"\W*(?:no|none|nil|not|absent|false|negative|without|n/?a)\b(?!.*\b(?:but|except|only)\b)", re.I
)
_NOT_SEEN = re.compile(r"\b(?:normal|isoelectric|unknown|unclear|cannot|unable)\b", re.I)
_NOTHING = re.compile(r"\W*(?:no|none|nil|n/?a|false|null)?\W*", re.I)
_LEAD_NAMES = {lead.upper(): lead for lead in cardio_data.ECG_LEADS}


def _named_leads(clause: str) -> list[str]:
    while (longer := _BARE_DIGIT.sub(r"\1V\2", clause)) != clause:
        clause = longer
    order, end = cardio_data.ECG_LEADS, 0
    found: list[str] = []
    for match in _LEAD.finditer(clause):
        lead = _LEAD_NAMES[match[0].upper()]
        if found and _RANGE.fullmatch(clause[end : match.start()]):
            first, last = sorted((order.index(found[-1]), order.index(lead)))
            if min(first // 3, 2) == min(last // 3, 2):  # both limb, both augmented or both chest leads
                found += order[first + 1 : last]
        found.append(lead)
        end = match.end()
    return found


def _leads(value: Any) -> list[str]:
    """The leads in whatever the model wrote. Text that names none is kept as it is unless it says there is nothing:
    ST elevation in "inferior leads" must still raise the urgent flag."""
    if isinstance(value, list):
        return list(dict.fromkeys(lead for item in value for lead in _leads(item)))
    text = "leads not named" if value is True else str(value or "").strip()
    clauses = [c for c in re.split(r"[;\n]|\.\s", text) if c.strip() and not _NEGATIVE.match(c)]
    named = list(dict.fromkeys(lead for clause in clauses for lead in _named_leads(clause)))
    return named or ([text] if clauses and not _NOT_SEEN.search(text) else [])


def _tidy(parsed: Any) -> Optional[dict]:
    """Model output is untrusted: the consensus and the safety net below crash, or read a text letter by letter, when
    a model answers with null or text where a list or an object belongs. What it said is kept, only in that shape."""
    if not isinstance(parsed, dict) or not parsed:
        return None
    if "ischemia" in parsed:
        given = parsed["ischemia"]
        ischemia = given if isinstance(given, dict) else {"summary": str(given)} if given else {}
        for key in ("st_elevation_leads", "st_depression_leads", "t_inversion_leads"):
            if key in ischemia:
                ischemia[key] = _leads(ischemia[key])
        parsed["ischemia"] = ischemia
    for key in ("urgent_flags", "other_findings"):
        if parsed.get(key):
            items = parsed[key] if isinstance(parsed[key], list) else [parsed[key]]
            parsed[key] = [str(x) for x in items if x and not _NOTHING.fullmatch(str(x))]
    rhythm = parsed.get("rhythm")
    if rhythm is not None and not isinstance(rhythm, str):
        parsed["rhythm"] = ", ".join(map(str, rhythm)) if isinstance(rhythm, list) else str(rhythm)
    return parsed


@router.post("/ecg/analyze")
async def ecg_analyze(body: EcgAnalyzeBody, user: CurrentUser):
    rate_limit(user["user_id"], "ecg_analyze", 10)
    att = await _owned_attachment(body.attachment_id, user["user_id"])
    if not att:
        raise HTTPException(status_code=404, detail="ECG attachment not found")
    if not await db.patients.find_one({"id": body.patient_id, "owner_id": user["user_id"]}, {"_id": 1}):
        raise HTTPException(status_code=404, detail="Patient not found")
    await ensure_unlocked(user["user_id"], body.encounter_id)
    tracing = (await load_pages(att["storage_path"], allow_pdf=False)).pages[0]
    reader = reader_for("ecg")
    await check_and_increment_usage(user, "ecg_analysis", enforce=False)

    async def _one_pass():
        raw = await read_image("ecg", cardio_data.ECG_SYSTEM, cardio_data.ECG_USER, tracing, vary=True)
        return _tidy(parse_json(raw))

    # Multi-pass consensus: a general vision model is unstable read-to-read, so run it
    # 3× concurrently and merge (majority-vote rhythm, union ST-elevation leads, flag disagreement).
    results = await asyncio.gather(*[_one_pass() for _ in range(3)], return_exceptions=True)
    for failed in (r for r in results if isinstance(r, BaseException)):
        logger.warning("ECG reading pass failed: %s", type(failed).__name__)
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
    # The reading can take minutes. When the encounter was completed or removed meanwhile, the study stays on the patient
    # only: a locked encounter does not change, and a finding that may be urgent is not thrown away.
    encounter_id: Optional[str] = body.encounter_id
    try:
        await ensure_unlocked(user["user_id"], encounter_id)
    except HTTPException:
        encounter_id = None
    eid = str(uuid.uuid4())
    study = {
        "id": eid,
        "owner_id": user["user_id"],
        "patient_id": body.patient_id,
        "encounter_id": encounter_id,
        "attachment_id": body.attachment_id,
        "ai_interpretation": parsed,
        "consensus": consensus,
        "suggested_history": cardio_data.suggested_history_from_ecg(parsed),
        "clinician_interpretation": None,
        "clinician_structured": None,
        "review_status": "CLINICIAN_REVIEW_PENDING",
        "model": reader["model"],
        "analysis_version": "2.0-consensus",
        "provenance": {
            "generated_by": "AI_ECG_ANALYSIS",
            **reader,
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
    await ensure_unlocked(
        user["user_id"], cur.get("encounter_id"), outlives_encounter=True
    )  # the comparison is saved on the study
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
    raw = await ai_generate(cardio_data.ECG_COMPARE_SYSTEM, prompt)
    parsed = parse_json(raw)
    if not isinstance(parsed, dict) or not parsed:
        parsed = {"changes": [], "summary": "Comparison could not be generated reliably."}
    parsed["available"] = True
    parsed["previous_date"] = prev.get("created_at")
    await ensure_unlocked(user["user_id"], cur.get("encounter_id"), outlives_encounter=True)  # it may be locked by now
    await db.ecg_studies.update_one({"id": eid}, {"$set": {"comparison": parsed, "updated_at": iso()}})
    await log_audit(user, "ecg_compared", cur.get("patient_id"))
    return parsed


@router.patch("/ecg/{eid}/review")
async def ecg_review(eid: str, body: EcgReviewBody, user: CurrentUser):
    s = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="ECG not found")
    await ensure_unlocked(user["user_id"], s.get("encounter_id"), outlives_encounter=True)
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
    await ensure_unlocked(user["user_id"], s.get("encounter_id"), outlives_encounter=True)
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
