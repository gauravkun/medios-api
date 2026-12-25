"""General Medicine prototype history templates (Part 3): chest pain, fever, breathlessness.

PROTOTYPE CONTENT — NOT CLINICALLY VALIDATED. Must be reviewed by a qualified clinician
before production use (`clinical_validation` field says so on every template).

Every item supports the six response states (positive / negative / unknown /
not_assessed / not_applicable / unable_to_obtain). `response_type` adds an optional
value captured alongside the state: state_only | single_select | multi_select |
numeric | text | datetime | severity. `show_if` = conditional display rule.
IDs are deterministic so seeding is idempotent; content changes => bump VERSION.
"""

from __future__ import annotations

PRESENTATIONS = [
    {
        "key": "chest_pain",
        "name": "Chest pain",
        "specialty": "general_medicine",
        "category": "Cardiac",
        "department": "General Medicine",
        "synonyms": ["chest discomfort", "chest tightness"],
    },
    {
        "key": "fever",
        "name": "Fever",
        "specialty": "general_medicine",
        "category": "General",
        "department": "General Medicine",
        "synonyms": ["pyrexia", "high temperature"],
    },
    {
        "key": "breathlessness",
        "name": "Breathlessness",
        "specialty": "general_medicine",
        "category": "Respiratory",
        "department": "General Medicine",
        "synonyms": ["shortness of breath", "dyspnoea", "SOB"],
    },
]

ONSET = ["Sudden", "Gradual"]
PROGRESSION = ["Worsening", "Improving", "Static", "Intermittent"]


def _i(key, text, rtype="state_only", required=False, options=None, unit=None, show_if=None, help=None):
    return {
        "key": key,
        "text": text,
        "response_type": rtype,
        "required": required,
        "options": options or [],
        "unit": unit,
        "show_if": show_if,
        "help": help,
    }


def _after(parent):
    """Show only when `parent` was answered positive."""
    return {"item": parent, "states": ["positive"]}


