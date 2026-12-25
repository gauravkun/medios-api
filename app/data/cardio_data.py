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

from app.services.ecg_leads import leads_in
from app.services.ecg_text import mentions
from app.services.ecg_wordings import ECG_LEADS, LEAD, REGION, plain, spell_out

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
        ["prolonged qt", "long qt"],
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


# mentions() knows the other ways to say these: "ST segments are elevated", "STE", "J point elevation", "T waves inverted".
_STE_HINTS = ("st elevation", "stemi", "tombston")
_ISCH_HINTS = (
    "nstemi",
    "st depression",
    "t wave inversion",
    "ischemi",
    "ischaemi",
    "hyperacute t",
    "wellens",
    "de winter",
)
_SENTENCE = re.compile(r"[;\n]|\.(?!\d)")
_PLACE_OR_SIZE = re.compile(
    r"\b(?:V[1-6]|aV[RLF]|II|III|leads? I|(?:antero|infero|postero|anterior|inferior|lateral|posterior|septal lead)\w*)\b"
    r"|\d ?mm\b",
    re.I,
)


# On a tracing that could not be assessed ST elevation counts only with a place or a size.
_PLACED = re.compile(rf"{_PLACE_OR_SIZE.pattern}|{REGION.pattern}|\bin I\b|\d ?mV\b", re.I)


def _about(name: str, text: object) -> str:
    """The text of a field that is all about one thing, with its name in each sentence: "elevated in V2" under ST."""
    # " / " stands between what different readings wrote: a "no" before it does not deny what comes after it.
    apart = re.sub(r"(?<!\bST) / (?!T\b)", "; ", str(text or ""))
    return "; ".join(f"{name}: {part}" for part in _SENTENCE.split(apart) if part.strip())


def _unusual_inversions(isch: dict) -> list:
    """T-wave inversion in aVR is normal, and so is V1 when no other lead has it."""
    leads = [lead for lead in isch.get("t_inversion_leads") or [] if lead != "aVR"]
    return [] if leads == ["V1"] else leads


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
    ti_leads = _unusual_inversions(isch)
    territory = str(isch.get("territory") or "").strip()
    # Joined as sentences, so a "no" at the end of one field does not cancel a finding in the next.
    texts = [_about("ST", interp.get("st_segments")), _about("T wave", interp.get("t_waves")), interp.get("rapid_read")]
    texts.append(interp.get("reciprocal_changes"))
    text_blob = ". ".join(
        str(x) for x in texts + _every([interp], "other_findings") + _every([interp], "observations") if x
    )
    # In the summary the word "ischemia" alone proves nothing ("ischemia unlikely"); a named change does.
    summary = str(isch.get("summary") or "")
    summary_hints = [h for h in _ISCH_HINTS if not h.startswith("isch")]
    assessable = isch.get("assessable") is not False
    stated = [s for s in _SENTENCE.split(f"{text_blob}. {summary}") if assessable or _PLACED.search(s)]

    def _has(*found: str) -> bool:
        return any(mentions(flag, found) for flag in current)

    if ste_leads:
        terr = f" ({territory})" if territory and territory.lower() not in ("none", "none identified") else ""
        msg = (
            f"ST elevation in {', '.join(str(l) for l in ste_leads)}{terr} — features "
            "concerning for acute myocardial injury; immediate clinician assessment required"
        )
        if not any("st elevation" in plain(flag) for flag in current if _has("st elevation")):
            flags.insert(0, msg)
    elif mentions(". ".join(stated), _STE_HINTS) and not _has("st elevation"):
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


def _number(value: object) -> float | None:
    """72, "72" and "72 bpm" as 72. A rate of 0 is a value: asystole."""
    found = None if isinstance(value, bool) else re.search(r"\d+(?:\.\d+)?", str(value))
    return float(found[0]) if found else None


def _in_ms(value: object) -> float | None:
    """0.52 (seconds) as 520. An interval of 0 is not a measurement."""
    found = _number(value) or None
    return round(found * 1000) * 1.0 if found and found < 1 else found


