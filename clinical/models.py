"""Pydantic models for the clinical foundation (Part 2).

Design rules enforced here:
- Raw observations (ENCOUNTER_OBSERVATIONS/VITALS/FINDINGS) are SEPARATE from AI
  interpretations (AI_ASSESSMENTS).
- Every observation keeps value + unit + timestamp + source; a missing value is
  never a negative finding (fields are Optional and default to None, not False).
- Checklist response state is separate from completion status.
- Assessments are immutable; reassessment creates a new version.
"""
from __future__ import annotations
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


# ---------- A. Patient & encounter ----------
class ClinicalEncounter(BaseModel):
    id: str
    owner_id: str                       # reuses existing doctor/user id (tenant isolation)
    organization_id: Optional[str] = None
    patient_id: Optional[str] = None    # references existing `patients`
    presenting_complaint: Optional[str] = None
    specialty: str = "general_medicine"
    presentation_key: Optional[str] = None
    setting: Optional[str] = None       # OPD / ER / ward / telemed
    age_years: Optional[float] = None   # privacy-aware: age preferred over DOB in clinical layer
    context: Optional[str] = None
    status: str = "open"
    created_by: str = ""
    updated_by: Optional[str] = None
    created_at: str = ""
    updated_at: Optional[str] = None


class Vital(BaseModel):
    """A single measured/reported value with full provenance."""
    name: str                           # e.g. sbp, dbp, hr, rr, temp_c, spo2, glucose, weight_kg, height_cm, gcs
    value: Optional[float] = None
    unit: Optional[str] = None
    source: str = "measured"            # measured|reported|imported|ai_extracted
    captured_at: Optional[str] = None


class EncounterVitals(BaseModel):
    id: str
    encounter_id: str
    owner_id: str
    vitals: List[Vital] = Field(default_factory=list)
    captured_at: str = ""


class EncounterObservation(BaseModel):
    id: str
    encounter_id: str
    owner_id: str
    key: str
    value: Optional[Any] = None
    unit: Optional[str] = None
    source: str = "measured"            # measured|reported|imported|ai_extracted
    observed_at: Optional[str] = None
    created_at: str = ""


class EncounterFinding(BaseModel):
    id: str
    encounter_id: str
    owner_id: str
    category: Optional[str] = None      # history | examination | investigation
    key: str
    state: Optional[str] = None         # positive|negative|unknown|not_assessed|not_applicable|unable_to_obtain
    detail: Optional[str] = None
    source: str = "measured"
    created_by: str = ""
    created_at: str = ""


# ---------- B. Checklist ----------
class ChecklistTemplate(BaseModel):
    id: str
    key: str                            # stable key, versioned
    version: int = 1
    title: str
    specialty: str = "general_medicine"
    presentation: Optional[str] = None
    active: bool = True
    created_at: str = ""


class ChecklistSection(BaseModel):
    id: str
    template_id: str
    title: str
    display_order: int = 0


class ChecklistItem(BaseModel):
    id: str
    section_id: str
    text: str
    item_type: str = "yes_no_unknown"   # yes_no_unknown|single_select|multi_select|numeric|text
    priority: str = "CORE"              # CORE|IMPORTANT|DIFFERENTIATING|HIGH_RISK|OPTIONAL
    display_order: int = 0


class ChecklistOption(BaseModel):
    id: str
    item_id: str
    label: str
    value: Optional[str] = None
    display_order: int = 0


class ChecklistResponse(BaseModel):
    id: str
    encounter_id: str
    item_id: str
    owner_id: str
    state: str = "not_assessed"         # the clinical answer (RESPONSE_STATES)
    completed: bool = False             # completion status — SEPARATE from the answer
    value: Optional[Any] = None
    source: str = "measured"
    created_by: str = ""
    created_at: str = ""
    updated_at: Optional[str] = None


# ---------- C. Knowledge ----------
class Specialty(BaseModel):
    id: str
    key: str
    name: str
    active: bool = True


class ClinicalPresentation(BaseModel):
    id: str
    key: str
    specialty: str
    name: str
    synonyms: List[str] = Field(default_factory=list)
    active: bool = True


