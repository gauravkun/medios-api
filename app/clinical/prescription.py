"""Prescription of one encounter (ADR-029): request bodies, the rules for medicines, and the steps around locking.

Medicines are append-only revisions. The "no medicines needed" mark and the general instructions live on the
encounter as `prescription`.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Dict, List, Literal, Mapping, Optional, Tuple

from fastapi import HTTPException
from pydantic import BeforeValidator, Field, StringConstraints, field_validator
from pymongo.errors import DuplicateKeyError

from . import schema as S
from .access import ClinicalRepo
from .encounter_common import LOCKED_STATUSES, Strict, iso, stamp

# The patient's long-term list is older than ClinicalRepo and not one of its collections: name owner_id in every query.
LONG_TERM = "patient_medications"
TIMES = ("morning", "afternoon", "evening", "night")
MEDICINE_TEXT = ("generic_name", "strength", "frequency", "duration", "time_of_day", "instructions")
Identity = Tuple[str, str, str, str, str]
CHANGED_ELSEWHERE = "The prescription changed elsewhere; reload and check it first"


# ---------------- request bodies ----------------
def _one_line(v: Any) -> Any:
    return " ".join(v.split()) if isinstance(v, str) else v


def _one_line_or_none(v: Any) -> Any:
    return (_one_line(v) or None) if isinstance(v, str) else v


def _text_or_none(v: Any) -> Any:
    return (v.strip() or None) if isinstance(v, str) else v


Line = Annotated[Optional[Annotated[str, StringConstraints(max_length=200)]], BeforeValidator(_one_line_or_none)]
Ref = Annotated[Optional[Annotated[str, StringConstraints(max_length=64)]], BeforeValidator(_text_or_none)]


class MedicineIn(Strict):
    generic_name: Annotated[str, StringConstraints(min_length=1, max_length=200), BeforeValidator(_one_line)]
    strength: Line = None
    frequency: Line = None
    duration: Line = None
    time_of_day: List[Literal["morning", "afternoon", "evening", "night"]] = Field(default_factory=list, max_length=4)
    instructions: Annotated[
        Optional[Annotated[str, StringConstraints(max_length=1000)]], BeforeValidator(_text_or_none)
    ] = None
    source: Literal["manual", "photo", "patient_list"] = "manual"
    source_medication_id: Ref = None

    @field_validator("time_of_day")
    @classmethod
    def _in_day_order(cls, v: List[str]) -> List[str]:
        return [t for t in TIMES if t in v]


class MedicinesIn(Strict):
    items: List[MedicineIn] = Field(min_length=1, max_length=30)


class MedicineEdit(MedicineIn):
    expected_revision: int = Field(ge=1)


class RemoveIn(Strict):
    expected_revision: int = Field(ge=1)


class InstructionIn(Strict):
    bundle_key: Ref = None
    item_id: Ref = None
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class PlanIn(Strict):
    no_medicines: bool
    general_instructions: List[InstructionIn] = Field(max_length=40)


# ---------------- rules ----------------
def _same(v: Optional[str]) -> str:
    return "".join((v or "").split()).casefold()


def identity(m: Mapping[str, Any]) -> Identity:
    """The same medicine taken the same way, ignoring case and spaces. A dose is often typed as the time of day or
    under "how to take it" ("10 units"), so a difference there is a different entry too: a changed dose must never be
    dropped as a repeat."""
    name = m.get("generic_name") or m.get("brand_name")  # older long-term entries may hold only a brand name
    times = m.get("time_of_day") or []
    return (
        _same(name),
        _same(m.get("strength")),
        _same(m.get("frequency")),
        ",".join(t for t in TIMES if t in times),
        _same(m.get("instructions")),
    )


def repeats(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Whether two lines of one prescription are the same medicine twice. A blank time of day or "how to take it" does
    not tell them apart; "20 units, morning" and "10 units, night" do."""
    x, y = identity(a), identity(b)
    return x[:3] == y[:3] and all(p == q or not p or not q for p, q in zip(x[3:], y[3:], strict=True))


def as_prescribed(entry: Mapping[str, Any]) -> dict:
    """A long-term entry the way the app puts it on a prescription, which has no route or purpose of its own: both
    are written under "how to take it"."""
    details = [f"{label}: {entry[key]}" for label, key in (("Route", "route"), ("For", "indication")) if entry.get(key)]
    plain = (entry.get("instructions") or "").strip().removesuffix(".")
    return {**entry, "instructions": ". ".join([plain, *details] if plain else details)} if details else {**entry}


