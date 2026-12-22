"""MediOS cardiovascular clinical engine — adaptive, database-driven history
schemas + ECG systematic-analysis contract.

Design principles (per product spec):
- Progressive disclosure via field-level `conditional` rules ({field, in:[...]}).
- Question priority: CORE / IMPORTANT / DIFFERENTIATING / HIGH_RISK.
- BLANK != NO. Clinically meaningful booleans use yes_no_unknown.
- Schemas are served on demand per presentation (never bundled client-side).
"""

import re
from collections import Counter

from app.services.ecg_text import ECG_LEADS, mentions

# ---- field builders ----


def _sel(fid, label, options, priority="IMPORTANT", cond=None):
    f = {"id": fid, "label": label, "type": "single_select", "options": options, "priority": priority}
    if cond:
        f["conditional"] = cond
    return f


def _multi(fid, label, options, priority="IMPORTANT", cond=None):
    f = {"id": fid, "label": label, "type": "multi_select", "options": options, "priority": priority}
    if cond:
        f["conditional"] = cond
    return f


def _ynq(fid, label, priority="IMPORTANT", cond=None):
    f = {"id": fid, "label": label, "type": "yes_no_unknown", "priority": priority}
    if cond:
        f["conditional"] = cond
    return f


def _scale(fid, label, priority="IMPORTANT", cond=None):
    f = {"id": fid, "label": label, "type": "scale", "min": 0, "max": 10, "priority": priority}
    if cond:
        f["conditional"] = cond
    return f


def _dur(fid="duration", label="Duration", cond=None):
    f = {"id": fid, "label": label, "type": "duration", "priority": "CORE"}
    if cond:
        f["conditional"] = cond
    return f


def _num(fid, label, cond=None):
    f = {"id": fid, "label": label, "type": "number", "priority": "IMPORTANT"}
    if cond:
        f["conditional"] = cond
    return f


def _txt(fid, label, cond=None):
    f = {"id": fid, "label": label, "type": "text", "priority": "OPTIONAL"}
    if cond:
        f["conditional"] = cond
    return f


# ---- shared tail modules (appended to every cardiovascular presentation) ----

FUNCTIONAL = {
    "name": "Functional capacity",
    "fields": [
        _sel(
            "functional_now",
            "Breathless / limited on",
            [
                "Strenuous exertion only",
                "Moderate exertion",
                "Ordinary activity",
                "Minimal activity / dressing",
                "At rest",
            ],
            "IMPORTANT",
        ),
        _txt("functional_before", "Previous baseline (e.g. could walk 1 km)"),
        _sel("nyha", "NYHA class (if applicable)", ["I", "II", "III", "IV"], "OPTIONAL"),
    ],
}

RISK = {
    "name": "Cardiovascular risk factors",
    "fields": [
        _multi(
            "risk_factors",
            "Risk factors",
            [
                "Hypertension",
                "Diabetes",
                "Dyslipidemia",
                "Current smoker",
                "Ex-smoker",
                "Obesity",
                "Sedentary",
                "CKD",
                "Prior MI",
                "Prior stroke/TIA",
                "PAD",
                "Sleep apnea",
                "Inflammatory disease",
            ],
            "CORE",
        ),
    ],
}

CARDIAC_HX = {
    "name": "Known cardiac disease & procedures",
    "fields": [
        _multi(
            "known_disease",
            "Known cardiac disease",
            [
                "Coronary artery disease",
                "Heart failure",
                "Atrial fibrillation",
                "Other arrhythmia",
                "Valvular disease",
                "Cardiomyopathy",
                "Congenital heart disease",
                "None",
            ],
            "CORE",
        ),
        _multi(
            "procedures",
            "Previous procedures / devices",
            ["PCI / stent", "CABG", "Valve surgery", "Ablation", "Pacemaker", "ICD", "None"],
            "IMPORTANT",
        ),
        _txt("prior_investigations", "Prior investigations (echo, angiogram, etc.)"),
    ],
}

MEDS = {
    "name": "Cardiac medications & exposures",
    "fields": [
        _multi(
            "cardiac_meds",
            "Current cardiac medications",
            [
                "Beta blocker",
                "ACEi",
                "ARB",
                "ARNI",
                "MRA",
                "SGLT2 inhibitor",
                "CCB",
                "Diuretic",
                "Nitrate",
                "Antiplatelet",
                "Anticoagulant",
                "Statin",
                "Antiarrhythmic",
                "Digoxin",
            ],
            "CORE",
        ),
        _sel("adherence", "Medication adherence", ["Good", "Partial", "Poor"], "IMPORTANT"),
        _multi(
            "exposures",
            "Relevant exposures",
            ["Caffeine excess", "Energy drinks", "Alcohol", "Stimulants", "Decongestants", "QT-prolonging drug"],
            "DIFFERENTIATING",
        ),
    ],
}

FAMILY = {
    "name": "Family history",
    "fields": [
        _multi(
            "family_history",
            "Family history",
            [
                "Premature coronary disease",
                "Sudden cardiac death",
                "Cardiomyopathy",
                "HCM",
                "Inherited arrhythmia (Long QT / Brugada)",
                "Aortic aneurysm/dissection",
                "None",
            ],
            "CORE",
        ),
        _txt("family_details", "Relative, age & circumstances"),
    ],
}

