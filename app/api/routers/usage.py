"""Usage and subscription routes."""

from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.core.clock import now_utc
from app.core.database import db

router = APIRouter()


@router.get("/usage")
async def get_usage(user: CurrentUser):
    period = now_utc().strftime("%Y-%m")
    recs = await db.usage_records.find({"user_id": user["user_id"], "period": period}, {"_id": 0}).to_list(50)
    usage = {r["feature"]: r["usage_count"] for r in recs}
    return {"period": period, "usage": usage, "ai_limit": None, "unlimited": True}


@router.get("/subscription")
async def get_subscription(user: CurrentUser):
    plans = [
        {
            "id": "FREE",
            "name": "Free",
            "price": "\u20b90",
            "features": ["Unlimited AI documents", "ECG & cardiology tools", "PDF export"],
        },
        {
            "id": "PRO",
            "name": "Pro",
            "price": "\u20b9499/mo",
            "features": ["Unlimited documentation", "PDF export", "OCR"],
        },
        {
            "id": "CLINIC",
            "name": "Clinic",
            "price": "\u20b91,999/mo",
            "features": ["Multiple doctors", "Shared templates"],
        },
        {"id": "HOSPITAL", "name": "Hospital", "price": "Custom", "features": ["Advanced admin", "Analytics", "SSO"]},
    ]
    return {"current_plan": user.get("plan", "FREE"), "plans": plans}
