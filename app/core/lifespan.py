"""Application lifespan: indexes, migrations, seeds on startup; client close on shutdown."""

from contextlib import asynccontextmanager

from starlette.concurrency import run_in_threadpool

from app import clinical
from app.core import runtime_config
from app.core.config import logger
from app.core.database import client, db
from app.data.seed_data import get_complaint_docs
from app.services.demo_seed import DEMO_TOKEN, seed_demo
from app.services.storage import init_storage


async def startup():
    try:
        await db.users.create_index("email", unique=True)
        await db.users.create_index("user_id", unique=True)
        await db.user_sessions.create_index("session_token", unique=True)
        await db.user_sessions.create_index("expires_at", expireAfterSeconds=0)
        await db.patients.create_index([("owner_id", 1), ("created_at", -1)])
        await db.encounters.create_index([("owner_id", 1), ("patient_id", 1)])
        await db.documents.create_index([("owner_id", 1), ("created_at", -1)])
        await db.complaints.create_index("name")
    except Exception as ex:
        logger.warning("index setup: %s", ex)
    # Clinical foundation (Part 2): additive, idempotent, non-destructive.
    try:
        res = await clinical.migrations.apply(db)
        logger.info(
            "clinical migration %s: +%d collections, %d indexes, seeded=%s",
            res["migration_id"],
            len(res["collections_created"]),
            res["indexes_ensured"],
            res.get("seeded"),
        )
    except Exception as ex:
        logger.warning("clinical migration: %s", ex)
    try:  # Part 4: versioned knowledge indexes + GM knowledge seed (awaiting human review)
        await db["guideline_jobs"].update_many(
            {"status": "running"}, {"$set": {"status": "failed", "error": "Server restarted — run again"}}
        )
        await db["knowledge_documents"].update_many(
            {"processing_status": "processing"},
            {
                "$set": {
                    "processing_status": "failed",
                    "status": "draft",
                    "extraction_error": "Server restarted during extraction — re-run extraction",
                }
            },
        )
        from app.clinical import knowledge_seed

        logger.info("knowledge seed: %s", await knowledge_seed.apply(db))
    except Exception as ex:
        logger.warning("knowledge seed: %s", ex)
    try:
        existing = await db.complaints.count_documents({"is_custom": False})
        docs = get_complaint_docs()
        if existing < len(docs):
            for d in docs:
                await db.complaints.update_one({"id": d["id"]}, {"$set": d}, upsert=True)
            logger.info("Seeded %d complaints", len(docs))
    except Exception as ex:
        logger.warning("seed complaints: %s", ex)
    try:
        await run_in_threadpool(init_storage)
    except Exception as ex:
        logger.warning("storage init: %s", ex)
    try:
        if runtime_config.demo_seed_enabled():
            await seed_demo()
        elif runtime_config.is_production():
            # Remove a demo session a non-production boot may have left in this database.
            removed = await db.user_sessions.delete_many({"session_token": DEMO_TOKEN})
            if removed.deleted_count:
                logger.warning("APP_ENV=production: removed the seeded demo session token")
        else:
            logger.info("demo seeding disabled (SEED_DEMO)")
    except Exception as ex:
        logger.warning("seed demo: %s", ex)


async def shutdown():
    await client.close()  # coroutine in PyMongo Async (Motor's was sync)


@asynccontextmanager
async def lifespan(_app):
    """Replaces the deprecated @app.on_event hooks."""
    await startup()
    try:
        yield
    finally:
        await shutdown()
