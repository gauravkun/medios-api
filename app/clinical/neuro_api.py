"""Neurology section routes: read and save the case of one encounter (ADR-028). Append-only revisions."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pymongo.errors import DuplicateKeyError

from . import addenda, neuro
from . import schema as S
from .access import ClinicalRepo
from .encounter_common import editable, get_enc, guard, make_repo_dep, stamp, touch


def build_neuro_router(db: Any, get_current_user: Callable, is_admin: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    repo_dep = make_repo_dep(db, get_current_user, is_admin)

    @r.get("/encounters/{eid}/neuro")
    @guard
    async def get_neuro(eid: str, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        await get_enc(repo, eid)
        return {"record": await neuro.latest(repo, eid)}

    @r.put("/encounters/{eid}/neuro")
    @guard
    async def save_neuro(eid: str, body: neuro.NeuroIn, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        enc = await get_enc(repo, eid)
        editable(enc)
        cur = await neuro.latest(repo, eid)
        rev = cur["revision"] if cur else 0
        data = body.model_dump(exclude={"expected_revision"})
        data["case_text"] = data["case_text"].strip()
        data["exam_done"] = sorted(set(data["exam_done"]))
        if not data["case_text"]:
            data["results"] = None  # results always belong to findings
        neuro.rank(data["results"])
        # Identical content is not a conflict: a retried save answers with what is stored.
        if neuro.content(cur) == neuro.content(data):
            return {**(cur or {"encounter_id": eid, "kind": neuro.KIND, "revision": 0, **data}), "unchanged": True}
        if body.expected_revision is not None and body.expected_revision != rev:
            raise HTTPException(409, f"The neurology case changed elsewhere (now revision {rev}); reload first")
        try:
            saved = await repo.insert(
                S.ENCOUNTER_OBSERVATIONS,
                {
                    "encounter_id": eid,
                    "kind": neuro.KIND,
                    "revision": rev + 1,
                    "supersedes": cur["id"] if cur else None,
                    "patient_id": enc.get("patient_id"),
                    "examiner_id": repo.uid,
                    "examiner_name": repo.user.get("name"),
                    "source": "clinician_entered",
                    **data,
                    **stamp(enc),
                },
            )
        except DuplicateKeyError as ex:
            raise HTTPException(409, "Saved elsewhere at the same time; reload") from ex
        await repo.audit(
            "neuro_case_saved", S.ENCOUNTER_OBSERVATIONS, saved["id"], {"encounter_id": eid, "revision": rev + 1}
        )
        await touch(repo, enc, history=False)
        await addenda.settle(repo, eid)
        return saved

    return r
