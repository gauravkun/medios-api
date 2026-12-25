"""Request bodies for the legacy routes in server.py: unknown fields rejected, every field size-capped.

Pure pydantic (no I/O), so they are unit-testable without a database.
"""

from __future__ import annotations

from typing import Annotated, Dict, List, Optional

from pydantic import Field, StringConstraints, model_validator

from app.schemas.request_models import (
    ID,
    LongText,
    MedicationList,
    Medium,
    ReviewStatus,
    Short,
    StrictBody,
)


class GoogleSignInBody(StrictBody):
    id_token: Annotated[str, StringConstraints(min_length=20, max_length=4096)]


class ProfileBody(StrictBody):
    name: Optional[Short] = None
    specialization: Optional[Short] = None
    registration_number: Optional[Short] = None
    clinic: Optional[Short] = None
    documentation_style: Optional[Short] = None
    onboarded: Optional[bool] = None


class EcgAnalyzeBody(StrictBody):
    attachment_id: ID
    encounter_id: Optional[ID] = None
    patient_id: ID


class EcgReviewBody(StrictBody):
    clinician_interpretation: LongText
    review_status: ReviewStatus


class EcgStructuredBody(StrictBody):
    rate_bpm: Optional[float] = Field(None, ge=0, le=400)
    rhythm: Optional[Short] = None
    regularity: Optional[Short] = None
    axis: Optional[Short] = None
    pr_ms: Optional[float] = Field(None, ge=0, le=2000)
    qrs_ms: Optional[float] = Field(None, ge=0, le=2000)
    qtc_ms: Optional[float] = Field(None, ge=0, le=2000)
    st_grid: Optional[
        Dict[Annotated[str, StringConstraints(max_length=8)], Annotated[str, StringConstraints(max_length=8)]]
    ] = Field(None, max_length=12)  # {lead: "STE"|"STD"|"TINV"|"ISO"}
    conduction: Optional[Short] = None
    impression: Optional[Medium] = None


class FavouriteBody(StrictBody):
    complaint_id: ID


class FavouriteOrderBody(StrictBody):
    complaint_ids: List[ID] = Field(max_length=500)


class CustomComplaintBody(StrictBody):
    display_name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    department: Short = "General Medicine"
    category: Short = "Custom"


class PatientUpdate(StrictBody):
    """PATCH body: every field optional, so a client can send only what changed; null clears a field."""

    first_name: Optional[Annotated[str, StringConstraints(min_length=1, max_length=100)]] = None
    middle_name: Optional[Annotated[str, StringConstraints(max_length=100)]] = None
    last_name: Optional[Annotated[str, StringConstraints(max_length=100)]] = None
    date_of_birth: Optional[Annotated[str, StringConstraints(max_length=32)]] = None
    age: Optional[int] = Field(None, ge=0, le=150)
    sex: Optional[Annotated[str, StringConstraints(max_length=32)]] = None
    phone: Optional[Annotated[str, StringConstraints(max_length=40)]] = None
    email: Optional[Annotated[str, StringConstraints(max_length=254)]] = None
    address: Optional[Medium] = None
    blood_group: Optional[Annotated[str, StringConstraints(max_length=8)]] = None
    allergies: Optional[List[Short]] = Field(None, max_length=50)
    height: Optional[float] = Field(None, ge=0, le=300)
    weight: Optional[float] = Field(None, ge=0, le=700)
    emergency_contact: Optional[Short] = None
    mrn: Optional[Annotated[str, StringConstraints(max_length=64)]] = None

    @model_validator(mode="after")
    def _first_name_cannot_be_cleared(self):
        if "first_name" in self.model_fields_set and self.first_name is None:
            raise ValueError("first_name cannot be cleared")
        return self

    def changes(self) -> Dict[str, object]:
        """Only the fields the client sent. An explicit null clears that field (first_name excepted)."""
        return self.model_dump(exclude_unset=True)


class PatientBody(PatientUpdate):
    """POST body: same fields, but a first name is required."""

    first_name: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class EncounterBody(StrictBody):
    patient_id: ID
    department: Optional[Short] = "General Medicine"
    encounter_type: Optional[Annotated[str, StringConstraints(max_length=32)]] = "OPD"
    encounter_date: Optional[Annotated[str, StringConstraints(max_length=40)]] = None


class GenerateBody(StrictBody):
    encounter_id: ID
    doc_type: Annotated[str, StringConstraints(min_length=1, max_length=64)]


class DocEditBody(StrictBody):
    content: LongText
    title: Optional[Short] = None


class ExtractBody(StrictBody):
    attachment_id: ID


class ConfirmMedsBody(StrictBody):
    patient_id: ID
    encounter_id: Optional[ID] = None
    medications: MedicationList
