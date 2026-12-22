"""Removing an unfinished encounter (ADR-031)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends

from . import drafts
from .access import ClinicalRepo
from .encounter_common import guard, make_repo_dep


def build_drafts_router(db: Any, get_current_user: Callable, is_admin: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    repo_dep = make_repo_dep(db, get_current_user, is_admin)

    @r.delete("/encounters/{eid}")
    @guard
    async def remove_encounter(eid: str, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        return await drafts.remove(repo, eid)

    return r