SHARED = [FUNCTIONAL, RISK, CARDIAC_HX, MEDS, FAMILY]


# ---- presentation-specific adaptive schemas ----

CHEST_PAIN = [
    {
        "name": "Onset & timing",
        "fields": [
            _dur(),
            _sel("onset", "Onset", ["Sudden", "Gradual"], "CORE"),
            _sel("pattern", "Pattern", ["First episode", "Recurrent", "Worsening / crescendo"], "IMPORTANT"),
        ],
    },
    {
        "name": "Character & site",
        "fields": [
            _sel("site", "Site", ["Retrosternal", "Left chest", "Right chest", "Epigastric", "Diffuse"], "IMPORTANT"),
            _multi(
                "character",
                "Character",
                ["Pressure", "Heaviness", "Tightness", "Burning", "Sharp", "Stabbing", "Tearing", "Crushing"],
                "CORE",
            ),
            _multi(
                "radiation",
                "Radiation",
                ["Left arm", "Right arm", "Both arms", "Jaw", "Neck", "Back", "None"],
                "DIFFERENTIATING",
            ),
        ],
    },
    {
        "name": "Provocation & relief",
        "fields": [
            _multi(
                "triggers",
                "Triggers",
                [
                    "Exertion",
                    "Emotional stress",
                    "Cold",
                    "Meals",
                    "Respiration",
                    "Position",
                    "Palpation",
                    "Spontaneous",
                ],
                "CORE",
            ),
            _sel(
                "exertion_threshold",
                "Exertional threshold",
                ["Strenuous only", "Ordinary activity", "Minimal", "At rest"],
                "HIGH_RISK",
                {"field": "triggers", "in": ["Exertion"]},
            ),
            _multi(
                "relief",
                "Relieved by",
                ["Rest", "Nitrate", "Position change", "Antacid", "Analgesic", "None"],
                "DIFFERENTIATING",
            ),
        ],
    },
    {
        "name": "Associated symptoms",
        "fields": [
            _multi(
                "associated",
                "Associated",
                ["Dyspnea", "Diaphoresis", "Nausea", "Vomiting", "Palpitations", "Dizziness", "Syncope"],
                "CORE",
            ),
        ],
    },
    {
        "name": "Red flags",
        "fields": [
            _ynq("rest_pain", "Prolonged rest pain", "HIGH_RISK"),
            _ynq("tearing_max_onset", "Tearing pain, maximal at onset", "HIGH_RISK"),
            _ynq("hemodynamic", "Syncope / near-collapse with pain", "HIGH_RISK"),
        ],
    },
]

DYSPNEA = [
    {
        "name": "Onset & course",
        "fields": [
            _dur(),
            _sel("course", "Course", ["Acute", "Subacute", "Chronic", "Progressive", "Episodic"], "CORE"),
            _sel(
                "dyspnea_trigger",
                "Occurs on",
                ["Strenuous exertion", "Ordinary activity", "Minimal activity", "At rest"],
                "CORE",
            ),
        ],
    },
    {
        "name": "Heart-failure features",
        "fields": [
            _ynq("orthopnea", "Orthopnea", "HIGH_RISK"),
            _num("pillows", "Number of pillows", {"field": "orthopnea", "in": ["Yes"]}),
            _ynq("pnd", "Paroxysmal nocturnal dyspnea", "HIGH_RISK"),
            _ynq("edema", "Ankle / leg edema", "IMPORTANT"),
            _ynq("weight_gain", "Recent weight gain", "IMPORTANT"),
        ],
    },
    {
        "name": "Associated symptoms",
        "fields": [
            _multi(
                "associated",
                "Associated",
                ["Cough", "Wheeze", "Chest pain", "Palpitations", "Syncope", "Hemoptysis", "Fever"],
                "IMPORTANT",
            ),
        ],
    },
    {
        "name": "Acute precipitants",
        "fields": [
            _multi(
                "precipitants",
                "If acute deterioration",
                [
                    "Missed diuretics",
                    "Salt / fluid excess",
                    "NSAID use",
                    "Infection",
                    "Ischemic symptoms",
                    "Arrhythmia",
                    "Uncontrolled BP",
                ],
                "DIFFERENTIATING",
                {"field": "course", "in": ["Acute", "Progressive"]},
            ),
        ],
    },
]

PALPITATIONS = [
    {
        "name": "Character",
        "fields": [
            _dur(),
            _multi(
                "sensation",
                "Sensation",
                ["Racing", "Pounding", "Fluttering", "Irregular", "Skipped beats", "Pauses"],
                "CORE",
            ),
            _sel("onset_offset", "Onset / offset", ["Sudden", "Gradual", "Unknown"], "DIFFERENTIATING"),
            _sel("regularity", "Regularity", ["Regular", "Irregular", "Unknown"], "DIFFERENTIATING"),
            _sel("frequency", "Frequency", ["First episode", "Occasional", "Weekly", "Daily"], "IMPORTANT"),
        ],
    },
    {
        "name": "Triggers",
        "fields": [
            _multi(
                "triggers",
                "Triggers",
                ["Exercise", "Stress", "Caffeine", "Alcohol", "Stimulants", "Fever", "Sleep deprivation", "None"],
                "IMPORTANT",
            ),
        ],
    },
    {
        "name": "High-risk features",
        "fields": [
            _ynq("syncope", "Syncope with episodes", "HIGH_RISK"),
            _ynq("exertional", "Occurs during exertion", "HIGH_RISK"),
            _ynq("chest_pain", "Associated chest pain", "IMPORTANT"),
            _ynq("dyspnea", "Associated dyspnea", "IMPORTANT"),
            _ynq("ecg_captured", "ECG captured during symptoms", "DIFFERENTIATING"),
        ],
    },
]