# A text is judged part by part: what is normal in one part does not make another one normal.
_PART = re.compile(
    rf"[;\n]|\.(?!\d)|,(?!\s*(?:and )?{LEAD.pattern})|\b(?:but|with)\b|(?=\bwithout\b|\bno [a-z])"
    r"|\band (?=(?:normal|narrow)\b|(?:pr|qrs|qtc?)\b[^,;]{0,20}\d)",
    re.I,
)
_CALLED = re.compile(  # "Q wave in III, normal variant" is one part: "Q wave in III (normal variant)"
    r"[,–-] ?((?:a )?(?:normal|physiolog\w+|insignificant|(?:not|non)[- ]?(?:signif|patholog)\w*|not met)(?: variant| finding)?)"
    r"\s*(?=$|[,;.])",
    re.I,
)


def _parts(text: str) -> list[str]:
    return [part for part in dict.fromkeys(p.strip() for p in _PART.split(_CALLED.sub(r" (\1)", text))) if part]


# "Normal" and "small" have to be said of the Q waves: "normal rhythm and Q waves in II, III, aVF" is a finding.
_NORMAL_Q = re.compile(
    r"\b(?:normal|physiolog\w+|small|tiny|(?<!deep )narrow|septal(?!.*\bV[1-3])|insignificant|non-?patholog\w+)"
    r"(?: (?!with|and|sinus|rhythm|axis)\w+){0,2} q\b"
    r"|\bq\b.{0,120}(?:physiolog|insignificant|\b(?:not|non)[- ]?(?:signif|patholog)"
    r"|(?:\b(?:is|are)|:|(?:\band|[(–-])(?! ?\w+ (?:in|elsewhere|lateral)\b)) ?(?:small|normal)\b"
    r"(?! (?:sinus|rhythm|axis|rate|pr|qrs|qtc?|st|[prt][- ]waves?|interval)))",
    re.I,
)
_Q_WAVE = ("q wave", "q-wave", "q in")
_NO_PATHOLOGICAL_Q = re.compile(
    r"\b(?:patholog\w+|abnormal|significant) q[- ]waves?:? (?:(?:are|is) )?(?:absent|none|nil|no"
    r"|not (?:seen|present|identified|noted|evident))(?: in any leads?)?"
    r"(?=\s*(?:$|[.;\n]))",
    re.I,
)
_Q_PLACE = re.compile(
    rf"{_PLACE_OR_SIZE.pattern}|{REGION.pattern}|\bq[- ]waves?:? (?:(?:are|is) )?(?:present|seen|noted)\b", re.I
)
_QTC = re.compile(  # "QTc 520 ms", "QTc 0.52 s", "QTc was 410, now 520 ms"
    r"\b(?:qtc|corrected qt|qt corrected)(?:[^\d<≤.;]|approx\.|ca\.){0,40}(0\.\d{1,3}|\d{3})(?!\d)"
    r"(?:(?:[^\d.;]{0,12}\b(?:to|now|today)\b[^\d.;]{0,12}| ?[-–] ?)(0\.\d{1,3}|\d{3})(?!\d))?",
    re.I,
)


def _abnormal_q_waves(text: str) -> bool:
    """Q waves count when they are called abnormal, or have a place and are not called normal, small or septal."""
    # The name of the field is not a finding when the sentence itself names the Q waves.
    text = _NO_PATHOLOGICAL_Q.sub(" ", text)
    sentences = (re.sub(r"^\W*q waves:(?=.*\bq\b)", "", s, flags=re.I) for s in _SENTENCE.split(spell_out(text)))
    return any(
        mentions(s, ("patholog", "abnormal", "significant q", "deep q", "wide q", "deep and wide"))
        or any(_Q_PLACE.search(p) and not _NORMAL_Q.search(p) and mentions(p, _Q_WAVE) for p in _parts(s))
        for s in sentences
        if mentions(s, _Q_WAVE)
    )


