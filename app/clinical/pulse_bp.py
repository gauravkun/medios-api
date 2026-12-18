"""Pulse & Blood Pressure examination module (Part 3 add-on).

Single source of truth for: the field specification (rendered generically by the app), live
calculations, safety flags, POSSIBLE clinical associations (never diagnoses) and the
documentation note. A blank field means "not examined" and is never written as normal.
Thresholds: orthostatic hypotension = SBP fall >=20 or DBP fall >=10 mmHg within 3 min
(consensus definition); pulsus paradoxus >10 mmHg; inter-arm SBP difference >10 mmHg flagged
(guideline-dependent 10–15 mmHg); adult rate reference 60–100/min (textbook, Harrison's).
"""

from __future__ import annotations
from typing import Any, Dict, List, Optional

PA = ["Present", "Absent"]
PALP = ["Palpable", "Diminished", "Absent"]
PERIPHERAL = ["carotid", "brachial", "radial", "ulnar", "femoral", "popliteal", "posterior_tibial", "dorsalis_pedis"]
PERIPHERAL_SITE = {
    "carotid": "anterior border of sternocleidomastoid, level of thyroid cartilage",
    "brachial": "medial to biceps tendon in the antecubital fossa",
    "radial": "lateral wrist, radial to flexor carpi radialis",
    "ulnar": "medial wrist, lateral to flexor carpi ulnaris",
    "femoral": "mid-inguinal point, below inguinal ligament",
    "popliteal": "deep in popliteal fossa, knee slightly flexed",
    "posterior_tibial": "behind the medial malleolus",
    "dorsalis_pedis": "dorsum of foot, lateral to extensor hallucis longus",
}


def _f(key, label, type_, options=None, unit=None, lo=None, hi=None):
    return {"key": key, "label": label, "type": type_, "options": options or [], "unit": unit, "min": lo, "max": hi}


