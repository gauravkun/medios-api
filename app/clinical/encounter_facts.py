"""What the encounter form currently holds, as structured facts.

Read-only helpers shared by the history summary, the hub documents and the addendum change log. Missing and
unknown answers stay labelled as such: nothing here turns "not asked" into "no".
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import neuro
from . import schema as S
from .access import ClinicalRepo
from .engines import HistoryAndChecklistEngine

HISTORY_DOMAINS = (
    "past_medical",
    "past_surgical",
    "medications",
    "allergies",
    "family",
    "personal",
    "social",
    "risk_factors",
    "pregnancy",
    "other",
)

# ---------------- vitals validation (plausibility, NOT normality) ----------------
# Ranges reject physiologically impossible / mistyped values only. A value inside the
# range is NOT labelled normal; no conversion is applied; the original unit is stored.
VITAL_SPECS = {
    "bp": {"mmHg": (30, 300)},
    "hr": {"bpm": (10, 300)},
    "rr": {"/min": (1, 80)},
    "temp": {"°C": (25, 45), "°F": (77, 113)},
    "spo2": {"%": (30, 100)},
    "glucose": {"mg/dL": (10, 1500), "mmol/L": (0.5, 85)},
    "weight": {"kg": (0.3, 400), "lb": (0.6, 900)},
    "height": {"cm": (20, 260), "in": (8, 102)},
    "gcs": {"score": (3, 15)},
}
VITAL_LABELS = {
    "bp": "Blood pressure",
    "hr": "Heart rate",
    "rr": "Respiratory rate",
    "temp": "Temperature",
    "spo2": "SpO2",
    "glucose": "Blood glucose",
    "weight": "Weight",
    "height": "Height",
    "gcs": "GCS",
}


async def current_responses(repo: ClinicalRepo, eid: str) -> Dict[str, dict]:
    rows = await repo.find(S.CHECKLIST_RESPONSES, {"encounter_id": eid}, limit=20000, sort=[("revision", -1)])
    cur: Dict[str, dict] = {}
    for row in rows:
        cur.setdefault(row["item_id"], row)
    return cur


async def checklists_for(repo: ClinicalRepo, engine: HistoryAndChecklistEngine, enc: dict) -> List[dict]:
    cur = await current_responses(repo, enc["id"])
    out = []
    for c in enc.get("complaints", []):
        if not c.get("template_id"):
            continue
        tpl = await engine.load_template(c["template_id"])
        if not tpl:
            continue
        out.append(
            {
                "complaint_id": c["id"],
                "complaint": c["label"],
                "template_id": tpl["id"],
                "template": tpl,
                "responses": {k: v for k, v in cur.items() if v["template_id"] == tpl["id"]},
                "progress": engine.progress(tpl, cur),
            }
        )
    return out


async def structured_summary(repo: ClinicalRepo, engine: HistoryAndChecklistEngine, enc: dict) -> dict:
    cls = await checklists_for(repo, engine, enc)
    complaints = []
    for c in cls:
        pos, neg, unk, missing = [], [], [], []
        for s in c["template"]["sections"]:
            for it in s["items"]:
                cond = it.get("show_if")
                if cond and (c["responses"].get(cond["item_id"]) or {}).get("state") not in cond["states"]:
                    continue
                resp = c["responses"].get(it["id"])
                entry = {"item_id": it["id"], "question": it["text"], "section": s["title"]}
                if not resp:
                    missing.append({**entry, "required": it.get("required", False)})
                elif resp["state"] == "positive":
                    pos.append(
                        {
                            **entry,
                            "value": resp.get("value"),
                            "notes": resp.get("notes"),
                            "source": resp.get("source"),
                        }
                    )
                elif resp["state"] == "negative":
                    neg.append({**entry, "notes": resp.get("notes")})
                else:
                    unk.append({**entry, "state": resp["state"], "notes": resp.get("notes")})
        complaints.append(
            {
                "complaint": c["complaint"],
                "template_id": c["template"]["id"],
                "template_version": c["template"]["version"],
                "relevant_positives": pos,
                "relevant_negatives": neg,
                "unknown_or_unassessed": unk,
                "no_response": missing,
                "incomplete_sections": [x["title"] for x in c["progress"]["sections"] if x["incomplete"]],
            }
        )
    free_text = [c["label"] for c in enc["complaints"] if c["free_text"]]
    entries = await repo.find(S.ENCOUNTER_HISTORY_ENTRIES, {"encounter_id": enc["id"], "status": "active"}, 1000)
    by_domain: Dict[str, list] = {}
    for e in entries:
        by_domain.setdefault(e["domain"], []).append(
            {"state": e["state"], "text": e.get("text"), "source": e["source"]}
        )
    vit_rows = await repo.find(
        S.ENCOUNTER_VITALS, {"encounter_id": enc["id"], "status": "active"}, 1000, sort=[("captured_at", -1)]
    )
    latest: Dict[str, dict] = {}
    for v in vit_rows:
        latest.setdefault(
            v["name"], {k: v.get(k) for k in ("name", "value", "value_2", "unit", "captured_at", "source")}
        )
    exam = await repo.find(
        S.ENCOUNTER_FINDINGS, {"encounter_id": enc["id"], "category": "examination", "status": "active"}, 1000
    )
    pbp = await repo.find(
        S.ENCOUNTER_OBSERVATIONS, {"encounter_id": enc["id"], "kind": "pulse_bp"}, 1, sort=[("revision", -1)]
    )
    return {
        "neurology": neuro.facts(await neuro.latest(repo, enc["id"])),
        "pulse_bp_note": (pbp[0].get("note_text") or pbp[0].get("generated_note")) if pbp else None,
        "presenting_complaint": enc.get("presenting_complaint"),
        "free_text_complaints": free_text,
        "setting": enc.get("setting"),
        "encounter_at": enc.get("encounter_at"),
        "context": enc.get("context"),
        "complaints": complaints,
        "past_medical_history": by_domain.get("past_medical", []),
        "past_surgical_history": by_domain.get("past_surgical", []),
        "medication_history": by_domain.get("medications", []),
        "allergy_history": by_domain.get("allergies", []),
        "family_history": by_domain.get("family", []),
        "social_history": by_domain.get("social", []) + by_domain.get("personal", []),
        "risk_factors": by_domain.get("risk_factors", []),
        "pregnancy": by_domain.get("pregnancy", []),
        "other_history": by_domain.get("other", []),
        "history_domains_not_recorded": sorted(set(HISTORY_DOMAINS) - set(by_domain)),
        "vitals_latest": list(latest.values()),
        "vitals_not_recorded": sorted(set(VITAL_SPECS) - set(latest)),
        "examination_findings": [{"system": f["key"], "text": f["detail"]} for f in exam],
    }


def format_value(v: Any) -> str:
    if isinstance(v, dict) and {"amount", "unit"} <= set(v):
        a = v["amount"]
        n = int(a) if a == int(a) else a
        return f"{n} {v['unit'][:-1] if n == 1 else v['unit']}"
    return ", ".join(map(str, v)) if isinstance(v, list) else str(v)


def deterministic_hpi(st: dict) -> str:
    lines = []
    for c in st["complaints"]:
        pos = "; ".join(
            f"{p['question']}: {format_value(p['value']) if p['value'] is not None else 'present'}"
            for p in c["relevant_positives"]
        )
        neg = ", ".join(n["question"] for n in c["relevant_negatives"])
        unk = ", ".join(f"{u['question']} ({u['state'].replace('_', ' ')})" for u in c["unknown_or_unassessed"])
        lines.append(
            f"{c['complaint']}. Reported: {pos or 'none recorded'}."
            + (f" Explicitly denied: {neg}." if neg else "")
            + (f" Not known / not assessed: {unk}." if unk else "")
            + (f" {len(c['no_response'])} question(s) have no response." if c["no_response"] else "")
        )
    if st["free_text_complaints"]:
        lines.append("Additional complaints (free text): " + "; ".join(st["free_text_complaints"]) + ".")
    return "\n".join(lines) or "No presenting-complaint history recorded."
