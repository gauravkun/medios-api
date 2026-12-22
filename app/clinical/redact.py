"""Removes patient identifiers from text before it goes to the AI provider (ADR-030).

Two sources: what the patient record holds (names, record numbers, phone, email, address, birth date) and the general
patterns of the PHI guard. Deleting a finding is as harmful as leaking a name, so a match that is plainly clinical (a
row of readings, "Pt: denies chest pain") stays, and so do dates other than the birth date: a stent date or the last
menstrual period is a finding. Known limits: other people's names, and a patient's name that is also
an ordinary word (ORDINARY_WORDS) when it stands alone.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple

from .phi_guard import PATTERNS

REMOVED = "[removed]"

# Real names (or parts of names as registered: "Baby of ...", "Unknown Male") that are also words of a clinical note.
# Removing them everywhere would turn "kidney stone" into "kidney [removed]", so these count as a name only when
# capitalised next to another of the patient's names or a title.
ORDINARY_WORDS = frozenset(
    """
    acute adult allen ana and april august baby back baker barr bell black blood blue bone bones boy brain brother brown
    burn burns can chest child chin cold colon cook cough daughter day days deep down driver dry dull father farmer fell
    female fever field foot for frank girl gold good graves gray green grey hand hands head heart heel high hot husband
    india infant joint june kala large late light little long low major mal malar male man march mark mason master may
    mini minor miss month morning mother mrs murphy name night nil none normal not old pain parkinson pat patient pink
    poor power rash ray red rice rich road rose sharp shin short shri silver sister skin small smt son sore stone street
    strong sugar sweet swift tailor test the thick thin turner twin unidentified unknown violet walk walker weak weber
    week weeks white wife will wilson with woman wood year young
    """.split()
)

_ADDRESS_WORDS = frozenset("block flat floor house phase plot sector ward wing".split())

# Indian scripts write vowels as marks that Python does not count as letters.
_INDIC = "\u0900-\u0963\u0966-\u0dff"
_LETTER = rf"(?:[^\W\d_]|[{_INDIC}])"
_NOT_IN_WORD = (rf"(?<![^\W\d_])(?<![{_INDIC}])", rf"(?!{_LETTER})")
_NOT_IN_CODE = (r"(?<![^\W_])", r"(?![^\W_])")

_TITLE = r"(?i:\b(?:mr|mrs|ms|miss|smt|shri|sri|master|kumari|dr)\b\.?)[ \t]+"
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = rf"(?:{'|'.join(_MONTHS)})[a-z]*"
# Dates are set aside before the general patterns run, or "20-12-2026 14 weeks" would count as a phone number.
_DATE = re.compile(r"(?<!\d)(\d{1,2}[/.-]\d{1,2}[/.-](?:19|20)\d{2}|(?:19|20)\d{2}-\d{2}-\d{2})(?!\d)")
_BIRTH_DATE = re.compile(
    r"\b(?:DOB|D\.O\.B|date of birth|born on)\b\.?\s*(?:(?:is|was)\b)?\s*[:\-]?\s*"
    rf"(?:(?:\d{{1,4}}(?:st|nd|rd|th)?|{_MONTH})[\s,/.\-]*){{1,3}}",
    re.I,
)
_LABELLED_NAME = re.compile(
    r"(\b(?i:patient|pt)(?:'s)?\s+(?i:name)(?:\s*[:\-]\s*|\s+(?:is\s+)?(?=[A-Z])))"
    r"[^\W\d_][\w'.]*(?:[ \t]+[A-Z][\w'.]*){0,3}"
)

_RECORD_LABEL = (
    r"\b(?:(?:MRN|UHID|ABHA|CRN)(?:\s*(?:No|Number|ID)\b\.?)?|(?:IPD?|OPD|Hosp(?:ital)?|Reg(?:istration)?|File)\s?"
    r"(?:No|Number)\b\.?)\s*[:#-]?\s*"
)
# "UHID 2019-12-23-0045": removed before the dates are set aside, or only the label would be left to look at.
_DATED_NUMBER = re.compile(rf"{_RECORD_LABEL}(?=[A-Za-z/-]{{0,10}}\d{{1,4}}[/-]\d{{1,2}}[/-]\d)[A-Za-z0-9/-]+", re.I)

# Twenty thousand characters without a space, or a very long gap, would keep these patterns busy for seconds: an email
# is only looked for at the start of a run of characters, and long gaps are shortened first.
_GENERAL = {
    "health_id": re.compile(r"(?<!\d)\d{2}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}(?!\d)"),  # ABHA number, 14 digits
    "health_address": re.compile(r"(?<![\w.-])[\w.-]{2,60}@(?:abdm|sbx)\b", re.I),
    "tax_id": re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),  # PAN
    **{k: v for k, v in PATTERNS.items() if k != "full_date"},
    "email": re.compile(r"(?<![A-Za-z0-9._%+-])" + PATTERNS["email"].pattern),
    "mrn": re.compile(_RECORD_LABEL + r"[A-Za-z0-9/-]{3,}", re.I),
}
_LONG_GAP = re.compile(r"(\s)\s{8,}")


_UNIT = re.compile(
    r"\s*(?:(?:ml|cc|mg|mcg|g|kg|cells|kcal|steps|mmhg|bpm)\b|/\s*(?:c(?:u\.?\s?)?mm|mm3|[uµμ]?l|min|day|hr?)\b)", re.I
)
_COUNT = re.compile(
    r"\b(?:tlc|wbc|anc|plt|platelets?|counts?|output|intake|urine|volumes?)\b[\s:=(-]*"
    r"(?:(?:is|was|were|of|today|trend)\b[\s:=(-]*)?$",
    re.I,
)
_IDENTITY = re.compile(
    r"\b(?:aadhaa?r|phone|mobile|mob|contact|call|tel|whatsapp)\b\.?[\s:=#-]*(?:(?:no|number|is|on|at)\b\.?[\s:=#-]*){0,2}$",
    re.I,
)


def _is_readings(m: re.Match[str]) -> bool:
    """ "120 80 72 18 98", "1000-500-1000 mg" or "TLC 11200 12350": short groups, round counts, or groups with a unit or
    a count's name beside them, unlike a phone or identity number."""
    groups = re.findall(r"\d+", m.group())
    label = m.string[max(0, m.start() - 40) : m.start()]
    if _IDENTITY.search(label):
        return False
    if all(len(g) <= 3 or (len(g) <= 6 and g.endswith("00")) for g in groups):
        return True
    if len(groups) < 2 or max(map(len, groups)) > 5 or re.fullmatch(r"[6-9]\d{4}\D\d{5}\s*", m.group()):
        return False  # one long number, or an Indian mobile number written as 5 + 5 digits
    return bool(_UNIT.match(m.string, m.end()) or _COUNT.search(label))


