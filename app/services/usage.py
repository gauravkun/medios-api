"""Usage recording and the in-process burst guard."""

from typing import Dict

from app.core.clock import now_utc
from app.core.database import db

# Document generation is UNLIMITED for every plan (dev/testing configuration).
# Usage is still recorded for admin monitoring. These "limits" are effectively
# unlimited and are retained only so existing reads keep working.
PLAN_LIMITS = {"FREE": 10**9, "PRO": 10**9, "CLINIC": 10**9, "HOSPITAL": 10**9}

# Lightweight in-memory burst guard against runaway abuse (not a subscription cap).
_BURST_WINDOW_SEC = 60
_BURST_MAX = 30
_burst_hits: Dict[str, list] = {}


def burst_ok(user_id: str) -> bool:
    import time

    now = time.time()
    hits = [t for t in _burst_hits.get(user_id, []) if now - t < _BURST_WINDOW_SEC]
    if len(hits) >= _BURST_MAX:
        _burst_hits[user_id] = hits
        return False
    hits.append(now)
    _burst_hits[user_id] = hits
    return True


async def check_and_increment_usage(user, feature, enforce=True) -> bool:
    period = now_utc().strftime("%Y-%m")
    await db.usage_records.update_one(
        {"user_id": user["user_id"], "feature": feature, "period": period},
        {"$inc": {"usage_count": 1}, "$set": {"organization_id": user["user_id"]}},
        upsert=True,
    )
    return True
