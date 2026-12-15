"""Part 4 — Clinical Knowledge API (/api/clinical/knowledge/*).

Permissions: any authenticated user may READ approved knowledge; admins and admin-appointed
knowledge reviewers may create/edit/upload/review. Approval requires a human reviewer identity
and timestamp; nothing in the system auto-approves (AI-compiled or AI-extracted records always
wait for a human). Storage paths and secrets are never returned.
NO diagnostic reasoning, differential generation, emergency screening execution or treatment here.
"""

from __future__ import annotations
import asyncio
import functools
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import schema as S, knowledge_ingest as KI, knowledge_search as KS, phi_guard
from .access import ClinicalRepo, AccessDenied
from .integrity import IntegrityError
from .knowledge_models import ENTITIES, EDITABLE_STATES, K_STATES, diff
from .phi_guard import PHIViolation

log = logging.getLogger("knowledge")
DOC_HIDDEN = {"_id": 0, "storage_path": 0}


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReviewIn(Strict):
    comment: str = Field(default="", max_length=2000)


class RejectIn(Strict):
    reason: str = Field(min_length=3, max_length=2000)


class SupersedeIn(Strict):
    by_source_key: str = Field(min_length=2, max_length=90)
    comment: str = Field(default="", max_length=2000)


class ReviewerIn(Strict):
    email: str = Field(min_length=3, max_length=200)
    enabled: bool = True


class SearchIn(Strict):
    query: str = Field(min_length=2, max_length=500)
    specialty: Optional[str] = None
    presentation: Optional[str] = None
    source_type: Optional[List[str]] = None
    jurisdiction: Optional[List[str]] = None
    source_keys: Optional[List[str]] = None
    source_version: Optional[str] = None
    published_from: Optional[str] = None
    published_to: Optional[str] = None
    review_status: Optional[List[str]] = None
    include_unapproved: bool = False  # reviewers only — review workflow, never active use
    method: str = Field(default="hybrid", pattern="^(hybrid|keyword|semantic)$")
    limit: int = Field(default=8, ge=1, le=30)


class Ctx:
    def __init__(self, user, admin, reviewer, repo):
        self.user, self.admin, self.reviewer, self.repo = user, admin, reviewer, repo
        self.uid = user["user_id"]