# The guard only has to notice an identifier, so its patterns are broad. Here a match is deleted: these are kept.
_CLINICAL: Dict[str, Callable[[re.Match[str]], bool]] = {
    "phone": _is_readings,
    "aadhaar": _is_readings,
    "nhs_number": _is_readings,
    "health_id": _is_readings,
    "mrn": lambda m: not re.search(r"\d", m.group()),  # "taken to hospital no relief"
    "dob": lambda m: True,  # a label without a date; _BIRTH_DATE has taken the others
    "patient_label": lambda m: True,  # "Pt: denies chest pain"; _LABELLED_NAME takes "Patient name: ..."
}


def _delete(rx: re.Pattern[str], text: str, keep: Callable[[re.Match[str]], bool] = lambda m: False) -> str:
    def repl(m: re.Match[str]) -> str:
        hit = m.group()
        return hit if keep(m) else REMOVED + hit[len(hit.rstrip()) :]

    return rx.sub(repl, text)


def _delete_any(options: List[str], edges: Tuple[str, str], text: str) -> str:
    """Deletes every occurrence of these regex fragments, longest first, ignoring case."""
    if not options:
        return text
    longest_first = sorted(set(options), key=lambda o: (-len(o), o))
    return _delete(re.compile(f"{edges[0]}(?:{'|'.join(longest_first)}){edges[1]}", re.I), text)


def _field(patient: dict, key: str) -> str:
    return unicodedata.normalize("NFC", str(patient.get(key) or "")).strip()


# ---------------- what the record holds ----------------
def _names(patient: dict) -> Tuple[List[str], List[str]]:
    """(names that always go, names that are also ordinary words). One and two letter parts identify nobody."""
    full = " ".join(_field(patient, k) for k in ("first_name", "middle_name", "last_name", "name"))
    words = {w.lower() for w in re.findall(rf"{_LETTER}{{3,}}", full)}
    return sorted(words - ORDINARY_WORDS), sorted(words & ORDINARY_WORDS)


def _phrase(value: str) -> str:
    return r"[\s,]+".join(re.escape(w) for w in re.split(r"[\s,]+", value) if w)