def suggested_history_from_ecg(interp: dict):
    """Given an ECG interpretation dict, return targeted history suggestions."""
    if not interp:
        return []
    isch = interp.get("ischemia") or {}
    names = {"st_segments": "ST", "t_waves": "T wave", "q_waves": "Q waves"}
    # " / " stands between what different readings wrote: a "no" before it does not deny what comes after it.
    apart = {key: str(interp.get(key) or "").replace(" / ", "; ") for key in ("q_waves", "conduction")}
    texts: list = [_about(name, apart.get(key, interp.get(key))) for key, name in names.items()]
    texts += [interp.get(key) for key in ("rhythm", "conduction", "rapid_read")] + [apart["conduction"]]
    texts += [isch.get("summary"), isch.get("territory")]
    texts += list(interp.get("other_findings") or []) + list(interp.get("urgent_flags") or [])
    texts += [f"QTc {interp['qtc_ms']}"] if isinstance(interp.get("qtc_ms"), str) else []
    blob = ". ".join(str(x) for x in texts if x)  # as sentences: a "no" in one field does not cancel the next
    if isch.get("st_elevation_leads") or isch.get("st_depression_leads") or _unusual_inversions(isch):
        blob += ". ischemia st elevation st depression."
    if _abnormal_q_waves(blob):
        blob += ". prior infarct."
    # QT numeric trigger
    out, seen = [], set()
    printed = re.sub(r"\bqt ?/ ?qtc\b[^\d.;]{0,12}\d{3} ?/ ?(?=\d{3})", "QTc ", blob, flags=re.I)  # "QT/QTc 440/540 ms"
    measured = [interp.get("qtc_ms"), *(value for found in _QTC.findall(printed) for value in found if value)]
    if any((_in_ms(value) or 0) >= 470 for value in measured):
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
    ("af", ["atrial fibrillation", "afib", "a-fib", "irregularly irregular", "af", "a fib", "atrial fib"]),
    ("flutter", ["atrial flutter", "flutter", "aflutter", "afl"]),
    (
        "vt",
        [
            "ventricular tachycardia",
            "wide-complex tach",
            "wide complex tach",
            "vt",
            "nsvt",
            "vtach",
            "v-tach",
            "v tach",
        ],
    ),
    ("vf", ["ventricular fibrillation", "vf", "vfib", "v-fib", "v fib"]),
    ("svt", ["svt", "psvt", "avnrt", "avrt", "supraventricular tach", "narrow-complex tach", "narrow complex tach"]),
    ("paced", ["paced", "pacemaker", "pacing"]),
    (
        "avblock",
        ["av block", "av-block", "chb", "heart block", "complete block", "mobitz", "third-degree", "3rd-degree"],
    ),
    ("junctional", ["junctional"]),
    ("asystole", ["asystol"]),
    ("idioventricular", ["idioventricular"]),
    ("torsades", ["torsade"]),
    ("atrial", ["ectopic atrial rhythm", "low atrial rhythm", "atrial tachycardia"]),
    ("sinus", ["sinus", "nsr"]),
]


_NO_RHYTHM = "not stated"
_NO_ATRIAL_ACTIVITY = re.compile(
    r"\b(?:no|without|nil|absent|absence of|missing|lack(?:s|ing| of)?)\b[^,;.]{0,40}?\b(?:p[- ]waves?|atrial activity)\b"
    r"|\bp[- ]waves? (?:(?:are|is) )?(?:absent|missing|not (?:seen|visible|present|discernible|identifiable))\b",
    re.I,
)


def _rhythm_class(rhythm: str) -> str:
    # "No P waves" speaks for atrial fibrillation, so that "no" does not deny what comes after it.
    r = _NO_ATRIAL_ACTIVITY.sub("", rhythm or "")
    for cls, kws in _RHYTHM_CLASSES:
        if mentions(r, kws):
            return cls
    return (rhythm or "").strip(" .").lower() or _NO_RHYTHM  # an unknown rhythm is only the same as itself


_CHANGE_NAMES = {
    "st_elevation_leads": "ST-elevation",
    "st_depression_leads": "ST-depression",
    "t_inversion_leads": "T-wave inversion",
}