def plan_of(enc: dict, active: List[dict]) -> dict:
    """An active medicine outweighs the "no medicines" mark: the two saves can cross, and showing "none" next to a
    prescribed drug would be the dangerous answer."""
    p = enc.get("prescription") or {}
    return {
        "no_medicines": bool(p.get("no_medicines")) and not active,
        "general_instructions": p.get("general_instructions") or [],
    }


def missing(enc: dict, active: List[dict]) -> Optional[str]:
    """What still has to happen before the encounter can be completed; None when it is ready."""
    if not enc.get("patient_id"):
        return "Link a patient before completing this encounter."
    if not active and not plan_of(enc, active)["no_medicines"]:
        return "Add the prescription first, or mark that no medicines are needed."
    return None


# ---------------- reading ----------------
async def latest_items(repo: ClinicalRepo, eid: str, without_addendum: Optional[str] = None) -> List[dict]:
    """Latest revision of every medicine, removed ones included, in the order they were first added.
    `without_addendum`: as it was before that addendum."""
    query = {"encounter_id": eid, **({"addendum_id": {"$ne": without_addendum}} if without_addendum else {})}
    rows = await repo.find(S.ENCOUNTER_PRESCRIPTION_ITEMS, query, 5000, sort=[("revision", 1)])
    first: Dict[str, str] = {}
    last: Dict[str, dict] = {}
    for r in rows:
        first.setdefault(r["item_key"], r["created_at"])
        last[r["item_key"]] = r
    return sorted(last.values(), key=lambda r: (first[r["item_key"]], r["item_key"]))


async def active_items(repo: ClinicalRepo, eid: str) -> List[dict]:
    """Latest revision of every medicine that has not been removed, in the order they were first added."""
    return [r for r in await latest_items(repo, eid) if r["status"] == "active"]


# ---------------- writing ----------------
async def set_on_encounter(repo: ClinicalRepo, eid: str, changes: dict) -> dict:
    """Writes prescription fields on the encounter, only while it is unlocked, and returns the current encounter.
    The filter is "not locked" and not the exact status read, so the first save of another section (draft ->
    in_progress) is not reported as a conflict."""
    fields = {f"prescription.{k}": v for k, v in changes.items()}
    fresh = await repo.update_if(
        S.CLINICAL_ENCOUNTERS,
        eid,
        {"status": {"$nin": list(LOCKED_STATUSES)}, "deleted_at": None},
        {**fields, "prescription.updated_at": iso(), "prescription.updated_by": repo.actor_id},
    )
    if not fresh:
        raise HTTPException(409, "The encounter changed elsewhere; reload first")
    return fresh


async def add_revision(repo: ClinicalRepo, enc: dict, item_key: str, prev: Optional[dict], data: dict) -> dict:
    """The unique index on (encounter, item, revision) decides between two saves made at the same time."""
    row = {
        **data,
        "encounter_id": enc["id"],
        "item_key": item_key,
        "revision": prev["revision"] + 1 if prev else 1,
        "supersedes": prev["id"] if prev else None,
        "patient_id": enc.get("patient_id"),
        "entered_by": repo.actor_id,
        **stamp(enc),
    }
    try:
        return await repo.insert(S.ENCOUNTER_PRESCRIPTION_ITEMS, row)
    except DuplicateKeyError as ex:
        raise HTTPException(409, CHANGED_ELSEWHERE) from ex


# ---------------- around the lock ----------------
async def require_ready(repo: ClinicalRepo, enc: dict) -> None:
    """BEFORE_LOCK: refuse to complete without a linked patient and a prescription."""
    problem = missing(enc, await active_items(repo, enc["id"]))
    if problem:
        raise HTTPException(422, problem)


