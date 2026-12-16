"""Shared building blocks for request bodies: reject unknown fields and cap every size.

Why: unknown fields silently accepted are a mass-assignment risk, and unbounded strings/lists let one
request consume memory and database space (OWASP API3/API4). The global 256 KB body limit is the
backstop; these caps give a clear 422 per field instead.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ID = Annotated[str, StringConstraints(min_length=1, max_length=64)]
Short = Annotated[str, StringConstraints(max_length=200)]
Medium = Annotated[str, StringConstraints(max_length=1000)]
LongText = Annotated[str, StringConstraints(max_length=50_000)]  # clinical free text

ReviewStatus = Literal["CLINICIAN_CONFIRMED", "CLINICIAN_EDITED", "CLINICIAN_REJECTED"]


class StrictBody(BaseModel):
    """Request body that rejects unknown fields (422) instead of ignoring them."""

    model_config = ConfigDict(extra="forbid")


class MedicationItem(BaseModel):
    """One medication in a confirm request. Extra keys are ignored: the handler copies only these fields."""

    generic_name: Short | None = None
    brand_name: Short | None = None
    strength: Short | None = None
    route: Short | None = None
    frequency: Short | None = None
    duration: Short | None = None
    indication: Medium | None = None
    source: Short | None = None


MedicationList = Annotated[list[MedicationItem], Field(max_length=50)]
