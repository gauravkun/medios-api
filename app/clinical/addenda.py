"""Encounter lock, addenda and the steps that run around locking (ADR-027).

State lives on the encounter document (`addenda`, `open_addendum_id`), so starting and finalising are single atomic
conditional updates: two people can never open or close the same addendum twice. The snapshot taken at the start is a
separate insert-only record because it holds document text and can be large.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from . import encounter_hooks, hub_documents
from . import schema as S
from .access import AccessDenied, ClinicalRepo
from .encounter_common import LOCKED_STATUSES, get_enc, is_locked, iso

logger = logging.getLogger("medios")

PUBLIC_FIELDS = (
    "id",
    "seq",
    "reason",
    "reopened_from",
    "started_at",
    "started_by",
    "started_by_name",
    "by_admin",
    "finalised_at",
    "finalised_by",
    "finalised_by_name",
)
# Fields edited in place, so only a snapshot can show what an addendum changed. Append-only rows are stamped instead.
ENCOUNTER_FIELDS = (
    "patient_id",
    "setting",
    "encounter_at",
    "context",
    "history_status",
    "complaints",
    "prescription",
)
LEGACY_FIELDS = (
    "complaints",
    "history",
    "vitals",
    "examination",
    "specialty",
    "cardio",
    "investigations",
    "assessment",
    "plan",
    "department",
    "encounter_type",
)
ECG_FIELDS = ("review_status", "clinician_interpretation", "clinician_structured", "comparison")


# ---------------- reading ----------------
def public(a: Optional[dict]) -> Optional[dict]:
    return {k: a.get(k) for k in PUBLIC_FIELDS} if a else None


def open_one(enc: dict) -> Optional[dict]:
    aid = enc.get("open_addendum_id")
    return next((a for a in enc.get("addenda") or [] if a["id"] == aid), None) if aid else None


def strip(enc: dict) -> dict:
    """The encounter as sent to clients: addenda have their own routes."""
    hidden = ("addenda", "open_addendum_id", "client_request_id", "after_lock_pending", "deleted_at", "deleted_by")
    return {k: v for k, v in enc.items() if k not in hidden}


def listing(enc: dict) -> List[dict]:
    """Newest first. Reopenings from before this feature have no change log and are marked `legacy`."""
    out: List[Dict[str, Any]] = [{**(public(a) or {}), "legacy": False} for a in enc.get("addenda") or []]
    for i, h in enumerate(enc.get("status_history") or []):
        if h.get("reopened_from") and not h.get("addendum_id"):
            out.append(
                {
                    **dict.fromkeys(PUBLIC_FIELDS),
                    "id": f"legacy-{i}",
                    "reason": h.get("reason"),
                    "reopened_from": h["reopened_from"],
                    "started_at": h.get("at"),
                    "started_by": h.get("by"),
                    "legacy": True,
                }
            )
    return sorted(out, key=lambda a: a["started_at"] or "", reverse=True)


# ---------------- snapshot of records edited in place ----------------
async def take_snapshot(repo: ClinicalRepo, enc: dict) -> dict:
    ids = [x for x in (enc["id"], enc.get("legacy_encounter_id")) if x]
    linked = {"encounter_id": {"$in": ids}, "owner_id": repo.uid, "deleted_at": None}
    legacy = None
    if enc.get("legacy_encounter_id"):
        row = await repo.db.encounters.find_one({"id": enc["legacy_encounter_id"], "owner_id": repo.uid}, {"_id": 0})
        legacy = {k: row.get(k) for k in LEGACY_FIELDS} if row else None
    ecgs = await repo.db.ecg_studies.find(linked, {"_id": 0, "id": 1, **dict.fromkeys(ECG_FIELDS, 1)}).to_list(500)
    files = await repo.db.attachments.find(linked, {"_id": 0, "id": 1, "filename": 1}).to_list(500)
    docs = await repo.db.documents.find(
        linked, {"_id": 0, "id": 1, "title": 1, "type": 1, "content": 1, "version": 1}
    ).to_list(500)
    return {
        "encounter": {k: enc.get(k) for k in ENCOUNTER_FIELDS},
        "legacy": legacy,
        "files": {f["id"]: f.get("filename") or "File" for f in files},
        "ecg": {e["id"]: {k: e.get(k) for k in ECG_FIELDS} for e in ecgs},
        "documents": {d["id"]: {k: d.get(k) for k in ("title", "type", "content", "version")} for d in docs},
    }


# ---------------- locking ----------------
async def _run_after_lock(repo: ClinicalRepo, enc: dict, addendum: Optional[dict]) -> dict:
    """Runs the idempotent after-lock steps. A failure leaves `after_lock_pending` set (retried on the next open)
    instead of undoing the lock: the doctor's completion must not be lost to, say, a brief database error."""
    try:
        for hook in encounter_hooks.AFTER_LOCK:
            await hook(repo, enc, addendum)
    except Exception as ex:
        # Type only: the message could hold clinical text.
        logger.warning("after-lock step failed for an encounter: %s", type(ex).__name__)
        return enc
    done = await repo.update_if(
        S.CLINICAL_ENCOUNTERS, enc["id"], {"after_lock_pending": True}, {"after_lock_pending": False}
    )
    return done or enc


