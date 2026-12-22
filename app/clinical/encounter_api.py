"""Part 3 — Encounter management + structured clinical history API.

Mounted under /api/clinical. Every route:
- requires authentication (existing `get_current_user`),
- goes through ClinicalRepo (owner enforcement, reference validation, audit),
- validates request bodies strictly (extra fields rejected, sizes bounded),
- is rate-limited per user.
NO diagnostic reasoning, differentials, emergency screening or recommendations here.
"""

from __future__ import annotations
import json
import math
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from pymongo.errors import DuplicateKeyError

from app.core.config import LLM_MODEL

from . import addenda, hub_documents, neuro, prescription, pulse_bp, pulse_bp_edu
from . import schema as S
from .access import ClinicalRepo
from .encounter_common import (
    Strict,
    editable,
    get_enc,
    guard,
    is_locked,
    iso,
    make_repo_dep,
    patient_brief,
    rate_limit,
    stamp,
    touch,
)
from .encounter_facts import (
    VITAL_LABELS,
    VITAL_SPECS,
    checklists_for,
    deterministic_hpi,
    structured_summary,
)
from .engines import HistoryAndChecklistEngine
from .redact import redact

STATES = Literal["positive", "negative", "unknown", "not_assessed", "not_applicable", "unable_to_obtain"]
RESP_SOURCES = Literal["patient_reported", "carer_reported", "clinician_observed", "record_reviewed", "other"]
OBS_SOURCES = Literal["measured", "reported", "imported", "device"]
SETTINGS = Literal["OPD", "ER", "Ward", "ICU", "Telemedicine", "Home visit"]
HISTORY_DOMAINS = Literal[
    "past_medical",
    "past_surgical",
    "medications",
    "allergies",
    "family",
    "personal",
    "social",
    "risk_factors",
    "pregnancy",
    "other",
]
EXAM_SYSTEMS = Literal[
    "general", "cardiovascular", "respiratory", "abdomen", "neurological", "musculoskeletal", "skin", "ent", "other"
]


# ---------------- request models ----------------
class ComplaintIn(Strict):
    presentation_key: Optional[str] = Field(None, max_length=60)
    free_text: Optional[str] = Field(None, min_length=1, max_length=300)


class EncounterCreate(Strict):
    patient_id: Optional[str] = Field(None, max_length=64)
    complaints: List[ComplaintIn] = Field(default_factory=list, max_length=10)
    setting: SETTINGS = "OPD"
    encounter_at: Optional[datetime] = None
    context: Optional[str] = Field(None, max_length=4000)
    client_request_id: Optional[str] = Field(None, min_length=8, max_length=64)


class EncounterPatch(Strict):
    patient_id: Optional[str] = Field(None, min_length=1, max_length=64)
    setting: Optional[SETTINGS] = None
    encounter_at: Optional[datetime] = None
    context: Optional[str] = Field(None, max_length=4000)
    status: Optional[Literal["in_progress", "completed", "closed"]] = None
    history_status: Optional[Literal["in_progress", "completed"]] = None


class ResponseIn(Strict):
    state: STATES
    value: Optional[Any] = None
    notes: Optional[str] = Field(None, max_length=2000)
    source: RESP_SOURCES = "patient_reported"
    expected_revision: Optional[int] = Field(None, ge=0)


class VitalIn(Strict):
    name: Literal["bp", "hr", "rr", "temp", "spo2", "glucose", "weight", "height", "gcs"]
    value: float
    value_2: Optional[float] = None  # diastolic for bp
    unit: str = Field(..., max_length=12)
    captured_at: Optional[datetime] = None
    source: OBS_SOURCES = "measured"


class VitalsIn(Strict):
    vitals: List[VitalIn] = Field(..., min_length=1, max_length=20)


class FindingIn(Strict):
    system: EXAM_SYSTEMS
    text: str = Field(..., min_length=1, max_length=4000)
    source: Literal["clinician_observed", "reported", "imported"] = "clinician_observed"


class HistoryEntryIn(Strict):
    domain: HISTORY_DOMAINS
    state: STATES = "positive"
    text: Optional[str] = Field(None, max_length=2000)
    source: Literal["encounter_confirmed", "patient_record_confirmed"] = "encounter_confirmed"
    patient_record_ref: Optional[str] = Field(None, max_length=120)


class PulseBpIn(Strict):
    data: Dict[str, Any] = Field(default_factory=dict)
    note_text: Optional[str] = Field(None, max_length=20000)  # clinician-edited note
    expected_revision: Optional[int] = Field(None, ge=0)


class PulseBpPreview(Strict):
    data: Dict[str, Any] = Field(default_factory=dict)
    age: Optional[float] = Field(default=None, ge=0, le=130)
    sex: Optional[str] = Field(default=None, max_length=20)


class RetractIn(Strict):
    reason: str = Field(..., min_length=3, max_length=300)


class SummaryIn(Strict):
    use_ai: bool = True


class SummaryEditIn(Strict):
    clinician_text: str = Field(..., min_length=1, max_length=20000)
    expected_version: Optional[int] = Field(None, ge=1)