TEMPLATES = {
    "chest_pain": {
        "title": "Chest pain history",
        "sections": [
            (
                "Pain characteristics",
                [
                    _i("onset", "Onset", "single_select", True, ONSET),
                    _i("duration", "Duration", "duration", True),
                    _i(
                        "site",
                        "Site",
                        "multi_select",
                        True,
                        ["Central / retrosternal", "Left chest", "Right chest", "Epigastric", "Back", "Diffuse"],
                    ),
                    _i(
                        "character",
                        "Character",
                        "single_select",
                        True,
                        [
                            "Pressure / heaviness",
                            "Tightness",
                            "Sharp / stabbing",
                            "Burning",
                            "Tearing",
                            "Dull ache",
                            "Pleuritic",
                        ],
                    ),
                    _i(
                        "radiation",
                        "Radiation",
                        "multi_select",
                        True,
                        ["Left arm", "Right arm", "Both arms", "Jaw", "Neck", "Back / interscapular", "Epigastrium"],
                    ),
                    _i("severity", "Severity (0–10)", "severity", True),
                    _i("progression", "Progression", "single_select", False, PROGRESSION),
                    _i(
                        "aggravating",
                        "Aggravating factors",
                        "multi_select",
                        False,
                        ["Exertion", "Deep breathing", "Movement / posture", "Food", "Lying flat", "Palpation"],
                    ),
                    _i(
                        "relieving",
                        "Relieving factors",
                        "multi_select",
                        False,
                        ["Rest", "Nitrates", "Sitting forward", "Antacids", "Analgesics"],
                    ),
                    _i("exertional", "Related to exertion", "state_only", True),
                ],
            ),
            (
                "Associated symptoms",
                [
                    _i("assoc_breathlessness", "Breathlessness", required=True),
                    _i("sweating", "Sweating", required=True),
                    _i("palpitations", "Palpitations"),
                    _i("syncope", "Syncope / pre-syncope", required=True),
                    _i("nausea_vomiting", "Nausea or vomiting"),
                    _i("cough_fever", "Cough or fever"),
                ],
            ),
            (
                "Background",
                [
                    _i(
                        "prev_cardiac",
                        "Previous cardiac disease",
                        "text",
                        True,
                        help="e.g. MI, PCI/CABG, heart failure",
                    ),
                    _i(
                        "cv_risk",
                        "Cardiovascular risk factors",
                        "multi_select",
                        True,
                        [
                            "Hypertension",
                            "Diabetes",
                            "Dyslipidaemia",
                            "Smoking",
                            "Obesity",
                            "Chronic kidney disease",
                            "Family history of premature CAD",
                        ],
                    ),
                    _i("medications", "Relevant medication history", "text"),
                    _i("family_history", "Relevant family history", "text"),
                ],
            ),
        ],
    },
    "fever": {
        "title": "Fever history",
        "sections": [
            (
                "Fever characteristics",
                [
                    _i("onset", "Onset", "single_select", True, ONSET),
                    _i("duration", "Duration", "duration", True),
                    _i(
                        "pattern",
                        "Pattern",
                        "single_select",
                        False,
                        ["Continuous", "Intermittent", "Remittent", "Evening rise", "Relapsing"],
                    ),
                    _i("max_temp", "Maximum recorded temperature", "numeric", False, unit="°C"),
                    _i("chills_rigors", "Chills / rigors", required=True),
                    _i("sweating", "Sweating"),
                ],
            ),
            (
                "Associated symptoms",
                [
                    _i("cough", "Cough", required=True),
                    _i("breathlessness", "Breathlessness", required=True),
                    _i("headache", "Headache"),
                    _i("altered_sensorium", "Altered sensorium", required=True),
                    _i("rash", "Rash"),
                    _i("joint", "Joint symptoms"),
                    _i("abdominal", "Abdominal symptoms"),
                    _i("urinary", "Urinary symptoms", required=True),
                    _i("gi", "Gastrointestinal symptoms (vomiting / diarrhoea)"),
                ],
            ),
            (
                "Exposure & background",
                [
                    _i("travel", "Recent travel", "text", True),
                    _i("exposure", "Exposure history (sick contacts, animals, water, insects)", "text"),
                    _i("prev_infection", "Previous infection", "text"),
                    _i("immunisation", "Immunisation history", "text"),
                    _i("antibiotics", "Medication / antibiotic history", "text", True),
                    _i(
                        "comorbidities",
                        "Relevant comorbidities",
                        "multi_select",
                        False,
                        [
                            "Diabetes",
                            "Immunosuppression",
                            "HIV",
                            "Chronic kidney disease",
                            "Chronic liver disease",
                            "Malignancy",
                            "Pregnancy",
                        ],
                    ),
                ],
            ),
        ],
    },
    "breathlessness": {
        "title": "Breathlessness history",
        "sections": [
            (
                "Breathlessness characteristics",
                [
                    _i("onset", "Onset", "single_select", True, ONSET),
                    _i("duration", "Duration", "duration", True),
                    _i("progression", "Progression", "single_select", False, PROGRESSION),
                    _i("severity", "Severity (0–10)", "severity", False),
                    _i(
                        "exertional_limit",
                        "Exertional limitation",
                        "single_select",
                        True,
                        ["Strenuous exertion only", "Walking on flat", "Minimal exertion", "At rest"],
                    ),
                    _i("at_rest", "Breathless at rest", required=True),
                    _i("orthopnoea", "Orthopnoea", required=True),
                    _i("pnd", "Paroxysmal nocturnal dyspnoea"),
                ],
            ),
            (
                "Associated symptoms",
                [
                    _i("wheeze", "Wheeze"),
                    _i("cough", "Cough", required=True),
                    _i("sputum", "Sputum", "text", show_if=_after("cough"), help="colour, volume"),
                    _i("chest_pain", "Chest pain", required=True),
                    _i("fever", "Fever"),
                    _i("haemoptysis", "Haemoptysis", required=True),
                    _i("palpitations", "Palpitations"),
                    _i("syncope", "Syncope"),
                    _i("oedema", "Peripheral oedema"),
                ],
            ),
            (
                "Background",
                [
                    _i("prev_resp_cardiac", "Previous respiratory or cardiac disease", "text", True),
                    _i("smoking_exposure", "Smoking and occupational / environmental exposure", "text", True),
                    _i("medications", "Relevant medication history", "text"),
                ],
            ),
        ],
    },
}

