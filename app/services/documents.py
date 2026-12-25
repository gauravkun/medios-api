"""Pure text builders and system prompts for generated clinical documents."""

from app.data import cardio_data
from app.data.seed_data import FORM_SCHEMAS


def _fmt_answer(field_id, value):
    if value is None or value == "" or value == []:
        return None
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        if "value" in value and "unit" in value:
            return f"{value.get('value')} {value.get('unit')}"
        return ", ".join(f"{k}: {v}" for k, v in value.items() if v)
    return str(value)


def build_complaint_summary(complaint) -> str:
    lines = [f"Complaint: {complaint.get('display_name')}"]
    schema = complaint.get("question_schema") or {}
    answers = complaint.get("answers") or {}
    label_map = {}
    for sec in schema.get("sections", []):
        for f in sec.get("fields", []):
            label_map[f["id"]] = f["label"]
    for fid, val in answers.items():
        formatted = _fmt_answer(fid, val)
        if formatted:
            lines.append(f"  - {label_map.get(fid, fid)}: {formatted}")
    return "\n".join(lines)


def render_form(schema, answers) -> str:
    """Render a structured form (history/exam/specialty) into labeled text lines."""
    if not answers:
        return ""
    label_map = {}
    for sec in schema.get("sections", []):
        for f in sec.get("fields", []):
            label_map[f["id"]] = f["label"]
    lines = []
    for fid, val in answers.items():
        formatted = _fmt_answer(fid, val)
        if formatted:
            lines.append(f"  - {label_map.get(fid, fid)}: {formatted}")
    return "\n".join(lines)


def build_structured_text(encounter, patient) -> str:
    parts = []
    p = patient or {}
    age = p.get("age") or "unknown age"
    # No name: this text goes to the AI provider, and redaction keeps a name such as "Rose" when it stands alone.
    parts.append(f"PATIENT: {age} years, {p.get('sex', '')}")
    parts.append(f"ENCOUNTER: {encounter.get('encounter_type')} / {encounter.get('department')}")
    parts.append("\nCHIEF COMPLAINTS (structured):")
    for c in encounter.get("complaints", []):
        parts.append(build_complaint_summary(c))
    hist = render_form(FORM_SCHEMAS["history"], encounter.get("history") or {})
    if hist:
        parts.append("\nPAST & PERSONAL HISTORY (documented only):")
        parts.append(hist)
    vitals = encounter.get("vitals") or {}
    if any(vitals.values()):
        parts.append("\nVITALS (documented):")
        for k, v in vitals.items():
            if v:
                parts.append(f"  - {k}: {v}")
    exam = render_form(FORM_SCHEMAS["examination"], encounter.get("examination") or {})
    if exam:
        parts.append("\nEXAMINATION (documented only):")
        parts.append(exam)
    spec = encounter.get("specialty") or {}
    if spec:
        peds = render_form(FORM_SCHEMAS["pediatrics"], spec)
        obs = render_form(FORM_SCHEMAS["obstetrics"], spec)
        specialty_text = peds if len(peds) >= len(obs) else obs
        if specialty_text:
            parts.append("\nSPECIALTY HISTORY (documented only):")
            parts.append(specialty_text)
    cardio = encounter.get("cardio") or {}
    if cardio.get("presentation"):
        pid = cardio["presentation"]
        cschema = cardio_data.get_presentation_schema(pid)
        crendered = render_form(cschema, cardio.get("answers") or {}) if cschema else ""
        parts.append(f"\nCARDIOVASCULAR PRESENTATION: {cschema['display_name'] if cschema else pid}")
        if crendered:
            parts.append(crendered)
        flags = cardio_data.compute_red_flags(pid, cardio.get("answers") or {})
        if flags:
            parts.append("DOCUMENTED RED FLAGS: " + "; ".join(flags))
    return "\n".join(parts)


# For every prompt whose data went through app/clinical/redact.py.
REMOVED_RULE = "[removed] stands for a deleted identifier: leave it out and never guess it."

HOPI_SYSTEM = (
    "You are a clinical documentation assistant for physicians. You convert structured, "
    "doctor-entered clinical data into professional medical prose. STRICT RULES: "
    "(1) Use ONLY the data provided. Never invent symptoms, negatives, examination findings, "
    "investigations, diagnoses, or medications. (2) A blank/absent field means 'not documented' "
    "- never write 'no history of...' unless it was explicitly provided. (3) Do not diagnose or "
    "prescribe. (4) Write in clear, chronological, third-person clinical English. Output plain text only."
)


def deterministic_chief_complaints(encounter) -> str:
    lines = []
    for i, c in enumerate(encounter.get("complaints", []), 1):
        answers = c.get("answers") or {}
        dur = _fmt_answer("duration", answers.get("duration"))
        name = c.get("display_name", "")
        lines.append(f"{i}. {name} for {dur}." if dur else f"{i}. {name}.")
    return "\n".join(lines) if lines else "No chief complaints documented."


DOC_TITLES = {
    "chief_complaints": "Chief Complaints",
    "hopi": "History of Presenting Illness",
    "full_history": "Full Clinical History",
    "examination": "Clinical Examination",
    "progress_note": "Progress Note",
    "discharge_summary": "Discharge Summary",
    "prescription": "Prescription",
    "cardiovascular_history": "Cardiovascular History",
}


CARDIO_SYSTEM = (
    "You are a clinical documentation assistant. Convert structured cardiovascular history "
    "(and, if present, a CLINICIAN-APPROVED ECG interpretation) into a professional CARDIOVASCULAR "
    "HISTORY note. STRICT RULES: use ONLY documented data; never invent symptoms, negatives, "
    "examination findings or ECG results; a blank field means 'not documented' (never write "
    "'no history of...' unless explicitly documented as absent); do not diagnose or prescribe. "
    "Use UPPERCASE major section headings (CHIEF COMPLAINT, HISTORY OF PRESENTING ILLNESS, "
    "FUNCTIONAL CAPACITY, CARDIOVASCULAR RISK FACTORS, PAST CARDIAC HISTORY, CURRENT MEDICATIONS, "
    "FAMILY HISTORY, ECG FINDINGS, RELEVANT DOCUMENTED NEGATIVES, CLINICAL SUMMARY) with "
    "sentence-case narrative beneath. Only include a section if data exists for it. Output plain text."
)


EXAM_SYSTEM = (
    "You are a clinical documentation assistant. Convert structured examination findings into a "
    "professional EXAMINATION note. Use ONLY documented findings; never invent normal findings for "
    "systems that were not documented. Output plain text with clear headings."
)
