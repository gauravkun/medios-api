"""Documents made from the encounter hub (ADR-030)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from .access import ClinicalRepo


def documents_query(repo: ClinicalRepo, enc: dict) -> Dict[str, Any]:
    """Documents of this encounter: its own and those of its linked heart workup."""
    ids = [x for x in (enc["id"], enc.get("legacy_encounter_id")) if x]
    return {"encounter_id": {"$in": ids}, "owner_id": repo.uid, "deleted_at": None}


async def refresh_prescription_document(repo: ClinicalRepo, enc: dict, addendum: Optional[dict]) -> None:
    """AFTER_LOCK: create the prescription document, or update it in place after an addendum."""
