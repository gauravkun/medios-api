"""Doctor dashboard summary."""

import asyncio
from typing import Any

from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.clinical import drafts
from app.clinical.access import ClinicalRepo
from app.core.clock import now_utc
from app.core.database import db

router = APIRouter()


@router.get("/dashboard")
async def dashboard(user: CurrentUser) -> dict[str, Any]:
    today = {"$regex": f"^{now_utc().date().isoformat()}"}
    mine = {"owner_id": user["user_id"], "deleted_at": None}
    # A heart workup opened from the hub belongs to its hub encounter, so it is not listed or counted by itself.
    earlier_form = {**mine, "clinical_encounter_id": None}
    earlier_drafts = {**earlier_form, "status": "draft"}
    newest = [("created_at", -1)]

    seen_earlier, seen_hub, pending_encounters, pending_documentation, drafts_total = await asyncio.gather(
        db.encounters.distinct("patient_id", {**earlier_form, "encounter_date": today}),
        db.clinical_encounters.distinct("patient_id", {**mine, "encounter_at": today}),
        drafts.pending(ClinicalRepo(db, user)),
        db.encounters.find(earlier_drafts, {"_id": 0}).sort(newest).to_list(10),
        db.encounters.count_documents(earlier_drafts),
    )
    seen_today = {pid for pid in [*seen_earlier, *seen_hub] if pid}
    today_patients, recent_patients, total_patients, recent_documents, documents_today = await asyncio.gather(
        db.patients.find({**mine, "id": {"$in": list(seen_today)}}, {"_id": 0}).to_list(200),
        db.patients.find(mine, {"_id": 0}).sort(newest).to_list(5),
        db.patients.count_documents(mine),
        db.documents.find(mine, {"_id": 0, "content": 0}).sort(newest).to_list(5),
        db.documents.count_documents({**mine, "created_at": today}),
    )
    return {
        "today_patients": today_patients,
        "pending_encounters": pending_encounters,
        "pending_documentation": pending_documentation,
        "recent_patients": recent_patients,
        "recent_documents": recent_documents,
        "stats": {
            "patients_today": len(seen_today),
            "documents_completed": documents_today,
            "documents_pending": drafts_total + pending_encounters["total"],
            "total_patients": total_patients,
        },
    }
