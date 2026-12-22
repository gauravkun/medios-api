"""Addendum routes: start, finalise, list and change log (ADR-027). The owning doctor or an admin starts and
finalises; clinical content stays readable and editable by the owning doctor only."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from . import addenda, addenda_log
from . import schema as S
from .access import ClinicalRepo
from .encounter_common import Strict, get_enc, guard, make_repo_dep, rate_limit


class ReopenIn(Strict):
    reason: str = Field(..., min_length=5, max_length=500)


def build_addenda_router(db: Any, get_current_user: Callable, is_admin: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    repo_dep = make_repo_dep(db, get_current_user, is_admin)

    async def owner_repo(user: dict, eid: str) -> tuple[ClinicalRepo, dict]:
        """The encounter plus a repo scoped to its owner. An admin acts on behalf of the owner and is the one
        named in the audit trail; anyone else sees 404 for an encounter that is not theirs."""
        rate_limit(user["user_id"], "clinical", 300)
        admin = is_admin(user)
        query = {"id": eid, "deleted_at": None, **({} if admin else {"owner_id": user["user_id"]})}
        enc = await db[S.CLINICAL_ENCOUNTERS].find_one(query, {"_id": 0})
        if not enc:
            raise HTTPException(404, "Encounter not found")
        if enc["owner_id"] == user["user_id"]:
            return ClinicalRepo(db, user, admin), enc
        owner = await db.users.find_one({"user_id": enc["owner_id"]}, {"_id": 0}) or {"user_id": enc["owner_id"]}
        return ClinicalRepo(db, owner, False, actor=user), enc

    @r.post("/encounters/{eid}/reopen")
    @guard
    async def start_addendum(eid: str, body: ReopenIn, user: dict = Depends(get_current_user)) -> dict:
        if len(body.reason.strip()) < 5:
            raise HTTPException(422, "Give a reason of at least 5 characters")
        repo, enc = await owner_repo(user, eid)
        a = await addenda.start(repo, enc, body.reason)
        return {
            "id": eid,
            "status": "in_progress",
            "reopened_from": a["reopened_from"],
            "addendum": addenda.public(a),
        }

    @r.post("/encounters/{eid}/addenda/{aid}/finalise")
    @guard
    async def finalise_addendum(eid: str, aid: str, user: dict = Depends(get_current_user)) -> dict:
        repo, enc = await owner_repo(user, eid)
        fresh = await addenda.finalise(repo, enc, aid)
        done = next(a for a in fresh["addenda"] if a["id"] == aid)
        return {
            "id": eid,
            "status": fresh["status"],
            "after_lock_pending": bool(fresh.get("after_lock_pending")),
            "addendum": addenda.public(done),
        }

    @r.get("/encounters/{eid}/addenda")
    @guard
    async def list_addenda(eid: str, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        return {"addenda": addenda.listing(await get_enc(repo, eid))}

    @r.get("/encounters/{eid}/addenda/{aid}")
    @guard
    async def addendum_changes(eid: str, aid: str, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        return await addenda_log.change_log(repo, await get_enc(repo, eid), aid)

    return r
