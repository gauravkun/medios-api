"""Ordered, recorded, idempotent data migrations (ADR-023).

Each migration is a function that is safe to repeat. Once it succeeds, a record is stored in the
`app_state` collection and it is skipped from then on, so a restart costs one read instead of hundreds of
round trips. To change seed data or add an index, add a NEW migration at the end of `MIGRATIONS`; never edit
the id of one that has shipped.

    python -m app.core.migrate            # apply whatever is pending (the one-off step before a deploy)
    python -m app.core.migrate --status   # show what is applied and pending

The app runs the same code at startup unless AUTO_MIGRATE=0 (then it only warns about pending ones).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app.core.clock import iso

logger = logging.getLogger("medios")

STATE = "app_state"


class MigrationError(Exception):
    """A migration failed; later ones are not attempted and the failed one is not recorded."""


@dataclass(frozen=True)
class Migration:
    id: str
    description: str
    run: Callable[[Any], Awaitable[Any]]


async def _base_indexes(db) -> None:
    await db.users.create_index("email", unique=True)
    await db.users.create_index("user_id", unique=True)
    await db.user_sessions.create_index("session_token", unique=True)
    await db.user_sessions.create_index("expires_at", expireAfterSeconds=0)
    await db.patients.create_index([("owner_id", 1), ("created_at", -1)])
    await db.encounters.create_index([("owner_id", 1), ("patient_id", 1)])
    await db.documents.create_index([("owner_id", 1), ("created_at", -1)])
    await db.complaints.create_index("name")


async def _clinical_foundation(db) -> None:
    from app.clinical import migrations

    res = await migrations.apply(db, seed=False)
    if res["status"] != "applied":
        raise MigrationError(f"clinical foundation incomplete: missing={res['missing']} errors={res['errors'][:3]}")


async def _gm_templates(db) -> None:
    from app.clinical import migrations

    await migrations.apply_seed(db)


async def _knowledge_seed(db) -> None:
    from app.clinical import knowledge_seed

    await knowledge_seed.apply(db)


async def _complaints(db) -> None:
    from app.data.seed_data import get_complaint_docs

    docs = get_complaint_docs()
    if await db.complaints.count_documents({"is_custom": False}) < len(docs):
        for d in docs:
            await db.complaints.update_one({"id": d["id"]}, {"$set": d}, upsert=True)


async def _encounter_hub(db) -> None:
    """Re-ensures every clinical collection and index, which now include the encounter hub's (ADR-027, 029, 032)."""
    await _clinical_foundation(db)


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        "0001_base_indexes", "Indexes on users, sessions, patients, encounters, documents, complaints", _base_indexes
    ),
    Migration(
        "0002_clinical_foundation", "Clinical collections and their indexes (no seed data)", _clinical_foundation
    ),
    Migration("0003_gm_templates", "General Medicine presentations and approved v1 templates", _gm_templates),
    Migration("0004_knowledge_seed", "Knowledge base starter content, awaiting human review", _knowledge_seed),
    Migration("0005_complaints", "Standard chief complaints list", _complaints),
    Migration(
        "0006_encounter_hub", "Collections for addendum snapshots, prescription items and lab reports", _encounter_hub
    ),
)


def _key(migration_id: str) -> str:
    return f"migration:{migration_id}"


async def applied_ids(db) -> set[str]:
    return {d["_id"] async for d in db[STATE].find({"kind": "migration"}, {"_id": 1})}


async def pending(db) -> list[Migration]:
    done = await applied_ids(db)
    return [m for m in MIGRATIONS if _key(m.id) not in done]


async def run_one(db, m: Migration) -> float:
    started = time.monotonic()
    try:
        await m.run(db)
    except Exception as ex:
        # Names the migration and the error type only: this text reaches logs and the CLI.
        raise MigrationError(f"{m.id} failed: {type(ex).__name__}: {str(ex)[:200]}") from ex
    took = round(time.monotonic() - started, 1)
    await db[STATE].update_one(
        {"_id": _key(m.id)},
        {
            "$set": {
                "kind": "migration",
                "migration_id": m.id,
                "description": m.description,
                "applied_at": iso(),
                "duration_s": took,
            }
        },
        upsert=True,
    )
    return took


async def run_pending(db) -> list[str]:
    ran: list[str] = []
    for m in await pending(db):
        took = await run_one(db, m)
        logger.info("migration %s applied in %.1fs", m.id, took)
        ran.append(m.id)
    return ran


async def ensure_migrated(db, auto: bool) -> list[str]:
    """Startup hook. Runs pending migrations when `auto`, otherwise only warns about them."""
    todo = await pending(db)
    if not todo:
        logger.info("migrations: up to date")
        return []
    names = ", ".join(m.id for m in todo)
    if not auto:
        logger.warning("migrations pending (%s): run `python -m app.core.migrate` or set AUTO_MIGRATE=1", names)
        return []
    logger.info("migrations: applying %d pending (%s)", len(todo), names)
    return await run_pending(db)


async def _cli(status_only: bool) -> int:
    from app.core.database import client, db

    try:
        done = await applied_ids(db)
        todo = [m for m in MIGRATIONS if _key(m.id) not in done]
        for m in MIGRATIONS:
            print(f"{'applied' if _key(m.id) in done else 'PENDING':8s} {m.id}  {m.description}")
        if status_only or not todo:
            print("up to date" if not todo else f"{len(todo)} pending")
            return 0
        for m in todo:
            print(f"running {m.id} ...", flush=True)
            print(f"  done in {await run_one(db, m)}s", flush=True)
        print("all migrations applied")
        return 0
    except MigrationError as ex:
        print(f"FAILED: {ex}", file=sys.stderr)
        return 1
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply pending data migrations.")
    parser.add_argument("--status", action="store_true", help="only show applied and pending migrations")
    sys.exit(asyncio.run(_cli(parser.parse_args().status)))


if __name__ == "__main__":
    main()