def _num(x: float) -> str:
    return str(int(x)) if x == int(x) else str(x)


def _validate_vital(v: VitalIn) -> None:
    label, units = VITAL_LABELS[v.name], VITAL_SPECS[v.name]
    if v.unit not in units:
        raise HTTPException(422, f"{label}: unit must be one of {', '.join(units)}")
    lo, hi = units[v.unit]
    for x in (v.value, v.value_2):
        if x is None:
            continue
        if not math.isfinite(x) or not (lo <= x <= hi):
            raise HTTPException(
                422, f"{label}: {_num(x)} {v.unit} is outside the plausible range {_num(lo)}–{_num(hi)} {v.unit}"
            )
    if v.name == "bp":
        if v.value_2 is None:
            raise HTTPException(422, "Blood pressure: diastolic value is required")
        if v.value_2 >= v.value:
            raise HTTPException(422, "Blood pressure: diastolic must be lower than systolic")
    elif v.value_2 is not None:
        raise HTTPException(422, f"{label}: a second value is only used for blood pressure")
    if v.name == "gcs" and v.value != int(v.value):
        raise HTTPException(422, "GCS: must be a whole number")


def _validate_value(item: dict, options: List[str], body: ResponseIn) -> Any:
    rtype, val = item["response_type"], body.value
    if val is None:
        return None
    if body.state != "positive":
        raise HTTPException(422, "A value can only be recorded with a 'positive' (present/answered) state")
    if rtype == "state_only":
        raise HTTPException(422, "This question records a state only")
    if rtype == "single_select":
        if not isinstance(val, str) or val not in options:
            raise HTTPException(422, "Value must be one of the listed options")
    elif rtype == "multi_select":
        if not isinstance(val, list) or not val or len(val) != len(set(val)) or any(x not in options for x in val):
            raise HTTPException(422, "Value must be a non-empty list of unique listed options")
    elif rtype in ("numeric", "severity"):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise HTTPException(422, "Value must be a number")
        if rtype == "severity" and (val != int(val) or not 0 <= val <= 10):
            raise HTTPException(422, "Severity must be a whole number 0–10")
        if item.get("unit") == "°C" and not 25 <= val <= 45:
            raise HTTPException(422, "Temperature outside plausible range 25–45 °C")
    elif rtype == "text":
        if not isinstance(val, str) or not val.strip() or len(val) > 2000:
            raise HTTPException(422, "Value must be text (1–2000 characters)")
    elif rtype == "duration":
        units = ["minutes", "hours", "days", "weeks", "months", "years"]
        if not isinstance(val, dict) or set(val) != {"amount", "unit"} or val["unit"] not in units:
            raise HTTPException(422, "Duration must be {amount, unit} with unit one of " + ", ".join(units))
        a = val["amount"]
        if isinstance(a, bool) or not isinstance(a, (int, float)) or not math.isfinite(a) or not 0 < a <= 1000:
            raise HTTPException(422, "Duration amount must be a number greater than 0 and at most 1000")
    elif rtype == "datetime":
        try:
            datetime.fromisoformat(str(val))
        except ValueError:
            raise HTTPException(422, "Value must be an ISO date/time")
    return val


DIAG_PHRASES = re.compile(
    r"\b(diagnos\w*|likely|suggestive of|consistent with|rule out|differential|"
    r"recommend\w*|impression|probable|treat(ment)?|prescribe\w*)\b",
    re.I,
)