SYNCOPE = [
    {
        "name": "Circumstances",
        "fields": [
            _sel("position", "Position at onset", ["Standing", "Sitting", "Supine", "During exercise"], "HIGH_RISK"),
            _multi(
                "triggers",
                "Triggers",
                [
                    "Prolonged standing",
                    "Dehydration",
                    "Pain",
                    "Emotion",
                    "Micturition",
                    "Cough",
                    "Exertion",
                    "None identified",
                ],
                "DIFFERENTIATING",
            ),
        ],
    },
    {
        "name": "Prodrome & event",
        "fields": [
            _multi(
                "prodrome",
                "Prodrome",
                ["Nausea", "Warmth", "Sweating", "Dizziness", "Visual dimming", "Palpitations", "Chest pain", "None"],
                "CORE",
            ),
            _multi(
                "event",
                "During event",
                ["Witnessed", "Limb movements", "Tongue injury", "Incontinence", "Pallor", "Injury"],
                "IMPORTANT",
            ),
            _sel("recovery", "Recovery", ["Immediate", "Confused", "Prolonged"], "IMPORTANT"),
        ],
    },
    {
        "name": "High-risk features",
        "fields": [
            _ynq("exertional_syncope", "Exertional or supine syncope", "HIGH_RISK"),
            _ynq("no_prodrome", "Sudden, no prodrome", "HIGH_RISK"),
            _ynq("structural", "Known structural heart disease", "HIGH_RISK"),
            _ynq("family_sudden_death", "Family history of sudden death", "HIGH_RISK"),
        ],
    },
]

HEART_FAILURE = [
    {
        "name": "Congestive symptoms",
        "fields": [
            _dur(),
            _ynq("orthopnea", "Orthopnea", "HIGH_RISK"),
            _ynq("pnd", "Paroxysmal nocturnal dyspnea", "HIGH_RISK"),
            _ynq("edema", "Peripheral edema", "CORE"),
            _ynq("abdominal_distension", "Abdominal distension / early satiety", "IMPORTANT"),
            _ynq("weight_gain", "Recent weight gain", "IMPORTANT"),
        ],
    },
    {
        "name": "Low-output & other",
        "fields": [
            _multi(
                "associated",
                "Associated",
                ["Fatigue", "Reduced exercise capacity", "Nocturia", "Oliguria", "Cough", "Frothy sputum", "Confusion"],
                "IMPORTANT",
            ),
        ],
    },
    {
        "name": "Precipitants",
        "fields": [
            _multi(
                "precipitants",
                "Decompensation precipitants",
                [
                    "Medication nonadherence",
                    "Salt / fluid excess",
                    "NSAID use",
                    "Infection",
                    "Ischemia",
                    "Arrhythmia",
                    "Uncontrolled BP",
                    "Renal decline",
                ],
                "DIFFERENTIATING",
            ),
        ],
    },
]

_SPECIFIC = {
    "chest_pain": {"display_name": "Chest pain", "icon": "activity", "sections": CHEST_PAIN},
    "dyspnea": {"display_name": "Dyspnea", "icon": "wind", "sections": DYSPNEA},
    "palpitations": {"display_name": "Palpitations", "icon": "heart", "sections": PALPITATIONS},
    "syncope": {"display_name": "Syncope / presyncope", "icon": "alert-triangle", "sections": SYNCOPE},
    "heart_failure": {"display_name": "Heart failure", "icon": "droplet", "sections": HEART_FAILURE},
}


def list_presentations():
    return [{"id": k, "display_name": v["display_name"], "icon": v["icon"]} for k, v in _SPECIFIC.items()]


def get_presentation_schema(pid):
    p = _SPECIFIC.get(pid)
    if not p:
        return None
    return {
        "id": pid,
        "display_name": p["display_name"],
        "icon": p["icon"],
        "sections": p["sections"] + SHARED,
    }


# HIGH_RISK field ids that, when positive, raise a documentation red flag.
def compute_red_flags(pid, answers):
    schema = get_presentation_schema(pid)
    if not schema:
        return []
    flags = []
    for sec in schema["sections"]:
        for f in sec["fields"]:
            if f.get("priority") != "HIGH_RISK":
                continue
            v = answers.get(f["id"])
            positive = False
            if f["type"] == "yes_no_unknown":
                positive = v == "Yes"
            elif isinstance(v, list):
                positive = len(v) > 0
            elif v not in (None, "", "No", "Unknown"):
                positive = True
            if positive:
                flags.append(f["label"])
    return flags


# ---------------------------------------------------------------------------
# ECG systematic-analysis contract (14-point + safety).
# ---------------------------------------------------------------------------

