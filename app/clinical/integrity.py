"""Application-level referential integrity for the clinical collections.

MongoDB enforces no foreign keys, so every write through ClinicalRepo calls
`validate_references`, which checks (per schema.REFERENCES) that each referenced
document exists and — for patient data — belongs to the same owner. `scan_orphans`
is an audit tool that reports dangling references already in the database.
"""

from __future__ import annotations
from typing import Any, List
from . import schema


class IntegrityError(ValueError):
    pass


async def validate_references(db: Any, collection: str, doc: dict) -> None:
    for field, target, required, owner_match in schema.REFERENCES.get(collection, []):
        ref = doc.get(field)
        if ref in (None, ""):
            if required:
                raise IntegrityError(f"{collection}.{field} is required")
            continue
        query = {"id": ref}
        if owner_match:
            query["owner_id"] = doc.get("owner_id")
        if not await db[target].find_one(query, {"_id": 1}):
            # Same message whether missing or owned by someone else: no existence leak.
            raise IntegrityError(f"{collection}.{field} references unknown {target} '{ref}'")


async def scan_orphans(db: Any) -> List[dict]:
    orphans = []
    for coll, refs in schema.REFERENCES.items():
        for field, target, _req, _own in refs:
            async for d in db[coll].find({field: {"$nin": [None, ""]}}, {"_id": 0, "id": 1, field: 1}):
                if not await db[target].find_one({"id": d[field]}, {"_id": 1}):
                    orphans.append({"collection": coll, "id": d.get("id"), "field": field, "missing": d[field]})
    return orphans
