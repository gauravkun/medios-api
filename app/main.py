"""Application factory. Run with `uvicorn app.main:app` (the root `server:app` shim still works)."""

from fastapi import FastAPI

from app.api.router import build_api_router
from app.core.config import IS_PRODUCTION
from app.core.lifespan import lifespan
from app.core.middleware import configure_middleware


def create_app(production: bool = IS_PRODUCTION) -> FastAPI:
    # In production the interactive docs and the schema are off: they hand an attacker the full route map
    # (CLAUDE.md section 5, security misconfiguration). Use a development profile to browse them.
    application = FastAPI(
        title="MediOS API",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    application.include_router(build_api_router())
    configure_middleware(application)
    return application


app = create_app()