_QUALITY = ("GOOD", "ACCEPTABLE", "LIMITED", "NON_DIAGNOSTIC")  # best to worst
_CONDUCTION: dict[str, tuple[str, ...]] = {
    "complete heart block": ("complete heart block", "third-degree", "3rd-degree", "complete av block"),
    "high-grade AV block": ("high-grade", "high grade", "advanced av block"),
    "second-degree block": (
        "second-degree",
        "2nd-degree",
        "mobitz",
        "wenckebach",
        "2:1 av block",
        "2:1 block",
        "2:1 av conduction",
        "2:1 conduction",
    ),
    "first-degree block": (
        "first-degree",
        "1st-degree",
        "prolonged pr",
        "pr prolong",
        "pr interval prolong",
        "long pr",
        "pr interval long",
    ),
    "AV dissociation": ("dissociat",),
    "left bundle branch block": ("lbbb", "left bundle"),
    "right bundle branch block": ("rbbb", "irbbb", "right bundle"),
    "bifascicular block": ("bifascicular",),
    "trifascicular block": ("trifascicular",),
    "fascicular block": ("fascicular", "hemiblock", "lafb", "lpfb"),
    "conduction delay": ("conduction delay", "ivcd", "nivcd"),
    "pre-excitation": ("pre-excitation", "preexcitation", "delta wave", "wpw"),
}
_HYPERTROPHY: dict[str, tuple[str, ...]] = {
    "left ventricular hypertrophy": ("lvh", "left ventricular hyp"),
    "right ventricular hypertrophy": ("rvh", "right ventricular hyp"),
}
_NORMAL = (
    r"normal(?:ly)?|none(?: \w+)?|nil|no|absent|negative|unremarkable|physiolog\w+|insignificant|(?:not|non)[- ]?(?:signif|patholog)\w*"
    r"|not (?:present|seen|met|identified|noted|evident|prolonged|widened|delayed)"
)
# For each text field in which the readings are compared: its name, the kinds of finding with the words for them, the words
# that call something normal, and other words that are a finding unless they are denied.
# Elevation, depression and inversion are not in the lists: the leads and the flags are compared for them.
_COMPARED: dict[str, tuple[str, dict[str, tuple[str, ...]], str, str]] = {
    "st_segments": (
        "ST segments",
        {},
        "isoelectric|(?:at )?baseline|flat",
        "coved|coving|saddle|convex|concave|slurr|sagging|upsloping|downsloping|abnormal|nonspecific|non-specific|early repol",
    ),
    "t_waves": (
        "T waves",
        {},
        r"upright|positive|concordant|(?:inverted|negative|biphasic) in (?:lead )?(?:avr|v1)(?:(?:,| and|/) v1)?(?! (?:and|to)|[-–,])",
        "flattened|low amplitude|biphasic|peaked|tall|hyperacute|tented|notched|abnormal|nonspecific|non-specific|pseudonormal",
    ),
    "conduction": (
        "conduction",
        _CONDUCTION,
        "intact|preserved|1:1|narrow|constant|regular|sinus",
        "block|bbb|delay|prolong|wide|broad|aberra|escape|abnormal|defect|short|slow|pause|arrest|accessory|epsilon|axis deviation"
        "|dropped|non-conducted|avb|chb|lahb|lphb|paced|pacing|increased|osborn|rsr'|notched|fragment|variable|retrograde",
    ),
    "p_waves": (
        "P waves",
        {},
        "upright|present|visible|seen|regular|before|preced\\w+|1:1|consistent|constant|sinus|identifiable|uniform|monomorphic"
        "|positive|one (?:p[- ]wave )?(?:per|before|for)|(?:inverted|negative|biphasic) in (?:lead )?(?:avr|v1)(?! (?:and|to)|[-–])",
        "retrograde|inverted in i|inverted in lead i|peaked|tall|notched|bifid|p mitrale|p pulmonale|dissociat|abnormal"
        "|biphasic|flutter|ectopic|enlarge|variable|unrelated|march|independent|sawtooth|saw-tooth|multifocal|morphologies|hidden|buried"
        "|after the qrs|following the qrs|not related|no relation|blocked|non-conducted|wide|low atrial|paced|pacing|irregular",
    ),
    "q_waves": (
        "Q waves",
        {},
        "septal|small|tiny|narrow",
        "patholog|abnormal|significant|deep|wide|broad|loss of|poor r|borderline|prominent|evolving|s1q3",
    ),
    "hypertrophy": (
        "hypertrophy",
        _HYPERTROPHY,
        "no criteria met",
        "hypertroph|enlarge|abnormal|strain|lae|rae|tall r|dominant r|deep s|bvh|hcm|p mitrale|high voltage|high qrs voltage"
        "|increased voltage|low voltage|criteria met|voltage positive",
    ),
}
_SAYS_NOTHING = re.compile(  # words that can stand next to "normal", and numbers: "PR 160 ms"
    r"\b(?:[pq]|pr|qrs|qtc?|av|\w+ventricular|waves?|complex(?:es)?|intervals?|durations?|width|conduction|voltages?|criteria"
    r"|index|morphology|axis|amplitude|contour|variant|findings?|limits|range|ms|msec|sec|s|mm|in|on|at|and|or|is|are|of|for"
    r"|the|an?|within|each|every|one|per|only|both|all|other|there|otherwise|clear(?:ly)?|grossly|appears?|approximately"
    r"|about|elsewhere|throughout|present|seen|noted"
    rf"|leads?|{LEAD.pattern}|{REGION.pattern})\b|(?<![\w:/.])\d{{1,4}}(?:\.\d+)?(?:ms|mm|s)?\b(?![:/])",
    re.I,
)
_NO_P_WAVES = re.compile(  # not "no retrograde P waves" or "no P wave enlargement"
    r"\b(?:no|without|absent|absence of|lack of|loss of) (?:(?:visible|clear|clearly|discernible|identifiable|definite|distinct"
    r"|consistent|organi[sz]ed|obvious|recogni[sz]able|regular|true|sinus|apparent|evident) )*p[- ]waves?\b"
    r"(?! (?:abnormal|enlarge|notch|peak|morpholog|inver|widen|broad|dilat))|\breplaced\b"
    r"|\bp[- ]waves?:? (?:(?:are|is|were) )?(?:none|nil|no\W*$|absent|lost|missing"
    r"|not (?:\w+ )?(?:seen|visible|present|identif\w+|discernible))",
    re.I,
)
_NO_AV_CONDUCTION = re.compile(
    r"\bno (?:av|atrioventricular) conduction\b(?! \w)|\bav conduction (?:is )?absent\b", re.I
)
_HYPERTROPHIES = r"(?:[lr]vh|(?:(?:left|right|ventricular|atrial) )*(?:hypertrophy|enlargement))"
_NO_HYPERTROPHY = re.compile(  # "LVH or RVH not seen" denies both
    rf"\b(?:criteria for )?{_HYPERTROPHIES}(?:(?: and | or |/){_HYPERTROPHIES})*:? (?:criteria )?(?:(?:is|are|was|were) )?"
    r"(?:not (?:met|seen|present|identified|evident|fulfilled)|absent)\b",
    re.I,
)
_ODD = re.compile(  # said of a field that is normal in most readings, this is a finding
    r"\bnot (?:normal|assessable|1:1|before|every|conducted|always)\b|\bcannot\b|\bunable\b|\bunrelated\b", re.I
)
# How far two readings may be apart
_MEASURED = {"rate_bpm": ("heart rate", 15, "bpm"), "qtc_ms": ("QTc", 30, "ms")}


