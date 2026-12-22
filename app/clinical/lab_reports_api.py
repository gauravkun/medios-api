"""Previous lab reports of a patient (ADR-032)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter


def build_lab_reports_router(db: Any, get_current_user: Callable, is_admin: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    return r
