"""Health, metadata, form schemas and the clinical module registry."""

from fastapi import APIRouter

from app import clinical
from app.api.deps import CurrentUser
from app.core.database import db
from app.data.seed_data import DEPARTMENTS, ENCOUNTER_TYPES, get_form_schemas

router = APIRouter()


@router.get("/health")
async def health():
    """Unauthenticated liveness probe for containers/load balancers. No DB access, no data."""
    return {"status": "ok"}


@router.get("/meta")
async def get_meta(user: CurrentUser):
    return {"departments": DEPARTMENTS, "encounter_types": ENCOUNTER_TYPES}


@router.get("/form-schemas")
async def form_schemas(user: CurrentUser):
    return get_form_schemas()


@router.get("/clinical/architecture")
async def clinical_architecture(user: CurrentUser):
    """Read-only: exposes the clinical module registry + migration status (evidence for Part 2)."""
    orch = clinical.engines.ClinicalIntelligenceOrchestrator(db)
    mig = await clinical.migrations.status(db)
    return {
        "architecture": "modular-monolith (FastAPI + MongoDB)",
        "stage": "Part 2 — foundation only (no clinical reasoning executed)",
        "modules": orch.registry(),
        "reused_collections": clinical.schema.REUSED,
        "clinical_collections": clinical.schema.ALL_COLLECTIONS,
        "migration": mig,
    }