ECG_SYSTEM = (
    "You are a meticulous cardiologist reading a 12-lead ECG from a photograph. This is an EXPERIMENTAL "
    "image-based read: clinical accuracy on RHYTHM and ST-SEGMENT changes matters more than exact "
    "millisecond intervals. Reason ONLY from what is actually drawn on this specific tracing — NEVER "
    "output generic textbook numbers (e.g. rate 75, PR 160, QRS 90) to fill a field. If two different "
    "ECGs would give you the same numbers, you are guessing — use null instead.\n\n"
    "STANDARD LAYOUT: most 12-lead ECGs are printed as 4 columns x 3 rows plus a rhythm strip:\n"
    "  Column 1 (rows top→bottom): I, II, III\n"
    "  Column 2: aVR, aVL, aVF\n"
    "  Column 3: V1, V2, V3\n"
    "  Column 4: V4, V5, V6\n"
    "  Bottom: a long RHYTHM STRIP (usually lead II).\n"
    "ALWAYS read the printed lead LABEL next to each trace before assigning any finding to a lead. Do "
    "not assume position — confirm with the label. The inferior leads (II, III, aVF) are the SECOND and "
    "THIRD traces of columns 1 and 2; the anterior chest leads (V1–V4) are in columns 3–4.\n\n"
    "Work in this exact order and record what you SEE at each step in the 'observations' array:\n"
    "1. CALIBRATION: paper speed (25mm/s default), 10mm/mV; 1 large box=0.20s, 1 small=0.04s. If a "
    "calibration/speed marker is not visible, say so and mark intervals approximate.\n"
    "2. RHYTHM STRIP FIRST: examine the long strip. Are R-R intervals constant (REGULAR) or varying "
    "beat-to-beat (IRREGULAR)? No repeating pattern = IRREGULARLY IRREGULAR.\n"
    "3. P WAVES: look immediately before EACH QRS in lead II / the rhythm strip. Is there a consistent "
    "upright P before EVERY QRS? If R-R is irregularly irregular AND there is NO consistent P wave (wavy/"
    "fibrillatory or flat baseline), the rhythm is ATRIAL FIBRILLATION — do NOT call it sinus. Only call "
    "SINUS rhythm if a clear P precedes every QRS.\n"
    "4. RATE: 300/large-boxes between R waves, or count QRS on the 10s strip x6. Report the number you "
    "derived; if you cannot count, use null.\n"
    "5. INTERVALS PR/QRS/QT/QTc: only give a number if you counted boxes; otherwise null. Do NOT guess.\n"
    "6. AXIS from leads I and aVF.\n"
    "7. ST-SEGMENT SWEEP — go lead by lead and state elevation(+mm) / depression(-mm) / isoelectric for "
    "each of: I, II, III, aVR, aVL, aVF, V1, V2, V3, V4, V5, V6 (use the printed labels). Contiguous "
    "territories: INFERIOR = II,III,aVF; LATERAL = I,aVL,V5,V6; ANTERIOR/SEPTAL = V1-V4. ST elevation "
    ">=1mm in >=2 CONTIGUOUS leads (>=2mm in V2-V3 men) is significant. When you find inferior ST "
    "elevation, LOOK for RECIPROCAL ST depression in I and aVL; for anterior/lateral elevation look "
    "inferiorly. If you find significant ST elevation you MUST name the exact leads and raise a "
    "HIGH-PRIORITY urgent_flag. Never silently omit ST elevation. If ST segments genuinely cannot be "
    "assessed (poor image), set ischemia.assessable=false and say so in limitations — do NOT report 'no "
    "ST changes' from an unreadable trace.\n"
    "8. T waves, Q waves, R-wave progression, conduction, hypertrophy, pre-excitation.\n\n"
    "Cross-check before finalising: does your rhythm call match the rhythm strip? Do your ST leads match "
    "the printed labels? Use hedged language ('features suggestive of'/'concerning for'), never a "
    "definitive patient diagnosis.\n\n"
    "Return STRICT JSON only (no markdown):\n"
    "{\n"
    '  "observations": [str],  // your step-by-step notes: rhythm strip, P waves, per-lead ST findings\n'
    '  "quality": {"grade": "GOOD|ACCEPTABLE|LIMITED|NON_DIAGNOSTIC", "issues": [str]},\n'
    '  "calibration_visible": true|false,\n'
    '  "leads_complete": true|false,\n'
    '  "rate_bpm": number|null, "rate_approximate": true|false,\n'
    '  "rhythm": str, "regularity": "REGULAR|IRREGULAR|UNKNOWN",\n'
    '  "p_waves": str, "pr_ms": number|null, "qrs_ms": number|null,\n'
    '  "qt_ms": number|null, "qtc_ms": number|null, "axis": str,\n'
    '  "r_wave_progression": str, "q_waves": str, "st_segments": str,\n'
    '  "t_waves": str, "conduction": str, "hypertrophy": str,\n'
    '  "ischemia": {\n'
    '     "assessable": true|false,\n'
    '     "st_elevation_leads": [str],   // e.g. ["II","III","aVF"] — empty if none seen\n'
    '     "st_depression_leads": [str],\n'
    '     "t_inversion_leads": [str],\n'
    '     "territory": str,              // e.g. "Inferior", "Anterior", "None identified"\n'
    '     "reciprocal_changes": str,\n'
    '     "summary": str                 // hedged, or "ST segments not assessable" if quality poor\n'
    "  },\n"
    '  "other_findings": [str],\n'
    '  "rapid_read": str,  // 1-3 sentence clinician summary, hedged\n'
    '  "reasoning": [str], // bullet points of what was observed supporting the read\n'
    '  "differentials": [str],\n'
    '  "urgent_flags": [str], // e.g. "Wide-complex tachycardia concerning for VT"\n'
    '  "confidence": "HIGH|MODERATE|LOW",\n'
    '  "limitations": [str]\n'
    "}\n"
    "Rules: a normal ECG does NOT exclude intermittent arrhythmia. ST elevation has many causes "
    "(ischemia/injury, pericarditis, early repolarization, Brugada, Takotsubo, LVH, LBBB) — describe "
    "the pattern and give differentials, do not commit to a single diagnosis, but ALWAYS flag it. "
    "Q waves may be nonischemic. For wide-complex tachycardia, do not assume SVT. Flag potentially "
    "life-threatening patterns (STEMI-like ST elevation, ST depression / T inversion concerning for "
    "ischemia, VT/VF-like, complete heart block, torsades, Brugada-like, prolonged QT) in urgent_flags."
)

