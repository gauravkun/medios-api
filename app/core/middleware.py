"""HTTP middleware: request-size limit for clinical JSON routes and the CORS allowlist."""

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from app.core.config import CORS_ORIGIN_REGEX, CORS_ORIGINS, MAX_CLINICAL_BODY

# Uploads have their own 20 MB limit.
_UPLOAD_PATHS = ("/api/clinical/knowledge/documents", "/api/clinical/guidelines/hospital/documents")


async def limit_clinical_body(request, call_next):
    if (
        request.url.path.startswith("/api/clinical")
        and request.method in ("POST", "PUT", "PATCH")
        and request.url.path not in _UPLOAD_PATHS
    ):
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if size > MAX_CLINICAL_BODY:
            return JSONResponse({"detail": "Request body too large"}, status_code=413)
    return await call_next(request)


def configure_middleware(app: FastAPI) -> None:
    """Order matters: CORS is added last so it is the outermost layer (it must answer preflights first)."""
    app.middleware("http")(limit_clinical_body)
    app.add_middleware(
        CORSMiddleware,
        allow_credentials=False,
        allow_origins=CORS_ORIGINS,
        allow_origin_regex=CORS_ORIGIN_REGEX,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
