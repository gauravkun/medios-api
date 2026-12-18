"""Bearer-session authentication and the admin check."""

from datetime import datetime, timezone
from typing import Optional

from fastapi import Header, HTTPException

from app.core.clock import now_utc
from app.core.config import ADMIN_EMAILS
from app.core.database import db


def is_admin(user: dict) -> bool:
    return (user.get("role") or "").lower() == "admin" or (user.get("email") or "").lower() in ADMIN_EMAILS


async def get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    bearer = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization.split(" ", 1)[1].strip()
    if not bearer:
        raise HTTPException(status_code=401, detail="Not authenticated")
    session = await db.user_sessions.find_one({"session_token": bearer}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")
    exp = session.get("expires_at")
    if isinstance(exp, str):
        exp = datetime.fromisoformat(exp)
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp and exp < now_utc():
        raise HTTPException(status_code=401, detail="Session expired")
    user = await db.users.find_one({"user_id": session["user_id"]}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user
