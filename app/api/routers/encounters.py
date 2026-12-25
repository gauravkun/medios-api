"""Encounters (visits)."""

import uuid

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser
from app.core.clock import iso
from app.core.database import db
from app.schemas.encounter_update import EncounterUpdate
from app.schemas.request_bodies import EncounterBody
from app.services.audit import log_audit
from app.services.encounter_lock import ensure_unlocked, lock_info

router = APIRouter()


@router.post("/encounters")
async def create_encounter(body: EncounterBody, user: CurrentUser):
    p = await db.patients.find_one({"id": body.patient_id, "owner_id": user["user_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    eid = str(uuid.uuid4())
    doc = {
        "id": eid,
        "owner_id": user["user_id"],
        "patient_id": body.patient_id,
        "department": body.department,
        "encounter_type": body.encounter_type,
        "encounter_date": body.encounter_date or iso(),
        "doctor_name": user.get("name"),
        "complaints": [],
        "history": {},
        "vitals": {},
        "examination": {},
        "specialty": {},
        "cardio": {},
        "investigations": [],
        "assessment": "",
        "plan": "",
        "status": "draft",
        "deleted_at": None,
        "created_at": iso(),
        "updated_at": iso(),
    }
    await db.encounters.insert_one(dict(doc))
    await log_audit(user, "encounter_created", body.patient_id)
    doc.pop("_id", None)
    return doc


@router.get("/encounters/{eid}")
async def get_encounter(eid: str, user: CurrentUser):
    e = await db.encounters.find_one({"id": eid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
    if not e:
        raise HTTPException(status_code=404, detail="Encounter not found")
    p = await db.patients.find_one({"id": e["patient_id"]}, {"_id": 0})
    return {"encounter": e, "patient": p, "lock": await lock_info(user["user_id"], eid)}


@router.patch("/encounters/{eid}")
async def update_encounter(eid: str, body: EncounterUpdate, user: CurrentUser):
    e = await db.encounters.find_one({"id": eid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
    if not e:
        raise HTTPException(status_code=404, detail="Encounter not found")
    await ensure_unlocked(user["user_id"], eid)
    updates = body.changes()
    updates["updated_at"] = iso()
    await db.encounters.update_one({"id": eid}, {"$set": updates})
    return await db.encounters.find_one({"id": eid}, {"_id": 0})