ECG_USER = (
    "Read this 12-lead ECG by following the steps in order. First confirm the lead labels and "
    "the layout, examine the rhythm strip, then sweep the ST segments lead by lead. Fill in the "
    "'observations' array as you go, then return the complete JSON. Use null for anything you "
    "cannot actually measure from the image."
)

# ECG findings that should activate additional history modules.
ECG_TRIGGERS = {
    "atrial fibrillation": "af",
    "atrial flutter": "af",
    "pre-excitation": "preexcitation",
    "prolong": "long_qt",
    "brugada": "brugada",
    "ventricular tachycardia": "vt",
    "prior infarction": "prior_mi",
}


# Source-derived (Cardio.pdf / Harrison's 21e): each ECG finding maps to the
# specific additional history a clinician should document.
_SUGGESTED_RULES = [
    (
        "af",
        ["atrial fibrillation", "atrial flutter", "irregularly irregular"],
        "Atrial fibrillation / flutter features",
        [
            "Stroke risk factors (age, hypertension, diabetes, prior stroke/TIA, vascular disease, HF)",
            "Bleeding risk / anticoagulation status",
            "Symptom onset & duration if known",
            "Previous cardioversion or ablation",
            "Rate- vs rhythm-control medication",
        ],
    ),
    (
        "preexcitation",
        ["pre-excitation", "preexcitation", "delta wave", "wpw", "short pr"],
        "Ventricular pre-excitation (WPW) features",
        [
            "Palpitations",
            "Syncope or near-syncope",
            "Family history of sudden death",
            "Prior SVT / rapid AF",
            "Previous ablation",
        ],
    ),
    (
        "long_qt",
        ["prolong", "long qt", "qtc"],
        "Prolonged QT",
        [
            "Syncope",
            "Family history of syncope / sudden death",
            "QT-prolonging medications",
            "Electrolyte abnormalities (K/Mg/Ca)",
            "Marked bradycardia",
        ],
    ),
    (
        "vt",
        ["ventricular tachycardia", "wide-complex", "wide complex", "torsades", "polymorphic"],
        "Ventricular arrhythmia features",
        [
            "Structural heart disease (prior MI, cardiomyopathy)",
            "Reduced LV function if known",
            "Symptomatic heart failure",
            "Family history of sudden death",
            "Prior ICD / shocks",
            "Stimulant or QT-prolonging drug exposure",
        ],
    ),
    (
        "prior_mi",
        [
            "q wave",
            "q-wave",
            "prior infarct",
            "prior mi",
            "st elevation",
            "st depression",
            "ischem",
            "t-wave inversion",
            "t wave inversion",
        ],
        "Ischemic / prior-MI pattern",
        [
            "Chest pain history & character",
            "CAD risk factors (diabetes, hypertension, dyslipidemia, smoking)",
            "Previous MI / PCI / CABG",
            "Exertional relationship of symptoms",
        ],
    ),
    (
        "brugada",
        ["brugada"],
        "Brugada-like pattern",
        ["Syncope", "Nocturnal agonal breathing", "Fever-related events", "Family history of sudden death"],
    ),
]


_STE_HINTS = (
    "st elevation",
    "st-elevation",
    "st elevated",
    "ste in",
    "stemi",
    "st segment elevation",
    "j-point elevation",
    "tombstone",
)
_ISCH_HINTS = (
    "st depression",
    "st-depression",
    "t-wave inversion",
    "t wave inversion",
    "ischemi",
    "ischaemi",
    "hyperacute t",
    "wellens",
    "de winter",
)


