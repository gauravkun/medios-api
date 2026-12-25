"""Additive, idempotent clinical-foundation migration (Part 2).

MongoDB is schemaless, so a "migration" here = create the new collections and their
indexes. Guarantees:
- ADDITIVE ONLY: never drops/renames/overwrites existing collections or data.
- IDEMPOTENT: safe to rerun (create_collection errors are swallowed; indexes are
  declarative).
- RECORDED: each run is logged in `clinical_migrations`.
- ROLLBACK: drops ONLY the new clinical collections and ONLY when every one of them
  is empty, so no clinical data can be lost. Existing app collections are never touched.
"""

from __future__ import annotations
import asyncio
from datetime import datetime, timezone
from . import schema

MIGRATION_ID = "0001_clinical_foundation"
MIGRATION_ID_0002 = "0002_encounters_history"


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def apply(db, seed: bool = True) -> dict:
    """Create collections and indexes; with seed=True (default) also seed GM templates and record 0002.
    The startup runner passes seed=False and seeds as its own migration (app/core/migrate.py)."""
    created, indexed, errors = [], 0, []
    existing = set(await db.list_collection_names())
    for coll in schema.ALL_COLLECTIONS:
        if coll in existing:
            continue
        for attempt in range(3):  # retry transient catalog contention
            try:
                await db.create_collection(coll)
                created.append(coll)
                break
            except Exception as ex:
                if coll in set(await db.list_collection_names()):
                    break  # created concurrently — fine, not counted as ours
                if attempt == 2:
                    errors.append(f"{coll}: {ex}")
                await asyncio.sleep(0.2 * (attempt + 1))
    for coll, specs in schema.INDEXES.items():
        for keys, opts in specs:
            try:
                await db[coll].create_index(keys, **opts)
                indexed += 1
            except Exception as ex:
                errors.append(f"index {coll}{keys}: {ex}")
    missing = [c for c in schema.ALL_COLLECTIONS if c not in set(await db.list_collection_names())]
    result = {
        "migration_id": MIGRATION_ID,
        "applied_at": _iso(),
        "collections_created": created,
        "collections_total": len(schema.ALL_COLLECTIONS),
        "data_collections": len(schema.DATA_COLLECTIONS),
        "bookkeeping_collections": [schema.CLINICAL_MIGRATIONS],
        "indexes_ensured": indexed,
        "errors": errors,
        "missing": missing,
        "status": "applied" if not missing and not errors else "incomplete",
    }
    await db[schema.CLINICAL_MIGRATIONS].update_one(
        {"migration_id": MIGRATION_ID}, {"$set": result, "$setOnInsert": {"first_applied_at": _iso()}}, upsert=True
    )
    if not seed:
        result["seeded"] = None
        return result
    return await _seed_and_record(db, result)


async def apply_seed(db) -> dict:
    """The seeding half of `apply`: GM presentations and templates, then the 0002 record."""
    return await _seed_and_record(db, {"status": "applied"})


async def _seed_and_record(db, result: dict) -> dict:
    seeded = await seed_general_medicine(db)
    await db[schema.CLINICAL_MIGRATIONS].update_one(
        {"migration_id": MIGRATION_ID_0002},
        {
            "$set": {
                "migration_id": MIGRATION_ID_0002,
                "applied_at": _iso(),
                "status": result["status"],
                "description": "Part 3: history entries + summaries collections, response revision "
                "unique index, idempotent encounter index, GM templates v1",
                "seeded": seeded,
            },
            "$setOnInsert": {"first_applied_at": _iso()},
        },
        upsert=True,
    )
    result["seeded"] = seeded
    return result


