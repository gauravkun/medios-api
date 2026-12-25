"""Shared pieces of every encounter route: error mapping, rate limit, tenant repo, lock and addendum stamp.

The lock rule lives here once (ADR-027): a completed or closed encounter is read-only, and a change needs an
addendum. Routers call `editable(enc)` before a write and add `**stamp(enc)` to the rows they insert.
"""

from __future__ import annotations

import functools
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import schema as S
from .access import AccessDenied, ClinicalRepo
from .integrity import IntegrityError
from .phi_guard import PHIViolation

LOCKED_STATUSES = ("completed", "closed")


def iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------- rate limiting (per user, in-memory sliding window) ----------------
_hits: Dict[str, List[float]] = {}


def rate_limit(uid: str, bucket: str, limit: int, window: int = 60) -> None:
    now, key = time.time(), f"{uid}:{bucket}"
    hits = [t for t in _hits.get(key, []) if now - t < window]
    if len(hits) >= limit:
        _hits[key] = hits
        raise HTTPException(429, "Too many requests — please slow down")
    hits.append(now)
    _hits[key] = hits


def make_repo_dep(db: Any, get_current_user: Callable, is_admin: Callable) -> Callable[..., Awaitable[ClinicalRepo]]:
    async def repo_dep(user: dict = Depends(get_current_user)) -> ClinicalRepo:
        rate_limit(user["user_id"], "clinical", 300)
        return ClinicalRepo(db, user, is_admin(user))

    return repo_dep


def guard(fn: Callable) -> Callable:
    """Map domain errors to consistent HTTP errors (404 hides foreign records)."""

    @functools.wraps(fn)
    async def wrapper(*a: Any, **kw: Any) -> Any:
        try:
            return await fn(*a, **kw)
        except AccessDenied as ex:
            raise HTTPException(404 if "not found" in str(ex) else 403, str(ex)) from ex
        except (IntegrityError, PHIViolation) as ex:
            raise HTTPException(422, str(ex)) from ex

    return wrapper


async def get_enc(repo: ClinicalRepo, eid: str) -> dict:
    try:
        return await repo.require_encounter(eid)
    except AccessDenied as ex:
        raise HTTPException(404, "Encounter not found") from ex


def is_locked(enc: dict) -> bool:
    return enc.get("status") in LOCKED_STATUSES


def lock_message(status: str) -> str:
    return f"Encounter is {status}. Start an addendum to make changes."


def editable(enc: dict) -> None:
    if is_locked(enc):
        raise HTTPException(409, lock_message(enc["status"]))


def stamp(enc: dict) -> dict:
    """Marks a row written while an addendum is open, so the change log can list it."""
    return {"addendum_id": enc["open_addendum_id"]} if enc.get("open_addendum_id") else {}


async def touch(repo: ClinicalRepo, enc: dict, history: bool = True) -> None:
    """First data entry moves draft -> in_progress (audited). `history=False` for sections that are not history
    collection (prescription, neurology), so they do not mark the history as started."""
    changes: Dict[str, Any] = {}
    if enc["status"] == "draft":
        changes["status"] = "in_progress"
        changes["status_history"] = enc.get("status_history", []) + [
            {"status": "in_progress", "at": iso(), "by": repo.uid, "reason": "data entry started"}
        ]
    if history and enc.get("history_status") == "not_started":
        changes["history_status"] = "in_progress"
    if not changes:
        return
    # Conditional: a slow save must never turn an encounter that was completed meanwhile back into in_progress.
    if not await repo.update_if(S.CLINICAL_ENCOUNTERS, enc["id"], {"status": enc["status"]}, changes):
        return
    if "status" in changes:
        await repo.audit(
            "encounter_status_changed", S.CLINICAL_ENCOUNTERS, enc["id"], {"from": "draft", "to": "in_progress"}
        )
    enc.update(changes)


async def patient_brief(repo: ClinicalRepo, pid: Optional[str]) -> Optional[dict]:
    if not pid:
        return None
    return await repo.db.patients.find_one(
        {"id": pid, "owner_id": repo.uid, "deleted_at": None},
        {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "age": 1, "sex": 1, "mrn": 1, "patient_number": 1},
    )