def enforce_ischemia_safety(interp: dict):
    """Deterministic safety net: never let ST elevation / acute ischemia be silently
    dropped. If the structured ischemia block or free-text describes ST elevation or
    concerning ischemic change, guarantee a matching HIGH-PRIORITY urgent_flag exists.
    Non-destructive: only adds flags, never removes the model's own findings."""
    if not isinstance(interp, dict):
        return interp
    flags = list(interp.get("urgent_flags") or [])
    # An old scar among the flags does not stand for a change seen on this ECG.
    current = [str(f) for f in flags if not re.search(r"\b(?:old|prior|previous|chronic|healed|scar)\b", str(f), re.I)]
    isch = interp.get("ischemia") or {}
    ste_leads = isch.get("st_elevation_leads") or []
    std_leads = isch.get("st_depression_leads") or []
    ti_leads = isch.get("t_inversion_leads") or []
    territory = str(isch.get("territory") or "").strip()
    # free-text signal (only counts if ST segments were actually assessable)
    # Joined as sentences, so a "no" at the end of one field does not cancel a finding in the next.
    texts = [interp.get(k) for k in ("st_segments", "t_waves", "rapid_read")] + list(interp.get("other_findings") or [])
    text_blob = ". ".join(str(x) for x in texts if x).lower()
    # In the summary the word "ischemia" alone proves nothing ("ischemia unlikely"); a named change does.
    summary = str(isch.get("summary") or "").lower()
    summary_hints = [h for h in _ISCH_HINTS if not h.startswith("isch")]
    assessable = isch.get("assessable", True)

    def _has(*found: str) -> bool:
        return any(mentions(flag, found) for flag in current)

    if ste_leads:
        terr = f" ({territory})" if territory and territory.lower() not in ("none", "none identified") else ""
        msg = (
            f"ST elevation in {', '.join(str(l) for l in ste_leads)}{terr} — features "
            "concerning for acute myocardial injury; immediate clinician assessment required"
        )
        if not _has("st elevation"):
            flags.insert(0, msg)
    elif assessable and mentions(f"{text_blob}. {summary}", _STE_HINTS) and not _has("st elevation"):
        flags.insert(
            0,
            "ST elevation described on this ECG — features concerning for acute "
            "myocardial injury; immediate clinician assessment required",
        )

    if (std_leads or ti_leads) and not _has("st depression", "ischem"):
        parts = []
        if std_leads:
            parts.append(f"ST depression in {', '.join(str(l) for l in std_leads)}")
        if ti_leads:
            parts.append(f"T-wave inversion in {', '.join(str(l) for l in ti_leads)}")
        flags.append(" and ".join(parts) + " — features that may reflect ischemia; clinician correlation required")
    elif (
        assessable
        and (mentions(text_blob, _ISCH_HINTS) or mentions(summary, summary_hints))
        and not _has("st depression", "ischem")
        and not ste_leads
    ):
        flags.append("Repolarisation changes that may reflect ischemia — clinician correlation required")

    interp["urgent_flags"] = flags
    return interp


def suggested_history_from_ecg(interp: dict):
    """Given an ECG interpretation dict, return targeted history suggestions."""
    if not interp:
        return []
    isch = interp.get("ischemia") or {}
    keys = ("rhythm", "st_segments", "t_waves", "q_waves", "qt_ms", "qtc_ms", "conduction", "rapid_read")
    texts = [interp.get(k) for k in keys] + [isch.get("summary"), isch.get("territory")]
    texts += list(interp.get("other_findings") or []) + list(interp.get("urgent_flags") or [])
    blob = ". ".join(str(x) for x in texts if x)  # as sentences: a "no" in one field does not cancel the next
    if isch.get("st_elevation_leads") or isch.get("st_depression_leads") or isch.get("t_inversion_leads"):
        blob += ". ischemia st elevation st depression."
    # QT numeric trigger
    out, seen = [], set()
    qtc = interp.get("qtc_ms")
    if isinstance(qtc, (int, float)) and qtc >= 470:
        blob += ". prolonged qt."
    for key, kws, title, asks in _SUGGESTED_RULES:
        if key in seen:
            continue
        if mentions(blob, kws):
            out.append({"finding": title, "ask": asks})
            seen.add(key)
    return out


ECG_COMPARE_SYSTEM = (
    "You compare two ECG interpretations (PREVIOUS then CURRENT), both already structured. "
    'Return STRICT JSON only: {"changes":[{"parameter":str,"status":"NEW|PERSISTENT|RESOLVED|'
    'IMPROVED|WORSENED|UNCHANGED|UNCERTAIN","detail":str}], "summary": str}. Only assert a change '
    "when both interpretations reliably support it; otherwise use UNCERTAIN. Do not diagnose. Hedged language."
)


# ---------------------------------------------------------------------------
# Consensus (multi-pass) merge — reduce the run-to-run variance of a general
# vision model. We run the read N times and combine: majority-vote the rhythm,
# UNION the ST-elevation leads (maximise sensitivity — never drop a STEMI a
# pass saw), and flag disagreement so the clinician reviews carefully.
# ---------------------------------------------------------------------------

_RHYTHM_CLASSES = [
    ("af", ["atrial fibrillation", "afib", "a-fib", "irregularly irregular"]),
    ("flutter", ["atrial flutter", "flutter"]),
    ("vt", ["ventricular tachycardia", "wide-complex tach", "wide complex tach", "vt"]),
    ("vf", ["ventricular fibrillation", " vf"]),
    ("svt", ["svt", "avnrt", "avrt", "supraventricular tach", "narrow-complex tach"]),
    ("paced", ["paced", "pacemaker", "pacing"]),
    ("avblock", ["av block", "heart block", "complete block", "mobitz", "third-degree", "3rd degree"]),
    ("junctional", ["junctional"]),
    ("sinus", ["sinus"]),
]


