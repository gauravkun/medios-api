"""Removing an unfinished encounter (ADR-031)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter


def build_drafts_router(db: Any, get_current_user: Callable, is_admin: Callable) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    return r
