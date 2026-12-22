"""Hub document routes (ADR-030): list an encounter's documents, and draft a history or a discharge summary."""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException

from app.core.config import LLM_MODEL
from app.services.usage import burst_ok, check_and_increment_usage

from . import hub_documents as docs
from .access import ClinicalRepo
from .encounter_common import Strict, editable, get_enc, guard, make_repo_dep, touch
from .encounter_facts import structured_summary
from .engines import HistoryAndChecklistEngine
from .redact import redact

LIST_FIELDS = (
    "id",
    "type",
    "title",
    "source",
    "version",
    "ai_generated",
    "read_only",
    "amendments",
    "created_at",
    "updated_at",
)


class HubDocumentIn(Strict):
    doc_type: Literal["full_history", "discharge_summary"]


def build_hub_documents_router(
    db: Any, get_current_user: Callable, is_admin: Callable, ai_generate: Callable
) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    engine = HistoryAndChecklistEngine(db)
    repo_dep = make_repo_dep(db, get_current_user, is_admin)

    @r.get("/encounters/{eid}/documents")
    @guard
    async def list_documents(eid: str, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        enc = await get_enc(repo, eid)
        rows = (
            await repo.db.documents.find(docs.documents_query(repo, enc), {"_id": 0, **dict.fromkeys(LIST_FIELDS, 1)})
            .sort("created_at", -1)
            .to_list(500)
        )
        return {
            "documents": [
                {
                    **dict.fromkeys(LIST_FIELDS),
                    **d,
                    "read_only": bool(d.get("read_only")),
                    "amendments": d.get("amendments") or [],
                    "amendments_count": len(d.get("amendments") or []),
                }
                for d in rows
            ]
        }

    @r.post("/encounters/{eid}/documents", status_code=201)
    @guard
    async def draft_document(eid: str, body: HubDocumentIn, repo: ClinicalRepo = Depends(repo_dep)) -> dict:
        enc = await get_enc(repo, eid)
        editable(enc)
        patient = await repo.db.patients.find_one(
            {"id": enc.get("patient_id"), "owner_id": repo.uid, "deleted_at": None}, {"_id": 0}
        )
        if not (enc.get("patient_id") and patient):
            raise HTTPException(422, "Link a patient before making documents")
        st = await structured_summary(repo, engine, enc)
        rx = await docs.discharge_prescription(repo, enc) if body.doc_type == "discharge_summary" else ""
        extra = await docs.heart_facts(repo, enc) + (["", "Prescription:", rx] if rx else [])
        facts = docs.facts_text(st, patient, extra)
        if not facts:
            raise HTTPException(422, "Nothing is recorded in this encounter yet")
        if not burst_ok(repo.uid):
            raise HTTPException(429, "Too many documents in a short time. Please wait a moment and retry.")
        await check_and_increment_usage(repo.user, "ai_generation", enforce=False)
        prompt = f"{docs.PROMPTS[body.doc_type]}\n\nDATA:\n{redact(facts, patient)}"
        text = (await ai_generate(docs.HUB_SYSTEM, prompt)).strip()
        if not text:
            raise HTTPException(502, "The AI service returned no text, please try again")
        # The model call can take minutes; the encounter may have been completed or removed meanwhile.
        enc = await get_enc(repo, eid)
        editable(enc)
        doc = await docs.save_ai_document(repo, enc, body.doc_type, text + docs.exact_sections(st, rx), LLM_MODEL)
        await touch(repo, enc, history=False)
        return doc

    return r