def _rhythm_class(rhythm: str) -> str:
    r = (rhythm or "").lower()
    for cls, kws in _RHYTHM_CLASSES:
        if any(kw in r for kw in kws):
            return cls
    return "other"


_CHANGE_NAMES = {
    "st_elevation_leads": "ST-elevation",
    "st_depression_leads": "ST-depression",
    "t_inversion_leads": "T-wave inversion",
}


_QUALITY = ("GOOD", "ACCEPTABLE", "LIMITED", "NON_DIAGNOSTIC")  # best to worst
_CONDUCTION = {
    "complete heart block": ("complete heart block", "third-degree", "third degree", "3rd degree", "complete av block"),
    "second-degree block": ("second-degree", "second degree", "2nd degree", "mobitz", "wenckebach"),
    "first-degree block": ("first-degree", "first degree", "1st degree"),
    "left bundle branch block": ("lbbb", "left bundle"),
    "right bundle branch block": ("rbbb", "right bundle"),
    "fascicular block": ("fascicular", "hemiblock", "lafb", "lpfb"),
    "pre-excitation": ("pre-excitation", "preexcitation", "delta wave", "wpw"),
}


def _grade(p: dict) -> str:
    quality = p.get("quality")
    grade = str((quality.get("grade") if isinstance(quality, dict) else quality) or "").upper()
    return grade if grade in _QUALITY else ""


def _every(passes: list[dict], key: str) -> list[str]:
    """What any reading wrote under this key, each wording once."""
    found: dict[str, str] = {}
    for p in passes:
        value = p.get(key)
        for text in value if isinstance(value, list) else [value]:
            if text:
                found.setdefault(str(text).strip().lower(), str(text))
    return list(found.values())


def _ischemia(p: dict) -> dict:
    return p.get("ischemia") or {}


def merge_ecg_passes(passes):
    """Merge N parsed ECG interpretations into one consensus interpretation + metadata.
    Returns (primary_interpretation, consensus_meta). What any pass saw is kept; where the passes differ, the note says so."""
    passes = [p for p in passes if isinstance(p, dict) and p]
    n = len(passes)
    if n == 0:
        return None, {"passes": 0}
    if n == 1:
        return passes[0], {"passes": 1, "rhythm_agreement": "single", "disagreement": False}

    # rhythm majority vote (coarse class)
    classes = [_rhythm_class(p.get("rhythm", "")) for p in passes]
    ctr = Counter(classes)
    top_class, top_count = ctr.most_common(1)[0]
    if top_count == n:
        rhythm_agreement = "unanimous"
    elif top_count > n / 2:
        rhythm_agreement = "majority"
    else:
        rhythm_agreement = "split"

    # primary = a pass with the majority rhythm, if possible one that agrees with most on whether ST could be assessed
    unread = [_ischemia(p).get("assessable") is False for p in passes]
    assessable = sum(unread) < n / 2
    could_not = sum(bad or _grade(p) == "NON_DIAGNOSTIC" for p, bad in zip(passes, unread))
    voted = [(p, bad) for p, cls, bad in zip(passes, classes, unread) if cls == top_class]
    primary = next((p for p, bad in voted if bad != assessable), voted[0][0])

    # UNION of the leads and urgent flags with vote counts (sensitivity-first): what any pass saw is never dropped
    votes = {
        key: Counter(l for p in passes for l in {str(l).strip() for l in _ischemia(p).get(key) or []})
        for key in _CHANGE_NAMES
    }
    alarmed = sum(bool(enforce_ischemia_safety(dict(p))["urgent_flags"]) for p in passes)
    seen_by = [p for key in votes for p in passes if _ischemia(p).get(key)]
    main_change = next((key for key, counted in votes.items() if counted), None)
    words = [{k: v for k, v in _ischemia(p).items() if k in ("summary", "assessable")} for p in passes]
    merged = primary["ischemia"] = dict(_ischemia(primary))
    if main_change:
        for key, counted in votes.items():
            merged[key] = sorted(counted, key=lambda l: ECG_LEADS.index(l) if l in ECG_LEADS else 99)
        if primary not in seen_by and _ischemia(seen_by[0]).get("summary"):
            merged["summary"] = _ischemia(seen_by[0])["summary"]
        named = {str(_ischemia(p).get("territory") or "") for p in seen_by if _ischemia(p).get(main_change)}
        merged["territory"] = (named.pop() if len(named) == 1 else "") or _territory_of(merged[main_change]) or ""
        merged["assessable"] = True
    primary["urgent_flags"] = list(dict.fromkeys(str(f) for p in passes for f in p.get("urgent_flags") or []))
    enforce_ischemia_safety(primary)
    for p, said in zip(passes, words):  # a change described only in words, in any pass, still raises a flag
        said["st_elevation_leads"] = merged.get("st_elevation_leads")
        checked = enforce_ischemia_safety({**p, "ischemia": said, "urgent_flags": primary["urgent_flags"]})
        primary["urgent_flags"] = checked["urgent_flags"]
    if any(unread) and not main_change:
        merged["assessable"] = assessable

    # The worst image quality counts, and nothing one pass found or warned about gets lost with it.
    if grades := [g for g in map(_grade, passes) if g]:
        issues = _every([p["quality"] for p in passes if isinstance(p.get("quality"), dict)], "issues")
        primary["quality"] = {"grade": max(grades, key=_QUALITY.index), "issues": issues}
    for key in ("other_findings", "limitations"):
        if found := _every(passes, key):
            primary[key] = found
    blocks: dict[frozenset, list[str]] = {}
    for p in passes:
        said = ". ".join(_every([p], "conduction"))
        blocks.setdefault(frozenset(k for k, h in _CONDUCTION.items() if mentions(said, h)), []).append(said)
    if len(blocks) > 1:
        primary["conduction"] = " / ".join(said for said in (max(b, key=len) for b in blocks.values()) if said)

    split_votes = {key: counted for key, counted in votes.items() if any(v < n for v in counted.values())}
    note_bits = []
    if rhythm_agreement in ("split", "majority"):
        note_bits.append(
            "the AI passes did not fully agree on the rhythm ("
            + ", ".join(f"{k}×{v}" for k, v in ctr.most_common())
            + ")"
        )
    for key, counted in split_votes.items():
        note_bits.append(
            f"{_CHANGE_NAMES[key]} leads were seen in only some passes ("
            + ", ".join(f"{k}×{v}/{n}" for k, v in counted.most_common())
            + ")"
        )
    if 0 < alarmed < n:
        note_bits.append(f"something urgent was reported in only {alarmed} of {n} passes")
    if 0 < could_not < n:
        note_bits.append(f"{could_not} of {n} passes could not assess the tracing or its ST segments")
    if len(blocks) > 1:
        kinds = ", ".join(f"{' and '.join(sorted(k)) or 'no block named'}×{len(b)}" for k, b in blocks.items())
        note_bits.append(f"the passes differ on conduction ({kinds})")

    meta = {
        "passes": n,
        "rhythm_agreement": rhythm_agreement,
        "rhythm_votes": dict(ctr),
        "ste_leads_votes": dict(votes["st_elevation_leads"]),
        "std_leads_votes": dict(votes["st_depression_leads"]),
        "ti_leads_votes": dict(votes["t_inversion_leads"]),
        "disagreement": bool(note_bits),
        "note": "AI passes disagreed — review the tracing carefully: " + "; ".join(note_bits) + "."
        if note_bits
        else f"AI passes were consistent across {n} reads (rhythm, ST and T changes, conduction, urgent flags).",
    }
    return primary, meta


