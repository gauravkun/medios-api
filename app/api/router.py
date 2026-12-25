"""Assembles every route under `/api`. Registration order matters for overlapping paths: the app's own
routers first, then the clinical routers (built with injected dependencies, see CLAUDE.md §4)."""

from functools import partial

from fastapi import APIRouter

from app.api.routers import (
    admin,
    auth,
    complaints,
    dashboard,
    documents,
    ecg,
    encounters,
    files,
    medications,
    patients,
    system,
    usage,
)
from app.clinical.addenda_api import build_addenda_router
from app.clinical.drafts_api import build_drafts_router
from app.clinical.encounter_api import build_router as build_encounter_router
from app.clinical.guideline_api import build_guideline_router
from app.clinical.hub_documents_api import build_hub_documents_router
from app.clinical.knowledge_api import build_knowledge_router
from app.clinical.knowledge_ingest import make_ocr
from app.clinical.lab_reports_api import build_lab_reports_router
from app.clinical.neuro_api import build_neuro_router
from app.clinical.prescription_api import build_prescription_router
from app.core.config import ANTHROPIC_API_KEY, OCR_MODEL
from app.core.database import db
from app.core.security import get_current_user, is_admin
from app.services.ai import ai_generate
from app.services.notes import write_note
from app.services.storage import get_object, put_object


def build_api_router() -> APIRouter:
    api = APIRouter(prefix="/api")
    for module in (
        auth,
        system,
        ecg,
        complaints,
        patients,
        encounters,
        documents,
        medications,
        files,
        dashboard,
        usage,
        admin,
    ):
        api.include_router(module.router)

    api.include_router(build_encounter_router(db, get_current_user, is_admin, write_note))
    for build in (
        build_addenda_router,
        build_neuro_router,
        build_prescription_router,
        build_drafts_router,
        build_lab_reports_router,
    ):
        api.include_router(build(db, get_current_user, is_admin))
    api.include_router(build_hub_documents_router(db, get_current_user, is_admin, write_note))
    knowledge = build_knowledge_router(
        db,
        get_current_user,
        is_admin,
        put_object,
        get_object,
        make_ocr(partial(ai_generate, model=OCR_MODEL)) if ANTHROPIC_API_KEY else None,
    )
    api.include_router(knowledge)
    api.include_router(
        build_guideline_router(
            db,
            get_current_user,
            is_admin,
            ai_generate,
            put_object,
            knowledge.schedule_processing,  # type: ignore[attr-defined]
        )
    )
    return api
