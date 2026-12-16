"""Short-lived signed download links (ADR-015)."""

from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from app.core import signed_urls
from app.core.config import SIGNED_LINK_INVALID, SIGNED_URL_SECRET, SIGNED_URL_TTL
from app.core.database import db


def signed_link(kind: str, resource_path: str, resource_id: str, user_id: str) -> dict:
    query, exp = signed_urls.build_query(SIGNED_URL_SECRET, kind, resource_id, user_id, SIGNED_URL_TTL)
    return {
        "url": f"/api/signed/{resource_path}?{query}",
        "expires_at": datetime.fromtimestamp(exp, timezone.utc).isoformat(),
        "expires_in": SIGNED_URL_TTL,
    }


async def user_from_signed_link(
    kind: str, resource_id: str, uid: Optional[str], exp: Optional[int], sig: Optional[str]
) -> dict:
    """Verify the signature, then load the signing user. Every failure is the same 401 (no oracle)."""
    if not uid or exp is None or not sig or not signed_urls.verify(SIGNED_URL_SECRET, kind, resource_id, uid, exp, sig):
        raise HTTPException(status_code=401, detail=SIGNED_LINK_INVALID)
    user = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail=SIGNED_LINK_INVALID)
    return user