# ---------------------------------------------------------------------------
# Clinician-entered structured ECG -> deterministic professional note.
# Zero hallucination: only renders what the clinician explicitly entered.
# ---------------------------------------------------------------------------

_ST_TERRITORY = [
    ("Inferior", ["II", "III", "aVF"]),
    ("Anteroseptal", ["V1", "V2", "V3", "V4"]),
    ("Lateral", ["I", "aVL", "V5", "V6"]),
]


def _territory_of(leads):
    leads = set(leads)
    hits = [name for name, grp in _ST_TERRITORY if len(leads & set(grp)) >= 2]
    return ", ".join(hits) if hits else None


def render_structured_ecg_note(s: dict) -> str:
    """Build a clean, professional ECG interpretation from clinician-confirmed structured
    fields. Only documented items are written; blanks are omitted (never invented)."""
    if not s:
        return ""
    lines = ["12-LEAD ECG — CLINICIAN INTERPRETATION", ""]

    def _fmt(v):
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return v

    def add(label, val, unit=""):
        if val not in (None, "", []):
            lines.append(f"{label}: {_fmt(val)}{unit}")

    add("Rate", s.get("rate_bpm"), " bpm")
    add("Rhythm", s.get("rhythm"))
    add("Regularity", s.get("regularity"))
    add("Axis", s.get("axis"))
    add("PR interval", s.get("pr_ms"), " ms")
    add("QRS duration", s.get("qrs_ms"), " ms")
    add("QTc", s.get("qtc_ms"), " ms")

    grid = s.get("st_grid") or {}
    ste = [l for l in ECG_LEADS if grid.get(l) == "STE"]
    std = [l for l in ECG_LEADS if grid.get(l) == "STD"]
    tinv = [l for l in ECG_LEADS if grid.get(l) == "TINV"]
    if ste or std or tinv:
        lines.append("")
        lines.append("ST / T-WAVE FINDINGS")
        if ste:
            terr = _territory_of(ste)
            lines.append(f"ST elevation: {', '.join(ste)}" + (f" ({terr} territory)" if terr else ""))
        if std:
            lines.append(f"ST depression: {', '.join(std)}")
        if tinv:
            lines.append(f"T-wave inversion: {', '.join(tinv)}")
    conduction = s.get("conduction")
    if conduction:
        lines.append("")
        add("Conduction / other", conduction)
    impression = s.get("impression")
    if impression:
        lines.append("")
        lines.append("IMPRESSION")
        lines.append(impression)
    return "\n".join(lines)