SPEC = [
    {
        "id": "prelim",
        "title": "Preliminary",
        "fields": [
            _f("position", "Patient position", "select", ["Sitting", "Supine", "Standing"]),
            _f("state", "State", "select", ["Resting", "Post-exertion"]),
        ],
    },
    {
        "id": "radial",
        "title": "Radial pulse",
        "fields": [
            _f("pulse_rate", "Pulse rate", "number", unit="/min", lo=10, hi=300),
            _f("rhythm", "Rhythm", "select", ["Regular", "Regularly irregular", "Irregularly irregular"]),
            _f("rhythm_detail", "Rhythm detail", "multi", ["Bigeminy", "Trigeminy", "Ectopic beats", "Other"]),
            _f(
                "volume",
                "Volume",
                "select",
                ["Normal", "Low volume", "High volume / Bounding", "Thready", "Imperceptible"],
            ),
            _f(
                "character",
                "Character",
                "multi",
                [
                    "Normal",
                    "Collapsing / Water-hammer",
                    "Slow-rising / Plateau",
                    "Pulsus bisferiens",
                    "Pulsus alternans",
                    "Pulsus parvus et tardus",
                    "Other",
                ],
            ),
            _f(
                "wall",
                "Arterial wall",
                "select",
                ["Normal", "Thickened", "Tortuous", "Calcified", "Hard / Non-compressible"],
            ),
        ],
    },
    {
        "id": "bilateral",
        "title": "Bilateral & radio-femoral",
        "fields": [
            _f("rr_delay", "Radio-radial delay", "select", PA),
            _f("rr_volume_diff", "Volume difference", "select", ["Equal", "Right greater", "Left greater"]),
            _f("rf_delay", "Radio-femoral delay", "select", PA),
            _f("femoral_volume", "Femoral pulse volume", "select", ["Normal", "Reduced", "Absent"]),
        ],
    },
    {
        "id": "peripheral",
        "title": "Peripheral pulses",
        "warning": "Never palpate both carotid arteries at the same time.",
        "fields": [
            f
            for p in PERIPHERAL
            for f in (
                _f(f"{p}_r", f"{p.replace('_', ' ').title()} — right", "select", PALP),
                _f(f"{p}_l", f"{p.replace('_', ' ').title()} — left", "select", PALP),
            )
        ],
        "sites": PERIPHERAL_SITE,
    },
    {
        "id": "special",
        "title": "Special pulse tests",
        "fields": [
            _f("collapsing", "Collapsing pulse (arm elevation test)", "select", PA),
            _f("bisferiens", "Pulsus bisferiens (two systolic peaks)", "select", PA),
            _f("alternans", "Pulsus alternans (alternating strong/weak beats)", "select", PA),
            _f("pp_insp_sbp", "Paradoxus: inspiratory SBP", "number", unit="mmHg", lo=40, hi=300),
            _f("pp_exp_sbp", "Paradoxus: expiratory SBP", "number", unit="mmHg", lo=40, hi=300),
        ],
    },
    {
        "id": "bp",
        "title": "Blood pressure",
        "fields": [
            _f(
                "prep",
                "Preparation checklist",
                "checks",
                [
                    "Rested ≥5 min",
                    "No smoking 30 min",
                    "No caffeine 30 min",
                    "No exercise 30 min",
                    "Bladder emptied",
                    "Back supported",
                    "Feet flat",
                    "Legs uncrossed",
                    "Arm at heart level",
                    "Cuff on bare skin",
                ],
            ),
            _f("equipment", "Equipment", "select", ["Manual sphygmomanometer", "Automated device"]),
            _f("arm_circ", "Arm circumference", "number", unit="cm", lo=10, hi=70),
            _f("cuff_size", "Cuff size", "select", ["Small adult", "Adult", "Large adult", "Thigh"]),
            _f("method", "Method", "select", ["Auscultatory", "Palpatory", "Automated"]),
            _f("palpatory_sbp", "Palpatory (estimated) SBP", "number", unit="mmHg", lo=40, hi=300),
            _f("bp_arm", "Arm", "select", ["Right", "Left"]),
            _f("sbp", "Systolic BP (Korotkoff phase I)", "number", unit="mmHg", lo=40, hi=300),
            _f("dbp", "Diastolic BP (Korotkoff phase V)", "number", unit="mmHg", lo=20, hi=200),
        ],
    },
    {
        "id": "interarm",
        "title": "Inter-arm comparison",
        "fields": [
            _f("r_sbp", "Right SBP", "number", unit="mmHg", lo=40, hi=300),
            _f("r_dbp", "Right DBP", "number", unit="mmHg", lo=20, hi=200),
            _f("l_sbp", "Left SBP", "number", unit="mmHg", lo=40, hi=300),
            _f("l_dbp", "Left DBP", "number", unit="mmHg", lo=20, hi=200),
        ],
    },
    {
        "id": "ortho",
        "title": "Orthostatic BP",
        "fields": [
            _f(
                f"{s}_{m}",
                f"{lbl} — {m.upper() if m != 'hr' else 'pulse'}",
                "number",
                unit="/min" if m == "hr" else "mmHg",
                lo=10 if m == "hr" else 20,
                hi=300,
            )
            for s, lbl in (("sup", "Supine 5 min"), ("st1", "Standing 1 min"), ("st3", "Standing 3 min"))
            for m in ("sbp", "dbp", "hr")
        ],
    },
    {
        "id": "gap",
        "title": "Auscultatory gap",
        "fields": [
            _f("gap", "Auscultatory gap", "select", PA),
            _f("gap_first", "First Korotkoff sound", "number", unit="mmHg", lo=40, hi=300),
            _f("gap_disappear", "Sounds disappear at", "number", unit="mmHg", lo=20, hi=300),
            _f("gap_reappear", "Sounds reappear at", "number", unit="mmHg", lo=20, hi=300),
        ],
    },
]
FIELDS = {f["key"]: f for s in SPEC for f in s["fields"]}
SBP_KEYS = ("sbp", "r_sbp", "l_sbp", "sup_sbp", "st1_sbp", "st3_sbp", "palpatory_sbp")
DBP_KEYS = ("dbp", "r_dbp", "l_dbp", "sup_dbp", "st1_dbp", "st3_dbp")
HR_KEYS = ("pulse_rate", "sup_hr", "st1_hr", "st3_hr")
for _k in SBP_KEYS:
    FIELDS[_k]["ref"] = "Normal <120 mmHg"
for _k in DBP_KEYS:
    FIELDS[_k]["ref"] = "Normal <80 mmHg"
for _k in HR_KEYS:
    FIELDS[_k]["ref"] = "Normal 60–100 /min"
FIELDS["arm_circ"]["ref"] = "Adult cuff 27–34 cm"
CUFF_FOR = [(22, 26, "Small adult"), (27, 34, "Adult"), (35, 44, "Large adult"), (45, 52, "Thigh")]