def _record_values(patient: dict) -> List[str]:
    out = []
    for key in ("mrn", "patient_number"):
        v = _field(patient, key)
        # "NIL" or "120" as a record number would delete findings; short ones still go when labelled "MRN 120".
        if re.search(r"\d", v) and (len(v) >= 5 or (len(v) >= 4 and re.search(r"[^\W\d_]", v))):
            out.append(_phrase(v))
    address = _field(patient, "address")
    parts = [p.strip() for p in re.split(r"[,;\n]+", address)]
    parts += [re.sub(r"[\s-]*\d{3}\s?\d{3}$", "", p) for p in parts]  # "Pune 411001" also as "Pune"
    for v in [address, *parts, _field(patient, "email"), _field(patient, "emergency_contact")]:
        # "B-12" or "Block C" alone identifies nobody, and is also a vitamin or a grade of heart block.
        words = {w for w in re.findall(rf"{_LETTER}+", v.lower()) if len(w) > 1 or not w.isascii()}
        if len(v) >= 4 and words - ORDINARY_WORDS - _ADDRESS_WORDS:
            out.append(_phrase(v))
    out += [rf"{a}\s?{b}" for a, b in re.findall(r"\b(\d{3})\s?(\d{3})\b", address)]  # PIN code
    birth = _field(patient, "date_of_birth")[:10]
    if len(birth) >= 8:
        out.append(re.escape(birth))
    if parts_of := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", birth):  # the record's format; notes are written day first
        year, month, day = parts_of.group(1), int(parts_of.group(2)), int(parts_of.group(3))
        if 1 <= month <= 12:
            name, either = rf"{_MONTHS[month - 1]}[a-z]*", rf"(?:{year}|{year[2:]})"
            out.append(rf"0?{day}[/. -]0?{month}[/. -]{either}")
            out.append(rf"{year}[/.]0?{month}[/.]0?{day}")
            out.append(rf"0?{day}(?:st|nd|rd|th)?[\s-]+(?:of\s+)?{name}[\s,.-]+{either}")
            out.append(rf"{name}[\s.-]+0?{day}(?:st|nd|rd|th)?[\s,-]+{either}")
    return out


def _phones(patient: dict) -> List[str]:
    out = []
    for one in re.split(r"[/,;]|\bor\b", _field(patient, "phone")):
        digits = re.sub(r"\D", "", one)[-10:]  # with or without the country code
        if len(digits) >= 6:
            out.append(r"(?:\+?\d{1,3}[\s-]*)?" + r"[\s().\-]*".join(digits))
    return out


# ---------------- redaction ----------------
def _remove_names(text: str, patient: dict) -> str:
    always, ordinary = _names(patient)
    if not (always or ordinary):
        return text
    cased = [form for w in ordinary for form in (w.capitalize(), w.upper())]
    name = "|".join(([f"(?i:{'|'.join(map(re.escape, always))})"] if always else []) + cased)
    start, end = _NOT_IN_WORD
    end = rf"(?i:ji|jee)?{end}"  # "Vermaji"
    # Two or more names in a row, with an optional initial between them: "Rahul K. Stone".
    text = _delete(re.compile(rf"{start}(?:{name})(?:(?:[ \t]+(?:[A-Z]\.?[ \t]+)?|-)(?:{name}))+{end}"), text)
    if cased:
        text = _delete(re.compile(rf"{_TITLE}(?:{'|'.join(cased)}){end}"), text)
    return _delete_any([re.escape(w) for w in always], (start, end), text)


def redact(text: str, patient: Optional[Dict[str, Any]]) -> str:
    """`text` without the patient's identifiers; each one is replaced by [removed]."""
    text = _LONG_GAP.sub(r"\1", unicodedata.normalize("NFC", text))
    text = _delete(_BIRTH_DATE, text)
    if patient:
        text = _delete_any(_record_values(patient) + _phones(patient), _NOT_IN_CODE, text)
        text = _remove_names(text, patient)
    text = _LABELLED_NAME.sub(rf"\1{REMOVED}", text)
    text = _delete(_DATED_NUMBER, text)
    between = _DATE.split(text)  # every second part is a date
    for i in range(0, len(between), 2):
        for kind, rx in _GENERAL.items():
            between[i] = _delete(rx, between[i], _CLINICAL.get(kind, lambda m: False))
    text = "".join(between)
    return re.sub(rf"{re.escape(REMOVED)}(?:[ \t]+{re.escape(REMOVED)})+", REMOVED, text)


def redact_all(value: Any, patient: Optional[Dict[str, Any]]) -> Any:
    """Every text inside lists and dicts. Before json.dumps, never after: there a line break is written as the letters
    backslash and n, which hides the start of the next word."""
    if isinstance(value, dict):
        return {k: redact_all(v, patient) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_all(v, patient) for v in value]
    return redact(value, patient) if isinstance(value, str) else value
