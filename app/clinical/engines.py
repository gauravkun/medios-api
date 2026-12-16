"""Clinical Intelligence engines — INTERFACE SCAFFOLDING ONLY (Part 2).

Each engine has a single, clear responsibility and a typed interface. NO clinical
reasoning is implemented here (that is Part 3+). Methods raise NotImplementedError
so nothing can silently emit fabricated clinical output. The orchestrator wires the
dependency graph but is not called from any live request path yet.

Dependency boundaries (see ARCHITECTURE_PART2.md):
  Orchestrator -> all engines
  PatientContextManager -> (reads clinical_encounters, patients)
  ClinicalDataParser -> ENCOUNTER_OBSERVATIONS/FINDINGS/VITALS
  HistoryAndChecklistEngine -> CHECKLIST_* + ClinicalDataParser
  EmergencyScreeningEngine -> RED_FLAGS + ClinicalKnowledgeEngine
  PatternRecognition/DifferentialDiagnosis -> ClinicalKnowledgeEngine
  Investigation/Management -> ClinicalKnowledgeEngine + EvidenceValidationEngine
  EvidenceValidationEngine -> EVIDENCE_SOURCES/KNOWLEDGE_*
  ReassessmentEngine -> AI_ASSESSMENTS (versioning)
  ClinicalOutputFormatter -> AiAssessment -> readable output
"""

from __future__ import annotations
from typing import Any, Dict, List, Optional, Protocol

_PART3 = "Clinical reasoning is implemented in Part 3+. Part 2 provides interfaces only."


class ClinicalContext(Protocol):
    encounter_id: str
    owner_id: str


class BaseEngine:
    """Common base. Engines are stateless services holding a db handle."""

    name = "base"
    responsibility = ""

    def __init__(self, db):
        self.db = db

    def describe(self) -> Dict[str, str]:
        return {"name": self.name, "responsibility": self.responsibility}


class PatientContextManager(BaseEngine):
    name = "PatientContextManager"
    responsibility = "Assemble a privacy-aware clinical context (patient, encounter, prior data)."

    async def build_context(self, encounter_id: str, owner_id: str) -> Dict[str, Any]:
        raise NotImplementedError(_PART3)