async def seed_general_medicine(db) -> dict:
    """Idempotent seed of GM presentations + approved v1 templates. Uses $setOnInsert so an
    existing template version is NEVER modified (content changes require a new version)."""
    from . import gm_templates, phi_guard

    counts = {"presentations": 0, "templates": 0, "items": 0}
    await db[schema.SPECIALTIES].update_one(
        {"key": "general_medicine"},
        {
            "$setOnInsert": {
                "id": "general_medicine",
                "key": "general_medicine",
                "name": "General Medicine",
                "active": True,
            }
        },
        upsert=True,
    )
    from app.data.seed_data import get_complaint_docs

    gm_keys = {p["key"] for p in gm_templates.PRESENTATIONS}
    work = [(p, gm_templates.build_documents(p["key"])) for p in gm_templates.PRESENTATIONS]
    for i, doc in enumerate(get_complaint_docs()):
        if doc["id"] not in gm_keys:
            work.append(gm_templates.build_library_documents(doc))
    for order, (p, built) in enumerate(work):
        phi_guard.assert_no_phi(p)
        meta = {k: p[k] for k in ("name", "category", "department", "synonyms") if k in p}
        r = await db[schema.CLINICAL_PRESENTATIONS].update_one(
            {"key": p["key"]},
            {
                "$set": {**meta, "sort_order": order},  # display metadata only — never template content
                "$setOnInsert": {"id": p["key"], "key": p["key"], "specialty": p["specialty"], "active": True},
            },
            upsert=True,
        )
        counts["presentations"] += 1 if r.upserted_id else 0
        if p["specialty"] != "general_medicine":
            await db[schema.SPECIALTIES].update_one(
                {"key": p["specialty"]},
                {
                    "$setOnInsert": {
                        "id": p["specialty"],
                        "key": p["specialty"],
                        "name": p.get("department") or p["specialty"],
                        "active": True,
                    }
                },
                upsert=True,
            )
        tpl, sections, items, options = built
        for coll, docs in (
            (schema.CHECKLIST_TEMPLATES, [tpl]),
            (schema.CHECKLIST_SECTIONS, sections),
            (schema.CHECKLIST_ITEMS, items),
            (schema.CHECKLIST_OPTIONS, options),
        ):
            for d in docs:
                phi_guard.assert_no_phi(d)
                r = await db[coll].update_one(
                    {"id": d["id"]}, {"$setOnInsert": {**d, "created_at": _iso()}}, upsert=True
                )
                if r.upserted_id and coll == schema.CHECKLIST_TEMPLATES:
                    counts["templates"] += 1
                if r.upserted_id and coll == schema.CHECKLIST_ITEMS:
                    counts["items"] += 1
    return counts


async def status(db) -> dict:
    rec = await db[schema.CLINICAL_MIGRATIONS].find_one({"migration_id": MIGRATION_ID}, {"_id": 0})
    present = set(await db.list_collection_names())
    missing = [c for c in schema.ALL_COLLECTIONS if c not in present]
    return {"migration": rec, "all_present": not missing, "missing": missing, "reused_collections": schema.REUSED}


async def rollback(db, confirm: bool = False) -> dict:
    """Drop ONLY the new clinical collections, and ONLY if they are all empty.
    Refuses (no-op) if any contains data, to guarantee no clinical data loss.
    Never touches existing app collections (patients/users/encounters/etc.)."""
    non_empty = {}
    for coll in schema.DATA_COLLECTIONS:
        cnt = await db[coll].estimated_document_count()
        if cnt:
            non_empty[coll] = cnt
    if non_empty and not confirm:
        return {
            "status": "refused",
            "reason": "non-empty clinical collections present; pass confirm=True to force",
            "non_empty": non_empty,
        }
    dropped = []
    for coll in schema.DATA_COLLECTIONS:
        if coll in set(await db.list_collection_names()):
            await db[coll].drop()
            dropped.append(coll)
    await db[schema.CLINICAL_MIGRATIONS].update_one(
        {"migration_id": MIGRATION_ID}, {"$set": {"status": "rolled_back", "rolled_back_at": _iso()}}
    )
    return {"status": "rolled_back", "dropped": dropped}
