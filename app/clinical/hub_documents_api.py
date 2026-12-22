"""Hub document routes (ADR-030)."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter


def build_hub_documents_router(
    db: Any, get_current_user: Callable, is_admin: Callable, ai_generate: Callable
) -> APIRouter:
    r = APIRouter(prefix="/clinical", tags=["clinical-encounters"])
    return r
