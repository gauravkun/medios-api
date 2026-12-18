"""Sign-in: find or create the user, grant admin to whitelisted emails, mint a session token."""

import secrets
import uuid
from datetime import timedelta

from app.core.clock import iso, now_utc
from app.core.config import ADMIN_EMAILS
from app.core.database import db


async def sign_in(email: str, name: str | None, picture: str | None) -> dict:
    existing = await db.users.find_one({"email": email}, {"_id": 0})
    if existing:
        user_id = existing["user_id"]
    else:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        await db.users.insert_one(
            {
                "user_id": user_id,
                "email": email,
                "name": name,
                "picture": picture,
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
    if email.lower() in ADMIN_EMAILS:
        await db.users.update_one({"user_id": user_id}, {"$set": {"role": "admin"}})
    session_token = secrets.token_urlsafe(32)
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
