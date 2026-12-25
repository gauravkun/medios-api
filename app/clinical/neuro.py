"""Neurology section of the encounter form (ADR-028): saved findings plus the engine's results.

The engine runs in the app. Its output reaches us as client input, so it is typed and size-capped here and always
stored and printed as decision support, never as a diagnosis.
"""

from __future__ import annotations

from typing import Annotated, Any, Dict, List, Literal, Optional

from pydantic import Field, StringConstraints

from . import schema as S
from .access import ClinicalRepo
from .encounter_common import Strict

KIND = "neuro_case"
SUPPORT_NOTE = "Decision support from the neurology engine. Not a diagnosis; verify clinically."

LogicId = Literal[
    "tloc_seizure_vs_syncope",
    "stroke_type",
    "headache_primary_vs_secondary",
    "dementia_subtype",
    "parkinsonism_cause",
    "cns_demyelination",
    "acute_weakness",
    "myelopathy_cause",
]
Level = Literal[
    "cerebrum",
    "brainstem",
    "spinal_cord",
    "spinal_roots",
    "peripheral_nerve",
    "neuromuscular_junction",
    "muscle",
]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Line = Annotated[str, StringConstraints(min_length=1, max_length=500)]
Prob = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class LevelProb(Strict):
    level: Level
    prob: Prob


class Localisation(Strict):
    levels: List[LevelProb] = Field(min_length=1, max_length=7)
    sub: Optional[Name] = None
    low_confidence: bool
    supporting: List[Name] = Field(default_factory=list, max_length=60)


class RankedDx(Strict):
    dx: Name
    prob: Prob


class LogicOut(Strict):
    id: LogicId
    title: Name
    low_confidence: bool
    ranked: List[RankedDx] = Field(min_length=1, max_length=30)


class NextTests(Strict):
    source: Name
    tests: List[Line] = Field(max_length=40)


class EngineResults(Strict):
    engine_version: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    localisation: Optional[Localisation] = None
    logics: List[LogicOut] = Field(default_factory=list, max_length=8)
    next_tests: List[NextTests] = Field(default_factory=list, max_length=20)


class NeuroIn(Strict):
    case_text: str = Field("", max_length=20000)
    manual_logics: Dict[LogicId, bool] = Field(default_factory=dict)
    exam_done: List[Name] = Field(default_factory=list, max_length=400)  # checklist steps marked as examined
    results: Optional[EngineResults] = None
    expected_revision: Optional[int] = Field(None, ge=0)


def rank(results: Optional[dict]) -> None:
    """Strongest first, whatever order the client sent, because readers take the first entry as the top one."""
    if not results:
        return
    if results["localisation"]:
        results["localisation"]["levels"].sort(key=lambda x: -x["prob"])
    for lg in results["logics"]:
        lg["ranked"].sort(key=lambda x: -x["prob"])


async def latest(repo: ClinicalRepo, eid: str) -> Optional[dict]:
    rows = await repo.find(S.ENCOUNTER_OBSERVATIONS, {"encounter_id": eid, "kind": KIND}, 1, sort=[("revision", -1)])
    return rows[0] if rows else None


def content(rec: Optional[dict]) -> dict:
    """The doctor-visible content of one revision, for comparing two saves."""
    rec = rec or {}
    return {
        "case_text": rec.get("case_text") or "",
        "manual_logics": rec.get("manual_logics") or {},
        "exam_done": sorted(rec.get("exam_done") or []),
        "results": rec.get("results"),
    }


def is_blank(rec: Optional[dict]) -> bool:
    c = content(rec)
    return not (c["case_text"].strip() or c["manual_logics"] or c["exam_done"])


def pretty(key: str) -> str:
    return key.replace("_", " ").capitalize()


def brief(rec: Optional[dict]) -> Optional[dict]:
    """What the hub row shows."""
    if not rec or is_blank(rec):
        return None
    loc = (rec.get("results") or {}).get("localisation")
    return {
        "revision": rec["revision"],
        "saved_at": rec["created_at"],
        "has_findings": bool((rec.get("case_text") or "").strip()),
        "top_level": loc["levels"][0]["level"] if loc else None,
        "low_confidence": loc["low_confidence"] if loc else None,
    }


def facts(rec: Optional[dict]) -> Optional[dict]:
    """The neurology part of the structured encounter summary."""
    if not rec or is_blank(rec):
        return None
    return {
        "revision": rec["revision"],
        "findings": (rec.get("case_text") or "").strip() or None,
        "exam_steps_done": len(rec.get("exam_done") or []),
        "support": rec.get("results"),
        "support_note": SUPPORT_NOTE if rec.get("results") else None,
    }


def _pct(p: Any) -> str:
    return f"{round(float(p) * 100)}%"


def support_lines(results: Optional[dict]) -> List[str]:
    """Engine results as plain text lines for documents and the change log. Low-confidence output says so."""
    if not results:
        return []
    out: List[str] = []
    loc = results.get("localisation")
    if loc:
        top = ", ".join(f"{pretty(x['level'])} {_pct(x['prob'])}" for x in loc["levels"][:3])
        sub = f"; sub-site {pretty(loc['sub'])}" if loc.get("sub") and loc["sub"] != "no_call" else ""
        low = " (low confidence)" if loc["low_confidence"] else ""
        out.append(f"Localisation{low}: {top}{sub}")
    for lg in results.get("logics") or []:
        ranked = ", ".join(f"{pretty(x['dx'])} {_pct(x['prob'])}" for x in lg["ranked"][:3])
        out.append(f"{lg['title']}{' (low confidence)' if lg['low_confidence'] else ''}: {ranked}")
    tests: List[str] = []
    for g in results.get("next_tests") or []:
        tests += [t for t in g["tests"] if t not in tests]
    if tests:
        out.append("Tests suggested by the engine: " + "; ".join(tests))
    return out