def _flag(status: str, text: str) -> Dict[str, str]:
    return {"status": status, "text": text}


def rate_flag(v: float) -> Dict[str, str]:
    if v < 40:
        return _flag("critical", "Marked bradycardia (<40)")
    if v < 60:
        return _flag("low", "Bradycardia (<60)")
    if v <= 100:
        return _flag("normal", "Normal (60–100)")
    if v <= 130:
        return _flag("high", "Tachycardia (>100)")
    return _flag("critical", "Marked tachycardia (>130)")


def sbp_flag(v: float) -> Dict[str, str]:
    if v < 90:
        return _flag("low", "Low (<90)")
    if v < 120:
        return _flag("normal", "Normal (<120)")
    if v < 130:
        return _flag("borderline", "Elevated (120–129)")
    if v < 140:
        return _flag("high", "Stage 1 range (130–139)")
    if v < 180:
        return _flag("high", "Stage 2 range (≥140)")
    return _flag("critical", "Severe (≥180)")


def dbp_flag(v: float) -> Dict[str, str]:
    if v < 60:
        return _flag("low", "Low (<60)")
    if v < 80:
        return _flag("normal", "Normal (<80)")
    if v < 90:
        return _flag("high", "Stage 1 range (80–89)")
    if v < 120:
        return _flag("high", "Stage 2 range (≥90)")
    return _flag("critical", "Severe (≥120)")


def bp_category(sbp: float, dbp: float) -> Dict[str, str]:
    """2017 ACC/AHA adult category of a single reading (one reading never establishes hypertension)."""
    if sbp >= 180 or dbp >= 120:
        return _flag("critical", "Severe range (≥180 and/or ≥120) — urgent clinician review")
    if sbp < 90:
        return _flag("low", "Hypotension range (SBP <90)")
    if sbp >= 140 or dbp >= 90:
        return _flag("high", "Stage 2 hypertension range (≥140 or ≥90)")
    if sbp >= 130 or dbp >= 80:
        return _flag("high", "Stage 1 hypertension range (130–139 or 80–89)")
    if sbp >= 120:
        return _flag("borderline", "Elevated (120–129 / <80)")
    return _flag("normal", "Normal (<120 / <80)")


def map_flag(v: float) -> Dict[str, str]:
    if v < 65:
        return _flag("critical", "Low — <65 suggests inadequate perfusion")
    if v < 70:
        return _flag("low", "Low-normal (65–69)")
    if v <= 100:
        return _flag("normal", "Normal (70–100)")
    return _flag("high", "Raised (>100)")


def validate(data: Dict[str, Any]) -> List[str]:
    errs = []
    for k, v in data.items():
        f = FIELDS.get(k)
        if f is None:
            errs.append(f"Unknown field '{k}'")
        elif v in (None, "", []):
            continue
        elif f["type"] == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not f["min"] <= v <= f["max"]:
                errs.append(f"{f['label']}: must be a number {f['min']}–{f['max']} {f['unit'] or ''}".strip())
        elif f["type"] == "select":
            if v not in f["options"]:
                errs.append(f"{f['label']}: invalid option")
        elif not isinstance(v, list) or any(x not in f["options"] for x in v):
            errs.append(f"{f['label']}: invalid selection")
    for s, d in (
        ("sbp", "dbp"),
        ("r_sbp", "r_dbp"),
        ("l_sbp", "l_dbp"),
        ("sup_sbp", "sup_dbp"),
        ("st1_sbp", "st1_dbp"),
        ("st3_sbp", "st3_dbp"),
    ):
        if _n(data, s) is not None and _n(data, d) is not None and _n(data, d) >= _n(data, s):
            errs.append(f"{FIELDS[d]['label']} must be lower than {FIELDS[s]['label']}")
    return errs


def _n(d: Dict, k: str) -> Optional[float]:
    v = d.get(k)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