def _content(key: str, text: str) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """What a text says, in a form that can be compared: the findings it names (none when all is normal), other words that it
    does not call normal, and numbers. Two readings disagree when the findings differ. The rest only has to stay visible: a
    word this code does not know may be one more way to say normal."""
    name, kinds, normal, words = _COMPARED[key]
    text = (text if key in ("conduction", "hypertrophy") else _about(name, text)).lower()
    only: set[str] = set()
    if key == "p_waves":
        text = re.sub(r"\b(?:negative|inverted) in (?:(?:avr|v1)(?:,| and|,? or) (?=i))?", "inverted in ", text)
        only = {"no P waves"} if _NO_P_WAVES.search(text) or mentions(text, ("fibrillat",)) else only
    elif key == "q_waves":
        text = _NO_PATHOLOGICAL_Q.sub(" ", text)
        only = {"Q waves", *leads_in(text)} if _abnormal_q_waves(text) else only
    elif key == "conduction" and _NO_AV_CONDUCTION.search(text):
        only = {"no AV conduction"}
    elif key == "hypertrophy":
        text = _NO_HYPERTROPHY.sub(" ", text)
        only = {"hypertrophy"} if re.fullmatch(r"\W*(?:yes|present)\W*", text) else only
    if only:
        return frozenset(only), frozenset(), frozenset()
    hints = [*words.split("|"), *(hint for found in kinds.values() for hint in found)]
    stated = [hint for hint in hints if hint in text and mentions(text, (hint,))]
    unusual: list[str] = []
    measured: list[str] = []
    for part in (parts := [p for p in _parts(text) if p != f"{name.lower()}:"]):
        left = re.sub(rf"\b(?:{normal}|{_NORMAL})(?!\w)", " ", part)
        named = [hint for hint in hints if re.search(rf"(?<![a-z]){re.escape(hint)}", left)]
        if named or re.search(rf"\((?:{_NORMAL})(?: variant| finding)?\)$", part):
            if any(hint in stated for hint in named):
                unusual.append(part)
        elif re.search(r"\w", _SAYS_NOTHING.sub(" ", left)):
            unusual.append(part)  # words this code does not know
        elif left == part and re.search(r"\d|\b[pq]\b", re.sub(LEAD.pattern, "", part)):
            (measured if re.search(r"\d", part) else unusual).append(part)
    if key == "conduction" and len(measured) == 1 and len(parts) > 1:
        unusual += measured  # "PR 280 ms, normal QRS": the interval that is not called normal is picked out
    found = frozenset(kind for kind, hints in kinds.items() if mentions(text, hints))
    # "Biphasic in V1" is normal: a stated word counts only when its part is not called normal.
    said = {hint for hint in stated if any(hint in part for part in unusual)} | {
        hit[0].lower() for hit in _ODD.finditer(text)
    }
    return found or frozenset(said), frozenset(unusual), frozenset(measured)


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


