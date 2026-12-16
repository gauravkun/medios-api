"""Authentication and profile routes."""

from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentUser
from app.core.clock import iso
from app.core.config import GOOGLE_CLIENT_IDS
from app.core.database import db
from app.core.security import is_admin
from app.schemas.request_bodies import GoogleSignInBody, ProfileBody
from app.services.google_auth import InvalidGoogleToken, verify_google_token
from app.services.sessions import sign_in

router = APIRouter()


@router.post("/auth/google")
async def auth_google(body: GoogleSignInBody):
    if not GOOGLE_CLIENT_IDS:
        raise HTTPException(status_code=503, detail="Sign-in is not configured")
    try:
        claims = await run_in_threadpool(verify_google_token, body.id_token)
    except InvalidGoogleToken as ex:
        raise HTTPException(status_code=401, detail="Invalid Google sign-in") from ex
    if not claims.get("email_verified"):
        raise HTTPException(status_code=401, detail="Email not verified. Verify it with Google and try again.")
    return await sign_in(claims["email"], claims.get("name"), claims.get("picture"))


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
