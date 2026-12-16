"""Application factory. Run with `uvicorn app.main:app` (the root `server:app` shim still works)."""

from fastapi import FastAPI

from app.api.router import build_api_router
from app.core.lifespan import lifespan
from app.core.middleware import configure_middleware


def create_app() -> FastAPI:
    application = FastAPI(title="MediOS API", lifespan=lifespan)
    application.include_router(build_api_router())
    configure_middleware(application)
    return application


app = create_app()