VERSION = 1
# v2 (Part 3 rev): duration questions use a structured {amount, unit} answer (slider + exact
# number) instead of free text. Templates containing a duration item are published as v2;
# v1 stays untouched for any encounter already pinned to it.
DURATION_UNITS = ["minutes", "hours", "days", "weeks", "months", "years"]


def version_for(tpl: dict) -> int:
    return 2 if any(it["response_type"] == "duration" for _t, its in tpl["sections"] for it in its) else 1


CLINICAL_VALIDATION = "PROTOTYPE — not clinically validated; requires qualified clinician review before production use"


def template_key(presentation: str) -> str:
    return f"gm_{presentation}"


def build_documents(presentation: str, version: int | None = None, tpl: dict | None = None):
    """Return (template, sections, items, options) docs with deterministic ids."""
    tpl = tpl or TEMPLATES[presentation]
    version = version or version_for(tpl)
    tkey = template_key(presentation)
    tid = f"{tkey}.v{version}"
    template = {
        "id": tid,
        "key": tkey,
        "version": version,
        "title": tpl["title"],
        "specialty": "general_medicine",
        "presentation": presentation,
        "status": "approved",
        "active": True,
        "clinical_validation": CLINICAL_VALIDATION,
    }
    sections, items, options = [], [], []
    for s_idx, (title, its) in enumerate(tpl["sections"]):
        sid = f"{tid}.s{s_idx + 1}"
        sections.append({"id": sid, "template_id": tid, "title": title, "display_order": s_idx})
        for i_idx, it in enumerate(its):
            iid = f"{tid}.{it['key']}"
            show_if = None
            if it["show_if"]:
                show_if = {"item_id": f"{tid}.{it['show_if']['item']}", "states": it["show_if"]["states"]}
            items.append(
                {
                    "id": iid,
                    "section_id": sid,
                    "template_id": tid,
                    "key": it["key"],
                    "text": it["text"],
                    "response_type": it["response_type"],
                    "required": it["required"],
                    "unit": it["unit"],
                    "help": it["help"],
                    "show_if": show_if,
                    "display_order": i_idx,
                }
            )
            for o_idx, label in enumerate(it["options"]):
                options.append(
                    {
                        "id": f"{iid}.o{o_idx + 1}",
                        "item_id": iid,
                        "label": label,
                        "value": label,
                        "display_order": o_idx,
                    }
                )
    return template, sections, items, options


# ---------------- Existing MediOS complaint library -> versioned checklist templates ----------------
# Every chief complaint MediOS already used (seed_data, 170 complaints) becomes a presentation +
# an approved v1 checklist stored in checklist_templates/sections/items/options. The three GM
# complaints above keep their dedicated detailed templates.
_LIB_TYPES = {
    "single_select": "single_select",
    "multi_select": "multi_select",
    "yes_no": "state_only",
    "scale": "severity",
    "number": "numeric",
    "duration": "duration",
    "text": "text",
}
_REQUIRED_LABELS = {"onset", "duration", "site", "location", "severity", "character"}


def _slug(s: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in (s or "general").lower()).strip("_")


def library_presentation(doc: dict) -> dict:
    return {
        "key": doc["id"],
        "name": doc.get("display_name") or doc["name"],
        "specialty": _slug(doc.get("department") or "General Medicine"),
        "category": doc.get("category") or doc.get("system") or "General",
        "department": doc.get("department"),
        "synonyms": [],
        "source": "medios_complaint_library",
    }


def library_template(doc: dict) -> dict:
    sections = []
    for sec in doc.get("question_schema", {}).get("sections", []):
        its = [
            _i(
                f["id"],
                f["label"],
                _LIB_TYPES.get(f.get("type"), "text"),
                f["label"].split(" (")[0].strip().lower() in _REQUIRED_LABELS,
                f.get("options") or [],
                help=None,
            )
            for f in sec.get("fields", [])
        ]
        if its:
            sections.append((sec["name"], its))
    return {"title": f"{library_presentation(doc)['name']} history", "sections": sections}


def build_library_documents(doc: dict, version: int | None = None):
    pres = library_presentation(doc)
    t, s, i, o = build_documents(doc["id"], version, library_template(doc))
    t["specialty"] = pres["specialty"]
    return pres, (t, s, i, o)
