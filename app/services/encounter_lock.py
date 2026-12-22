"""Lock for records that hang off an encounter outside the clinical router (ADR-027).

The heart workup, ECG studies, documents, uploads and medicines store a "legacy" encounter id. When that encounter was
opened from the hub (`clinical_encounter_id`), or when the id is a hub id itself, the hub encounter decides whether
they may change. Encounters from the earlier form have no hub encounter and are not locked.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException

from app.clinical.encounter_common import is_locked, lock_message
from app.core.database import db

_FIELDS = {"_id": 0, "id": 1, "status": 1, "open_addendum_id": 1, "deleted_at": 1}


async def hub_encounter(user_id: str, encounter_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not encounter_id:
        return None
    mine = {"owner_id": user_id}
    legacy = await db.encounters.find_one({"id": encounter_id, **mine}, {"_id": 0, "clinical_encounter_id": 1})
    hub_id = (legacy or {}).get("clinical_encounter_id") or (None if legacy else encounter_id)
    return await db.clinical_encounters.find_one({"id": hub_id, **mine}, _FIELDS) if hub_id else None


async def lock_info(user_id: str, encounter_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """What a client needs to show a record as read-only; null when no hub encounter owns it (any more)."""
    enc = await hub_encounter(user_id, encounter_id)
    if not enc or enc.get("deleted_at"):
        return None
    return {
        "encounter_id": enc["id"],
        "locked": is_locked(enc),
        "status": enc["status"],
        "addendum_id": enc.get("open_addendum_id"),
    }


async def ensure_unlocked(user_id: str, encounter_id: Optional[str], *, outlives_encounter: bool = False) -> None:
    """409 when the hub encounter behind this record is completed or closed, 404 when it was removed.
    `outlives_encounter`: an ECG stays on the patient when its unfinished encounter is removed (ADR-031), so it must
    stay reviewable; an unreviewed one would never raise the ischaemia alert."""
    enc = await hub_encounter(user_id, encounter_id)
    if not enc:
        return
    if enc.get("deleted_at"):
        if outlives_encounter:
            return
        raise HTTPException(status_code=404, detail="Encounter not found")
    if is_locked(enc):
        raise HTTPException(status_code=409, detail=lock_message(enc["status"]))