_ALL_COMPARED = "rhythm|heart rate|P waves|Q waves|ST and T changes|QTc|conduction|hypertrophy|urgent flags".split("|")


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
    stated = Counter(cls for cls in classes if cls != _NO_RHYTHM) or ctr
    top_class, top_count = stated.most_common(1)[0]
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
    differences = []
    worded = []  # fields whose texts differ in words that are no known finding
    for key, (label, *_) in _COMPARED.items():
        groups: dict[tuple[frozenset, frozenset, frozenset], list[str]] = {}
        for p in passes:
            said = ". ".join(_every([p], key))
            groups.setdefault(_content(key, said), []).append(said)
        if len(groups) > 1:
            longest = [(max(texts, key=len), len(texts)) for texts in groups.values()]
            primary[key] = " / ".join(said for said, _ in longest if said)
        if len({found for found, *_ in groups}) > 1:
            kinds = ", ".join(f"{said or 'nothing written'}×{count}" for said, count in longest)
            differences.append(f"the passes differ on {label} ({kinds})")
        elif len({unusual for _, unusual, _ in groups}) > 1:
            worded.append(label)
    for key, (label, apart, unit) in _MEASURED.items():
        # A rate of 0 is asystole, but no interval lasts 0 ms.
        read = [_number(p.get(key)) if key == "rate_bpm" else _in_ms(p.get(key)) for p in passes]
        values = sorted(v for v in read if v is not None)
        if not values:
            continue
        far_apart = values[-1] - values[0] > apart
        shown = read[next(i for i, p in enumerate(passes) if p is primary)]
        if far_apart or shown is None:
            middle = values[len(values) // 2]  # what most of three readings say, the higher one of two
            if key == "rate_bpm":  # a rate has to fit the rhythm that is shown
                fitting = [v for v, cls in zip(read, classes) if v is not None and cls == top_class]
                if len(values) > 2 and middle in fitting:
                    shown = middle
                elif shown is None and fitting:
                    shown = fitting[0]
            else:
                shown = middle
        if shown != _number(primary.get(key)):
            primary[key] = int(shown) if shown is not None and shown.is_integer() else shown
        if far_apart or shown is None:
            differences.append(f"the passes differ on {label} ({', '.join(f'{v:g}' for v in values)} {unit})")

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
    note_bits += differences
    other_words = f" The wording differs on {', '.join(worded)}: every wording is shown." if worded else ""

    meta = {
        "passes": n,
        "rhythm_agreement": rhythm_agreement,
        "rhythm_votes": dict(ctr),
        "ste_leads_votes": dict(votes["st_elevation_leads"]),
        "std_leads_votes": dict(votes["st_depression_leads"]),
        "ti_leads_votes": dict(votes["t_inversion_leads"]),
        "worded_differently": worded,
        "disagreement": bool(note_bits),
        "note": "AI passes disagreed — review the tracing carefully: " + "; ".join(note_bits) + "." + other_words
        if note_bits
        else f"AI passes were consistent across {n} reads ({', '.join(f for f in _ALL_COMPARED if f not in worded)}).{other_words}",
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
