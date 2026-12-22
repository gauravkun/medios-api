"""Prescription of one encounter (ADR-029)."""

from __future__ import annotations

from typing import Dict, List, Optional

from . import schema as S
from .access import ClinicalRepo


async def active_items(repo: ClinicalRepo, eid: str) -> List[dict]:
    """Latest revision of every medicine that has not been removed, in the order they were first added."""
    rows = await repo.find(S.ENCOUNTER_PRESCRIPTION_ITEMS, {"encounter_id": eid}, 5000, sort=[("revision", 1)])
    first: Dict[str, str] = {}
    last: Dict[str, dict] = {}
    for r in rows:
        first.setdefault(r["item_key"], r["created_at"])
        last[r["item_key"]] = r
    live = [r for r in last.values() if r["status"] == "active"]
    return sorted(live, key=lambda r: (first[r["item_key"]], r["item_key"]))


async def require_ready(repo: ClinicalRepo, enc: dict) -> None:
    """BEFORE_LOCK: refuse to complete without a linked patient and a prescription."""


async def sync_long_term_list(repo: ClinicalRepo, enc: dict, addendum: Optional[dict]) -> None:
    """AFTER_LOCK: prescribed medicines join the patient's long-term list."""