class Disease(BaseModel):
    id: str
    key: str
    name: str
    specialties: List[str] = Field(default_factory=list)
    icd10: Optional[str] = None


class Manifestation(BaseModel):
    id: str
    key: str
    name: str
    kind: str = "symptom"               # symptom|sign


class DiseaseManifestation(BaseModel):
    id: str
    disease_id: str
    manifestation_id: str
    weight: Optional[float] = None      # association strength (data-driven, editable)
    typicality: Optional[str] = None    # typical|atypical|rare


class RedFlag(BaseModel):
    id: str
    key: str
    specialty: str = "general_medicine"
    presentation: Optional[str] = None
    description: str
    urgency: str = "urgent"
    evidence_source_id: Optional[str] = None


class Investigation(BaseModel):
    id: str
    key: str
    name: str
    category: Optional[str] = None      # lab|imaging|bedside
    evidence_source_id: Optional[str] = None


class ManagementPathway(BaseModel):
    id: str
    key: str
    disease_id: Optional[str] = None
    presentation: Optional[str] = None
    title: str
    steps: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_source_id: Optional[str] = None


# ---------- D. Assessment (immutable, versioned) ----------
class Differential(BaseModel):
    disease_key: Optional[str] = None
    label: str
    likelihood: Optional[str] = None    # high|moderate|low
    supporting_findings: List[str] = Field(default_factory=list)
    contradictory_findings: List[str] = Field(default_factory=list)


class MissingInfo(BaseModel):
    key: str
    label: str
    why: Optional[str] = None
    priority: str = "IMPORTANT"


class Recommendation(BaseModel):
    id: str
    assessment_id: str
    encounter_id: str
    kind: str = "next_step"             # next_step|investigation|management
    text: str
    status: str = "suggested"           # RECOMMENDATION_STATES
    evidence_available: bool = False
    created_at: str = ""
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[str] = None


class AiAssessment(BaseModel):
    """Immutable. A reassessment inserts a NEW document with version+1."""
    id: str
    encounter_id: str
    owner_id: str
    version: int = 1
    urgency: str = "routine"
    emergency_alerts: List[str] = Field(default_factory=list)
    differentials: List[Differential] = Field(default_factory=list)
    supporting_findings: List[str] = Field(default_factory=list)
    contradictory_findings: List[str] = Field(default_factory=list)
    missing_information: List[MissingInfo] = Field(default_factory=list)
    next_steps: List[str] = Field(default_factory=list)
    investigation_considerations: List[str] = Field(default_factory=list)
    management_considerations: List[str] = Field(default_factory=list)
    evidence_references: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    model: Optional[str] = None
    prompt_version: Optional[str] = None
    created_at: str = ""


# ---------- E. Evidence & RAG ----------
class EvidenceSource(BaseModel):
    id: str
    key: str
    title: str
    publisher: Optional[str] = None
    source_type: Optional[str] = None   # guideline|textbook|journal|protocol
    published_date: Optional[str] = None
    version: Optional[str] = None
    jurisdiction: Optional[str] = None
    reference: Optional[str] = None     # URL or bibliographic reference
    licence: Optional[str] = None
    last_verified: Optional[str] = None
    review_status: str = "draft"        # REVIEW_STATES
    reviewer: Optional[str] = None


class KnowledgeDocument(BaseModel):
    id: str
    source_id: str
    title: str
    review_status: str = "draft"
    created_at: str = ""


class KnowledgeChunk(BaseModel):
    id: str
    document_id: str                    # preserves source-document relationship
    source_id: str
    chunk_index: int = 0
    text: str
    # embedding deferred to a later part; no vector DB introduced now.
    embedding: Optional[List[float]] = None
    tokens: Optional[int] = None


class KnowledgeReview(BaseModel):
    id: str
    document_id: str
    reviewer: str
    decision: str = "in_review"         # REVIEW_STATES
    notes: Optional[str] = None
    created_at: str = ""


# ---------- F. Audit ----------
class AuditEvent(BaseModel):
    id: str
    actor_id: str
    action: str                         # e.g. finding_changed | recommendation_accepted
    entity_type: str
    entity_id: Optional[str] = None
    patient_id: Optional[str] = None
    detail: Optional[Dict[str, Any]] = None
    created_at: str = ""
