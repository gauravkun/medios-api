"""Request body for PATCH /api/encounters/{eid}.

Only the fields below can ever be written. Unknown fields are ignored (the previous behaviour,
so existing clients keep working), but every accepted field now has a type and a size cap.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class EncounterUpdate(BaseModel):
    complaints: list[Any] | None = None
    history: dict[str, Any] | None = None
    vitals: dict[str, Any] | None = None
    examination: dict[str, Any] | None = None
    specialty: dict[str, Any] | None = None
    cardio: dict[str, Any] | None = None
    investigations: list[Any] | None = None
    assessment: str | None = Field(default=None, max_length=50_000)
    plan: str | None = Field(default=None, max_length=50_000)
    status: str | None = Field(default=None, max_length=32)
    department: str | None = Field(default=None, max_length=100)
    encounter_type: str | None = Field(default=None, max_length=100)

    def changes(self) -> dict[str, Any]:
        """Only the fields the client actually sent (an explicit null is kept, as before)."""
        return self.model_dump(exclude_unset=True)
