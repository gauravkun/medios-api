"""Guideline API: hospitals (organisations), ICMR chief logic, hospital guideline comparison & overlay.

/api/clinical/orgs/*        create / join a hospital (invite code), members
/api/clinical/guidelines/*  chief (ICMR) logic, hospital documents, differences, effective logic
Decision support only — shows what the guidelines say with page citations; the doctor decides.
"""

from __future__ import annotations
import asyncio
import logging
import re
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

import requests
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import guideline_logic as GL, knowledge_ingest as KI, schema as S
from .access import ClinicalRepo

log = logging.getLogger("guidelines")
ORGS, LOGIC, DIFFS, JOBS = "organizations", "guideline_logic", "guideline_diffs", "guideline_jobs"
ICMR_KEY = "icmr_amr_2019"
ICMR_URL = "https://www.icmr.gov.in/icmrobject/custom_data/pdf/resource-guidelines/Treatment_Guidelines_2019_Final.pdf"
ICMR_SOURCE = {
    "key": ICMR_KEY,
    "title": "Treatment Guidelines for Antimicrobial Use in Common Syndromes",
    "publisher": "Indian Council of Medical Research",
    "authors": "",
    "source_type": "government_guidance",
    "published_date": "2019",
    "edition": "2nd edition (2019)",
    "jurisdiction": "India",
    "reference": ICMR_URL,
    "licence": "Public government publication",
    "permitted_use": "Clinical reference with citation",
    "last_verified": None,
}
_GOV = {
    "source_type": "government_guidance",
    "jurisdiction": "India",
    "authors": "",
    "licence": "Public government publication",
    "permitted_use": "Clinical reference with citation",
    "last_verified": None,
}
_NCVBDC = "National Center for Vector Borne Diseases Control (NCVBDC), MoHFW"
# Chief (national) guidelines. Each syndrome's chief is set in guideline_logic.SYNDROMES ('chief', default ICMR).
CHIEFS: Dict[str, Dict[str, Any]] = {
    ICMR_KEY: {
        "label": "ICMR",
        "source": ICMR_SOURCE,
        "url": ICMR_URL,
        "filename": "icmr_treatment_guidelines_2019.pdf",
        "doc_title": "ICMR Treatment Guidelines for Antimicrobial Use in Common Syndromes 2019",
        "year": "2019",
        "presentations": ["fever", "breathlessness"],
    },
    "ntep_modules_2020": {
        "label": "NTEP",
        "url": "https://tbcindia.mohfw.gov.in/wp-content/uploads/2023/05/NTEPTrainingModules1to4.pdf",
        "filename": "ntep_training_modules_1_4_2020.pdf",
        "year": "2020",
        "presentations": ["fever", "cough", "breathlessness"],
        "doc_title": "NTEP Training Modules (1-4) for Programme Managers and Medical Officers 2020",
        "source": {
            **_GOV,
            "title": "Training Modules (1-4) for Programme Managers and Medical Officers",
            "publisher": "Central TB Division, MoHFW (National TB Elimination Programme)",
            "published_date": "2020-07",
            "edition": "July 2020",
        },
    },
    "ncvbdc_chikungunya_2023": {
        "label": "NCVBDC",
        "url": "https://ncvbdc.mohfw.gov.in/Doc/National-Guidelines-for-Clinical-Management-of-Chikungunya-Fever-2023.pdf",
        "filename": "ncvbdc_chikungunya_2023.pdf",
        "year": "2023",
        "presentations": ["fever"],
        "doc_title": "National Guidelines for Clinical Management of Chikungunya Fever 2023",
        "source": {
            **_GOV,
            "title": "National Guidelines for Clinical Management of Chikungunya Fever",
            "publisher": _NCVBDC,
            "published_date": "2023",
            "edition": "2023",
        },
    },
    "ncvbdc_aes_je": {
        "label": "NCVBDC",
        "url": "https://ncvbdc.mohfw.gov.in/WriteReadData/l892s/Revised_guidelines_on_AES_JE.pdf",
        "filename": "ncvbdc_aes_je_guidelines.pdf",
        "year": "2009",
        "presentations": ["fever", "headache"],
        "doc_title": "Guidelines: Clinical Management of Acute Encephalitis Syndrome including Japanese Encephalitis",
        "source": {
            **_GOV,
            "title": "Clinical Management of Acute Encephalitis Syndrome including Japanese Encephalitis",
            "publisher": _NCVBDC,
            "published_date": "2009",
            "edition": "Revised",
        },
    },
    "ncvbdc_kala_azar_2015": {
        "label": "NCVBDC",
        "url": "https://ncvbdc.mohfw.gov.in/Doc/opertional-guideline-KA-2015.pdf",
        "filename": "ncvbdc_kala_azar_2015.pdf",
        "year": "2015",
        "presentations": ["fever"],
        "doc_title": "Operational Guidelines on Kala-azar (Visceral Leishmaniasis) Elimination in India 2015",
        "source": {
            **_GOV,
            "title": "Operational Guidelines on Kala-azar (Visceral Leishmaniasis) Elimination in India",
            "publisher": _NCVBDC,
            "published_date": "2015",
            "edition": "2015",
        },
    },
    "ncvbdc_elf_2024": {
        "label": "NCVBDC",
        "url": "https://ncvbdc.mohfw.gov.in/Doc/Guidelines/Fil/ELF-Guideline-2024.pdf",
        "filename": "ncvbdc_elf_2024.pdf",
        "year": "2024",
        "presentations": ["fever"],
        "doc_title": "Revised Guideline on Elimination of Lymphatic Filariasis 2024",
        "source": {
            **_GOV,
            "title": "Revised Guideline on Elimination of Lymphatic Filariasis",
            "publisher": _NCVBDC,
            "published_date": "2024",
            "edition": "2024",
        },
    },
}
for _k, _v in CHIEFS.items():
    _v["source"] = {**_v["source"], "key": _k, "reference": _v["url"]}