PAED = _flag("info", "Paediatric — adult range not applied; use age-specific norms")
# AHA PALS 2020 awake heart-rate bands (upper age bound in years exclusive, low, high).
PALS_HR = [(1, 85, 205, "infant <1 y"), (2, 100, 190, "1–2 y"), (10, 60, 140, "2–10 y"), (18, 60, 100, ">10 y")]
# AAP 2017 simplified screening table (Flynn JT et al. Pediatrics 2017;140:e20171904, Table 6):
# BP at/above these values needs further evaluation. age -> (boys SBP, DBP, girls SBP, DBP); >=13 uses 120/80.
AAP_SCREEN = {
    1: (98, 52, 98, 54),
    2: (100, 55, 101, 58),
    3: (101, 58, 102, 60),
    4: (102, 60, 103, 62),
    5: (103, 63, 104, 64),
    6: (105, 66, 105, 67),
    7: (106, 68, 106, 68),
    8: (107, 69, 107, 69),
    9: (107, 70, 108, 71),
    10: (108, 72, 109, 72),
    11: (110, 74, 111, 74),
    12: (113, 75, 114, 75),
}


def paed_rate_flag(age: float, v: float) -> Dict[str, str]:
    lo, hi, band = next((lo, hi, b) for ub, lo, hi, b in PALS_HR if age < ub)
    if v < lo:
        return _flag("low", f"Below PALS range for {band} ({lo}–{hi})")
    if v > hi:
        return _flag("high", f"Above PALS range for {band} ({lo}–{hi})")
    return _flag("normal", f"Within PALS range for {band} ({lo}–{hi})")


def paed_hypotension_sbp(age: float) -> float:
    """PALS hypotension threshold: <60 (<1 mo), <70 (1–12 mo), <70+2×age (1–10 y), <90 (>10 y)."""
    if age < 1:
        return 70
    return 70 + 2 * int(age) if age <= 10 else 90


def paed_screen(age: float, sex: Optional[str]):
    if age < 1:
        return None
    if age >= 13:
        return 120, 80
    b = AAP_SCREEN[int(age)]
    return (b[2], b[3]) if (sex or "").lower().startswith("f") else (b[0], b[1])


def paed_sbp_flag(age: float, sex: Optional[str], v: float) -> Dict[str, str]:
    hyp = paed_hypotension_sbp(age)
    if v < hyp:
        return _flag("low", f"Below PALS hypotension threshold ({hyp:g})")
    scr = paed_screen(age, sex)
    if scr is None:
        return _flag("info", "Infant — no AAP screening table; interpret clinically")
    return (
        _flag("high", f"At/above AAP screening value ({scr[0]}) — needs further evaluation")
        if v >= scr[0]
        else _flag("normal", f"Below AAP screening value ({scr[0]})")
    )


def paed_dbp_flag(age: float, sex: Optional[str], v: float) -> Dict[str, str]:
    scr = paed_screen(age, sex)
    if scr is None:
        return _flag("info", "Infant — no AAP screening table; interpret clinically")
    return (
        _flag("high", f"At/above AAP screening value ({scr[1]}) — needs further evaluation")
        if v >= scr[1]
        else _flag("normal", f"Below AAP screening value ({scr[1]})")
    )


