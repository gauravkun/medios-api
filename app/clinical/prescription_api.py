"""Prescription routes (ADR-029)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter


def build_prescription_router(db: Any, get_current_user: Callable, is_admin: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    return r
