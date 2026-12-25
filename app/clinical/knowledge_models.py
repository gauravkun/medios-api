"""Part 4 — Structured clinical knowledge: validated input models and the shared record envelope.

Every structured knowledge record (disease, manifestation, relationship, rule, investigation,
pathway, red flag, contraindication, evidence source) is stored as an immutable-by-version
document: {key, version, status, ...entity fields, evidence[], review_history[]}.
- A new version never overwrites an approved one; approval of v(n+1) marks v(n) superseded.
- Evidence items pin the exact source *version id* used.
- No diagnostic weights / probabilities exist anywhere in these models (by design).
"""

from __future__ import annotations
import re
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import schema as S

# Review lifecycle (Part 4). Only "approved" can support active clinical use.
K_STATES = ["draft", "processing", "awaiting_review", "approved", "rejected", "superseded", "archived"]
EDITABLE_STATES = {"draft", "rejected"}
SOURCE_TYPES = Literal[
    "official_guideline",
    "government_guidance",
    "professional_society",
    "peer_reviewed_research",
    "licensed_textbook",
    "institutional_protocol",
]
CREATED_KINDS = Literal["human", "ai_compiled", "ai_extracted"]
KEY_RX = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,80}$")
DATE_RX = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
T = lambda n=300: Field(default="", max_length=n)  # noqa: E731
L = lambda: Field(default_factory=list, max_length=60)  # noqa: E731


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EvidenceRef(Strict):
    source_key: str = Field(min_length=2, max_length=90)
    locator: str = Field(default="", max_length=200)  # section / page / table / recommendation no.
    statement: str = Field(default="", max_length=1000)  # what THIS source says (kept per source)


class Base(Strict):
    key: str
    evidence: List[EvidenceRef] = Field(default_factory=list, max_length=20)
    conflict: bool = False  # sources disagree — statements kept separately, never merged
    conflict_note: str = T(1000)
    verification_note: str = T(1000)

    @field_validator("key")
    @classmethod
    def _key(cls, v):
        if not KEY_RX.match(v):
            raise ValueError("key must be lowercase letters, digits, _ or - (2–80 chars)")
        return v


class DiseaseIn(Base):
    name: str = Field(min_length=2, max_length=200)
    synonyms: List[str] = L()
    specialty: str = "general_medicine"
    description: str = T(2000)
    age_groups: List[Literal["neonate", "child", "adolescent", "adult", "older_adult", "all"]] = L()
    settings: List[Literal["OPD", "ER", "Ward", "ICU", "community", "all"]] = L()
    category: str = T(100)
    presentations: List[str] = L()
    differential_keys: List[str] = L()  # "consider also" links between diseases — no weights
    icd10: Optional[str] = Field(default=None, max_length=20)


class ManifestationIn(Base):
    name: str = Field(min_length=2, max_length=200)
    kind: Literal["symptom", "sign", "risk_factor", "history", "examination", "laboratory", "imaging"]
    description: str = T(1000)


class RelationshipIn(Base):
    disease_key: str
    manifestation_key: str
    relation_type: Literal[
        "typical_feature", "associated_feature", "risk_factor", "red_flag", "supporting_finding", "complication"
    ]
    clinical_context: str = T(500)
    population: str = T(300)
    exceptions: List[str] = L()


class RuleIn(Base):
    name: str = Field(min_length=2, max_length=200)
    clinical_context: str = T(500)
    presentation: Optional[str] = None
    required_inputs: List[str] = L()
    conditions: List[str] = L()
    output: str = T(1000)
    severity: Literal["info", "caution", "warning", "critical"] = "info"
    exceptions: List[str] = L()


class Finding(Strict):
    disease_key: str = Field(max_length=90)
    finding: str = Field(max_length=500)


class InvestigationIn(Base):
    name: str = Field(min_length=2, max_length=200)
    category: Literal["bedside", "laboratory", "imaging", "microbiology", "physiological", "other"] = "other"
    purpose: str = T(1000)
    presentations: List[str] = L()
    disease_keys: List[str] = L()
    expected_findings: List[Finding] = L()
    limitations: List[str] = L()
    precautions: List[str] = L()


