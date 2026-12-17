"""Contract tests that need no database: the app imports, its OpenAPI schema is unchanged, and the
compatibility shim exposes the same app.

The snapshot (`snapshots/openapi.json`) was taken from the monolithic `server.py` before it was split into
the `app/` package (ADR-021), so it proves the move changed no route, parameter, body or response model.
When an endpoint changes ON PURPOSE, regenerate it:

    UPDATE_SNAPSHOT=1 uv run pytest tests/unit/test_api_contract.py -n 0
"""

import json
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SNAPSHOT = Path(__file__).parent / "snapshots" / "openapi.json"


@pytest.fixture(scope="module")
def application():
    # Importing the app reads these; the Mongo client connects lazily, so no server is needed.
    os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
    os.environ.setdefault("DB_NAME", "medios_contract_test")
    from app.main import app

    return app


def _render(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True, indent=1)


def test_openapi_matches_snapshot(application):
    current = _render(application.openapi())
    if os.environ.get("UPDATE_SNAPSHOT") == "1":
        SNAPSHOT.write_text(current + "\n", encoding="utf-8", newline="\n")
    # The end-of-file hook adds a final newline, so compare without it.
    assert current == SNAPSHOT.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n")


def test_every_route_lives_under_api(application):
    paths = application.openapi()["paths"]
    assert paths and all(p.startswith("/api/") for p in paths)


def test_health_is_the_only_unauthenticated_get_outside_signed_links(application):
    open_gets = []
    for path, ops in application.openapi()["paths"].items():
        get = ops.get("get")
        # Protected routes declare the Authorization header through the get_current_user dependency.
        if get and not any(p.get("name") == "authorization" for p in get.get("parameters", [])):
            open_gets.append(path)
    assert set(open_gets) == {"/api/health", "/api/signed/documents/{did}/pdf", "/api/signed/files/{aid}"}


def test_cors_is_the_outermost_middleware(application):
    assert [m.cls.__name__ for m in application.user_middleware] == ["CORSMiddleware", "BaseHTTPMiddleware"]


def test_server_shim_exposes_the_same_app(application):
    import server

    assert server.app is application


def test_docs_and_schema_are_closed_in_production(application):
    from starlette.testclient import TestClient

    from app.main import create_app

    prod = TestClient(create_app(production=True))
    assert [prod.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404, 404, 404]
    assert prod.get("/api/health").status_code == 200  # the API itself is untouched
    dev = TestClient(create_app(production=False))
    assert dev.get("/openapi.json").status_code == 200
