"""Chief-complaint catalogue, favourites and custom complaints."""

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.core.database import db
from app.schemas.request_bodies import (
    CustomComplaintBody,
    FavouriteBody,
    FavouriteOrderBody,
)

router = APIRouter()


@router.get("/complaints")
async def list_complaints(user: CurrentUser, search: Optional[str] = None, department: Optional[str] = None):
    q: Dict[str, Any] = {"active": True, "$or": [{"owner_id": None}, {"owner_id": user["user_id"]}]}
    if department and department != "All":
        q["department"] = department
    if search:
        q["display_name"] = {"$regex": search, "$options": "i"}
    docs = await db.complaints.find(q, {"_id": 0}).sort("sort_order", 1).to_list(1000)
    return docs


@router.get("/complaints/favourites")
async def get_favourite_complaints(user: CurrentUser):
    rec = await db.user_prefs.find_one({"user_id": user["user_id"]}, {"_id": 0})
    return {"complaint_ids": (rec or {}).get("favourite_complaints", [])}


@router.post("/complaints/favourites")
async def toggle_favourite_complaint(body: FavouriteBody, user: CurrentUser):
    rec = await db.user_prefs.find_one({"user_id": user["user_id"]}, {"_id": 0})
    favs = (rec or {}).get("favourite_complaints", [])
    if body.complaint_id in favs:
        favs = [f for f in favs if f != body.complaint_id]
    else:
        favs = favs + [body.complaint_id]
    await db.user_prefs.update_one({"user_id": user["user_id"]}, {"$set": {"favourite_complaints": favs}}, upsert=True)
    return {"complaint_ids": favs}


@router.put("/complaints/favourites/order")
async def reorder_favourite_complaints(body: FavouriteOrderBody, user: CurrentUser):
    rec = await db.user_prefs.find_one({"user_id": user["user_id"]}, {"_id": 0})
    current_list = (rec or {}).get("favourite_complaints", [])
    current = set(current_list)
    ordered: List[str] = []
    for cid in body.complaint_ids:
        if cid in current and cid not in ordered:
            ordered.append(cid)
    # append any pinned ids omitted from the payload, preserving their original order
    for cid in current_list:
        if cid not in ordered:
            ordered.append(cid)
    await db.user_prefs.update_one(
        {"user_id": user["user_id"]}, {"$set": {"favourite_complaints": ordered}}, upsert=True
    )
    return {"complaint_ids": ordered}


@router.post("/complaints/custom")
async def create_custom_complaint(body: CustomComplaintBody, user: CurrentUser):
    from app.data.seed_data import SCHEMAS

    cid = f"custom_{uuid.uuid4().hex[:10]}"
    doc = {
        "id": cid,
        "name": cid,
        "display_name": body.display_name,
        "department": body.department,
        "system": "General",
        "category": body.category,
        "description": "",
        "active": True,
        "sort_order": 9999,
        "is_custom": True,
        "owner_id": user["user_id"],
        "question_schema": SCHEMAS["generic"],
    }
    await db.complaints.insert_one(dict(doc))
    doc.pop("_id", None)
    return doc
