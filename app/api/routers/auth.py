"""Authentication and profile routes."""

import uuid
from datetime import timedelta
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Header, HTTPException

from app.api.deps import CurrentUser
from app.core.clock import iso, now_utc
from app.core.config import ADMIN_EMAILS, EMERGENT_AUTH_BASE
from app.core.database import db
from app.core.security import is_admin
from app.schemas.request_bodies import ProfileBody, SessionBody

router = APIRouter()


@router.post("/auth/session")
async def auth_session(body: SessionBody):
    async with httpx.AsyncClient(timeout=30) as hc:
        r = await hc.get(f"{EMERGENT_AUTH_BASE}/oauth/session-data", headers={"X-Session-ID": body.session_id})
    if r.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid session_id")
    data = r.json()
    email = data.get("email")
    existing = await db.users.find_one({"email": email}, {"_id": 0})
    if existing:
        user_id = existing["user_id"]
    else:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        await db.users.insert_one(
            {
                "user_id": user_id,
                "email": email,
                "name": data.get("name"),
                "picture": data.get("picture"),
                "onboarded": False,
                "profile": {
                    "specialization": None,
                    "registration_number": None,
                    "clinic": None,
                    "documentation_style": "Formal",
                },
                "role": "Doctor",
                "plan": "FREE",
                "created_at": iso(),
            }
        )
    # Grant admin to whitelisted beta emails (idempotent).
    if (email or "").lower() in ADMIN_EMAILS:
        await db.users.update_one({"user_id": user_id}, {"$set": {"role": "admin"}})
    session_token = data.get("session_token")
    await db.user_sessions.insert_one(
        {
            "session_token": session_token,
            "user_id": user_id,
            "created_at": iso(),
            "expires_at": now_utc() + timedelta(days=7),
        }
    )
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    return {"session_token": session_token, "user": user}


@router.get("/auth/me")
async def auth_me(user: CurrentUser):
    return {**user, "is_admin": is_admin(user)}


@router.post("/auth/logout")
async def auth_logout(user: CurrentUser, authorization: Optional[str] = Header(None)):
    if authorization and authorization.lower().startswith("bearer "):
        tok = authorization.split(" ", 1)[1].strip()
        await db.user_sessions.delete_one({"session_token": tok})
    return {"ok": True}


@router.patch("/profile")
async def update_profile(body: ProfileBody, user: CurrentUser):
    updates: dict[str, Any] = {}
    if body.name is not None:
        updates["name"] = body.name
    for f in ["specialization", "registration_number", "clinic", "documentation_style"]:
        val = getattr(body, f)
        if val is not None:
            updates[f"profile.{f}"] = val
    if body.onboarded is not None:
        updates["onboarded"] = body.onboarded
    updates["updated_at"] = iso()
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": updates})
    return await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0})