def build_knowledge_router(
    db,
    get_current_user: Callable,
    is_admin: Callable,
    put_object: Callable,
    get_object: Callable,
    ocr: Optional[Callable],
) -> APIRouter:
    r = APIRouter(prefix="/clinical/knowledge", tags=["clinical-knowledge"])
    tasks: set = set()

    async def ctx_dep(user: dict = Depends(get_current_user)) -> Ctx:
        admin = is_admin(user)
        reviewer = admin or bool(user.get("knowledge_reviewer"))
        return Ctx(user, admin, reviewer, ClinicalRepo(db, user, reviewer))

    def need_reviewer(c: Ctx):
        if not c.reviewer:
            raise HTTPException(403, "Knowledge reviewer or administrator permission required")

    def guard(fn):
        @functools.wraps(fn)
        async def w(*a, **kw):
            try:
                return await fn(*a, **kw)
            except AccessDenied as ex:
                raise HTTPException(404 if "not found" in str(ex) else 403, str(ex))
            except (IntegrityError, PHIViolation) as ex:
                raise HTTPException(422, str(ex))

        return w

    def ent(entity: str):
        if entity not in ENTITIES:
            raise HTTPException(404, f"Unknown knowledge entity '{entity}'")
        return ENTITIES[entity]

    def clean(d: dict) -> dict:
        d.pop("_id", None)
        return d

    async def resolve_evidence(items: List[dict]) -> List[dict]:
        out = []
        for e in items:
            src = await db[S.EVIDENCE_SOURCES].find_one(
                {"key": e["source_key"], "status": {"$nin": ["rejected", "archived"]}},
                {"_id": 0},
                sort=[("status", 1), ("version", -1)],
            )
            appr = await db[S.EVIDENCE_SOURCES].find_one({"key": e["source_key"], "status": "approved"}, {"_id": 0})
            src = appr or src
            if not src:
                raise HTTPException(422, f"Evidence source '{e['source_key']}' is not registered")
            out.append(
                {
                    **e,
                    "source_id": src["id"],
                    "source_version": src["version"],
                    "source_title": src["title"],
                    "jurisdiction": src["jurisdiction"],
                    "published_date": src["published_date"],
                }
            )
        return out

    async def check_links(entity: str, data: dict):
        async def exists(coll, key):
            return await db[coll].find_one({"key": key}, {"_id": 1}) is not None

        if entity == "relationships":
            for coll, k in ((S.DISEASES, data["disease_key"]), (S.MANIFESTATIONS, data["manifestation_key"])):
                if not await exists(coll, k):
                    raise HTTPException(422, f"Unknown {coll[:-1]} '{k}'")
        for k in (
            data.get("disease_keys", [])
            + data.get("differential_keys", [])
            + ([data["disease_key"]] if data.get("disease_key") else [])
        ):
            if not await exists(S.DISEASES, k):
                raise HTTPException(422, f"Unknown disease '{k}'")
        for p in data.get("presentations", []) + ([data["presentation"]] if data.get("presentation") else []):
            if not await exists(S.CLINICAL_PRESENTATIONS, p):
                raise HTTPException(422, f"Unknown presentation '{p}'")

    async def validated(entity: str, body: dict) -> dict:
        _, model, _ = ent(entity)
        try:
            data = model(**body).model_dump()
        except ValidationError as ex:
            raise HTTPException(422, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in ex.errors()))
        await check_links(entity, data)
        if "evidence" in data:
            data["evidence"] = await resolve_evidence(data["evidence"])
        return data

    async def review_log(c: Ctx, entity, rec, decision, comment=""):
        await db[S.KNOWLEDGE_REVIEWS].insert_one(
            {
                "id": str(uuid.uuid4()),
                "entity": entity,
                "record_id": rec["id"],
                "record_key": rec["key"],
                "version": rec.get("version"),
                "decision": decision,
                "comment": comment,
                "reviewer": c.uid,
                "reviewer_name": c.user.get("name"),
                "reviewer_kind": "human",
                "created_at": _iso(),
            }
        )

    async def get_rec(c: Ctx, entity: str, rid: str) -> dict:
        coll = ent(entity)[0]
        rec = await db[coll].find_one({"id": rid}, {"_id": 0})
        if rec and rec.get("org_id") and rec["org_id"] != c.user.get("org_id"):
            rec = None
        if not rec or (not c.reviewer and rec.get("status") != "approved"):
            raise HTTPException(404, "Knowledge record not found")
        return rec

    def hist(c: Ctx, action: str, extra: Optional[dict] = None) -> dict:
        return {"action": action, "by": c.uid, "by_name": c.user.get("name"), "at": _iso(), **(extra or {})}

    # ---------------- meta / reviewers ----------------
    @r.get("/meta")
    async def meta(c: Ctx = Depends(ctx_dep)):
        return {
            "statuses": K_STATES,
            "entities": list(ENTITIES),
            "can_review": c.reviewer,
            "is_admin": c.admin,
            "retrieval": KS.status(),
            "ocr_available": ocr is not None,
            "allowed_upload_types": sorted(KI.ALLOWED),
            "max_upload_mb": KI.MAX_BYTES // 1024 // 1024,
        }

    @r.get("/reviewers")
    async def reviewers(c: Ctx = Depends(ctx_dep)):
        if not c.admin:
            raise HTTPException(403, "Administrator only")
        users = await db.users.find(
            {}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "knowledge_reviewer": 1}
        ).to_list(500)
        return {
            "items": [
                {**u, "is_admin": is_admin(u), "knowledge_reviewer": bool(u.get("knowledge_reviewer"))} for u in users
            ]
        }

    @r.post("/reviewers")
    async def set_reviewer(body: ReviewerIn, c: Ctx = Depends(ctx_dep)):
        if not c.admin:
            raise HTTPException(403, "Administrator only")
        res = await db.users.update_one({"email": body.email.lower()}, {"$set": {"knowledge_reviewer": body.enabled}})
        if not res.matched_count:
            raise HTTPException(404, "No user with that email has signed in yet")
        await c.repo.audit("knowledge_reviewer_set", "users", body.email.lower(), {"enabled": body.enabled})
        return {"ok": True}

    # ---------------- presentations / specialties (Part 2/3 collections, read-only here) ----------------
    @r.get("/specialties")
    async def specialties(c: Ctx = Depends(ctx_dep)):
        return {"items": await db[S.SPECIALTIES].find({}, {"_id": 0}).to_list(200)}

    @r.get("/presentations")
    async def presentations(q: str = "", c: Ctx = Depends(ctx_dep)):
        flt = {"name": {"$regex": q[:60], "$options": "i"}} if q else {}
        items = await db[S.CLINICAL_PRESENTATIONS].find(flt, {"_id": 0}).sort("sort_order", 1).to_list(300)
        tpls = (
            await db[S.CHECKLIST_TEMPLATES]
            .find({"status": "approved"}, {"_id": 0, "id": 1, "presentation": 1, "version": 1})
            .to_list(1000)
        )
        dz = await db[S.DISEASES].find({"status": "approved"}, {"_id": 0, "key": 1, "presentations": 1}).to_list(2000)
        for p in items:
            p["template_ids"] = [t["id"] for t in tpls if t.get("presentation") == p["key"]]
            p["approved_disease_keys"] = [d["key"] for d in dz if p["key"] in d.get("presentations", [])]
        return {"items": items}

    # ---------------- documents (declared before the generic /{entity} routes) ----------------
    async def sync_chunk_status(doc: dict):
        await db[S.KNOWLEDGE_CHUNKS].update_many(
            {"document_id": doc["id"]}, {"$set": {"document_status": doc["status"]}}
        )

    async def run_process(doc_id: str):
        doc = await db[S.KNOWLEDGE_DOCUMENTS].find_one({"id": doc_id}, {"_id": 0})
        src = await db[S.EVIDENCE_SOURCES].find_one({"id": doc["source_id"]}, {"_id": 0})
        try:
            data, _ = await asyncio.to_thread(get_object, doc["storage_path"])
            ex = await KI.extract(doc["ext"], data, ocr)
            chunks = KI.chunk(ex)
            if not chunks:
                raise KI.IngestError("Extraction produced no chunks")
            content_hash = KI.sha256("\n".join(c["text_hash"] for c in chunks).encode())
            dup = await db[S.KNOWLEDGE_DOCUMENTS].find_one(
                {"content_hash": content_hash, "id": {"$ne": doc_id}, "status": {"$nin": ["archived", "rejected"]}},
                {"_id": 0, "id": 1, "title": 1},
            )
            if dup:
                raise KI.IngestError(
                    f"Duplicate content: same text as already-ingested document '{dup['title']}' ({dup['id']})"
                )
            await db[S.KNOWLEDGE_DOCUMENTS].update_one({"id": doc_id}, {"$set": {"content_hash": content_hash}})
            known = await phi_guard.known_patient_identifiers(db)
            meta_ = {
                "document_id": doc["id"],
                "source_id": src["id"],
                "source_key": src["key"],
                "source_title": src["title"],
                "source_type": src["source_type"],
                "jurisdiction": src["jurisdiction"],
                "published_date": src["published_date"],
                "source_version": src["version"],
                "source_edition": src.get("edition"),
                "source_status": src["status"],
                "document_title": doc["title"],
                "document_version": doc.get("document_version"),
                "document_status": "draft",
                "specialties": doc.get("specialties", []),
                "presentations": doc.get("presentations", []),
                "org_id": doc.get("org_id"),
                "created_at": _iso(),
            }
            for ch in chunks:
                ch.update(meta_)
                ch["phi_suspected"] = bool(phi_guard.scan_text(ch["text"], known))
            await db[S.KNOWLEDGE_CHUNKS].delete_many({"document_id": doc["id"]})
            await db[S.KNOWLEDGE_CHUNKS].insert_many([dict(x) for x in chunks])
            stats = {
                "page_count": ex["page_count"],
                "chunk_count": len(chunks),
                "table_chunks": sum(1 for x in chunks if x["kind"] == "table"),
                "ocr_pages": ex["ocr_pages"],
                "ocr_failed_pages": ex["ocr_failed_pages"],
                "phi_suspected_chunks": sum(1 for x in chunks if x["phi_suspected"]),
                "char_count": ex["char_count"],
                "pages_without_text": [p["page"] for p in ex["pages"] if not p["lines"] and not p["tables"]],
            }
            await db[S.KNOWLEDGE_DOCUMENTS].update_one(
                {"id": doc_id},
                {
                    "$set": {
                        "processing_status": "extracted",
                        "status": "draft",
                        "extraction": stats,
                        "extraction_error": None,
                        "processed_at": _iso(),
                    },
                    "$push": {"review_history": {"action": "extracted", "at": _iso(), **stats}},
                },
            )
        except Exception as e:  # report failure clearly — never silently
            msg = str(e) if isinstance(e, KI.IngestError) else f"Extraction failed: {type(e).__name__}"
            log.warning("knowledge extraction failed %s: %s", doc_id, e)
            await db[S.KNOWLEDGE_DOCUMENTS].update_one(
                {"id": doc_id},
                {
                    "$set": {
                        "processing_status": "failed",
                        "status": "draft",
                        "extraction_error": msg,
                        "processed_at": _iso(),
                    },
                    "$push": {"review_history": {"action": "extraction_failed", "at": _iso(), "error": msg}},
                },
            )

    def schedule(doc_id: str):
        t = asyncio.create_task(run_process(doc_id))
        tasks.add(t)
        t.add_done_callback(tasks.discard)

    r.schedule_processing = schedule  # reused by the hospital-guideline upload

    @r.post("/documents", status_code=201)
    @guard
    async def upload_document(
        file: UploadFile = File(...),
        source_key: str = Form(...),
        title: str = Form(""),
        specialties: str = Form("general_medicine"),
        presentations: str = Form(""),
        document_version: str = Form(""),
        process: bool = Form(True),
        c: Ctx = Depends(ctx_dep),
    ):
        need_reviewer(c)
        data = await file.read(KI.MAX_BYTES + 1)
        try:
            ext, mime = KI.validate_file(file.filename or "", data)
        except KI.IngestError as ex:
            raise HTTPException(415 if "Unsupported" in str(ex) else 413 if "too large" in str(ex) else 422, str(ex))
        src = await db[S.EVIDENCE_SOURCES].find_one(
            {"key": source_key, "status": {"$nin": ["rejected", "archived"]}}, {"_id": 0}, sort=[("version", -1)]
        )
        if not src:
            raise HTTPException(422, f"Evidence source '{source_key}' is not registered")
        digest = KI.sha256(data)
        dup = await db[S.KNOWLEDGE_DOCUMENTS].find_one(
            {"sha256": digest, "status": {"$ne": "archived"}}, {"_id": 0, "id": 1, "title": 1}
        )
        if dup:
            raise HTTPException(
                409, f"Duplicate: this exact file is already ingested as '{dup['title']}' ({dup['id']})"
            )
        pres = [p for p in (x.strip() for x in presentations.split(",")) if p]
        for p in pres:
            if not await db[S.CLINICAL_PRESENTATIONS].find_one({"key": p}, {"_id": 1}):
                raise HTTPException(422, f"Unknown presentation '{p}'")
        did = str(uuid.uuid4())
        path = f"medios/knowledge/{did}{ext}"
        await asyncio.to_thread(put_object, path, data, mime)
        doc = {
            "id": did,
            "source_id": src["id"],
            "source_key": src["key"],
            "title": (title or file.filename)[:300],
            "filename": (file.filename or "")[:200],
            "ext": ext,
            "mime": mime,
            "size": len(data),
            "sha256": digest,
            "storage_path": path,
            "status": "draft",
            "processing_status": "uploaded",
            "document_version": document_version[:60],
            "version": 1,
            "specialties": [s for s in (x.strip() for x in specialties.split(",")) if s],
            "presentations": pres,
            "created_by": c.uid,
            "created_by_name": c.user.get("name"),
            "created_at": _iso(),
            "review_history": [{"action": "uploaded", "by": c.uid, "at": _iso()}],
        }
        await c.repo.insert(S.KNOWLEDGE_DOCUMENTS, doc)
        if process:
            await db[S.KNOWLEDGE_DOCUMENTS].update_one(
                {"id": did}, {"$set": {"processing_status": "processing", "status": "processing"}}
            )
            schedule(did)
        return await db[S.KNOWLEDGE_DOCUMENTS].find_one({"id": did}, DOC_HIDDEN)

    @r.get("/documents")
    async def list_documents(status: Optional[str] = None, source_key: Optional[str] = None, c: Ctx = Depends(ctx_dep)):
        q: Dict[str, Any] = {"org_id": {"$in": [None, c.user.get("org_id") or "__none__"]}}
        if not c.reviewer:
            q["status"] = "approved"
        elif status:
            q["status"] = status
        if source_key:
            q["source_key"] = source_key
        items = (
            await db[S.KNOWLEDGE_DOCUMENTS]
            .find(q, {**DOC_HIDDEN, "review_history": 0})
            .sort("created_at", -1)
            .to_list(500)
        )
        return {"items": items}

    async def get_doc(c: Ctx, did: str) -> dict:
        d = await db[S.KNOWLEDGE_DOCUMENTS].find_one({"id": did}, DOC_HIDDEN)
        own_org = bool(d and d.get("org_id") and d["org_id"] == c.user.get("org_id"))
        if d and d.get("org_id") and not own_org:
            d = None  # hospital documents are visible only inside that hospital
        if not d or (not c.reviewer and not own_org and d["status"] != "approved"):
            raise HTTPException(404, "Document not found")
        return d

    @r.get("/documents/{did}")
    async def document(did: str, c: Ctx = Depends(ctx_dep)):
        d = await get_doc(c, did)
        d["source"] = await db[S.EVIDENCE_SOURCES].find_one({"id": d["source_id"]}, {"_id": 0})
        d["reviews"] = (
            await db[S.KNOWLEDGE_REVIEWS].find({"record_id": did}, {"_id": 0}).sort("created_at", -1).to_list(100)
        )
        return d

    @r.get("/documents/{did}/status")
    async def document_status(did: str, c: Ctx = Depends(ctx_dep)):
        d = await get_doc(c, did)
        return {
            k: d.get(k)
            for k in (
                "id",
                "status",
                "processing_status",
                "extraction",
                "extraction_error",
                "index",
                "processed_at",
                "approved_at",
                "approved_by_name",
            )
        }

    @r.get("/documents/{did}/chunks")
    async def document_chunks(
        did: str,
        page: Optional[int] = None,
        skip: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=200),
        c: Ctx = Depends(ctx_dep),
    ):
        await get_doc(c, did)
        q: Dict[str, Any] = {"document_id": did}
        if page:
            q["page_start"] = page
        total = await db[S.KNOWLEDGE_CHUNKS].count_documents(q)
        items = (
            await db[S.KNOWLEDGE_CHUNKS]
            .find(q, {"_id": 0, "embedding": 0})
            .sort("chunk_index", 1)
            .skip(skip)
            .to_list(limit)
        )
        return {"total": total, "items": items}

    @r.post("/documents/{did}/process")
    async def process_document(did: str, c: Ctx = Depends(ctx_dep)):
        need_reviewer(c)
        d = await get_doc(c, did)
        if d["status"] in ("approved", "superseded", "archived"):
            raise HTTPException(409, f"Document is {d['status']}; upload a new version instead of re-processing")
        if d["processing_status"] == "processing":
            raise HTTPException(409, "Already processing")
        await db[S.KNOWLEDGE_DOCUMENTS].update_one(
            {"id": did}, {"$set": {"processing_status": "processing", "status": "processing"}}
        )
        schedule(did)
        return {"id": did, "processing_status": "processing"}

    @r.post("/documents/{did}/submit-review")
    async def submit_document(did: str, body: ReviewIn, c: Ctx = Depends(ctx_dep)):
        need_reviewer(c)
        d = await get_doc(c, did)
        if d["processing_status"] not in ("extracted", "indexed") or d["status"] not in EDITABLE_STATES:
            raise HTTPException(409, f"Cannot submit: status {d['status']}, processing {d['processing_status']}")
        await db[S.KNOWLEDGE_DOCUMENTS].update_one(
            {"id": did},
            {
                "$set": {"status": "awaiting_review"},
                "$push": {"review_history": hist(c, "submitted", {"comment": body.comment})},
            },
        )
        d["status"] = "awaiting_review"
        await sync_chunk_status(d)
        await review_log(c, "documents", {"id": did, "key": d["sha256"][:12]}, "awaiting_review", body.comment)
        return {"id": did, "status": "awaiting_review"}

    @r.post("/documents/{did}/approve")
    async def approve_document(did: str, body: ReviewIn, c: Ctx = Depends(ctx_dep)):
        need_reviewer(c)
        d = await get_doc(c, did)
        if d["status"] != "awaiting_review":
            raise HTTPException(409, "Only documents awaiting review can be approved")
        if d["created_by"] == c.uid and not c.admin:
            raise HTTPException(403, "Reviewers cannot approve documents they uploaded")
        await db[S.KNOWLEDGE_DOCUMENTS].update_one(
            {"id": did},
            {
                "$set": {
                    "status": "approved",
                    "approved_by": c.uid,
                    "approved_by_name": c.user.get("name"),
                    "approved_at": _iso(),
                },
                "$push": {"review_history": hist(c, "approved", {"comment": body.comment})},
            },
        )
        d["status"] = "approved"
        await sync_chunk_status(d)
        await review_log(c, "documents", {"id": did, "key": d["sha256"][:12]}, "approved", body.comment)
        # Index for retrieval: embeddings only after approval, through the PHI/approval gate.
        chunks = await db[S.KNOWLEDGE_CHUNKS].find({"document_id": did}, {"_id": 0, "embedding": 0}).to_list(20000)
        ok, skipped = [], 0
        for ch in chunks:
            try:
                if ch.get("phi_suspected"):
                    raise PHIViolation([{"type": "suspected"}])
                # gate scans the clinical text only (hashes/ids would false-positive as phone numbers)
                await phi_guard.embedding_gate(
                    db,
                    {
                        "document_id": ch["document_id"],
                        "text": ch["text"],
                        "section_heading": ch.get("section_heading") or "",
                    },
                )
                ok.append(ch)
            except (PHIViolation, PermissionError):
                skipped += 1
        embedded = 0
        for i in range(0, len(ok), 64):
            batch = ok[i : i + 64]
            vecs = await asyncio.to_thread(KS.embed, [f"{b.get('section_heading') or ''}\n{b['text']}" for b in batch])
            if vecs is None:
                break
            for b, v in zip(batch, vecs):
                await db[S.KNOWLEDGE_CHUNKS].update_one(
                    {"id": b["id"]}, {"$set": {"embedding": v.tolist(), "embedding_model": KS.MODEL_NAME}}
                )
                embedded += 1
        index = {
            "keyword_indexed": len(chunks),
            "embedded": embedded,
            "skipped_phi": skipped,
            "embedding_model": KS.MODEL_NAME if embedded else None,
            "indexed_at": _iso(),
        }
        await db[S.KNOWLEDGE_DOCUMENTS].update_one(
            {"id": did}, {"$set": {"processing_status": "indexed", "index": index}}
        )
        return {"id": did, "status": "approved", "index": index}

    @r.post("/documents/{did}/reject")
    async def reject_document(did: str, body: RejectIn, c: Ctx = Depends(ctx_dep)):
        need_reviewer(c)
        d = await get_doc(c, did)
        if d["status"] not in ("awaiting_review", "draft"):
            raise HTTPException(409, f"Cannot reject a {d['status']} document")
        await db[S.KNOWLEDGE_DOCUMENTS].update_one(
            {"id": did},
            {
                "$set": {"status": "rejected", "rejection_reason": body.reason},
                "$push": {"review_history": hist(c, "rejected", {"reason": body.reason})},
            },
        )
        d["status"] = "rejected"
        await sync_chunk_status(d)
        await review_log(c, "documents", {"id": did, "key": d["sha256"][:12]}, "rejected", body.reason)
        return {"id": did, "status": "rejected"}

    # ---------------- search ----------------
    @r.post("/search")
    async def search(body: SearchIn, c: Ctx = Depends(ctx_dep)):
        if body.include_unapproved and not c.reviewer:
            raise HTTPException(403, "Unapproved knowledge is visible only in the reviewer workflow")
        f = body.model_dump(exclude={"query", "include_unapproved", "method", "limit"})
        f["org_scope"] = c.user.get("org_id")
        res = await KS.search(
            db, body.query, f, active_only=not body.include_unapproved, method=body.method, limit=body.limit
        )
        # Approved structured knowledge matches (keyword on names/synonyms/titles).
        words = [w for w in body.query.lower().split() if len(w) > 2][:6]
        structured = []
        if words:
            rx = "|".join(map(__import__("re").escape, words))
            for slug in ("diseases", "investigations", "red-flags", "pathways", "rules"):
                coll, _, label = ENTITIES[slug]
                q: Dict[str, Any] = {
                    "status": "approved",
                    "$or": [{label: {"$regex": rx, "$options": "i"}}, {"synonyms": {"$regex": rx, "$options": "i"}}],
                }
                if body.presentation and slug != "rules":
                    q["$and"] = [{"$or": [{"presentations": body.presentation}, {"presentation": body.presentation}]}]
                for d in await db[coll].find(q, {"_id": 0}).limit(5).to_list(5):
                    structured.append(
                        {
                            "entity": slug,
                            "id": d["id"],
                            "key": d["key"],
                            "label": d.get(label),
                            "version": d["version"],
                            "status": d["status"],
                            "evidence": [
                                {
                                    k: e.get(k)
                                    for k in (
                                        "source_key",
                                        "source_id",
                                        "source_version",
                                        "locator",
                                        "jurisdiction",
                                        "source_title",
                                    )
                                }
                                for e in d.get("evidence", [])
                            ],
                        }
                    )
        res["structured"] = structured
        res["active_clinical_use"] = not body.include_unapproved
        return res

    # ---------------- export / integrity / conflicts ----------------
    @r.get("/export")
    async def export(c: Ctx = Depends(ctx_dep)):
        need_reviewer(c)
        out: Dict[str, Any] = {"exported_at": _iso(), "exported_by": c.uid, "collections": {}}
        for slug, (coll, _, _) in ENTITIES.items():
            out["collections"][slug] = await db[coll].find({}, {"_id": 0}).to_list(20000)
        out["collections"]["documents"] = await db[S.KNOWLEDGE_DOCUMENTS].find({}, DOC_HIDDEN).to_list(5000)
        out["collections"]["chunks"] = await db[S.KNOWLEDGE_CHUNKS].find({}, {"_id": 0, "embedding": 0}).to_list(100000)
        out["collections"]["reviews"] = await db[S.KNOWLEDGE_REVIEWS].find({}, {"_id": 0}).to_list(100000)
        out["counts"] = {k: len(v) for k, v in out["collections"].items()}
        await c.repo.audit("knowledge_export", S.KNOWLEDGE_DOCUMENTS, None, out["counts"])
        return out

    @r.get("/integrity")
    async def integrity(c: Ctx = Depends(ctx_dep)):
        need_reviewer(c)
        problems = []
        src_ids = {s["id"] for s in await db[S.EVIDENCE_SOURCES].find({}, {"_id": 0, "id": 1}).to_list(10000)}
        for slug, (coll, _, _) in ENTITIES.items():
            per_key: Dict[str, int] = {}
            async for d in db[coll].find({}, {"_id": 0, "id": 1, "key": 1, "status": 1, "evidence": 1}):
                if d.get("status") == "approved":
                    per_key[d["key"]] = per_key.get(d["key"], 0) + 1
                for e in d.get("evidence", []):
                    if e.get("source_id") not in src_ids:
                        problems.append(
                            {"entity": slug, "id": d["id"], "problem": f"evidence source {e.get('source_key')} missing"}
                        )
            problems += [
                {"entity": slug, "key": k, "problem": f"{n} approved versions"} for k, n in per_key.items() if n > 1
            ]
        async for rel in db[S.DISEASE_MANIFESTATIONS].find(
            {}, {"_id": 0, "id": 1, "disease_key": 1, "manifestation_key": 1}
        ):
            for coll, k in ((S.DISEASES, rel["disease_key"]), (S.MANIFESTATIONS, rel["manifestation_key"])):
                if not await db[coll].find_one({"key": k}, {"_id": 1}):
                    problems.append({"entity": "relationships", "id": rel["id"], "problem": f"missing {k}"})
        doc_ids = {d["id"] for d in await db[S.KNOWLEDGE_DOCUMENTS].find({}, {"_id": 0, "id": 1}).to_list(10000)}
        bad_chunks = await db[S.KNOWLEDGE_CHUNKS].count_documents(
            {"$or": [{"document_id": {"$nin": list(doc_ids)}}, {"source_id": {"$nin": list(src_ids)}}]}
        )
        if bad_chunks:
            problems.append({"entity": "chunks", "problem": f"{bad_chunks} chunks with missing document/source"})
        return {"ok": not problems, "problems": problems[:200]}

    @r.get("/conflicts")
    async def conflicts(c: Ctx = Depends(ctx_dep)):
        out = []
        for slug, (coll, _, label) in ENTITIES.items():
            q: Dict[str, Any] = {"conflict": True}
            if not c.reviewer:
                q["status"] = "approved"
            for d in await db[coll].find(q, {"_id": 0}).to_list(500):
                out.append(
                    {
                        "entity": slug,
                        "id": d["id"],
                        "key": d["key"],
                        "label": d.get(label),
                        "status": d["status"],
                        "conflict_note": d.get("conflict_note"),
                        "statements": [
                            {
                                k: e.get(k)
                                for k in ("source_key", "source_title", "jurisdiction", "locator", "statement")
                            }
                            for e in d.get("evidence", [])
                        ],
                    }
                )
        return {"items": out}

    @r.post("/approve-all")
    async def approve_all(body: ReviewIn, c: Ctx = Depends(ctx_dep)):
        """Bulk approval on the account owner's instruction. Uses the normal approve path per record
        (version supersede, review log, approver identity); reviewers still cannot approve their own items."""
        need_reviewer(c)
        note = body.comment or "Bulk approved on the account owner's instruction"
        counts: Dict[str, int] = {}
        skipped = 0
        for slug, (coll, _, _) in ENTITIES.items():  # sources first, so evidence resolves to approved sources
            n = 0
            for rec in (
                await db[coll]
                .find({"status": "awaiting_review", "org_id": {"$in": [None]}}, {"_id": 0, "id": 1})
                .to_list(5000)
            ):
                try:
                    await transition(slug, rec["id"], c, "approve", note)
                    n += 1
                except HTTPException:
                    skipped += 1
            counts[slug] = n
        docs = 0
        for d in (
            await db[S.KNOWLEDGE_DOCUMENTS]
            .find(
                {
                    "org_id": None,
                    "status": {"$in": ["draft", "awaiting_review"]},
                    "processing_status": {"$in": ["extracted", "indexed"]},
                },
                {"_id": 0, "id": 1, "status": 1},
            )
            .to_list(500)
        ):
            try:
                if d["status"] == "draft":
                    await submit_document(d["id"], ReviewIn(comment=note), c)
                await approve_document(d["id"], ReviewIn(comment=note), c)
                docs += 1
            except HTTPException:
                skipped += 1
        counts["documents"] = docs
        await c.repo.audit("knowledge_bulk_approved", "knowledge", "all", {"counts": counts, "skipped": skipped})
        return {"approved": counts, "skipped": skipped}

    @r.get("/{entity}")
    async def list_records(
        entity: str,
        status: Optional[str] = None,
        q: str = "",
        presentation: Optional[str] = None,
        all_versions: bool = False,
        c: Ctx = Depends(ctx_dep),
    ):
        coll, _, label = ent(entity)
        flt: Dict[str, Any] = {
            "org_id": {"$in": [None, c.user.get("org_id") or "__none__"]}
        }  # hospital sources stay private
        if not c.reviewer:
            flt["status"] = "approved"
        elif status:
            if status not in K_STATES:
                raise HTTPException(422, "Unknown status")
            flt["status"] = status
        if q:
            flt["$or"] = [
                {label: {"$regex": __import__("re").escape(q[:60]), "$options": "i"}},
                {"key": {"$regex": __import__("re").escape(q[:60])}},
            ]
        if presentation:
            flt["$and"] = [{"$or": [{"presentations": presentation}, {"presentation": presentation}]}]
        rows = (
            await db[coll].find(flt, {"_id": 0, "review_history": 0}).sort([("key", 1), ("version", -1)]).to_list(3000)
        )
        if not all_versions and not status:
            seen, keep = set(), []
            for d in rows:
                if d["key"] not in seen:
                    seen.add(d["key"])
                    keep.append(d)
            rows = keep
        counts = {}
        if c.reviewer:
            for s in K_STATES:
                counts[s] = await db[coll].count_documents({"status": s, "org_id": flt["org_id"]})
        return {"items": rows, "counts": counts}

    @r.post("/{entity}", status_code=201)
    @guard
    async def create_record(entity: str, body: Dict[str, Any], c: Ctx = Depends(ctx_dep)):
        need_reviewer(c)
        coll = ent(entity)[0]
        data = await validated(entity, body)
        if await db[coll].find_one({"key": data["key"]}, {"_id": 1}):
            raise HTTPException(409, f"'{data['key']}' already exists — edit it to create a new version")
        doc = {
            **data,
            "version": 1,
            "status": "draft",
            "created_by": c.uid,
            "created_by_kind": "human",
            "review_history": [hist(c, "created")],
            "previous_version_id": None,
            "change_summary": [],
        }
        doc = await c.repo.insert(coll, doc)
        return clean(doc)

    @r.get("/{entity}/{rid}")
    async def get_record(entity: str, rid: str, c: Ctx = Depends(ctx_dep)):
        rec = await get_rec(c, entity, rid)
        rec["reviews"] = (
            await db[S.KNOWLEDGE_REVIEWS].find({"record_id": rid}, {"_id": 0}).sort("created_at", -1).to_list(100)
        )
        if entity == "diseases":
            rels = (
                await db[S.DISEASE_MANIFESTATIONS]
                .find(
                    {"disease_key": rec["key"], **({} if c.reviewer else {"status": "approved"})},
                    {"_id": 0, "review_history": 0},
                )
                .to_list(500)
            )
            mk = {
                m["key"]: m
                for m in await db[S.MANIFESTATIONS]
                .find(
                    {"key": {"$in": [x["manifestation_key"] for x in rels]}}, {"_id": 0, "key": 1, "name": 1, "kind": 1}
                )
                .to_list(1000)
            }
            rec["relationships"] = [{**x, "manifestation": mk.get(x["manifestation_key"])} for x in rels]
        if entity == "sources":
            rec["documents"] = (
                await db[S.KNOWLEDGE_DOCUMENTS]
                .find({"source_key": rec["key"]}, {**DOC_HIDDEN, "review_history": 0})
                .to_list(200)
            )
        return rec

    @r.get("/{entity}/{rid}/versions")
    async def versions(entity: str, rid: str, c: Ctx = Depends(ctx_dep)):
        coll = ent(entity)[0]
        rec = await get_rec(c, entity, rid)
        q: Dict[str, Any] = {"key": rec["key"]}
        if not c.reviewer:
            q["status"] = {"$in": ["approved", "superseded"]}
        return {"items": await db[coll].find(q, {"_id": 0}).sort("version", -1).to_list(200)}

    @r.patch("/{entity}/{rid}")
    @guard
    async def edit_record(entity: str, rid: str, body: Dict[str, Any], c: Ctx = Depends(ctx_dep)):
        need_reviewer(c)
        coll, model, _ = ent(entity)
        rec = await get_rec(c, entity, rid)
        if "key" in body and body["key"] != rec["key"]:
            raise HTTPException(422, "key cannot change")
        latest = await db[coll].find_one({"key": rec["key"]}, {"_id": 0}, sort=[("version", -1)])
        if latest["id"] != rec["id"]:
            raise HTTPException(409, f"Not the latest version (v{latest['version']} exists) — edit the latest")
        current = {k: v for k, v in rec.items() if k in model.model_fields}
        if "evidence" in current:  # back to input shape
            current["evidence"] = [
                {k: e.get(k, "") for k in ("source_key", "locator", "statement")} for e in current["evidence"]
            ]
        data = await validated(entity, {**current, **body})
        changes = diff({k: rec.get(k) for k in data}, data)
        if not changes:
            return rec
        if rec["status"] in EDITABLE_STATES:  # unapproved draft: edit in place, keep a change log
            await c.repo.update(
                coll,
                rid,
                {
                    **data,
                    "status": "draft",
                    "review_history": rec.get("review_history", []) + [hist(c, "edited", {"changes": changes})],
                },
            )
            return clean(await db[coll].find_one({"id": rid}))
        if rec["status"] == "archived":
            raise HTTPException(409, "Archived records cannot be edited")
        # approved / awaiting / superseded -> NEW version; the previous version is never overwritten
        doc = {
            **data,
            "version": rec["version"] + 1,
            "status": "draft",
            "created_by": c.uid,
            "created_by_kind": "human",
            "previous_version_id": rec["id"],
            "change_summary": changes,
            "review_history": [hist(c, "new_version", {"from_version": rec["version"]})],
        }
        doc = await c.repo.insert(coll, doc)
        return clean(doc)

    async def transition(entity: str, rid: str, c: Ctx, action: str, comment: str = "") -> dict:
        need_reviewer(c)
        coll = ent(entity)[0]
        rec = await get_rec(c, entity, rid)
        st = rec["status"]
        if action == "submit":
            if st not in EDITABLE_STATES:
                raise HTTPException(409, f"Cannot submit a {st} record")
            new = "awaiting_review"
        elif action == "approve":
            if st != "awaiting_review":
                raise HTTPException(409, "Only records awaiting review can be approved")
            if rec.get("created_by") == c.uid and rec.get("created_by_kind") == "human" and not c.admin:
                raise HTTPException(403, "Reviewers cannot approve records they created")
            new = "approved"
        elif action == "reject":
            if st not in ("awaiting_review", "draft"):
                raise HTTPException(409, f"Cannot reject a {st} record")
            new = "rejected"
        else:  # archive
            if not c.admin:
                raise HTTPException(403, "Administrator only")
            new = "archived"
        changes: Dict[str, Any] = {
            "status": new,
            "review_history": rec.get("review_history", []) + [hist(c, action, {"comment": comment})],
        }
        if new == "approved":
            changes.update(
                approved_by=c.uid, approved_by_name=c.user.get("name"), approved_at=_iso(), approved_by_kind="human"
            )
            for old in (
                await db[coll]
                .find({"key": rec["key"], "status": "approved", "id": {"$ne": rid}}, {"_id": 0})
                .to_list(50)
            ):
                await c.repo.update(
                    coll,
                    old["id"],
                    {
                        "status": "superseded",
                        "superseded_by": rid,
                        "review_history": old.get("review_history", [])
                        + [hist(c, "superseded", {"by_version": rec["version"]})],
                    },
                )
                if entity == "sources":
                    await db[S.KNOWLEDGE_CHUNKS].update_many(
                        {"source_id": old["id"]}, {"$set": {"source_status": "superseded"}}
                    )
            if entity == "sources":
                await db[S.KNOWLEDGE_CHUNKS].update_many({"source_id": rid}, {"$set": {"source_status": "approved"}})
        if new == "rejected":
            changes["rejection_reason"] = comment
        if entity == "sources" and new != "approved":
            await db[S.KNOWLEDGE_CHUNKS].update_many({"source_id": rid}, {"$set": {"source_status": new}})
        await c.repo.update(coll, rid, changes)
        await review_log(c, entity, rec, new, comment)
        return clean(await db[coll].find_one({"id": rid}))

    @r.post("/{entity}/{rid}/submit-review")
    @guard
    async def submit(entity: str, rid: str, body: ReviewIn, c: Ctx = Depends(ctx_dep)):
        return await transition(entity, rid, c, "submit", body.comment)

    @r.post("/{entity}/{rid}/approve")
    @guard
    async def approve(entity: str, rid: str, body: ReviewIn, c: Ctx = Depends(ctx_dep)):
        return await transition(entity, rid, c, "approve", body.comment)

    @r.post("/{entity}/{rid}/reject")
    @guard
    async def reject(entity: str, rid: str, body: RejectIn, c: Ctx = Depends(ctx_dep)):
        return await transition(entity, rid, c, "reject", body.reason)

    @r.post("/{entity}/{rid}/archive")
    @guard
    async def archive(entity: str, rid: str, body: ReviewIn, c: Ctx = Depends(ctx_dep)):
        return await transition(entity, rid, c, "archive", body.comment)

    @r.post("/sources/{rid}/supersede")
    @guard
    async def supersede_source(rid: str, body: SupersedeIn, c: Ctx = Depends(ctx_dep)):
        """Mark a source superseded by another source; nothing is deleted and existing references keep
        pointing at the exact old version. Its passages leave ACTIVE retrieval."""
        need_reviewer(c)
        rec = await get_rec(c, "sources", rid)
        by = await db[S.EVIDENCE_SOURCES].find_one({"key": body.by_source_key, "status": "approved"}, {"_id": 0})
        if not by or by["key"] == rec["key"]:
            raise HTTPException(422, "Superseding source must be a different, approved source")
        await c.repo.update(
            S.EVIDENCE_SOURCES,
            rid,
            {
                "status": "superseded",
                "superseded_by": by["id"],
                "review_history": rec.get("review_history", [])
                + [hist(c, "superseded", {"by": by["key"], "comment": body.comment})],
            },
        )
        await db[S.KNOWLEDGE_CHUNKS].update_many({"source_id": rid}, {"$set": {"source_status": "superseded"}})
        await review_log(c, "sources", rec, "superseded", body.comment)
        return clean(await db[S.EVIDENCE_SOURCES].find_one({"id": rid}))

    return r
