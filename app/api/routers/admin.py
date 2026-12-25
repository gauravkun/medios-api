"""Admin-only reporting routes."""

from typing import Dict

from fastapi import APIRouter, HTTPException

from app import clinical
from app.api.deps import CurrentUser
from app.core.clock import now_utc
from app.core.database import db
from app.core.security import is_admin

router = APIRouter()


@router.get("/admin/usage")
async def admin_usage(user: CurrentUser):
    """Aggregate document-generation activity across users for admin monitoring."""
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    period = now_utc().strftime("%Y-%m")
    recs = await db.usage_records.find({"feature": "ai_generation", "period": period}, {"_id": 0}).to_list(5000)
    total = sum(r.get("usage_count", 0) for r in recs)
    by_user = sorted(
        [{"user_id": r["user_id"], "count": r.get("usage_count", 0)} for r in recs],
        key=lambda x: x["count"],
        reverse=True,
    )
    return {"period": period, "total_documents": total, "active_users": len(recs), "by_user": by_user}


@router.get("/admin/overview")
async def admin_overview(user: CurrentUser):
    """High-level platform stats for the admin dashboard."""
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    period = now_utc().strftime("%Y-%m")
    docs_month = await db.usage_records.find({"feature": "ai_generation", "period": period}, {"_id": 0}).to_list(5000)
    ecg_month = await db.usage_records.find({"feature": "ecg_analysis", "period": period}, {"_id": 0}).to_list(5000)
    return {
        "period": period,
        "totals": {
            "users": await db.users.count_documents({}),
            "patients": await db.patients.count_documents({}),
            "encounters": await db.encounters.count_documents({"deleted_at": None}),
            "documents": await db.documents.count_documents({}),
            "ecgs": await db.ecg_studies.count_documents({"deleted_at": None}),
        },
        "this_month": {
            "documents_generated": sum(r.get("usage_count", 0) for r in docs_month),
            "ecgs_analyzed": sum(r.get("usage_count", 0) for r in ecg_month),
            "active_doctors": len({r["user_id"] for r in docs_month}),
        },
    }


@router.get("/admin/users")
async def admin_users(user: CurrentUser):
    """Per-user breakdown for the admin dashboard."""
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    period = now_utc().strftime("%Y-%m")
    users = await db.users.find({}, {"_id": 0}).sort("created_at", -1).to_list(2000)
    usage = await db.usage_records.find({"period": period}, {"_id": 0}).to_list(10000)
    by_user: Dict[str, Dict[str, int]] = {}
    for r in usage:
        by_user.setdefault(r["user_id"], {})[r["feature"]] = r.get("usage_count", 0)
    out = []
    for u in users:
        uid = u["user_id"]
        um = by_user.get(uid, {})
        out.append(
            {
                "user_id": uid,
                "name": u.get("name"),
                "email": u.get("email"),
                "role": u.get("role"),
                "plan": u.get("plan"),
                "specialization": (u.get("profile") or {}).get("specialization"),
                "onboarded": u.get("onboarded", False),
                "created_at": u.get("created_at"),
                "patients": await db.patients.count_documents({"owner_id": uid}),
                "encounters": await db.encounters.count_documents({"owner_id": uid, "deleted_at": None}),
                "ecgs": await db.ecg_studies.count_documents({"owner_id": uid, "deleted_at": None}),
                "documents_this_month": um.get("ai_generation", 0),
                "ecgs_this_month": um.get("ecg_analysis", 0),
            }
        )
    return {"period": period, "users": out}


@router.get("/admin/clinical/migration")
async def admin_clinical_migration(user: CurrentUser):
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    return await clinical.migrations.status(db)