class ClinicalDataParser(BaseEngine):
    name = "ClinicalDataParser"
    responsibility = "Normalise raw inputs into structured observations/findings/vitals with provenance."

    async def parse(self, context: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError(_PART3)


class HistoryAndChecklistEngine(BaseEngine):
    """Retrieves APPROVED, versioned checklist templates and assembles them (sections,
    items, options) for an encounter. Implemented in Part 3. Contains NO reasoning."""

    name = "HistoryAndChecklistEngine"
    responsibility = "Drive adaptive checklists; record response state separate from completion."

    async def applicable_templates(self, specialty: str, presentation: Optional[str]) -> List[Dict]:
        """Latest approved+active version per presentation (used when a complaint is added)."""
        q = {"specialty": specialty, "status": "approved", "active": True}
        if presentation:
            q["presentation"] = presentation
        docs = await self.db.checklist_templates.find(q, {"_id": 0}).sort("version", -1).to_list(50)
        latest: Dict[str, Dict] = {}
        for d in docs:
            latest.setdefault(d["presentation"], d)
        return list(latest.values())

    async def load_template(self, template_id: str) -> Optional[Dict]:
        """Exact pinned version (an encounter keeps the version it started with)."""
        tpl = await self.db.checklist_templates.find_one({"id": template_id}, {"_id": 0})
        if not tpl:
            return None
        sections = (
            await self.db.checklist_sections.find({"template_id": template_id}, {"_id": 0})
            .sort("display_order", 1)
            .to_list(100)
        )
        items = (
            await self.db.checklist_items.find({"template_id": template_id}, {"_id": 0})
            .sort("display_order", 1)
            .to_list(1000)
        )
        opts = (
            await self.db.checklist_options.find({"item_id": {"$in": [i["id"] for i in items]}}, {"_id": 0})
            .sort("display_order", 1)
            .to_list(5000)
        )
        by_item: Dict[str, List[Dict]] = {}
        for o in opts:
            by_item.setdefault(o["item_id"], []).append(o)
        for s in sections:
            s["items"] = [{**i, "options": by_item.get(i["id"], [])} for i in items if i["section_id"] == s["id"]]
        tpl["sections"] = sections
        return tpl

    @staticmethod
    def progress(template: Dict, current: Dict[str, Dict]) -> Dict:
        """Completion = whether a response STATE was recorded — never whether findings are
        positive/negative. Hidden conditional items are excluded."""
        out_sections, tot, done, req_tot, req_done = [], 0, 0, 0, 0
        states: Dict[str, int] = {}
        for s in template["sections"]:
            s_tot = s_done = s_req = s_req_done = 0
            for it in s["items"]:
                cond = it.get("show_if")
                if cond and (current.get(cond["item_id"]) or {}).get("state") not in cond["states"]:
                    continue
                r = current.get(it["id"])
                s_tot += 1
                s_req += 1 if it.get("required") else 0
                if r:
                    s_done += 1
                    s_req_done += 1 if it.get("required") else 0
                    states[r["state"]] = states.get(r["state"], 0) + 1
            out_sections.append(
                {
                    "section_id": s["id"],
                    "title": s["title"],
                    "answered": s_done,
                    "total": s_tot,
                    "required_answered": s_req_done,
                    "required_total": s_req,
                    "incomplete": s_req_done < s_req,
                }
            )
            tot, done, req_tot, req_done = tot + s_tot, done + s_done, req_tot + s_req, req_done + s_req_done
        return {
            "answered": done,
            "total": tot,
            "required_answered": req_done,
            "required_total": req_tot,
            "by_state": states,
            "sections": out_sections,
        }


class EmergencyScreeningEngine(BaseEngine):
    name = "EmergencyScreeningEngine"
    responsibility = "Screen findings against red flags; surface urgency. Never auto-diagnose."

    async def screen(self, context: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError(_PART3)


class ClinicalKnowledgeEngine(BaseEngine):
    name = "ClinicalKnowledgeEngine"
    responsibility = "Serve maintainable medical knowledge (diseases, manifestations, rules) from the DB."

    async def knowledge_for(self, presentation: str) -> Dict[str, Any]:
        raise NotImplementedError(_PART3)


class PatternRecognitionEngine(BaseEngine):
    name = "PatternRecognitionEngine"
    responsibility = "Match structured findings to known clinical patterns."

    async def recognise(self, context: Dict[str, Any]) -> List[Dict]:
        raise NotImplementedError(_PART3)


class DifferentialDiagnosisEngine(BaseEngine):
    name = "DifferentialDiagnosisEngine"
    responsibility = "Produce ranked differentials with supporting/contradictory findings."

    async def differentials(self, context: Dict[str, Any]) -> List[Dict]:
        raise NotImplementedError(_PART3)


class MissingInformationEngine(BaseEngine):
    name = "MissingInformationEngine"
    responsibility = "Identify undocumented items; a blank is 'not documented', never negative."

    async def missing(self, context: Dict[str, Any]) -> List[Dict]:
        raise NotImplementedError(_PART3)


class NextBestStepEngine(BaseEngine):
    name = "NextBestStepEngine"
    responsibility = "Suggest next clinical steps for clinician review."

    async def next_steps(self, context: Dict[str, Any]) -> List[Dict]:
        raise NotImplementedError(_PART3)


class InvestigationRecommendationEngine(BaseEngine):
    name = "InvestigationRecommendationEngine"
    responsibility = "Recommend investigations, each with traceable evidence or 'evidence unavailable'."

    async def investigations(self, context: Dict[str, Any]) -> List[Dict]:
        raise NotImplementedError(_PART3)


class ManagementSupportEngine(BaseEngine):
    name = "ManagementSupportEngine"
    responsibility = "Surface management pathways/considerations. No autonomous prescribing."

    async def management(self, context: Dict[str, Any]) -> List[Dict]:
        raise NotImplementedError(_PART3)


class EvidenceValidationEngine(BaseEngine):
    name = "EvidenceValidationEngine"
    responsibility = "Gate recommendations on reviewed/approved evidence; attach references."

    async def validate(self, recommendations: List[Dict]) -> List[Dict]:
        raise NotImplementedError(_PART3)


class ReassessmentEngine(BaseEngine):
    name = "ReassessmentEngine"
    responsibility = "Create a new immutable assessment version on re-evaluation; never overwrite."

    async def reassess(self, encounter_id: str, owner_id: str) -> Dict[str, Any]:
        raise NotImplementedError(_PART3)


class ClinicalOutputFormatter(BaseEngine):
    name = "ClinicalOutputFormatter"
    responsibility = "Render an immutable assessment into a professional, clinician-facing output."

    async def format(self, assessment: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError(_PART3)


# Engine registry (order ~ data-flow stages).
ENGINE_CLASSES = [
    PatientContextManager,
    ClinicalDataParser,
    HistoryAndChecklistEngine,
    EmergencyScreeningEngine,
    ClinicalKnowledgeEngine,
    PatternRecognitionEngine,
    DifferentialDiagnosisEngine,
    MissingInformationEngine,
    NextBestStepEngine,
    InvestigationRecommendationEngine,
    ManagementSupportEngine,
    EvidenceValidationEngine,
    ReassessmentEngine,
    ClinicalOutputFormatter,
]


class ClinicalIntelligenceOrchestrator(BaseEngine):
    name = "ClinicalIntelligenceOrchestrator"
    responsibility = "Coordinate engines into a single clinician-reviewed assessment pipeline."

    def __init__(self, db):
        super().__init__(db)
        self.engines = {c.name: c(db) for c in ENGINE_CLASSES}

    def registry(self) -> List[Dict[str, str]]:
        out = [self.describe()]
        out += [e.describe() for e in self.engines.values()]
        return out

    async def run(self, encounter_id: str, owner_id: str) -> Dict[str, Any]:
        # Wiring exists; execution is Part 3. Explicitly refuse to fabricate output.
        raise NotImplementedError(_PART3)