async def _save_entry(repo: ClinicalRepo, pid: str, eid: str, item: dict) -> None:
    """Writes the one long-term entry this medicine owns. Its `_id` is built from the encounter and item, so two runs
    at the same time write the same entry."""
    now = iso()
    try:
        saved = await repo.db[LONG_TERM].find_one_and_update(
            {"_id": f"{eid}:{item['item_key']}", "owner_id": repo.uid},
            {
                "$set": {
                    **{f: item.get(f) for f in MEDICINE_TEXT},
                    "source_revision": item["revision"],
                    "deleted_at": None,
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "id": str(uuid.uuid4()),
                    "patient_id": pid,
                    "encounter_id": eid,
                    "brand_name": None,
                    "route": None,
                    "indication": None,
                    "source": "ENCOUNTER",
                    "source_encounter_id": eid,
                    "source_item_key": item["item_key"],
                    "created_at": now,
                },
            },
            projection={"_id": 0, "id": 1},
            upsert=True,
            return_document=True,
        )
    except DuplicateKeyError:
        return  # another run of this step inserted the same entry a moment ago
    await repo.audit(
        "long_term_medicine_saved", LONG_TERM, saved["id"], {"encounter_id": eid, "item_key": item["item_key"]}
    )


async def _prescribed_elsewhere(repo: ClinicalRepo, pid: str, eid: str) -> Dict[Identity, Tuple[str, dict]]:
    """Medicines on the patient's other completed encounters, newest encounter first. One with an open addendum counts
    with the prescription it issued, not with its unfinished edits."""
    others = await repo.find(
        S.CLINICAL_ENCOUNTERS,
        {
            "patient_id": pid,
            "id": {"$ne": eid},
            "$or": [{"status": {"$in": list(LOCKED_STATUSES)}}, {"open_addendum_id": {"$ne": None}}],
            "deleted_at": None,
        },
        1000,
        sort=[("encounter_at", -1)],
    )
    found: Dict[Identity, Tuple[str, dict]] = {}
    for other in others:
        for item in await latest_items(repo, other["id"], without_addendum=other.get("open_addendum_id")):
            if item["status"] == "active":
                found.setdefault(identity(item), (other["id"], item))
    return found


async def sync_long_term_list(repo: ClinicalRepo, enc: dict, addendum: Optional[dict]) -> None:
    """AFTER_LOCK: prescribed medicines join the patient's long-term list.

    `source_revision` records what was last copied: an unchanged medicine is left alone, even if its entry was removed
    from the list since.
    """
    pid, eid = enc.get("patient_id"), enc["id"]
    if not pid:
        return
    listed = (
        await repo.db[LONG_TERM]
        .find(
            {
                "owner_id": repo.uid,
                "patient_id": pid,
                "$or": [{"deleted_at": None}, {"source_encounter_id": eid}],
            },
            {"_id": 0},
        )
        .to_list(None)
    )
    own = {m["source_item_key"]: m for m in listed if m.get("source_encounter_id") == eid}
    # Only entries from elsewhere count as repeats: this encounter's own may still hold the values before a correction.
    others_listed = [m for m in listed if m.get("source_encounter_id") != eid]
    elsewhere = {identity(m) for m in others_listed} | {identity(as_prescribed(m)) for m in others_listed}
    changed = [
        i
        for i in await latest_items(repo, eid)
        if i["item_key"] not in own or own[i["item_key"]]["source_revision"] != i["revision"]
    ]

    # An entry stands for every visit that prescribed the same medicine. Before this one stops doing so, hand it to
    # another visit that still prescribes it, or a correction here would take a current medicine off the list.
    leaving = {
        identity(own[i["item_key"]])
        for i in changed
        if i["item_key"] in own
        and not own[i["item_key"]].get("deleted_at")
        and (i["status"] != "active" or identity(i) != identity(own[i["item_key"]]))
    } - elsewhere
    if leaving:
        others = await _prescribed_elsewhere(repo, pid, eid)
        for medicine in leaving & others.keys():
            await _save_entry(repo, pid, *others[medicine])
            elsewhere.add(medicine)

    for item in changed:
        mine = own.get(item["item_key"])
        if item["status"] == "active" and identity(item) not in elsewhere:
            await _save_entry(repo, pid, eid, item)
        elif mine:  # removed, or corrected into something the patient already has
            now = iso()
            await repo.db[LONG_TERM].update_one(
                {"id": mine["id"], "owner_id": repo.uid},
                {
                    "$set": {
                        "source_revision": item["revision"],
                        "deleted_at": mine.get("deleted_at") or now,
                        "updated_at": now,
                    }
                },
            )
            await repo.audit(
                "long_term_medicine_removed", LONG_TERM, mine["id"], {"encounter_id": eid, "item_key": item["item_key"]}
            )