async def retry_after_lock(repo: ClinicalRepo, enc: dict) -> dict:
    if not (enc.get("after_lock_pending") and is_locked(enc)):
        return enc
    try:
        await _check_before_lock(repo, enc)
    except HTTPException:
        return enc  # not confirmed: the lock is about to be taken back, or the medicine to be put back
    finalised = [a for a in enc.get("addenda") or [] if a.get("finalised_at")]
    return await _run_after_lock(repo, enc, finalised[-1] if finalised else None)


async def settle(repo: ClinicalRepo, eid: str) -> None:
    """After a save that documents print (prescription, neurology). One that started before the lock may land just
    after it: the after-lock steps then run again. Before the lock, AI drafts follow the save."""
    enc = await get_enc(repo, eid)
    if is_locked(enc):
        marked = await repo.update_if(
            S.CLINICAL_ENCOUNTERS, eid, {"status": enc["status"]}, {"after_lock_pending": True}
        )
        if marked:
            await retry_after_lock(repo, marked)
    elif not enc.get("open_addendum_id"):  # an addendum changes documents when it is finalised
        await hub_documents.refresh_ai_documents(repo, enc, None)


async def _legacy_complete(repo: ClinicalRepo, enc: dict) -> None:
    if enc.get("legacy_encounter_id"):
        # keep the linked cardio/ECG workup encounter in step (no orphan drafts)
        await repo.db.encounters.update_one(
            {"id": enc["legacy_encounter_id"], "owner_id": repo.uid},
            {"$set": {"status": "complete", "updated_at": iso()}},
        )


async def _check_before_lock(repo: ClinicalRepo, enc: dict) -> None:
    for check in encounter_hooks.BEFORE_LOCK:
        await check(repo, enc)


async def _confirm_lock(repo: ClinicalRepo, fresh: dict, undo: Dict[str, Any], aid: Optional[str] = None) -> None:
    """The checks once more, now that the lock is on. A medicine removed between the first check and the lock would
    otherwise leave a completed encounter without a prescription. On failure the lock is taken back."""
    try:
        await _check_before_lock(repo, fresh)
    except HTTPException as refused:
        back = await repo.update_if(
            S.CLINICAL_ENCOUNTERS,
            fresh["id"],
            {
                "status": fresh["status"],
                "open_addendum_id": None,
                "after_lock_pending": True,
                **({"addenda.id": aid} if aid else {}),
            },
            # Without the entry of this lock: an encounter that was never completed can still be removed (ADR-031).
            {**undo, "after_lock_pending": False, "status_history": fresh["status_history"][:-1]},
        )
        if not back:
            raise HTTPException(409, "The encounter changed elsewhere; reload first") from refused
        await repo.audit(
            "encounter_lock_undone", S.CLINICAL_ENCOUNTERS, fresh["id"], {"from": fresh["status"], "to": back["status"]}
        )
        raise


async def change_status(repo: ClinicalRepo, enc: dict, target: str) -> dict:
    """PATCH status. Entering a locked state runs the checks and hooks; an open addendum is finalised instead."""
    current = open_one(enc)
    if current and target in LOCKED_STATUSES:
        return await finalise(repo, enc, current["id"], target)
    entering_lock = target in LOCKED_STATUSES and not is_locked(enc)
    if entering_lock:
        await _check_before_lock(repo, enc)
    changes: Dict[str, Any] = {"status": target, **({"after_lock_pending": True} if entering_lock else {})}
    fresh = await repo.update_if(
        S.CLINICAL_ENCOUNTERS,
        enc["id"],
        {"status": enc["status"], "open_addendum_id": None, "deleted_at": None},
        changes,
        push={"status_history": {"status": target, "at": iso(), "by": repo.actor_id, "reason": None}},
    )
    if not fresh:
        raise HTTPException(409, "The encounter changed elsewhere; reload first")
    if entering_lock:
        await _confirm_lock(repo, fresh, {"status": enc["status"]})
    await repo.audit(
        "encounter_updated",
        S.CLINICAL_ENCOUNTERS,
        enc["id"],
        {"fields": ["status"], "status_from": enc["status"], "status_to": target},
    )
    if entering_lock:
        await _legacy_complete(repo, fresh)
        fresh = await _run_after_lock(repo, fresh, None)
    return fresh


