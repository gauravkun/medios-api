"""Compatibility entry point: `uvicorn server:app` keeps working for existing launchers (Docker, CI and any
older launcher). The application lives in the `app` package; prefer `uvicorn app.main:app`."""

from app.main import app  # noqa: F401
