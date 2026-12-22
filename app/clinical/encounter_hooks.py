"""Steps around locking an encounter (completing it, or finalising an addendum). See ADR-027.

BEFORE_LOCK checks may refuse by raising HTTPException; they must not write.
AFTER_LOCK steps run in order once the encounter is locked. They must be idempotent: a failed run is repeated.
"""

from __future__ import annotations

from typing import Awaitable, Callable, Optional, Tuple

from . import hub_documents, prescription
from .access import ClinicalRepo

BeforeLock = Callable[[ClinicalRepo, dict], Awaitable[None]]
AfterLock = Callable[[ClinicalRepo, dict, Optional[dict]], Awaitable[None]]

BEFORE_LOCK: Tuple[BeforeLock, ...] = (prescription.require_ready,)
AFTER_LOCK: Tuple[AfterLock, ...] = (
    prescription.sync_long_term_list,
    hub_documents.refresh_prescription_document,
    hub_documents.refresh_ai_documents,
)