def calculate(d: Dict[str, Any], age: Optional[float] = None, sex: Optional[str] = None) -> Dict[str, Any]:
    """Pure calculations. Each output only appears when all its inputs are present.
    Under 18 the adult thresholds are NOT applied: PALS heart-rate bands and the AAP 2017 simplified
    BP screening table (sex-specific) are used instead; screening-level, for clinician review."""
    paed = age is not None and age < 18
    out: Dict[str, Any] = {"paediatric": paed} if paed else {}
    flags: List[str] = []
    ff: Dict[str, Dict[str, str]] = {}  # per-field adult reference-range flags
    cf: Dict[str, Dict[str, str]] = {}  # per-calculation flags
    fns = (
        (
            (HR_KEYS, lambda v: paed_rate_flag(age, v)),
            (SBP_KEYS, lambda v: paed_sbp_flag(age, sex, v)),
            (DBP_KEYS, lambda v: paed_dbp_flag(age, sex, v)),
        )
        if paed
        else ((HR_KEYS, rate_flag), (SBP_KEYS, sbp_flag), (DBP_KEYS, dbp_flag))
    )
    for keys, fn in fns:
        for k in keys:
            if _n(d, k) is not None:
                ff[k] = fn(_n(d, k))
    ac, cuff = _n(d, "arm_circ"), d.get("cuff_size")
    if ac is not None:
        fit = next((c for lo, hi, c in CUFF_FOR if lo <= ac <= hi + 0.99), None)
        out["recommended_cuff"] = fit or (
            "Below adult cuff range — use paediatric cuff" if ac < 22 else "Above thigh cuff range"
        )
        if fit and cuff and cuff != fit:
            ff["cuff_size"] = _flag("high", f"Mismatch — {fit} cuff recommended for {ac:g} cm")
            flags.append(
                f"Cuff size '{cuff}' does not match arm circumference {ac:g} cm ({fit} recommended) — reading may be inaccurate"
            )
        elif fit and cuff:
            ff["cuff_size"] = _flag("normal", "Appropriate for arm circumference")
    rate = _n(d, "pulse_rate")
    if rate is not None:
        out["rate_class"] = ff["pulse_rate"]["text"]
        cf["rate_class"] = ff["pulse_rate"]
        if not paed and (rate < 40 or rate > 130):
            flags.append(f"Pulse rate {rate:g}/min outside 40–130 — urgent clinician review")
    sbp, dbp = _n(d, "sbp"), _n(d, "dbp")
    if sbp is not None and dbp is not None:
        pp = sbp - dbp
        out["pulse_pressure"] = round(pp)
        out["map"] = round(dbp + pp / 3)
        if paed and ff["sbp"]["status"] == "low":
            flags.append(f"SBP {sbp:g} mmHg below PALS hypotension threshold for age — urgent clinician review")
        if paed:
            fs_, fd_ = ff["sbp"], ff["dbp"]
            worst = next((f for st in ("low", "high") for f in (fs_, fd_) if f["status"] == st), fs_)
            cat = (
                _flag(worst["status"], "Paediatric screening: " + worst["text"]) if worst["status"] != "info" else PAED
            )
        else:
            cat = bp_category(sbp, dbp)
        out["bp_category"] = cat["text"]
        cf["bp_category"] = cat
        cf["map"] = PAED if paed else map_flag(out["map"])
        cf["pulse_pressure"] = PAED if paed else _flag("normal", "Within reference (≥25% of SBP, ≤60)")
        if paed:
            pass
        elif pp < 0.25 * sbp:
            out["pulse_pressure_note"] = "Narrow (<25% of SBP)"
            cf["pulse_pressure"] = _flag("low", "Narrow (<25% of SBP)")
        elif pp > 60:
            out["pulse_pressure_note"] = "Wide (>60 mmHg)"
            cf["pulse_pressure"] = _flag("high", "Wide (>60 mmHg)")
        if cat["status"] == "critical":
            flags.append(f"BP {sbp:g}/{dbp:g} mmHg in severe range — urgent clinician review")
        if not paed and out["map"] < 65:
            flags.append(f"MAP {out['map']} mmHg (<65) — assess perfusion urgently")
    rs, rd, ls, ld = (_n(d, k) for k in ("r_sbp", "r_dbp", "l_sbp", "l_dbp"))
    if rs is not None and ls is not None:
        diff = abs(rs - ls)
        out["interarm_sbp_diff"] = round(diff)
        out["higher_arm"] = "Equal" if rs == ls else ("Right" if rs > ls else "Left")
        cf["interarm_sbp_diff"] = _flag("high", "Above 10 mmHg") if diff > 10 else _flag("normal", "Normal (≤10)")
        if diff > 10:
            flags.append(f"Inter-arm systolic difference {round(diff)} mmHg (>10) — confirm with repeat measurement")
        if rs != ls:
            out["use_arm"] = f"Use the {out['higher_arm'].lower()} arm for subsequent readings"
    if rd is not None and ld is not None:
        out["interarm_dbp_diff"] = round(abs(rd - ld))
    s0, d0, h0 = _n(d, "sup_sbp"), _n(d, "sup_dbp"), _n(d, "sup_hr")
    ortho = {}
    for st in ("st1", "st3"):
        s, dd, h = _n(d, f"{st}_sbp"), _n(d, f"{st}_dbp"), _n(d, f"{st}_hr")
        ch = {}
        if s0 is not None and s is not None:
            ch["sbp_change"] = round(s - s0)
        if d0 is not None and dd is not None:
            ch["dbp_change"] = round(dd - d0)
        if h0 is not None and h is not None:
            ch["hr_change"] = round(h - h0)
        if ch:
            ortho[st] = ch
    if ortho:
        out["orthostatic"] = ortho
        oh = any(c.get("sbp_change", 0) <= -20 or c.get("dbp_change", 0) <= -10 for c in ortho.values())
        out["orthostatic_hypotension"] = oh
        cf["orthostatic"] = (
            _flag("high", "Orthostatic hypotension criteria met") if oh else _flag("normal", "Criteria not met")
        )
        if oh:
            flags.append("Orthostatic hypotension criteria met (SBP fall ≥20 or DBP fall ≥10 mmHg within 3 min)")
        if any(c.get("hr_change", 0) >= 30 for c in ortho.values()):
            out["orthostatic_hr_rise"] = True
            flags.append("Heart-rate rise ≥30/min on standing — note for clinician review")
    pi, pe = _n(d, "pp_insp_sbp"), _n(d, "pp_exp_sbp")
    if pi is not None and pe is not None:
        out["paradoxus_mmHg"] = round(pe - pi)
        out["paradoxus_positive"] = (pe - pi) > 10
        pv = pe - pi
        cf["paradoxus_mmHg"] = (
            _flag("critical", "Marked (>20)")
            if pv > 20
            else _flag("high", "Abnormal (>10)")
            if pv > 10
            else _flag("normal", "Normal (≤10)")
        )
        if out["paradoxus_positive"]:
            flags.append(f"Pulsus paradoxus {round(pe - pi)} mmHg (>10) — urgent clinician review")
    if d.get("volume") == "Imperceptible":
        flags.append("Imperceptible pulse — urgent clinician review")
    out["flags"] = flags
    out["field_flags"] = ff
    out["calc_flags"] = cf
    out["possible_associations"] = associations(d, out)
    return out


