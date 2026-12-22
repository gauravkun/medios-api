"""Unfinished encounters: the list for Home, and removing one (ADR-031).

A blank encounter is erased. One with anything in it is hidden (`deleted_at`) and kept, because a doctor's entries are
never destroyed.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

from fastapi import HTTPException

from . import addenda
from . import schema as S
from .access import ClinicalRepo
from .encounter_common import LOCKED_STATUSES, get_enc, iso

UNFINISHED: Dict[str, Any] = {"deleted_at": None, "status": {"$in": ["draft", "in_progress"]}}
NEVER_COMPLETED: Dict[str, Any] = {
    **UNFINISHED,
    "addenda.0": {"$exists": False},
    "status_history.status": {"$nin": list(LOCKED_STATUSES)},
    "status_history.reopened_from": {"$exists": False},  # reopened before addenda existed
}
# Taken from the schema, so a section added later counts as content without a change here.
ENTRY_COLLECTIONS = tuple(
    coll
    for coll, refs in S.REFERENCES.items()
    if any(field == "encounter_id" and target == S.CLINICAL_ENCOUNTERS for field, target, *_ in refs)
)
# Older collections. Their encounter_id is the hub encounter or its heart workup.
LINKED_COLLECTIONS = ("documents", "attachments", "ecg_studies", "patient_medications")
# Department and encounter type are preset when a heart workup is opened, so they do not show that it was used.
WORKUP_FIELDS = tuple(k for k in addenda.LEGACY_FIELDS if k not in ("department", "encounter_type"))
PENDING_FIELDS = ("id", "status", "encounter_at", "setting", "presenting_complaint")


async def pending(repo: ClinicalRepo, limit: int = 10) -> Dict[str, Any]:
    """Unfinished encounters, newest first."""
    rows, total = await asyncio.gather(
        repo.find(S.CLINICAL_ENCOUNTERS, UNFINISHED, limit, sort=[("encounter_at", -1)]),
        repo.count(S.CLINICAL_ENCOUNTERS, UNFINISHED),
    )
    pids = list({e["patient_id"] for e in rows if e.get("patient_id")})
    patients = await repo.db.patients.find(
        {"id": {"$in": pids}, "owner_id": repo.uid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1}
    ).to_list(limit)
    by_id = {p["id"]: p for p in patients}
    items = [
        {
            **{k: e.get(k) for k in PENDING_FIELDS},
            "patient": by_id.get(e.get("patient_id")),
            "open_addendum": addenda.public(addenda.open_one(e)),
        }
        for e in rows
    ]
    return {"items": items, "total": total}


def filled(value: Any) -> bool:
    """True when anything was entered at any depth. False and 0 are answers; blank text and empty containers are not."""
    if isinstance(value, dict):
        return any(filled(v) for v in value.values())
    if isinstance(value, list):
        return any(filled(v) for v in value)
    return bool(value.strip()) if isinstance(value, str) else value is not None


async def content(repo: ClinicalRepo, enc: dict, workups: List[dict]) -> Dict[str, int]:
    """What was entered, as a count per kind; empty for a blank encounter. Holds no clinical text: it is audited.
    Retracted entries count too. A chosen complaint without answers does not."""
    linked = {"owner_id": repo.uid, "encounter_id": {"$in": [enc["id"], *(w["id"] for w in workups)]}}
    found = await asyncio.gather(
        *(repo.count(c, {"encounter_id": enc["id"]}) for c in ENTRY_COLLECTIONS),
        *(repo.db[c].count_documents(linked) for c in LINKED_COLLECTIONS),
    )
    counts = {
        **dict(zip((*ENTRY_COLLECTIONS, *LINKED_COLLECTIONS), found, strict=True)),
        "context": int(filled(enc.get("context"))),
        "free_text_complaints": sum(bool(c.get("free_text")) for c in enc.get("complaints") or []),
        "prescription_plan": int(any((enc.get("prescription") or {}).values())),
        "heart_workups": sum(any(filled(w.get(k)) for k in WORKUP_FIELDS) for w in workups),
    }
    return {k: n for k, n in counts.items() if n}


async def _erase(repo: ClinicalRepo, enc: dict, workups: List[dict]) -> bool:
    """Deletes exactly the versions that were found blank. A save that landed since then has moved `updated_at`, so it
    is not deleted and the caller hides the encounter instead."""
    rows = [(repo.db.encounters, w) for w in workups] + [(repo.db[S.CLINICAL_ENCOUNTERS], enc)]
    for coll, row in rows:
        done = await coll.delete_one({"id": row["id"], "owner_id": repo.uid, "updated_at": row["updated_at"]})
        if not done.deleted_count:
            return False
    return True


async def remove(repo: ClinicalRepo, eid: str) -> Dict[str, str]:
    """Hides first, so every route already answers 404, then looks for content and erases only a blank encounter.
    In this order a save that was under way is kept."""
    await get_enc(repo, eid)
    gone = {"deleted_at": iso(), "deleted_by": repo.uid}
    enc = await repo.update_if(S.CLINICAL_ENCOUNTERS, eid, NEVER_COMPLETED, gone)
    if not enc:
        await get_enc(repo, eid)  # 404 when someone else removed it a moment ago
        raise HTTPException(409, "This encounter was completed or closed, so it cannot be removed")

    # By back-link rather than `legacy_encounter_id`: a double tap on "heart workup" can leave two of them.
    own_workups = {"owner_id": repo.uid, "clinical_encounter_id": eid}
    workups = await repo.db.encounters.find(own_workups, {"_id": 0}).to_list(50)
    entered = await content(repo, enc, workups)
    if not entered and await _erase(repo, enc, workups):
        await repo.audit("encounter_erased", S.CLINICAL_ENCOUNTERS, eid, {"heart_workups": len(workups)})
        return {"id": eid, "removed": "erased"}

    # ECG studies and uploaded files stay on the patient: hiding a confirmed abnormal ECG would be unsafe (ADR-031).
    hide = {"$set": {**gone, "updated_at": gone["deleted_at"]}}
    await repo.db.encounters.update_many(own_workups, hide)
    ids = [eid, *(w["id"] for w in workups)]
    await repo.db.documents.update_many({"owner_id": repo.uid, "encounter_id": {"$in": ids}, "deleted_at": None}, hide)
    await repo.audit("encounter_hidden", S.CLINICAL_ENCOUNTERS, eid, {"entered": entered})
    return {"id": eid, "removed": "hidden"}
