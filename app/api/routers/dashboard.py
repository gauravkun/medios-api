"""Doctor dashboard summary."""

from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.core.clock import now_utc
from app.core.database import db

router = APIRouter()


@router.get("/dashboard")
async def dashboard(user: CurrentUser):
    today = now_utc().date().isoformat()
    all_enc = await db.encounters.find({"owner_id": user["user_id"], "deleted_at": None}, {"_id": 0}).to_list(2000)
    today_enc = [e for e in all_enc if (e.get("encounter_date") or "")[:10] == today]
    patient_ids_today = list({e["patient_id"] for e in today_enc})
    today_patients = await db.patients.find({"id": {"$in": patient_ids_today}}, {"_id": 0}).to_list(200)
    docs = (
        await db.documents.find({"owner_id": user["user_id"], "deleted_at": None}, {"_id": 0, "content": 0})
        .sort("created_at", -1)
        .to_list(500)
    )
    today_docs = [d for d in docs if (d.get("created_at") or "")[:10] == today]
    pending = [e for e in all_enc if e.get("status") == "draft"]
    recent_patients = (
        await db.patients.find({"owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
        .sort("created_at", -1)
        .to_list(5)
    )
    total_patients = await db.patients.count_documents({"owner_id": user["user_id"], "deleted_at": None})
    return {
        "today_patients": today_patients,
        "pending_documentation": pending[:10],
        "recent_patients": recent_patients,
        "recent_documents": docs[:5],
        "stats": {
            "patients_today": len(patient_ids_today),
            "documents_completed": len(today_docs),
            "documents_pending": len(pending),
            "total_patients": total_patients,
        },
    }
