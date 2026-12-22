"""Removes patient identifiers from text before it goes to the AI provider (ADR-030).

Two sources: what the patient record holds (names, record numbers, phone, email, address, birth date) and the general
patterns of the PHI guard. Deleting a finding is as harmful as leaking a name, so a match that is plainly clinical (a
row of readings, "Pt: denies chest pain") stays. Known limits: other people's names, and a patient's name that is also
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

# Indian scripts write vowels as marks that Python does not count as letters.
_INDIC = "\u0900-\u0963\u0966-\u0dff"
_LETTER = rf"(?:[^\W\d_]|[{_INDIC}])"
_NOT_IN_WORD = (rf"(?<![^\W\d_])(?<![{_INDIC}])", rf"(?!{_LETTER})")
_NOT_IN_CODE = (r"(?<![^\W_])", r"(?![^\W_])")

_TITLE = r"(?i:\b(?:mr|mrs|ms|miss|smt|shri|sri|master|kumari|dr)\b\.?)[ \t]+"
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_BIRTH_DATE = re.compile(
    r"\b(?:DOB|D\.O\.B|date of birth|born on)\b\.?\s*(?:(?:is|was)\b)?\s*[:\-]?\s*"
    rf"(?:(?:\d{{1,4}}(?:st|nd|rd|th)?|{_MONTH})[\s,/.\-]*){{1,3}}",
    re.I,
)
_LABELLED_NAME = re.compile(
    r"(\b(?i:patient|pt)(?:'s)?\s+(?i:name)(?:\s*[:\-]\s*|\s+(?:is\s+)?(?=[A-Z])))"
    r"[^\W\d_][\w'.]*(?:[ \t]+[A-Z][\w'.]*){0,3}"
)

# Twenty thousand characters without a space, or a very long gap, would keep these patterns busy for seconds: an email
# is only looked for at the start of a run of characters, and long gaps are shortened first.
_GENERAL = {**PATTERNS, "email": re.compile(r"(?<![A-Za-z0-9._%+-])" + PATTERNS["email"].pattern)}
_LONG_GAP = re.compile(r"(\s)\s{8,}")


def _is_readings(match: str) -> bool:
    """ "120 80 72 18 98" or "1000-500-1000" (mg): short groups or round counts, unlike a phone or identity number."""
    if re.match(r"(?:19|20)\d\d-\d\d-\d\d\b", match):
        return True  # an ISO date followed by another number
    groups = re.findall(r"\d+", match)
    return all(len(g) <= 3 or (len(g) <= 6 and g.endswith("00")) for g in groups)


# The guard only has to notice an identifier, so its patterns are broad. Here a match is deleted: these are kept.
_CLINICAL: Dict[str, Callable[[str], bool]] = {
    "phone": _is_readings,
    "aadhaar": _is_readings,
    "nhs_number": _is_readings,
    "mrn": lambda m: not re.search(r"\d", m),  # "taken to hospital no relief"
    "dob": lambda m: True,  # a label without a date; _BIRTH_DATE has taken the others
    "patient_label": lambda m: True,  # "Pt: denies chest pain"; _LABELLED_NAME takes "Patient name: ..."
}


def _delete(rx: re.Pattern[str], text: str, keep: Callable[[str], bool] = lambda m: False) -> str:
    def repl(m: re.Match[str]) -> str:
        hit = m.group()
        return hit if keep(hit) else REMOVED + hit[len(hit.rstrip()) :]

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
        if re.search(r"\d", v) and (len(v) >= 6 or (len(v) >= 4 and re.search(r"[^\W\d_]", v))):
            out.append(_phrase(v))
    address = _field(patient, "address")
    parts = [p.strip() for p in re.split(r"[,;\n]+", address)]
    parts += [re.sub(r"[\s-]*\d{3}\s?\d{3}$", "", p) for p in parts]  # "Pune 411001" also as "Pune"
    for v in [address, *parts, _field(patient, "email"), _field(patient, "emergency_contact")]:
        words = re.findall(rf"{_LETTER}+", v.lower())
        if len(v) >= 4 and words and not set(words) <= ORDINARY_WORDS:
            out.append(_phrase(v))
    out += [rf"{a}\s?{b}" for a, b in re.findall(r"\b(\d{3})\s?(\d{3})\b", address)]  # PIN code
    birth = _field(patient, "date_of_birth")[:10]
    return out + ([re.escape(birth)] if len(birth) >= 8 else [])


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
    # Two or more names in a row, with an optional initial between them: "Rahul K. Stone".
    text = _delete(re.compile(rf"{start}(?:{name})(?:(?:[ \t]+(?:[A-Z]\.?[ \t]+)?|-)(?:{name}))+{end}"), text)
    if cased:
        text = _delete(re.compile(rf"{_TITLE}(?:{'|'.join(cased)}){end}"), text)
    return _delete_any([re.escape(w) for w in always], _NOT_IN_WORD, text)


def redact(text: str, patient: Optional[Dict[str, Any]]) -> str:
    """`text` without the patient's identifiers; each one is replaced by [removed]."""
    text = _LONG_GAP.sub(r"\1", unicodedata.normalize("NFC", text))
    if patient:
        text = _delete_any(_record_values(patient) + _phones(patient), _NOT_IN_CODE, text)
        text = _remove_names(text, patient)
    text = _LABELLED_NAME.sub(rf"\1{REMOVED}", text)
    text = _delete(_BIRTH_DATE, text)
    for kind, rx in _GENERAL.items():
        text = _delete(rx, text, _CLINICAL.get(kind, lambda m: False))
    return re.sub(rf"{re.escape(REMOVED)}(?:[ \t]+{re.escape(REMOVED)})+", REMOVED, text)
