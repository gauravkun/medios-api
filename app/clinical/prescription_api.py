"""Prescription routes (ADR-029): medicines of one encounter, its general instructions, and the instruction bundles."""

from __future__ import annotations

import uuid
from typing import Any, Callable, List, Optional

from fastapi import APIRouter, Depends, HTTPException

from app.data.instruction_bundles import BUNDLES

from . import addenda, hub_documents
from . import prescription as rx
from . import schema as S
from .access import AccessDenied, ClinicalRepo
from .encounter_common import editable, get_enc, guard, is_locked, make_repo_dep, touch

PATIENT_MEDICINE_FIELDS = (
    "id",
    "generic_name",
    "brand_name",
    "strength",
    "route",
    "indication",
    "frequency",
    "duration",
    "instructions",
    "created_at",
    "source_encounter_id",
)


async def _patient_medicines(repo: ClinicalRepo, pid: Optional[str], active: List[dict]) -> List[dict]:
    if not pid:
        return []
    rows = (
        await repo.db[rx.LONG_TERM]
        .find({"patient_id": pid, "owner_id": repo.uid, "deleted_at": None}, {"_id": 0})
        .sort("created_at", -1)
        .to_list(500)
    )
    return [
        {
            **{f: m.get(f) for f in PATIENT_MEDICINE_FIELDS},
            "time_of_day": m.get("time_of_day") or [],
            "on_prescription": any(rx.repeats(m, i) or rx.repeats(rx.as_prescribed(m), i) for i in active),
        }
        for m in rows
    ]


async def _document(repo: ClinicalRepo, eid: str) -> Optional[dict]:
    doc = await repo.db.documents.find_one(
        {"encounter_id": eid, "owner_id": repo.uid, "type": "prescription", "deleted_at": None},
        {"_id": 0, "id": 1, "version": 1, "updated_at": 1, "created_at": 1},
    )
    if not doc:
        return None
    return {
        "id": doc["id"],
        "version": doc.get("version", 1),
        "updated_at": doc.get("updated_at") or doc.get("created_at"),
    }


async def _check_sources(repo: ClinicalRepo, enc: dict, medicines: List[dict]) -> None:
    """A medicine taken from the long-term list must point at an entry of this patient. A removed entry still counts,
    so that an item can be edited after its source left the list."""
    ids = {m["source_medication_id"] for m in medicines if m["source_medication_id"]}
    if not ids:
        return
    mine = {"id": {"$in": list(ids)}, "owner_id": repo.uid, "patient_id": enc.get("patient_id")}
    if len(await repo.db[rx.LONG_TERM].distinct("id", mine)) != len(ids):
        raise HTTPException(422, "source_medication_id is not on this patient's medicine list")


def _current(items: List[dict], item_key: str, expected_revision: int) -> dict:
    cur = next((i for i in items if i["item_key"] == item_key), None)
    if not cur:
        raise AccessDenied("medicine not found")
    if cur["revision"] != expected_revision:
        raise HTTPException(409, rx.CHANGED_ELSEWHERE)
    if cur["status"] == "removed":
        raise HTTPException(409, "This medicine was removed; add it again instead")
    return cur


async def _settle(repo: ClinicalRepo, eid: str) -> dict:
    """After a save. One that started before the lock may land just after it (ADR-027): the prescription document and
    the long-term list are then made again. Before the lock, AI drafts that print the prescription follow it."""
    enc = await get_enc(repo, eid)
    if is_locked(enc):
        await addenda.run_after_lock_again(repo, enc)
    elif not enc.get("open_addendum_id"):  # an addendum changes documents when it is finalised
        await hub_documents.refresh_ai_documents(repo, enc, None)
    return enc


