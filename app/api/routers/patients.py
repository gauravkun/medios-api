"""Patient records."""

import re
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser
from app.core.clock import iso
from app.core.database import db
from app.data import cardio_data
from app.schemas.request_bodies import PatientBody, PatientUpdate
from app.services.audit import log_audit

router = APIRouter()


@router.get("/patients")
async def list_patients(user: CurrentUser, search: Optional[str] = None):
    q: Dict[str, Any] = {"owner_id": user["user_id"], "deleted_at": None}
    if search:
        search = re.escape(search.strip())  # "+91" or "(" is text to find, not a pattern
        q["$or"] = [
            {"first_name": {"$regex": search, "$options": "i"}},
            {"last_name": {"$regex": search, "$options": "i"}},
            {"mrn": {"$regex": search, "$options": "i"}},
            {"phone": {"$regex": search, "$options": "i"}},
            {"patient_number": {"$regex": search, "$options": "i"}},
        ]
    docs = await db.patients.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return docs


@router.post("/patients")
async def create_patient(body: PatientBody, user: CurrentUser):
    count = await db.patients.count_documents({"owner_id": user["user_id"]})
    pid = str(uuid.uuid4())
    doc = body.dict()
    doc.update(
        {
            "id": pid,
            "owner_id": user["user_id"],
            "patient_number": f"P{count + 1:05d}",
            "mrn": body.mrn or f"MRN{count + 1:06d}",
            "allergies": body.allergies or [],
            "deleted_at": None,
            "created_at": iso(),
            "updated_at": iso(),
        }
    )
    await db.patients.insert_one(dict(doc))
    await log_audit(user, "patient_created", pid)
    doc.pop("_id", None)
    return doc


@router.get("/patients/{pid}")
async def get_patient(pid: str, user: CurrentUser):
    p = await db.patients.find_one({"id": pid, "owner_id": user["user_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    encounters = (
        await db.encounters.find({"patient_id": pid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
        .sort("created_at", -1)
        .to_list(500)
    )
    documents = (
        await db.documents.find(
            {"patient_id": pid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0, "content": 0}
        )
        .sort("created_at", -1)
        .to_list(500)
    )
    medications = (
        await db.patient_medications.find(
            {"patient_id": pid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0}
        )
        .sort("created_at", -1)
        .to_list(500)
    )
    attachments = (
        await db.attachments.find({"patient_id": pid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
        .sort("created_at", -1)
        .to_list(500)
    )
    # Ischemia alert: any CONFIRMED ECG for this patient with active ST elevation.
    ischemia_alert = None
    conf_ecgs = (
        await db.ecg_studies.find(
            {
                "patient_id": pid,
                "owner_id": user["user_id"],
                "deleted_at": None,
                "review_status": {"$in": ["CLINICIAN_CONFIRMED", "CLINICIAN_EDITED"]},
            },
            {"_id": 0},
        )
        .sort("created_at", -1)
        .to_list(200)
    )
    for s in conf_ecgs:
        grid = (s.get("clinician_structured") or {}).get("st_grid") or {}
        ste = [l for l, v in grid.items() if v == "STE"]
        if ste:
            ordered = [l for l in cardio_data.ECG_LEADS if l in ste]
            ischemia_alert = {
                "ecg_id": s["id"],
                "leads": ordered,
                "territory": cardio_data._territory_of(ordered) or "ST elevation",
                "date": s.get("reviewed_at") or s.get("created_at"),
            }
            break
    await log_audit(user, "patient_viewed", pid)
    return {
        "patient": p,
        "encounters": encounters,
        "documents": documents,
        "medications": medications,
        "attachments": attachments,
        "ischemia_alert": ischemia_alert,
    }


@router.patch("/patients/{pid}")
async def update_patient(pid: str, body: PatientUpdate, user: CurrentUser):
    p = await db.patients.find_one({"id": pid, "owner_id": user["user_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    updates = body.changes()
    if not updates:
        return p  # nothing to change: no write, no audit entry
    updates["updated_at"] = iso()
    await db.patients.update_one({"id": pid}, {"$set": updates})
    await log_audit(user, "patient_edited", pid)
    return await db.patients.find_one({"id": pid}, {"_id": 0})