def associations(d: Dict, c: Dict) -> List[Dict[str, str]]:
    """POSSIBLE associations for clinician consideration — never a diagnosis."""
    a = []
    ch = d.get("character") or []

    def add(f, x):
        a.append({"finding": f, "possible_association": x})

    if "Collapsing / Water-hammer" in ch or d.get("collapsing") == "Present":
        add("Collapsing pulse", "Aortic regurgitation, PDA, hyperdynamic circulation, AV fistula")
    if "Slow-rising / Plateau" in ch or "Pulsus parvus et tardus" in ch:
        add("Slow-rising pulse", "Aortic stenosis")
    if "Pulsus bisferiens" in ch or d.get("bisferiens") == "Present":
        add("Pulsus bisferiens", "Aortic regurgitation, mixed aortic valve disease, HOCM")
    if "Pulsus alternans" in ch or d.get("alternans") == "Present":
        add("Pulsus alternans", "Severe LV systolic dysfunction")
    if c.get("paradoxus_positive"):
        add("Pulsus paradoxus", "Cardiac tamponade, severe asthma/COPD, occasionally constrictive pericarditis")
    if d.get("rhythm") == "Irregularly irregular":
        add("Irregularly irregular rhythm", "Atrial fibrillation (confirm with ECG)")
    if d.get("rf_delay") == "Present":
        add("Radio-femoral delay", "Coarctation of aorta, aortoiliac disease")
    if d.get("rr_delay") == "Present":
        add("Radio-radial delay", "Subclavian artery stenosis, aortic dissection, Takayasu arteritis")
    if d.get("volume") == "High volume / Bounding":
        add("Bounding pulse", "Hyperdynamic circulation (fever, anaemia, thyrotoxicosis, pregnancy), CO2 retention")
    if c.get("pulse_pressure_note", "").startswith("Narrow"):
        add("Narrow pulse pressure", "Reduced stroke volume (e.g. aortic stenosis, heart failure, tamponade)")
    if c.get("pulse_pressure_note", "").startswith("Wide"):
        add("Wide pulse pressure", "Aortic regurgitation, arterial stiffness, hyperdynamic states")
    if c.get("orthostatic_hypotension"):
        add("Orthostatic hypotension", "Volume depletion, autonomic neuropathy (diabetes, parkinsonism), medications")
    return a


def _note_cls(t: str) -> str:
    """Class text for the note; a reading inside range is written as 'within reference range', never 'normal'."""
    if t.startswith("Paediatric —"):
        return "paediatric patient — interpret against age-specific norms"
    if t.startswith("Paediatric screening: "):
        t = t[len("Paediatric screening: ") :]
    if t.startswith(("Within PALS", "Below AAP", "Above PALS", "Below PALS", "At/above AAP", "Infant")):
        return t[0].lower() + t[1:]
    t = t.split(" — ")[0]
    return "within adult reference range " + t[t.index("(") + 1 : -1] if t.startswith("Normal") else t.lower()


