"""Application lifespan: indexes, migrations, seeds on startup; client close on shutdown."""

from contextlib import asynccontextmanager

from app.core.config import AUTO_MIGRATE, DEMO_SEED_ENABLED, IS_PRODUCTION, logger
from app.core.database import client, db
from app.core.migrate import ensure_migrated
from app.services.demo_seed import DEMO_TOKEN, seed_demo


async def startup():
    # Cheap and needed on every boot: a crash can leave jobs stuck in "running".
    try:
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
    except Exception as ex:
        logger.warning("reset stale jobs: %s", ex)
    # Indexes and seed data are recorded migrations (ADR-023): a warm start is one read.
    try:
        await ensure_migrated(db, AUTO_MIGRATE)
    except Exception as ex:
        logger.warning("migrations: %s", ex)
    try:
        if DEMO_SEED_ENABLED:
            await seed_demo()
        elif IS_PRODUCTION:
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