class PathwayIn(Base):
    title: str = Field(min_length=2, max_length=200)
    clinical_scenario: str = T(1000)
    presentation: Optional[str] = None
    disease_key: Optional[str] = None
    initial_assessment: List[str] = L()
    management_considerations: List[str] = L()
    escalation_conditions: List[str] = L()
    contraindications: List[str] = L()
    monitoring: List[str] = L()
    reassessment: List[str] = L()


class RedFlagIn(Base):
    title: str = Field(min_length=2, max_length=200)
    presentation: Optional[str] = None
    triggering_findings: List[str] = L()
    population: str = T(300)
    required_action: str = T(500)
    urgency: Literal["urgent", "emergency"] = "urgent"
    exceptions: List[str] = L()


class ContraindicationIn(Base):
    subject: str = Field(min_length=2, max_length=200)
    context: str = T(500)
    statement: str = Field(min_length=3, max_length=1000)
    population: str = T(300)
    exceptions: List[str] = L()


class SourceIn(Strict):
    key: str
    title: str = Field(min_length=3, max_length=400)
    publisher: str = Field(min_length=2, max_length=300)  # author or publishing organisation
    authors: str = T(400)
    source_type: SOURCE_TYPES
    published_date: str
    edition: str = T(100)
    jurisdiction: str = Field(min_length=2, max_length=60)  # India / International / Europe / USA / UK ...
    reference: str = Field(min_length=5, max_length=600)  # URL or bibliographic reference
    licence: str = T(300)
    permitted_use: str = T(300)
    last_verified: Optional[str] = None
    verification_note: str = T(1000)

    @field_validator("key")
    @classmethod
    def _key(cls, v):
        if not KEY_RX.match(v):
            raise ValueError("key must be lowercase letters, digits, _ or - (2–80 chars)")
        return v

    @field_validator("published_date", "last_verified")
    @classmethod
    def _date(cls, v):
        if v is not None and not DATE_RX.match(v):
            raise ValueError("date must be YYYY, YYYY-MM or YYYY-MM-DD")
        return v

    @field_validator("reference")
    @classmethod
    def _ref(cls, v):
        if v.lower().startswith(("http:", "https:")) and not re.match(r"^https?://[^\s/$.?#].[^\s]*$", v):
            raise ValueError("invalid URL")
        return v


# entity slug -> (collection, input model, display field)
ENTITIES: Dict[str, tuple] = {
    "sources": (S.EVIDENCE_SOURCES, SourceIn, "title"),
    "diseases": (S.DISEASES, DiseaseIn, "name"),
    "manifestations": (S.MANIFESTATIONS, ManifestationIn, "name"),
    "relationships": (S.DISEASE_MANIFESTATIONS, RelationshipIn, "key"),
    "rules": (S.CLINICAL_RULES, RuleIn, "name"),
    "investigations": (S.INVESTIGATIONS, InvestigationIn, "name"),
    "pathways": (S.MANAGEMENT_PATHWAYS, PathwayIn, "title"),
    "red-flags": (S.RED_FLAGS, RedFlagIn, "title"),
    "contraindications": (S.CONTRAINDICATIONS, ContraindicationIn, "subject"),
}
ENVELOPE = {
    "id",
    "key",
    "version",
    "status",
    "created_at",
    "created_by",
    "created_by_kind",
    "updated_at",
    "updated_by",
    "review_history",
    "previous_version_id",
    "change_summary",
    "approved_by",
    "approved_by_name",
    "approved_at",
    "superseded_by",
    "rejection_reason",
    "evidence_resolved",
}


def diff(old: Dict[str, Any], new: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Field-level change list between two versions (envelope fields ignored)."""
    out = []
    for k in sorted(set(old) | set(new)):
        if k in ENVELOPE or k == "_id":
            continue
        if old.get(k) != new.get(k):
            out.append({"field": k, "from": old.get(k), "to": new.get(k)})
    return out