async def start(repo: ClinicalRepo, enc: dict, reason: str) -> dict:
    """Unlock with a new addendum. The snapshot is written first; if someone else wins the update it is removed."""
    if not is_locked(enc):
        raise HTTPException(409, "Only completed or closed encounters can be reopened")
    enc = await retry_after_lock(repo, enc)  # so the snapshot includes the finished documents
    seq, now = len(enc.get("addenda") or []) + 1, iso()
    addendum = {
        "id": str(uuid.uuid4()),
        "seq": seq,
        "reason": reason.strip(),
        "reopened_from": enc["status"],
        "started_at": now,
        "started_by": repo.actor_id,
        "started_by_name": repo.actor.get("name"),
        "by_admin": repo.actor_id != repo.uid,
        "finalised_at": None,
        "finalised_by": None,
        "finalised_by_name": None,
    }
    snap = await repo.insert(
        S.ENCOUNTER_ADDENDUM_SNAPSHOTS,
        {"encounter_id": enc["id"], "addendum_id": addendum["id"], "before": await take_snapshot(repo, enc)},
    )
    fresh = await repo.update_if(
        S.CLINICAL_ENCOUNTERS,
        enc["id"],
        # `addenda.<seq-1>` must not exist yet: a full start+finalise in between would reuse this number
        {"status": enc["status"], "open_addendum_id": None, f"addenda.{seq - 1}": {"$exists": False}},
        {"status": "in_progress", "open_addendum_id": addendum["id"]},
        push={
            "addenda": addendum,
            "status_history": {
                "status": "in_progress",
                "at": now,
                "by": repo.actor_id,
                "reason": addendum["reason"],
                "reopened_from": enc["status"],
                "addendum_id": addendum["id"],
            },
        },
    )
    if not fresh:
        await repo.db[S.ENCOUNTER_ADDENDUM_SNAPSHOTS].delete_one({"id": snap["id"], "owner_id": repo.uid})
        raise HTTPException(409, "Only completed or closed encounters can be reopened")
    await repo.audit(
        "encounter_reopened",
        S.CLINICAL_ENCOUNTERS,
        enc["id"],
        {
            "from": enc["status"],
            "by_admin": addendum["by_admin"],
            "reason_length": len(addendum["reason"]),
            "addendum_id": addendum["id"],
            "seq": seq,
        },
    )
    return addendum


async def finalise(repo: ClinicalRepo, enc: dict, aid: str, target: Optional[str] = None) -> dict:
    """Re-lock and close the addendum. Repeating it on a finalised addendum is safe and returns the encounter."""
    current = next((a for a in enc.get("addenda") or [] if a["id"] == aid), None)
    if not current:
        raise AccessDenied("addendum not found")
    if current.get("finalised_at"):
        return await retry_after_lock(repo, enc)
    await _check_before_lock(repo, enc)
    # Never less locked than before the addendum, and "closed" when the caller asks for it.
    status = "closed" if "closed" in (current["reopened_from"], target) else "completed"
    now = iso()
    fresh = await repo.update_if(
        S.CLINICAL_ENCOUNTERS,
        enc["id"],
        {"open_addendum_id": aid, "status": "in_progress", "addenda.id": aid},
        {
            "status": status,
            "open_addendum_id": None,
            "after_lock_pending": True,
            "addenda.$.finalised_at": now,
            "addenda.$.finalised_by": repo.actor_id,
            "addenda.$.finalised_by_name": repo.actor.get("name"),
        },
        push={
            "status_history": {
                "status": status,
                "at": now,
                "by": repo.actor_id,
                "reason": "addendum finalised",
                "addendum_id": aid,
            }
        },
    )
    if not fresh:
        raise HTTPException(409, "The encounter changed elsewhere; reload first")
    undo = {f"addenda.$.{f}": None for f in ("finalised_at", "finalised_by", "finalised_by_name")}
    await _confirm_lock(repo, fresh, {"status": "in_progress", "open_addendum_id": aid, **undo}, aid)
    await repo.audit(
        "encounter_addendum_finalised",
        S.CLINICAL_ENCOUNTERS,
        enc["id"],
        {"addendum_id": aid, "seq": current["seq"], "status_to": status},
    )
    await _legacy_complete(repo, fresh)
    done = next(a for a in fresh["addenda"] if a["id"] == aid)
    return await _run_after_lock(repo, fresh, done)