def build_prescription_router(db: Any, get_current_user: Callable, is_admin: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    repo_dep = make_repo_dep(db, get_current_user, is_admin)

    @r.get("/instruction-bundles")
    @guard
    async def instruction_bundles(repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        return {"bundles": BUNDLES}

    @r.get("/encounters/{eid}/prescription")
    @guard
    async def get_prescription(eid: str, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        enc = await get_enc(repo, eid)
        items = await rx.active_items(repo, eid)
        return {
            "items": items,
            **rx.plan_of(enc, items),
            "patient_medicines": await _patient_medicines(repo, enc.get("patient_id"), items),
            "ready": rx.missing(enc, items) is None,
            "locked": is_locked(enc),
            "document": await _document(repo, eid),
        }

    @r.post("/encounters/{eid}/prescription/items", status_code=201)
    @guard
    async def add_medicines(eid: str, body: rx.MedicinesIn, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        enc = await get_enc(repo, eid)
        editable(enc)
        new = [m.model_dump() for m in body.items]
        await _check_sources(repo, enc, new)
        known = await rx.latest_items(repo, eid)
        taken = [i for i in known if i["status"] == "active"]
        for n, m in enumerate(new, 1):
            if any(rx.repeats(m, i) for i in taken):
                raise HTTPException(
                    409, f"Medicine {n} is already on the prescription with the same strength and frequency"
                )
            taken.append(m)
        # Cleared before the medicines are added: a save that stops halfway leaves "not ready", never "none needed".
        enc = await rx.set_on_encounter(repo, eid, {"no_medicines": False})
        # Numbered keys: two adds at the same time (a double tap) want the same number, and the unique index refuses one.
        keys = [f"m{n:04d}" for n in range(len(known) + 1, len(known) + len(new) + 1)]
        for key, m in zip(keys, new, strict=True):
            await rx.add_revision(repo, enc, key, None, {**m, "status": "active"})
        await repo.audit("prescription_items_added", S.CLINICAL_ENCOUNTERS, eid, {"item_keys": keys})
        await touch(repo, enc, history=False)
        await _settle(repo, eid)
        return {"items": await rx.active_items(repo, eid)}

    @r.put("/encounters/{eid}/prescription/items/{item_key}")
    @guard
    async def edit_medicine(
        eid: str, item_key: str, body: rx.MedicineEdit, repo: ClinicalRepo = Depends(repo_dep)
    ) -> dict:
        enc = await get_enc(repo, eid)
        editable(enc)
        items = await rx.latest_items(repo, eid)
        cur = _current(items, item_key, body.expected_revision)
        data = body.model_dump(exclude={"expected_revision"})
        if all(cur.get(k) == v for k, v in data.items()):
            return {**cur, "unchanged": True}  # nothing for the change log
        others = [i for i in items if i["status"] == "active" and i["item_key"] != item_key]
        if any(rx.repeats(data, i) for i in others):
            raise HTTPException(409, "Already on the prescription with the same strength and frequency")
        await _check_sources(repo, enc, [data])
        enc = await rx.set_on_encounter(repo, eid, {"no_medicines": False})
        saved = await rx.add_revision(repo, enc, item_key, cur, {**data, "status": "active"})
        await repo.audit(
            "prescription_item_changed",
            S.CLINICAL_ENCOUNTERS,
            eid,
            {"item_key": item_key, "revision": saved["revision"]},
        )
        await _settle(repo, eid)
        return saved

    @r.post("/encounters/{eid}/prescription/items/{item_key}/remove")
    @guard
    async def remove_medicine(
        eid: str, item_key: str, body: rx.RemoveIn, repo: ClinicalRepo = Depends(repo_dep)
    ) -> dict:
        enc = await get_enc(repo, eid)
        editable(enc)
        cur = _current(await rx.latest_items(repo, eid), item_key, body.expected_revision)
        enc = await rx.set_on_encounter(repo, eid, {"no_medicines": False})
        data = {k: cur[k] for k in rx.MedicineIn.model_fields}
        saved = await rx.add_revision(repo, enc, item_key, cur, {**data, "status": "removed"})
        now = await get_enc(repo, eid)
        if is_locked(now) and rx.missing(now, await rx.active_items(repo, eid)):
            # Completed in the same moment, and this was its only medicine: a completed encounter keeps its prescription.
            await rx.add_revision(repo, now, item_key, saved, {**data, "status": "active"})
            await _settle(repo, eid)
            editable(now)  # answers "completed, start an addendum"
        await repo.audit(
            "prescription_item_removed",
            S.CLINICAL_ENCOUNTERS,
            eid,
            {"item_key": item_key, "revision": saved["revision"]},
        )
        await _settle(repo, eid)
        return saved

    @r.put("/encounters/{eid}/prescription/plan")
    @guard
    async def save_plan(eid: str, body: rx.PlanIn, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        enc = await get_enc(repo, eid)
        editable(enc)
        items = await rx.active_items(repo, eid)
        if body.no_medicines and items:
            raise HTTPException(422, "Remove the medicines first, or do not mark that none are needed")
        enc = await rx.set_on_encounter(
            repo,
            eid,
            {
                "no_medicines": body.no_medicines,
                "general_instructions": [
                    {"id": str(uuid.uuid4()), **i.model_dump()} for i in body.general_instructions
                ],
            },
        )
        await repo.audit(
            "prescription_plan_saved",
            S.CLINICAL_ENCOUNTERS,
            eid,
            {"no_medicines": body.no_medicines, "instructions": len(body.general_instructions)},
        )
        await touch(repo, enc, history=False)
        await _settle(repo, eid)
        return rx.plan_of(enc, items)

    return r