def note(d: Dict[str, Any], c: Dict[str, Any]) -> str:
    """Documentation from entered fields only. Blank = not examined (listed, never 'normal')."""
    P, missing = [], []

    def has(k):
        return d.get(k) not in (None, "", [])

    parts = []
    if has("pulse_rate"):
        parts.append(f"{d['pulse_rate']:g} beats/minute ({_note_cls(c['rate_class'])})")
    if has("rhythm"):
        parts.append(
            f"{d['rhythm'].lower()} in rhythm"
            + (f" ({', '.join(d['rhythm_detail']).lower()})" if has("rhythm_detail") else "")
        )
    if has("volume"):
        parts.append(f"{d['volume'].lower()} volume")
    if has("character"):
        parts.append(f"character: {', '.join(d['character']).lower()}")
    if has("wall"):
        parts.append(f"arterial wall {d['wall'].lower()}")
    for k, lbl in (("rr_delay", "radio-radial delay"), ("rf_delay", "radio-femoral delay")):
        if has(k):
            parts.append(f"{lbl} {d[k].lower()}")
    if has("rr_volume_diff"):
        parts.append(f"radial volume {d['rr_volume_diff'].lower()}")
    if parts:
        P.append("Pulse: " + ", ".join(parts) + ".")
    per = [
        f"{p.replace('_', ' ')} R {d.get(p + '_r', '—').lower()} / L {d.get(p + '_l', '—').lower()}"
        for p in PERIPHERAL
        if has(p + "_r") or has(p + "_l")
    ]
    if per:
        P.append("Peripheral pulses: " + "; ".join(per) + ".")
    sp = [f"{k} {d[k].lower()}" for k in ("collapsing", "bisferiens", "alternans") if has(k)]
    if "paradoxus_mmHg" in c:
        sp.append(
            f"pulsus paradoxus {c['paradoxus_mmHg']} mmHg ({'positive' if c['paradoxus_positive'] else 'not significant'})"
        )
    if sp:
        P.append("Special tests: " + ", ".join(sp) + ".")
    if has("sbp") and has("dbp"):
        how = ", ".join(
            x
            for x in (
                f"{d['bp_arm'].lower()} upper limb" if has("bp_arm") else "",
                f"{d['position'].lower()} position" if has("position") else "",
                f"{d['method'].lower()} method" if has("method") else "",
            )
            if x
        )
        P.append(
            f"Blood pressure: {d['sbp']:g}/{d['dbp']:g} mmHg"
            + (f" ({how})" if how else "")
            + f". Pulse pressure {c['pulse_pressure']} mmHg. MAP {c['map']} mmHg. "
            + (
                f"Paediatric screening (AAP 2017 simplified table / PALS): {_note_cls(c['bp_category'])}."
                if c.get("paediatric")
                else f"Single-reading category (adult, ACC/AHA 2017): {_note_cls(c['bp_category'])}."
            )
        )
    if "interarm_sbp_diff" in c:
        P.append(
            f"Inter-arm: R {d['r_sbp']:g}/{d.get('r_dbp', '—')} vs L {d['l_sbp']:g}/{d.get('l_dbp', '—')} mmHg; "
            f"systolic difference {c['interarm_sbp_diff']} mmHg, higher {c['higher_arm'].lower()}."
        )
    if "orthostatic" in c:
        bits = [
            f"{'1 min' if k == 'st1' else '3 min'}: "
            + ", ".join(f"{m.split('_')[0].upper()} {v:+d}" for m, v in ch.items())
            for k, ch in c["orthostatic"].items()
        ]
        P.append(
            "Orthostatic (change from supine): "
            + "; ".join(bits)
            + ". Criteria for orthostatic hypotension "
            + ("met." if c["orthostatic_hypotension"] else "not met.")
        )
    if has("gap"):
        P.append(
            f"Auscultatory gap {d['gap'].lower()}"
            + (
                f" (sounds {d.get('gap_first', '—')}, absent {d.get('gap_disappear', '—')}–{d.get('gap_reappear', '—')} mmHg)"
                if d["gap"] == "Present"
                else ""
            )
            + "."
        )
    if not P:
        return "No pulse or blood pressure findings recorded."
    for s in SPEC:
        if not any(has(f["key"]) for f in s["fields"]):
            missing.append(s["title"])
    if missing:
        P.append("Not examined / not recorded: " + ", ".join(missing) + ".")
    return "\n".join(P)