OFFICIAL_MAX_BYTES = (
    40 * 1024 * 1024
)  # official government downloads (fixed URLs above) may exceed the 20 MB user-upload limit


def chief_label(key: str) -> str:
    return CHIEFS[GL.chief_of(key)]["label"] if key in GL.SYNDROMES else "ICMR"


def _iso():
    return datetime.now(timezone.utc).isoformat()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class OrgIn(Strict):
    name: str = Field(min_length=2, max_length=120)


class JoinIn(Strict):
    code: str = Field(min_length=4, max_length=20)


class GenIn(Strict):
    syndromes: Optional[List[str]] = None


class BootIn(Strict):
    source_key: str = ICMR_KEY


class CompareIn(Strict):
    document_id: str
    syndromes: Optional[List[str]] = None


class DecideIn(Strict):
    item_id: str
    decision: str = Field(pattern="^(accepted|rejected|pending)$")
    note: str = Field(default="", max_length=1000)


class ReviewIn(Strict):
    comment: str = Field(default="", max_length=2000)


def build_guideline_router(
    db,
    get_current_user: Callable,
    is_admin: Callable,
    ai: Callable,
    put_object: Callable,
    schedule_processing: Callable,
) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-guidelines"])
    tasks: set = set()

    def bg(coro):
        t = asyncio.create_task(coro)
        tasks.add(t)
        t.add_done_callback(tasks.discard)

    async def me(user: dict = Depends(get_current_user)) -> dict:
        org = await db[ORGS].find_one({"id": user.get("org_id")}, {"_id": 0}) if user.get("org_id") else None
        admin = is_admin(user)
        return {
            "user": user,
            "uid": user["user_id"],
            "admin": admin,
            "reviewer": admin or bool(user.get("knowledge_reviewer")),
            "org": org,
            "org_admin": bool(org and user["user_id"] in org.get("admins", [])),
            "repo": ClinicalRepo(db, user, True),
        }

    def need(cond: bool, msg: str):
        if not cond:
            raise HTTPException(403, msg)

    # ---------------- organisations ----------------
    @r.post("/orgs", status_code=201)
    async def create_org(body: OrgIn, c: dict = Depends(me)):
        if c["org"]:
            raise HTTPException(409, "You already belong to a hospital")
        org = {
            "id": str(uuid.uuid4()),
            "name": body.name,
            "invite_code": secrets.token_hex(3).upper(),
            "admins": [c["uid"]],
            "created_by": c["uid"],
            "created_at": _iso(),
        }
        await db[ORGS].insert_one(dict(org))
        await db.users.update_one({"user_id": c["uid"]}, {"$set": {"org_id": org["id"]}})
        await c["repo"].audit("org_created", ORGS, org["id"], {"name": body.name})
        return org

    @r.post("/orgs/join")
    async def join_org(body: JoinIn, c: dict = Depends(me)):
        if c["org"]:
            raise HTTPException(409, "You already belong to a hospital")
        org = await db[ORGS].find_one({"invite_code": body.code.upper()}, {"_id": 0})
        if not org:
            raise HTTPException(404, "Invalid invite code")
        await db.users.update_one({"user_id": c["uid"]}, {"$set": {"org_id": org["id"]}})
        await c["repo"].audit("org_joined", ORGS, org["id"], {})
        return {"id": org["id"], "name": org["name"]}

    @r.get("/orgs/me")
    async def my_org(c: dict = Depends(me)):
        org = c["org"]
        if not org:
            return {"org": None}
        members = await db.users.find({"org_id": org["id"]}, {"_id": 0, "user_id": 1, "name": 1, "email": 1}).to_list(
            500
        )
        if not c["org_admin"]:
            org = {k: v for k, v in org.items() if k != "invite_code"}
        return {
            "org": org,
            "is_org_admin": c["org_admin"],
            "members": [{**m, "is_org_admin": m["user_id"] in org.get("admins", [])} for m in members],
        }

    # ---------------- helpers ----------------
    async def page_texts(doc_id: str) -> Dict[int, str]:
        pages: Dict[int, List[str]] = {}
        async for ch in (
            db[S.KNOWLEDGE_CHUNKS]
            .find({"document_id": doc_id}, {"_id": 0, "page_start": 1, "text": 1})
            .sort("chunk_index", 1)
        ):
            pages.setdefault(ch["page_start"], []).append(ch["text"])
        return {p: "\n".join(t) for p, t in pages.items()}

    async def chief_doc(source_key: str = ICMR_KEY) -> Optional[dict]:
        return await db[S.KNOWLEDGE_DOCUMENTS].find_one(
            {"source_key": source_key, "status": {"$nin": ["rejected", "archived"]}, "org_id": None},
            {"_id": 0, "storage_path": 0},
            sort=[("created_at", -1)],
        )

    def doc_brief(doc: Optional[dict]) -> Optional[dict]:
        return (
            {k: doc.get(k) for k in ("id", "title", "status", "processing_status", "extraction", "error")}
            if doc
            else None
        )

    async def latest(scope_q: dict, key: str, approved_only: bool) -> Optional[dict]:
        q = {
            **scope_q,
            "syndrome_key": key,
            "status": "approved" if approved_only else {"$nin": ["rejected", "superseded", "archived"]},
        }
        return await db[LOGIC].find_one(q, {"_id": 0}, sort=[("version", -1)])

    async def job(kind: str, c: dict, extra: dict) -> dict:
        j = {
            "id": str(uuid.uuid4()),
            "kind": kind,
            "status": "running",
            "created_by": c["uid"],
            "created_at": _iso(),
            "progress": [],
            **extra,
        }
        await db[JOBS].insert_one(dict(j))
        return j

    async def job_step(jid: str, step: dict, done: bool = False, error: Optional[str] = None):
        upd: Dict[str, Any] = {"$push": {"progress": step}} if step else {}
        if done or error:
            upd.setdefault("$set", {})["status"] = "failed" if error else "done"
            if error:
                upd["$set"]["error"] = error
            upd["$set"]["finished_at"] = _iso()
        if upd:
            await db[JOBS].update_one({"id": jid}, upd)

    @r.get("/guidelines/jobs/{jid}")
    async def get_job(jid: str, c: dict = Depends(me)):
        j = await db[JOBS].find_one({"id": jid}, {"_id": 0})
        if (
            not j
            or (j.get("org_id") and (not c["org"] or c["org"]["id"] != j["org_id"]))
            or (not j.get("org_id") and not c["reviewer"])
        ):
            raise HTTPException(404, "Job not found")
        return j

    # ---------------- chief (ICMR) ----------------
    @r.get("/guidelines/chief/sources")
    async def chief_sources(c: dict = Depends(me)):
        out = []
        for key, ch in CHIEFS.items():
            out.append(
                {
                    "key": key,
                    "label": ch["label"],
                    "title": ch["source"]["title"],
                    "publisher": ch["source"]["publisher"],
                    "year": ch["year"],
                    "url": ch["url"],
                    "syndromes": [k for k in GL.SYNDROMES if GL.chief_of(k) == key],
                    "document": doc_brief(await chief_doc(key)),
                }
            )
        return {"items": out}

    @r.post("/guidelines/chief/bootstrap")
    async def bootstrap(body: Optional[BootIn] = None, c: dict = Depends(me)):
        """Register a national chief source and ingest its official PDF (downloaded from the government website)."""
        need(c["reviewer"], "Knowledge reviewer or administrator permission required")
        key = (body or BootIn()).source_key
        if key not in CHIEFS:
            raise HTTPException(422, f"Unknown chief guideline '{key}'")
        ch = CHIEFS[key]
        if not await db[S.EVIDENCE_SOURCES].find_one({"key": key}):
            await db[S.EVIDENCE_SOURCES].insert_one(
                {
                    **ch["source"],
                    "id": str(uuid.uuid4()),
                    "version": 1,
                    "status": "awaiting_review",
                    "created_by": c["uid"],
                    "created_by_kind": "human",
                    "created_at": _iso(),
                    "review_history": [{"action": "created", "by": c["uid"], "at": _iso()}],
                    "previous_version_id": None,
                    "change_summary": [],
                    "evidence": [],
                    "verification_note": f"Official PDF downloaded from {ch['url'].split('/')[2]}",
                }
            )
        existing = await chief_doc(key)
        if existing:
            return {
                "document_id": existing["id"],
                "status": existing["status"],
                "processing_status": existing["processing_status"],
                "existing": True,
            }
        try:
            resp = await asyncio.to_thread(
                requests.get, ch["url"], timeout=180, headers={"User-Agent": "Mozilla/5.0 MediOS"}
            )
            resp.raise_for_status()
            data = resp.content
            ext, mime = KI.validate_file(ch["filename"], data, OFFICIAL_MAX_BYTES)
        except Exception as ex:
            raise HTTPException(502, f"Could not download the {ch['label']} PDF ({type(ex).__name__}: {str(ex)[:120]})")
        src = await db[S.EVIDENCE_SOURCES].find_one({"key": key}, {"_id": 0}, sort=[("version", -1)])
        did = str(uuid.uuid4())
        path = f"medios/knowledge/{did}{ext}"
        await asyncio.to_thread(put_object, path, data, mime)
        await db[S.KNOWLEDGE_DOCUMENTS].insert_one(
            {
                "id": did,
                "source_id": src["id"],
                "source_key": key,
                "title": ch["doc_title"],
                "filename": ch["filename"],
                "ext": ext,
                "mime": mime,
                "size": len(data),
                "sha256": KI.sha256(data),
                "storage_path": path,
                "status": "processing",
                "processing_status": "processing",
                "document_version": ch["year"],
                "version": 1,
                "specialties": ["general_medicine"],
                "presentations": ch["presentations"],
                "org_id": None,
                "chief": True,
                "created_by": c["uid"],
                "created_by_name": c["user"].get("name"),
                "created_at": _iso(),
                "review_history": [{"action": "downloaded_official", "by": c["uid"], "at": _iso(), "url": ch["url"]}],
            }
        )
        schedule_processing(did)
        return {"document_id": did, "status": "processing", "processing_status": "processing", "existing": False}

    async def run_generate(jid: str, c: dict, docs: Dict[str, dict], keys: List[str]):
        try:
            cache: Dict[str, Dict[int, str]] = {}
            for k in keys:
                spec = GL.SYNDROMES[k]
                skey = GL.chief_of(k)
                doc, label = docs[skey], CHIEFS[skey]["label"]
                if skey not in cache:
                    cache[skey] = await page_texts(doc["id"])
                pages = cache[skey]
                nums = GL.pick_pages(pages, spec["kw"], spec.get("icmr_pages"))
                if not nums:
                    await job_step(jid, {"syndrome": k, "result": f"not covered by {label} document"})
                    continue
                try:
                    ex = await GL.extract(ai, k, pages, nums, doc["title"])
                except Exception as e:
                    await job_step(jid, {"syndrome": k, "result": f"AI extraction failed: {type(e).__name__}"})
                    continue
                if not any(ex["fields"].values()):
                    await job_step(
                        jid,
                        {
                            "syndrome": k,
                            "result": f"not covered by {label} document (no verifiable items)",
                            "dropped_unverified": ex["dropped_unverified"],
                        },
                    )
                    continue
                prev = await db[LOGIC].find_one(
                    {"scope": "chief", "syndrome_key": k}, {"_id": 0}, sort=[("version", -1)]
                )
                rec = {
                    "id": str(uuid.uuid4()),
                    "scope": "chief",
                    "org_id": None,
                    "syndrome_key": k,
                    "title": spec["title"],
                    "presentations": spec["presentations"],
                    "version": (prev["version"] + 1) if prev else 1,
                    "status": "awaiting_review",
                    "fields": ex["fields"],
                    "covered": ex["covered"],
                    "pages_used": ex["pages_used"],
                    "dropped_unverified": ex["dropped_unverified"],
                    "source_key": skey,
                    "source_label": label,
                    "source_id": doc["source_id"],
                    "document_id": doc["id"],
                    "document_title": doc["title"],
                    "created_by": c["uid"],
                    "created_by_kind": "ai_extracted",
                    "created_at": _iso(),
                    "previous_version_id": prev["id"] if prev else None,
                    "review_history": [{"action": "ai_extracted", "at": _iso(), "pages": ex["pages_used"]}],
                }
                await db[LOGIC].insert_one(dict(rec))
                await job_step(
                    jid,
                    {
                        "syndrome": k,
                        "result": "extracted",
                        "items": sum(len(v) for v in ex["fields"].values()),
                        "dropped_unverified": ex["dropped_unverified"],
                        "logic_id": rec["id"],
                    },
                )
            await job_step(jid, {}, done=True)
        except Exception as e:
            log.exception("chief generate failed")
            await job_step(jid, {}, error=str(e)[:300])

    @r.post("/guidelines/chief/generate")
    async def generate_chief(body: GenIn, c: dict = Depends(me)):
        need(c["reviewer"], "Knowledge reviewer or administrator permission required")
        bad = [k for k in (body.syndromes or []) if k not in GL.SYNDROMES]
        if bad:
            raise HTTPException(422, f"Unknown syndromes: {bad}")
        docs: Dict[str, dict] = {}
        for skey in {GL.chief_of(k) for k in (body.syndromes or GL.SYNDROMES)}:
            d = await chief_doc(skey)
            if d and d["processing_status"] in ("extracted", "indexed"):
                docs[skey] = d
        keys = [k for k in (body.syndromes or GL.SYNDROMES) if GL.chief_of(k) in docs]
        if not keys or (body.syndromes and len(keys) < len(body.syndromes)):
            raise HTTPException(
                409, "The chief guideline document is not ingested yet (download it first and wait for extraction)"
            )
        j = await job("chief_generate", c, {"document_ids": [d["id"] for d in docs.values()], "syndromes": keys})
        bg(run_generate(j["id"], c, docs, keys))
        return j

    @r.post("/guidelines/chief/approve-all")
    async def approve_all_chief(body: ReviewIn, c: dict = Depends(me)):
        """Bulk approval on the owner's instruction: latest awaiting-review chief logic per syndrome."""
        need(c["reviewer"], "Knowledge reviewer or administrator permission required")
        done, skipped = [], []
        for k in GL.SYNDROMES:
            rec = await db[LOGIC].find_one(
                {"scope": "chief", "syndrome_key": k, "status": "awaiting_review"}, {"_id": 0}, sort=[("version", -1)]
            )
            if not rec:
                continue
            if rec.get("created_by") == c["uid"] and not c["admin"]:
                skipped.append(k)
                continue
            await approve_logic(
                rec["id"], ReviewIn(comment=body.comment or "Bulk approved on the account owner's instruction"), c
            )
            done.append(k)
        return {"approved": done, "skipped_own": skipped}

    @r.post("/guidelines/logic/{lid}/approve")
    async def approve_logic(lid: str, body: ReviewIn, c: dict = Depends(me)):
        rec = await db[LOGIC].find_one({"id": lid}, {"_id": 0})
        if not rec or rec["scope"] != "chief":
            raise HTTPException(404, "Chief logic not found")
        need(c["reviewer"], "Knowledge reviewer or administrator permission required")
        if rec["status"] != "awaiting_review":
            raise HTTPException(409, "Only logic awaiting review can be approved")
        if rec.get("created_by") == c["uid"] and not c["admin"]:
            raise HTTPException(
                403, "Reviewers cannot approve logic they generated — another reviewer or the admin must approve"
            )
        await db[LOGIC].update_many(
            {"scope": "chief", "syndrome_key": rec["syndrome_key"], "status": "approved"},
            {"$set": {"status": "superseded", "superseded_by": lid}},
        )
        await db[LOGIC].update_one(
            {"id": lid},
            {
                "$set": {
                    "status": "approved",
                    "approved_by": c["uid"],
                    "approved_by_name": c["user"].get("name"),
                    "approved_at": _iso(),
                    "approved_by_kind": "human",
                },
                "$push": {
                    "review_history": {"action": "approved", "by": c["uid"], "at": _iso(), "comment": body.comment}
                },
            },
        )
        await c["repo"].audit("guideline_logic_approved", LOGIC, lid, {"syndrome": rec["syndrome_key"]})
        return {"id": lid, "status": "approved"}

    @r.post("/guidelines/logic/{lid}/reject")
    async def reject_logic(lid: str, body: ReviewIn, c: dict = Depends(me)):
        need(c["reviewer"], "Knowledge reviewer or administrator permission required")
        if len(body.comment) < 3:
            raise HTTPException(422, "A rejection reason is required")
        res = await db[LOGIC].update_one(
            {"id": lid, "scope": "chief", "status": "awaiting_review"},
            {
                "$set": {"status": "rejected", "rejection_reason": body.comment},
                "$push": {
                    "review_history": {"action": "rejected", "by": c["uid"], "at": _iso(), "comment": body.comment}
                },
            },
        )
        if not res.modified_count:
            raise HTTPException(409, "Only logic awaiting review can be rejected")
        return {"id": lid, "status": "rejected"}

    # ---------------- overview / effective logic ----------------
    @r.get("/guidelines")
    async def overview(c: dict = Depends(me)):
        doc = await chief_doc()
        org_id = c["org"]["id"] if c["org"] else None
        items = []
        for k, spec in GL.SYNDROMES.items():
            chief = await latest({"scope": "chief"}, k, approved_only=not c["reviewer"])
            org = await latest({"scope": "org", "org_id": org_id}, k, True) if org_id else None
            open_diffs = (
                await db[DIFFS].count_documents({"org_id": org_id, "syndrome_key": k, "status": "open"})
                if org_id
                else 0
            )
            items.append(
                {
                    "key": k,
                    "title": spec["title"],
                    "presentations": spec["presentations"],
                    "chief_label": chief_label(k),
                    "chief_source_key": GL.chief_of(k),
                    "chief": {k2: chief.get(k2) for k2 in ("id", "status", "version", "covered")} if chief else None,
                    "hospital": {k2: org.get(k2) for k2 in ("id", "version", "approved_at")} if org else None,
                    "open_differences": open_diffs,
                }
            )
        return {
            "items": items,
            "icmr_document": doc_brief(doc),
            "org": {"id": c["org"]["id"], "name": c["org"]["name"]} if c["org"] else None,
            "is_org_admin": c["org_admin"],
            "can_review": c["reviewer"],
            "chest_pain_note": "The ICMR antimicrobial guideline does not cover non-infective chest pain; chest-pain logic comes only from pneumonia here.",
        }

    @r.get("/guidelines/{key}")
    async def syndrome(key: str, c: dict = Depends(me)):
        if key not in GL.SYNDROMES:
            raise HTTPException(404, "Unknown syndrome")
        chief = await latest({"scope": "chief"}, key, approved_only=not c["reviewer"])
        org_id = c["org"]["id"] if c["org"] else None
        org = await latest({"scope": "org", "org_id": org_id}, key, True) if org_id else None
        diffs = (
            await db[DIFFS]
            .find(
                {"org_id": org_id, "syndrome_key": key, "status": {"$nin": ["replaced", "no_differences"]}}, {"_id": 0}
            )
            .sort("created_at", -1)
            .to_list(20)
            if org_id
            else []
        )
        eff = org or (chief if chief and chief["status"] == "approved" else None)
        appr = await latest({"scope": "chief"}, key, True)
        outdated = bool(org and appr and appr["version"] > org.get("based_on_chief_version", 0))
        return {
            "key": key,
            "title": GL.SYNDROMES[key]["title"],
            "field_labels": GL.FIELDS,
            "chief": chief,
            "hospital": org,
            "chief_label": chief_label(key),
            "chief_source": CHIEFS[GL.chief_of(key)]["source"]["title"],
            "effective": eff,
            "effective_scope": "hospital" if org else ("icmr" if eff else None),
            "differences": diffs,
            "hospital_outdated": outdated,
            "decision_support_note": "Guideline text with page citations — the treating doctor decides. Nothing is prescribed automatically.",
        }

    # ---------------- hospital guideline documents ----------------
    @r.post("/guidelines/hospital/documents", status_code=201)
    async def upload_hospital(file: UploadFile = File(...), title: str = Form(""), c: dict = Depends(me)):
        need(c["org_admin"], "Only a hospital admin can upload the hospital's guidelines")
        data = await file.read(KI.MAX_BYTES + 1)
        try:
            ext, mime = KI.validate_file(file.filename or "", data)
        except KI.IngestError as ex:
            raise HTTPException(415 if "Unsupported" in str(ex) else 413 if "too large" in str(ex) else 422, str(ex))
        org = c["org"]
        digest = KI.sha256(data)
        if await db[S.KNOWLEDGE_DOCUMENTS].find_one(
            {"sha256": digest, "org_id": org["id"], "status": {"$ne": "archived"}}
        ):
            raise HTTPException(409, "This file is already uploaded for your hospital")
        skey = f"org_{org['id'][:8]}_{re.sub(r'[^a-z0-9]+', '_', (title or file.filename or 'guideline').lower())[:40]}".strip(
            "_"
        )
        src = await db[S.EVIDENCE_SOURCES].find_one({"key": skey}, {"_id": 0})
        if not src:
            src = {
                "id": str(uuid.uuid4()),
                "key": skey,
                "title": (title or file.filename)[:300],
                "publisher": org["name"],
                "authors": "",
                "source_type": "institutional_protocol",
                "published_date": datetime.now().strftime("%Y"),
                "edition": "",
                "jurisdiction": "India",
                "reference": f"Uploaded by {org['name']}",
                "licence": "Hospital internal",
                "permitted_use": f"{org['name']} only",
                "last_verified": None,
                "version": 1,
                "status": "approved",
                "org_id": org["id"],
                "created_by": c["uid"],
                "created_by_kind": "human",
                "created_at": _iso(),
                "evidence": [],
                "review_history": [],
                "previous_version_id": None,
                "change_summary": [],
                "verification_note": "Hospital's own guideline (scoped to the hospital)",
            }
            await db[S.EVIDENCE_SOURCES].insert_one(dict(src))
        did = str(uuid.uuid4())
        path = f"medios/knowledge/org/{org['id']}/{did}{ext}"
        await asyncio.to_thread(put_object, path, data, mime)
        await db[S.KNOWLEDGE_DOCUMENTS].insert_one(
            {
                "id": did,
                "source_id": src["id"],
                "source_key": skey,
                "title": (title or file.filename)[:300],
                "filename": (file.filename or "")[:200],
                "ext": ext,
                "mime": mime,
                "size": len(data),
                "sha256": digest,
                "storage_path": path,
                "status": "processing",
                "processing_status": "processing",
                "document_version": "",
                "version": 1,
                "specialties": ["general_medicine"],
                "presentations": [],
                "org_id": org["id"],
                "created_by": c["uid"],
                "created_by_name": c["user"].get("name"),
                "created_at": _iso(),
                "review_history": [{"action": "uploaded", "by": c["uid"], "at": _iso()}],
            }
        )
        schedule_processing(did)
        await c["repo"].audit("hospital_guideline_uploaded", S.KNOWLEDGE_DOCUMENTS, did, {"org": org["id"]})
        return {"id": did, "title": (title or file.filename), "processing_status": "processing"}

    @r.get("/guidelines/hospital/documents")
    async def hospital_docs(c: dict = Depends(me)):
        if not c["org"]:
            return {"items": []}
        items = (
            await db[S.KNOWLEDGE_DOCUMENTS]
            .find({"org_id": c["org"]["id"]}, {"_id": 0, "storage_path": 0, "review_history": 0})
            .sort("created_at", -1)
            .to_list(100)
        )
        return {"items": items}

    async def run_compare(jid: str, c: dict, doc: dict, keys: List[str]):
        try:
            pages = await page_texts(doc["id"])
            for k in keys:
                spec = GL.SYNDROMES[k]
                chief = await latest({"scope": "chief"}, k, approved_only=False)
                if not chief:
                    await job_step(jid, {"syndrome": k, "result": f"no {chief_label(k)} logic yet"})
                    continue
                nums = GL.pick_pages(pages, spec["kw"])
                if not nums:
                    await job_step(jid, {"syndrome": k, "result": "not found in hospital guideline"})
                    continue
                try:
                    cmp = await GL.compare(ai, k, chief["fields"], pages, nums, doc["title"])
                except Exception as e:
                    await job_step(jid, {"syndrome": k, "result": f"AI comparison failed: {type(e).__name__}"})
                    continue
                items = [{**d, "id": str(uuid.uuid4()), "decision": "pending"} for d in cmp["differences"]]
                await db[DIFFS].update_many(
                    {"org_id": doc["org_id"], "syndrome_key": k, "status": "open"}, {"$set": {"status": "replaced"}}
                )
                ds = {
                    "id": str(uuid.uuid4()),
                    "org_id": doc["org_id"],
                    "syndrome_key": k,
                    "title": spec["title"],
                    "document_id": doc["id"],
                    "document_title": doc["title"],
                    "chief_logic_id": chief["id"],
                    "chief_version": chief["version"],
                    "chief_status": chief["status"],
                    "items": items,
                    "covered": cmp["covered"],
                    "pages_used": cmp["pages_used"],
                    "dropped_unverified": cmp["dropped_unverified"],
                    "status": "open" if items else "no_differences",
                    "created_by": c["uid"],
                    "created_by_kind": "ai_extracted",
                    "created_at": _iso(),
                }
                await db[DIFFS].insert_one(dict(ds))
                await job_step(
                    jid,
                    {
                        "syndrome": k,
                        "result": f"{len(items)} difference{'' if len(items) == 1 else 's'}",
                        "diff_id": ds["id"],
                    },
                )
            await job_step(jid, {}, done=True)
        except Exception as e:
            log.exception("compare failed")
            await job_step(jid, {}, error=str(e)[:300])

    @r.post("/guidelines/hospital/compare")
    async def compare(body: CompareIn, c: dict = Depends(me)):
        need(c["org_admin"], "Only a hospital admin can compare guidelines")
        doc = await db[S.KNOWLEDGE_DOCUMENTS].find_one(
            {"id": body.document_id, "org_id": c["org"]["id"]}, {"_id": 0, "storage_path": 0}
        )
        if not doc:
            raise HTTPException(404, "Hospital document not found")
        if doc["processing_status"] not in ("extracted", "indexed"):
            raise HTTPException(409, f"Document is {doc['processing_status']} — wait for extraction to finish")
        keys = body.syndromes or list(GL.SYNDROMES)
        j = await job("hospital_compare", c, {"org_id": c["org"]["id"], "document_id": doc["id"], "syndromes": keys})
        bg(run_compare(j["id"], c, doc, keys))
        return j

    async def get_diff(c: dict, did: str) -> dict:
        d = await db[DIFFS].find_one({"id": did}, {"_id": 0})
        if not d or not c["org"] or d["org_id"] != c["org"]["id"]:
            raise HTTPException(404, "Difference set not found")
        return d

    @r.get("/guidelines/differences/{did}")
    async def diff(did: str, c: dict = Depends(me)):
        d = await get_diff(c, did)
        d["field_labels"] = GL.FIELDS
        d["chief_label"] = chief_label(d["syndrome_key"]) if d["syndrome_key"] in GL.SYNDROMES else "ICMR"
        base = await db[LOGIC].find_one({"id": d["chief_logic_id"]}, {"_id": 0, "status": 1})
        d["chief_status"] = base["status"] if base else "missing"  # live status, not the status at comparison time
        return d

    @r.post("/guidelines/differences/{did}/decide")
    async def decide(did: str, body: DecideIn, c: dict = Depends(me)):
        need(c["org_admin"], "Only a hospital admin can accept or reject differences")
        d = await get_diff(c, did)
        if d["status"] != "open":
            raise HTTPException(409, "This difference set is closed")
        res = await db[DIFFS].update_one(
            {"id": did, "items.id": body.item_id},
            {
                "$set": {
                    "items.$.decision": body.decision,
                    "items.$.note": body.note,
                    "items.$.decided_by": c["uid"],
                    "items.$.decided_by_name": c["user"].get("name"),
                    "items.$.decided_at": _iso(),
                }
            },
        )
        if not res.matched_count:
            raise HTTPException(404, "Difference not found")
        return await diff(did, c)  # same enriched payload as GET (live chief_status + field_labels)

    @r.post("/guidelines/differences/{did}/apply")
    async def apply_diffs(did: str, c: dict = Depends(me)):
        need(c["org_admin"], "Only a hospital admin can change the hospital's logic")
        d = await get_diff(c, did)
        if d["status"] != "open":
            raise HTTPException(409, "This difference set is closed")
        if any(i["decision"] == "pending" for i in d["items"]):
            raise HTTPException(409, "Decide every difference (accept or reject) before applying")
        accepted = [i for i in d["items"] if i["decision"] == "accepted"]
        base = await db[LOGIC].find_one({"id": d["chief_logic_id"]}, {"_id": 0, "status": 1})
        if accepted and (not base or base["status"] != "approved"):
            raise HTTPException(
                409,
                f"The {chief_label(d['syndrome_key'])} logic this comparison is based on is not approved yet — approve it first",
            )
        result = {"id": did, "accepted": len(accepted), "rejected": len(d["items"]) - len(accepted)}
        if accepted:
            chief = await db[LOGIC].find_one({"id": d["chief_logic_id"]}, {"_id": 0})
            doc = await db[S.KNOWLEDGE_DOCUMENTS].find_one({"id": d["document_id"]}, {"_id": 0, "id": 1, "title": 1})
            prev = await db[LOGIC].find_one(
                {"scope": "org", "org_id": d["org_id"], "syndrome_key": d["syndrome_key"]},
                {"_id": 0},
                sort=[("version", -1)],
            )
            rec = {
                "id": str(uuid.uuid4()),
                "scope": "org",
                "org_id": d["org_id"],
                "syndrome_key": d["syndrome_key"],
                "title": d["title"],
                "version": (prev["version"] + 1) if prev else 1,
                "status": "approved",
                "fields": GL.apply(chief["fields"], accepted, doc),
                "based_on_chief_id": chief["id"],
                "based_on_chief_version": chief["version"],
                "difference_set_id": did,
                "document_id": doc["id"],
                "document_title": doc["title"],
                "previous_version_id": prev["id"] if prev else None,
                "approved_by": c["uid"],
                "approved_by_name": c["user"].get("name"),
                "approved_at": _iso(),
                "approved_by_kind": "human",
                "created_at": _iso(),
                "created_by": c["uid"],
            }
            await db[LOGIC].update_many(
                {"scope": "org", "org_id": d["org_id"], "syndrome_key": d["syndrome_key"], "status": "approved"},
                {"$set": {"status": "superseded", "superseded_by": rec["id"]}},
            )
            await db[LOGIC].insert_one(dict(rec))
            result["hospital_logic_id"] = rec["id"]
        await db[DIFFS].update_one(
            {"id": did},
            {"$set": {"status": "applied" if accepted else "closed", "applied_at": _iso(), "applied_by": c["uid"]}},
        )
        await c["repo"].audit("hospital_logic_applied", DIFFS, did, result)
        return result

    return r