def build_router(db, get_current_user: Callable, is_admin: Callable, ai_generate: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    engine = HistoryAndChecklistEngine(db)
    repo_dep = make_repo_dep(db, get_current_user, is_admin)

    async def build_complaint(c: ComplaintIn) -> dict:
        if bool(c.presentation_key) == bool(c.free_text):
            raise HTTPException(422, "Each complaint needs exactly one of presentation_key or free_text")
        if c.free_text:
            return {
                "id": str(uuid.uuid4()),
                "presentation_key": None,
                "label": c.free_text.strip(),
                "free_text": True,
                "template_id": None,
                "template_version": None,
            }
        pres = await db[S.CLINICAL_PRESENTATIONS].find_one({"key": c.presentation_key, "active": True}, {"_id": 0})
        if not pres:
            raise HTTPException(422, f"Unknown presentation '{c.presentation_key}'")
        tpls = await engine.applicable_templates(pres["specialty"], pres["key"])
        tpl = tpls[0] if tpls else None
        return {
            "id": str(uuid.uuid4()),
            "presentation_key": pres["key"],
            "label": pres["name"],
            "free_text": False,
            "template_id": tpl["id"] if tpl else None,
            "template_version": tpl["version"] if tpl else None,
        }

    def _enc_out(e: dict) -> dict:
        return {
            "id": e["id"],
            "status": e["status"],
            "history_status": e.get("history_status"),
            "created_at": e["created_at"],
            "patient_id": e.get("patient_id"),
            "setting": e.get("setting"),
            "encounter_at": e.get("encounter_at"),
            "complaints": e.get("complaints", []),
            "presenting_complaint": e.get("presenting_complaint"),
            "open_addendum": addenda.public(addenda.open_one(e)),
        }

    # ---------- presentations ----------
    @r.get("/presentations")
    async def presentations(repo: ClinicalRepo = Depends(repo_dep)):
        docs = await db[S.CLINICAL_PRESENTATIONS].find({"active": True}, {"_id": 0}).sort("sort_order", 1).to_list(1000)
        tpls = (
            await db[S.CHECKLIST_TEMPLATES]
            .find({"status": "approved", "active": True}, {"_id": 0, "id": 1, "presentation": 1, "version": 1})
            .sort("version", -1)
            .to_list(5000)
        )
        latest: Dict[str, dict] = {}
        for t in tpls:
            latest.setdefault(t["presentation"], t)
        for d in docs:
            t = latest.get(d["key"])
            d["template"] = {"id": t["id"], "version": t["version"]} if t else None
        return {"presentations": docs, "free_text_allowed": True}

    # ---------- encounters ----------
    @r.post("/encounters", status_code=201)
    @guard
    async def create_encounter(body: EncounterCreate, repo: ClinicalRepo = Depends(repo_dep)):
        if body.client_request_id:
            prior = await repo.find(S.CLINICAL_ENCOUNTERS, {"client_request_id": body.client_request_id}, 1)
            if prior and prior[0].get("deleted_at"):
                raise HTTPException(409, "This encounter was started and then removed; start a new one")
            if prior:
                return {**_enc_out(prior[0]), "idempotent_replay": True}
        if body.patient_id and not await patient_brief(repo, body.patient_id):
            raise HTTPException(404, "Patient not found")
        complaints = [await build_complaint(c) for c in body.complaints]
        keys = [c["presentation_key"] for c in complaints if c["presentation_key"]]
        if len(keys) != len(set(keys)):
            raise HTTPException(422, "Duplicate presenting complaint")
        now = iso()
        doc = {
            "patient_id": body.patient_id,
            "specialty": "general_medicine",
            "setting": body.setting,
            "encounter_at": (body.encounter_at or datetime.now(timezone.utc)).isoformat(),
            "context": body.context,
            "complaints": complaints,
            "presenting_complaint": ", ".join(c["label"] for c in complaints) or None,
            "status": "draft",
            "history_status": "not_started",
            "assessment_status": "not_started",
            "status_history": [{"status": "draft", "at": now, "by": repo.uid, "reason": "created"}],
            "client_request_id": body.client_request_id,
            "updated_at": now,
        }
        try:
            enc = await repo.insert(S.CLINICAL_ENCOUNTERS, doc)
        except DuplicateKeyError:  # concurrent replay of the same client_request_id
            prior = await repo.find(S.CLINICAL_ENCOUNTERS, {"client_request_id": body.client_request_id}, 1)
            return {**_enc_out(prior[0]), "idempotent_replay": True}
        return _enc_out(enc)

    @r.get("/encounters")
    @guard
    async def list_encounters(
        repo: ClinicalRepo = Depends(repo_dep),
        patient_id: Optional[str] = Query(None, max_length=64),
        status: Optional[Literal["draft", "in_progress", "completed", "closed", "pending"]] = None,
        limit: int = Query(20, ge=1, le=100),
        skip: int = Query(0, ge=0, le=100000),
    ):
        q: Dict[str, Any] = {"deleted_at": None}
        if patient_id:
            q["patient_id"] = patient_id
        if status:
            q["status"] = {"$in": ["draft", "in_progress"]} if status == "pending" else status
        items = await repo.find(S.CLINICAL_ENCOUNTERS, q, limit, sort=[("encounter_at", -1)], skip=skip)
        total = await repo.count(S.CLINICAL_ENCOUNTERS, q)
        pids = list({i["patient_id"] for i in items if i.get("patient_id")})
        pts = {
            p["id"]: p
            for p in await db.patients.find(
                {"id": {"$in": pids}, "owner_id": repo.uid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1}
            ).to_list(len(pids) or 1)
        }
        return {
            "items": [{**_enc_out(i), "patient": pts.get(i.get("patient_id"))} for i in items],
            "total": total,
            "limit": limit,
            "skip": skip,
        }

    @r.get("/encounters/{eid}")
    @guard
    async def get_encounter(eid: str, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await addenda.retry_after_lock(repo, await get_enc(repo, eid))
        cls = await checklists_for(repo, engine, enc)
        counts = {
            "vitals": await repo.count(S.ENCOUNTER_VITALS, {"encounter_id": eid, "status": "active"}),
            "exam_findings": await repo.count(
                S.ENCOUNTER_FINDINGS, {"encounter_id": eid, "category": "examination", "status": "active"}
            ),
            "history_entries": await repo.count(S.ENCOUNTER_HISTORY_ENTRIES, {"encounter_id": eid, "status": "active"}),
            "summaries": await repo.count(S.HISTORY_SUMMARIES, {"encounter_id": eid}),
            "addenda": len(addenda.listing(enc)),
            "prescription_items": len(await prescription.active_items(repo, eid)),
            "documents": await db.documents.count_documents(hub_documents.documents_query(repo, enc)),
        }
        return {
            "encounter": addenda.strip(enc),
            "locked": is_locked(enc),
            "open_addendum": addenda.public(addenda.open_one(enc)),
            "after_lock_pending": bool(enc.get("after_lock_pending")),
            "neuro": neuro.brief(await neuro.latest(repo, eid)),
            "patient": await patient_brief(repo, enc.get("patient_id")),
            "checklists": [
                {
                    "complaint_id": c["complaint_id"],
                    "complaint": c["complaint"],
                    "template_id": c["template_id"],
                    "template_version": c["template"]["version"],
                    "progress": c["progress"],
                }
                for c in cls
            ],
            "counts": counts,
            "note": "History completion is not a clinical assessment. No diagnosis is generated.",
        }

    @r.patch("/encounters/{eid}")
    @guard
    async def patch_encounter(eid: str, body: EncounterPatch, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        data = body.model_dump(exclude_none=True)
        if not data:
            raise HTTPException(422, "Nothing to update")
        meta = {k: data[k] for k in ("setting", "encounter_at", "context", "history_status") if k in data}
        target = data.get("status")
        if target and target != enc["status"] and target not in S.STATUS_TRANSITIONS[enc["status"]]:
            raise HTTPException(
                409, f"Cannot move encounter from {enc['status']} to {target} (start an addendum to go back)"
            )
        changed = False
        expected: Dict[str, Any] = {"status": enc["status"], "deleted_at": None}
        if data.get("patient_id") not in (None, enc.get("patient_id")):
            if enc.get("patient_id"):  # moving clinical data between patients is never a simple edit
                raise HTTPException(409, "This encounter already belongs to a patient")
            if not await patient_brief(repo, data["patient_id"]):
                raise HTTPException(404, "Patient not found")
            meta["patient_id"], expected["patient_id"] = data["patient_id"], None
        if meta:
            editable(enc)
            if "encounter_at" in meta:
                meta["encounter_at"] = meta["encounter_at"].isoformat()
            fresh = await repo.update_if(S.CLINICAL_ENCOUNTERS, eid, expected, meta)
            if not fresh:
                raise HTTPException(409, "The encounter changed elsewhere; reload first")
            await repo.audit("encounter_updated", S.CLINICAL_ENCOUNTERS, eid, {"fields": sorted(meta)})
            enc, changed = fresh, True
        if target and target != enc["status"]:
            enc, changed = await addenda.change_status(repo, enc, target), True
        elif target:
            enc = await addenda.retry_after_lock(repo, enc)
        out: Dict[str, Any] = {"encounter": addenda.strip(enc)}
        return out if changed else {**out, "unchanged": True}

    @r.post("/encounters/{eid}/complaints", status_code=201)
    @guard
    async def add_complaint(eid: str, body: ComplaintIn, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        editable(enc)
        c = await build_complaint(body)
        if c["presentation_key"] and any(x["presentation_key"] == c["presentation_key"] for x in enc["complaints"]):
            raise HTTPException(409, "Complaint already on this encounter")
        complaints = enc["complaints"] + [c]
        await repo.update(
            S.CLINICAL_ENCOUNTERS,
            eid,
            {"complaints": complaints, "presenting_complaint": ", ".join(x["label"] for x in complaints)},
        )
        await repo.audit(
            "complaint_added",
            S.CLINICAL_ENCOUNTERS,
            eid,
            {"presentation_key": c["presentation_key"], "template_id": c["template_id"]},
        )
        return c

    @r.post("/encounters/{eid}/cardio-link")
    @guard
    async def cardio_link(eid: str, repo: ClinicalRepo = Depends(repo_dep)):
        """Opens the EXISTING cardiovascular workup / ECG analyser for this patient by linking
        (once) a standard MediOS encounter. No cardio logic is duplicated here."""
        enc = await get_enc(repo, eid)
        if not enc.get("patient_id"):
            raise HTTPException(422, "Link a patient to use the cardiovascular workup")
        if enc.get("legacy_encounter_id") and await db.encounters.find_one(
            {"id": enc["legacy_encounter_id"], "owner_id": repo.uid}, {"_id": 1}
        ):
            return {"encounter_id": enc["legacy_encounter_id"], "patient_id": enc["patient_id"]}
        editable(enc)  # viewing an existing workup is fine when locked; starting one is a change
        lid, now = str(uuid.uuid4()), iso()
        await db.encounters.insert_one(
            {
                "id": lid,
                "owner_id": repo.uid,
                "patient_id": enc["patient_id"],
                "department": "Cardiology",
                "encounter_type": enc.get("setting") or "OPD",
                "encounter_date": enc.get("encounter_at") or now,
                "doctor_name": repo.user.get("name"),
                "complaints": [],
                "history": {},
                "vitals": {},
                "examination": {},
                "specialty": {},
                "cardio": {},
                "investigations": [],
                "assessment": "",
                "plan": "",
                "status": "in_progress",
                "deleted_at": None,
                "created_at": now,
                "updated_at": now,
                "clinical_encounter_id": eid,
                "linked_from": "structured_history",
            }
        )
        await repo.update(S.CLINICAL_ENCOUNTERS, eid, {"legacy_encounter_id": lid})
        await repo.audit("cardio_workup_linked", S.CLINICAL_ENCOUNTERS, eid, {"legacy_encounter_id": lid})
        return {"encounter_id": lid, "patient_id": enc["patient_id"]}

    # ---------- checklist ----------
    @r.get("/encounters/{eid}/checklists")
    @guard
    async def get_checklists(eid: str, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        return {
            "encounter_id": eid,
            "status": enc["status"],
            "checklists": await checklists_for(repo, engine, enc),
            "state_meaning": {
                "negative": "explicitly absent",
                "unknown": "asked, answer not known",
                "not_assessed": "not asked",
                "missing": "no response — NOT negative",
            },
        }

    @r.put("/encounters/{eid}/responses/{item_id}")
    @guard
    async def save_response(eid: str, item_id: str, body: ResponseIn, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        editable(enc)
        item = await db[S.CHECKLIST_ITEMS].find_one({"id": item_id}, {"_id": 0})
        pinned = {c["template_id"] for c in enc["complaints"] if c.get("template_id")}
        if not item or item["template_id"] not in pinned:
            raise HTTPException(422, "Checklist item does not belong to this encounter's template version")
        tpl = await db[S.CHECKLIST_TEMPLATES].find_one({"id": item["template_id"]}, {"_id": 0, "version": 1})
        opts = [o["label"] for o in await db[S.CHECKLIST_OPTIONS].find({"item_id": item_id}, {"_id": 0}).to_list(100)]
        value = _validate_value(item, opts, body)
        notes = (body.notes or "").strip() or None

        async def current():
            rows = await repo.find(
                S.CHECKLIST_RESPONSES, {"encounter_id": eid, "item_id": item_id}, 1, sort=[("revision", -1)]
            )
            return rows[0] if rows else None

        def same(cur):
            return (
                cur
                and cur["state"] == body.state
                and cur.get("value") == value
                and cur.get("notes") == notes
                and cur.get("source") == body.source
            )

        for _attempt in range(2):
            cur = await current()
            if same(cur):
                return {**cur, "unchanged": True}
            cur_rev = cur["revision"] if cur else 0
            if body.expected_revision is not None and body.expected_revision != cur_rev:
                raise HTTPException(409, f"Response changed elsewhere (now revision {cur_rev}); reload first")
            doc = {
                "encounter_id": eid,
                "item_id": item_id,
                "template_id": item["template_id"],
                "template_version": tpl["version"],
                "state": body.state,
                "value": value,
                "notes": notes,
                "source": body.source,
                "completed": True,
                "revision": cur_rev + 1,
                "supersedes": cur["id"] if cur else None,
                "entered_by": repo.uid,
                **stamp(enc),
            }
            try:
                saved = await repo.insert(S.CHECKLIST_RESPONSES, doc)
            except DuplicateKeyError:
                continue  # concurrent save won the revision; re-evaluate against it
            if cur:
                await repo.audit(
                    "checklist_response_changed",
                    S.CHECKLIST_RESPONSES,
                    saved["id"],
                    {
                        "item_id": item_id,
                        "from_state": cur["state"],
                        "to_state": body.state,
                        "revision": saved["revision"],
                    },
                )
            await touch(repo, enc)
            return saved
        raise HTTPException(409, "Concurrent edit detected — reload and retry")

    @r.get("/encounters/{eid}/responses/{item_id}/history")
    @guard
    async def response_history(eid: str, item_id: str, repo: ClinicalRepo = Depends(repo_dep)):
        await get_enc(repo, eid)
        rows = await repo.find(
            S.CHECKLIST_RESPONSES, {"encounter_id": eid, "item_id": item_id}, 500, sort=[("revision", -1)]
        )
        return {"item_id": item_id, "revisions": rows}

    # ---------- vitals ----------
    @r.post("/encounters/{eid}/vitals", status_code=201)
    @guard
    async def add_vitals(eid: str, body: VitalsIn, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        editable(enc)
        for v in body.vitals:
            _validate_vital(v)
        now, saved = iso(), []
        for v in body.vitals:
            saved.append(
                await repo.insert(
                    S.ENCOUNTER_VITALS,
                    {
                        "encounter_id": eid,
                        "name": v.name,
                        "value": v.value,
                        "value_2": v.value_2,
                        "unit": v.unit,
                        "captured_at": (v.captured_at.isoformat() if v.captured_at else now),
                        "source": v.source,
                        "entered_by": repo.uid,
                        "status": "active",
                        **stamp(enc),
                    },
                )
            )
        await touch(repo, enc)
        return {"saved": saved}

    @r.get("/encounters/{eid}/vitals")
    @guard
    async def list_vitals(eid: str, repo: ClinicalRepo = Depends(repo_dep)):
        await get_enc(repo, eid)
        return {
            "vitals": await repo.find(S.ENCOUNTER_VITALS, {"encounter_id": eid}, 1000, sort=[("captured_at", -1)]),
            "specs": {k: list(u) for k, u in VITAL_SPECS.items()},
            "labels": VITAL_LABELS,
        }

    async def _retract(repo, coll, eid, rid, reason):
        enc = await get_enc(repo, eid)
        editable(enc)
        row = await repo.get(coll, rid)
        if not row or row.get("encounter_id") != eid:
            raise HTTPException(404, "Record not found")
        if row.get("status") == "entered_in_error":
            return row
        changes = {
            "status": "entered_in_error",
            "retracted_reason": reason,
            "retracted_at": iso(),
            "retracted_by": repo.uid,
        }
        if enc.get("open_addendum_id"):
            changes["retracted_addendum_id"] = enc["open_addendum_id"]
        await repo.update(coll, rid, changes)
        await repo.audit("record_entered_in_error", coll, rid, {"encounter_id": eid})
        return await repo.get(coll, rid)

    @r.post("/encounters/{eid}/vitals/{vid}/retract")
    @guard
    async def retract_vital(eid: str, vid: str, body: RetractIn, repo: ClinicalRepo = Depends(repo_dep)):
        return await _retract(repo, S.ENCOUNTER_VITALS, eid, vid, body.reason)

    # ---------- pulse & BP examination ----------
    @r.get("/pulse-bp/spec")
    async def pulse_bp_spec(repo: ClinicalRepo = Depends(repo_dep)):
        return {
            "sections": pulse_bp.SPEC,
            "education": pulse_bp_edu.EDU,
            "viva": pulse_bp_edu.VIVA,
            "reference_ranges": pulse_bp_edu.REFERENCE,
        }

    def _pbp(data: dict, age: Optional[float] = None, sex: Optional[str] = None) -> dict:
        errs = pulse_bp.validate(data)
        if errs:
            raise HTTPException(422, "; ".join(errs))
        calc = pulse_bp.calculate(data, age, sex)
        return {"calculations": calc, "generated_note": pulse_bp.note(data, calc)}

    @r.post("/pulse-bp/preview")
    async def pulse_bp_preview(body: PulseBpPreview, repo: ClinicalRepo = Depends(repo_dep)):
        return _pbp(body.data, body.age, body.sex)

    @r.get("/encounters/{eid}/pulse-bp")
    @guard
    async def get_pulse_bp(eid: str, repo: ClinicalRepo = Depends(repo_dep)):
        await get_enc(repo, eid)
        rows = await repo.find(
            S.ENCOUNTER_OBSERVATIONS, {"encounter_id": eid, "kind": "pulse_bp"}, 1, sort=[("revision", -1)]
        )
        return {"record": rows[0] if rows else None}

    @r.put("/encounters/{eid}/pulse-bp")
    @guard
    async def save_pulse_bp(eid: str, body: PulseBpIn, repo: ClinicalRepo = Depends(repo_dep)):
        """Append-only revision (previous revisions kept). Blank fields are dropped = not examined."""
        enc = await get_enc(repo, eid)
        editable(enc)
        data = {k: v for k, v in body.data.items() if v not in (None, "", [])}
        pt = await patient_brief(repo, enc.get("patient_id")) or {}
        age = pt.get("age") if isinstance(pt.get("age"), (int, float)) else None
        out = _pbp(data, age, pt.get("sex"))
        rows = await repo.find(
            S.ENCOUNTER_OBSERVATIONS, {"encounter_id": eid, "kind": "pulse_bp"}, 1, sort=[("revision", -1)]
        )
        cur = rows[0] if rows else None
        rev = cur["revision"] if cur else 0
        if body.expected_revision is not None and body.expected_revision != rev:
            raise HTTPException(409, f"Examination changed elsewhere (now revision {rev}); reload first")
        note_text = (body.note_text or "").strip() or None
        if cur and cur["data"] == data and cur.get("note_text") == note_text:
            return {**cur, "unchanged": True}
        try:
            saved = await repo.insert(
                S.ENCOUNTER_OBSERVATIONS,
                {
                    "encounter_id": eid,
                    "kind": "pulse_bp",
                    "revision": rev + 1,
                    "data": data,
                    **out,
                    "note_text": note_text,
                    "patient_id": enc.get("patient_id"),
                    "examiner_id": repo.uid,
                    "examiner_name": repo.user.get("name"),
                    "source": "measured",
                    **stamp(enc),
                },
            )
        except DuplicateKeyError:
            raise HTTPException(409, "Saved elsewhere at the same time — reload")
        if out["calculations"]["flags"]:
            await repo.audit(
                "pulse_bp_flags",
                S.ENCOUNTER_OBSERVATIONS,
                saved["id"],
                {"encounter_id": eid, "flag_count": len(out["calculations"]["flags"])},
            )
        await touch(repo, enc)
        return saved

    # ---------- examination findings ----------
    @r.post("/encounters/{eid}/findings", status_code=201)
    @guard
    async def add_finding(eid: str, body: FindingIn, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        editable(enc)
        f = await repo.insert(
            S.ENCOUNTER_FINDINGS,
            {
                "encounter_id": eid,
                "category": "examination",
                "key": body.system,
                "state": None,
                "detail": body.text.strip(),
                "source": body.source,
                "status": "active",
                **stamp(enc),
            },
        )
        await touch(repo, enc)
        return f

    @r.get("/encounters/{eid}/findings")
    @guard
    async def list_findings(eid: str, repo: ClinicalRepo = Depends(repo_dep)):
        await get_enc(repo, eid)
        return {
            "findings": await repo.find(
                S.ENCOUNTER_FINDINGS, {"encounter_id": eid, "category": "examination"}, 1000, sort=[("created_at", -1)]
            )
        }

    @r.post("/encounters/{eid}/findings/{fid}/retract")
    @guard
    async def retract_finding(eid: str, fid: str, body: RetractIn, repo: ClinicalRepo = Depends(repo_dep)):
        return await _retract(repo, S.ENCOUNTER_FINDINGS, eid, fid, body.reason)

    # ---------- additional history ----------
    @r.get("/encounters/{eid}/additional-history")
    @guard
    async def get_additional(eid: str, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        entries = await repo.find(S.ENCOUNTER_HISTORY_ENTRIES, {"encounter_id": eid}, 1000, sort=[("created_at", -1)])
        record = {"allergies": [], "medications": []}
        if enc.get("patient_id"):
            p = await db.patients.find_one({"id": enc["patient_id"], "owner_id": repo.uid}, {"_id": 0, "allergies": 1})
            record["allergies"] = [{"ref": f"allergy:{a}", "text": a} for a in (p or {}).get("allergies") or []]
            meds = await db.patient_medications.find(
                {"patient_id": enc["patient_id"], "owner_id": repo.uid, "deleted_at": None}, {"_id": 0}
            ).to_list(200)
            record["medications"] = [
                {
                    "ref": f"med:{m['id']}",
                    "text": " ".join(
                        str(x)
                        for x in [m.get("generic_name") or m.get("brand_name"), m.get("strength"), m.get("frequency")]
                        if x
                    ),
                }
                for m in meds
            ]
        return {
            "entries": entries,
            "patient_record": record,
            "patient_record_note": "Historical patient-record data — NOT confirmed in this encounter "
            "until the clinician confirms it.",
        }

    @r.post("/encounters/{eid}/additional-history", status_code=201)
    @guard
    async def add_additional(eid: str, body: HistoryEntryIn, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        editable(enc)
        if body.state == "positive" and not (body.text or "").strip():
            raise HTTPException(422, "Describe the positive history item")
        if body.source == "patient_record_confirmed" and not body.patient_record_ref:
            raise HTTPException(422, "patient_record_ref is required when confirming a record item")
        e = await repo.insert(
            S.ENCOUNTER_HISTORY_ENTRIES,
            {
                "encounter_id": eid,
                "domain": body.domain,
                "state": body.state,
                "text": (body.text or "").strip() or None,
                "source": body.source,
                "patient_record_ref": body.patient_record_ref,
                "status": "active",
                "entered_by": repo.uid,
                **stamp(enc),
            },
        )
        await touch(repo, enc)
        return e

    @r.post("/encounters/{eid}/additional-history/{hid}/retract")
    @guard
    async def retract_additional(eid: str, hid: str, body: RetractIn, repo: ClinicalRepo = Depends(repo_dep)):
        return await _retract(repo, S.ENCOUNTER_HISTORY_ENTRIES, eid, hid, body.reason)

    # ---------- history summary ----------
    def ai_flags(text: str, st: dict) -> List[str]:
        flags = [f"contains interpretive phrase '{m.group(0)}'" for m in DIAG_PHRASES.finditer(text)]
        low = text.lower()
        for c in st["complaints"]:
            for u in c["unknown_or_unassessed"] + c["no_response"]:
                q = u["question"].lower().split(" (")[0]
                if re.search(rf"\b(no|denies|denied|without|absent)\b[^.]{{0,40}}{re.escape(q)}", low):
                    flags.append(f"may state '{u['question']}' as negative but it is not a recorded negative")
        return sorted(set(flags))

    HPI_SYSTEM = (
        "You are a clinical DOCUMENTATION assistant. Write the History of Presenting Illness as concise "
        "clinical prose using ONLY the JSON facts provided. STRICT RULES: (1) Never add any symptom, value, "
        "duration or detail not in the facts. (2) Only items under relevant_negatives may be written as "
        "denied/absent. Items under unknown_or_unassessed or no_response must NEVER be written as absent — "
        "either say they were not assessed/unknown or omit them. (3) No diagnosis, differential, "
        "interpretation, likelihood, investigation or treatment advice. (4) Plain text, third person, "
        "no headings, under 180 words. (5) [removed] stands for a deleted identifier: leave it out, never guess it."
    )

    @r.post("/encounters/{eid}/history-summary", status_code=201)
    @guard
    async def make_summary(eid: str, body: SummaryIn, repo: ClinicalRepo = Depends(repo_dep)):
        enc = await get_enc(repo, eid)
        editable(enc)
        st = await structured_summary(repo, engine, enc)
        hpi_det = deterministic_hpi(st)
        ai_text, ai_err, flags = None, None, []
        if body.use_ai:
            rate_limit(repo.uid, "summary_ai", 10)
            facts = {
                "complaints": [
                    {
                        k: c[k]
                        for k in (
                            "complaint",
                            "relevant_positives",
                            "relevant_negatives",
                            "unknown_or_unassessed",
                            "no_response",
                        )
                    }
                    for c in st["complaints"]
                ],
                "free_text_complaints": st["free_text_complaints"],
            }
            try:
                patient = await repo.db.patients.find_one(
                    {"id": enc.get("patient_id"), "owner_id": repo.uid}, {"_id": 0}
                )
                # ensure_ascii would hide names in Indian scripts from the redaction
                text = redact(json.dumps(facts, default=str, ensure_ascii=False), patient)
                ai_text = (await ai_generate(HPI_SYSTEM, "FACTS:\n" + text)).strip()
                flags = ai_flags(ai_text, st)
            except Exception:
                ai_err = "AI draft unavailable — deterministic summary shown"
            # The model call can take minutes; the encounter may have been completed or removed meanwhile.
            enc = await get_enc(repo, eid)
            editable(enc)
        prev = await repo.find(S.HISTORY_SUMMARIES, {"encounter_id": eid}, 1, sort=[("version", -1)])
        version = (prev[0]["version"] + 1) if prev else 1
        resp_ids = sorted(v["id"] for c in await checklists_for(repo, engine, enc) for v in c["responses"].values())
        try:
            return await repo.insert(
                S.HISTORY_SUMMARIES,
                {
                    "encounter_id": eid,
                    "version": version,
                    "kind": "generated",
                    "structured": st,
                    "hpi_deterministic": hpi_det,
                    "hpi_ai_text": ai_text,
                    "ai_generated": bool(ai_text),
                    "ai_label": "AI-generated draft — verify against the structured responses" if ai_text else None,
                    "ai_model": LLM_MODEL if ai_text else None,
                    "ai_review_flags": flags,
                    "ai_error": ai_err,
                    "clinician_text": None,
                    "status": "draft",
                    "source_response_ids": resp_ids,
                    "entered_by": repo.uid,
                    **stamp(enc),
                },
            )
        except DuplicateKeyError:
            raise HTTPException(409, "Another summary was generated at the same time — reload")

    @r.get("/encounters/{eid}/history-summary")
    @guard
    async def get_summary(eid: str, repo: ClinicalRepo = Depends(repo_dep)):
        await get_enc(repo, eid)
        rows = await repo.find(S.HISTORY_SUMMARIES, {"encounter_id": eid}, 50, sort=[("version", -1)])
        return {
            "latest": rows[0] if rows else None,
            "versions": [{"version": x["version"], "kind": x["kind"], "created_at": x["created_at"]} for x in rows],
        }

    @r.post("/encounters/{eid}/history-summary/edit", status_code=201)
    @guard
    async def edit_summary(eid: str, body: SummaryEditIn, repo: ClinicalRepo = Depends(repo_dep)):
        """Clinician edit = NEW immutable version; AI text and source data are preserved."""
        enc = await get_enc(repo, eid)
        editable(enc)
        prev = await repo.find(S.HISTORY_SUMMARIES, {"encounter_id": eid}, 1, sort=[("version", -1)])
        if not prev:
            raise HTTPException(404, "Generate a summary first")
        base = prev[0]
        if body.expected_version is not None and body.expected_version != base["version"]:
            raise HTTPException(409, f"Summary changed (now version {base['version']}); reload first")
        current_text = base.get("clinician_text") or base.get("hpi_ai_text") or base.get("hpi_deterministic")
        if body.clinician_text.strip() == (current_text or "").strip():
            return {**base, "unchanged": True}
        keep = {
            k: base.get(k)
            for k in (
                "structured",
                "hpi_deterministic",
                "hpi_ai_text",
                "ai_generated",
                "ai_label",
                "ai_model",
                "ai_review_flags",
                "source_response_ids",
            )
        }
        try:
            doc = await repo.insert(
                S.HISTORY_SUMMARIES,
                {
                    **keep,
                    "encounter_id": eid,
                    "version": base["version"] + 1,
                    "kind": "clinician_edited",
                    "based_on_version": base["version"],
                    "clinician_text": body.clinician_text.strip(),
                    "status": "clinician_reviewed",
                    "entered_by": repo.uid,
                    **stamp(enc),
                },
            )
        except DuplicateKeyError:
            raise HTTPException(409, "Summary edited elsewhere at the same time — reload")
        await repo.audit(
            "history_summary_edited", S.HISTORY_SUMMARIES, doc["id"], {"encounter_id": eid, "version": doc["version"]}
        )
        return doc

    return r
