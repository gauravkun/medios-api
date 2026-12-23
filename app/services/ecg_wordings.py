"""An ECG change can be written in many ways. Here each text about an ECG is brought into one wording, so that ecg_text.py
has to look for one form only."""

from __future__ import annotations

import re

# 12-lead order used across the structured entry + rendering.
ECG_LEADS = ["I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"]

ONE_LEAD = r"(?<![A-Za-z0-9])(?:V[1-6]|aV[RLF]|I{1,3})(?![A-Za-z0-9])"
LEAD = re.compile(ONE_LEAD, re.I)
REGION = re.compile(
    r"\b(?:antero\w*|anterior\w*|infero\w*|inferior\w*|lateral\w*|sept\w+|posterior\w*|precordial|chest|limb|diffuse\w*"
    r"|widespread|global\w*|(?:all|every|most|several|multiple) leads?)\b",
    re.I,
)
SENTENCE = re.compile(r"[;\n]|\.(?!\d)")

# "Upward ST displacement", "ST segments are shifted upwards"
_MOVED = r"\b{0}wards? (?:{1} of(?: the)? st|st {1})\b|\bst (?:(?:is|are) )?{1} {0}wards?\b"
_BY = r"(?:displac|deviat|shift)\w*"
_INFARCT = (  # "acute anterior wall myocardial infarction", "acute MI", but not an old one
    r"\b(?:acute|evolving)(?: on (?:old|chronic|previous))? (?:(?:[a-z]*(?:terior|ferior|lateral|septal|apical)|wall|right|left|ventricular|extensive|large|evolving"
    r"|transmural|st[- ]elevation)[ /-])*(?:myocardial infarct\w*|infarct\w*|mi)\b"
)
_WORDINGS = [
    (re.compile(pattern), word)
    for pattern, word in (
        (r"[^\S\n]+", " "),
        (r"’", "'"),
        (r"\bcan(?:'t| not)\b", "cannot"),
        (r"n't\b", " not"),
        (r"\bnon[- ]st(?:[- ]segment)?[- ]elevation\b", "nstemi"),
        (  # "ST-T", "ST and T wave", but not "normal ST segments and T waves inverted"
            r"\bst(?:[- ]segments?)?(?:(?:[-/ ]| and )t(?:[- ]waves?)?+\b(?! (?:\w+ ){0,4}?inver))?\b",
            "st",
        ),
        (r"\bt[- ]waves?\b|\bt(?= inver)", "t wave"),
        (r"\b([pqru])-(?=waves?\b)", r"\1 "),
        (r"\b(st elevation) and (?=depression(?: in any leads?)?\s*(?:[.;\n]|$))", r"\1 or "),
        (_MOVED.format("up", _BY), "st elevation"),
        (_MOVED.format("down", _BY), "st depression"),
        (r"\bst (?:(?:is|are) )?raised\b|\braised st\b", "st elevation"),
        (r"\bstes?\b|\bst ?↑|\b(?:elevated|elevation of(?: the)?) st\b", "st elevation"),
        (r"\bstds?\b|\bst ?↓|\b(?:depressed|depression of(?: the)?) st\b", "st depression"),
        (r"\btwis?\b|\binver(?:ted|sions? of(?: the)?) t wave\b", "t wave inversion"),
        (_INFARCT, "stemi"),
        (  # "A normal ECG does not exclude acute MI" says nothing about this ECG
            r"\b(?:normal|single|one|initial) (?:ecg|ekg|tracing) (?:does not|cannot|may not) (?:exclude|rule out)"
            r" (?:(?:an?|acute|myocardial) )*(?:stemi|isch\w*)",
            "",
        ),
        (r"\bnone of (the [^,;.]{1,60}?) (?:has|have) resolved\b", r"\1 persists"),
        (r"-degree\b", " degree"),
        (r"\bprolonged (?:(?:pr|qrs|corrected|and|/),? )*qtc?\b", "prolonged qt"),
        (  # "QT interval may be prolonged", but not "QTc 410 ms, PR prolonged". The text stays: more may be said in it.
            r"\bq-?tc?\b(?:(?!\b(?:no|not?r?|none|nil|neither|never|without|absen\w+|free|lack\w*|unlikely|normal|pr|qrs|rr"
            r"|[prtu] waves?|conduction|pauses?)\b)(?:[^.;\n]|\.(?=\d))){0,60}?\b(?:prolong|elongat|lengthen)\w*+"
            r"(?! (?:if|when|above|over|pr|qrs|rr|[prtu] waves?|av|conduction)\b| ?>)",
            r"\g<0> prolonged qt",
        ),
        (r"\bprolongation of (?:the )?(?:corrected )?qtc?\b", "prolonged qt"),
    )
]
# The "+" after "*" keeps what was read: without it, each further lead in a list doubles the time.
_PLACES = rf"(?:(?:of|the|leads?|{REGION.pattern}|{ONE_LEAD}(?:[-–,/ ]+{ONE_LEAD})*+) )*+"
_OF_OTHER = (
    rf"(?! {_PLACES}(?:heart|rate|pr|qtc?|qrs|[pqru](?: |-)waves?|voltages?|lv|(?:left |right )?ventric\w+|blood|baseline(?! st\b)"
    r"|complex(?:es)?|noise|forces|amplitudes?|risk|suspicion|concern|probability|likelihood|troponin\w*|potassium|pressures?)\b)"
)
_CHANGE = re.compile(  # a change, or what it may be a change of: "ST elevated V2-V4 QRS 90 ms" already says it
    rf"(?P<up>\b(?:st|j[- ]point)[- ]elevat(?:ions?|ed)\b|\belevat(?:ions?|ed)\b{_OF_OTHER})"
    rf"|(?P<down>\bst[- ]depress(?:ions?|ed)\b|\bdepress(?:ions?|ed)\b{_OF_OTHER})"
    rf"|(?P<turned>\b(?:t wave|st) inver(?:sions?|ted)\b|\binver(?:sions?|ted)\b{_OF_OTHER})"
    r"|(?P<plus>\+ ?(?=[\d.]*[1-9])\d[\d.]* ?mm\b)|(?P<minus>(?<=[:=( ])[-−–](?=[\d.]*[1-9])\d[\d.]* ?mm\b)"
    r"|(?P<wave>\b(?:[pqrtu] waves?|qrs|p(?= (?:is |are )?inver))\b)|(?P<next>\b(?:and|with|or|but)\b|[:(])"
    r"|(?P<other>\b(?:pr|qtc?|rate|axis|voltages?|pressure|baseline(?= (?:is )?(?:elevat|depress)))\b)",
    re.I,
)


def plain(text: str) -> str:
    text = text.lower()
    for pattern, word in _WORDINGS:
        text = pattern.sub(word, text)
    return text


def _name_changes(sentence: str) -> str:
    """'st in v2 are elevated': 'st in v2 are st elevation'. 't wave, inverted in v2': 't wave, t wave inversion in v2'."""
    st, t = bool(re.search(r"\bst\b|\bj[- ]point\b", sentence)), "t wave" in sentence
    wave, placed, other, parts = "", False, False, []

    def name(hit: re.Match[str]) -> str:
        nonlocal wave, other
        kind, word = hit.lastgroup, hit[0]
        own = word.startswith(("st", "j", "t "))
        if kind == "wave":
            wave, other = word, word != "t wave"
        elif kind in ("other", "next"):
            other = kind == "other"
        elif kind == "turned" and (own or ((st or t or placed) and wave in ("", "t wave"))):
            return "t wave inversion"
        elif kind in ("up", "down") and (own or ((st or placed) and not other)):
            return "st elevation" if kind == "up" else "st depression"
        elif kind in ("plus", "minus") and st and not other:
            return f"st {'elevation' if kind == 'plus' else 'depression'} {word[1:]}"
        return word

    for part in sentence.split(","):
        placed, other = bool(LEAD.search(part) or REGION.search(part)), False
        parts.append(_CHANGE.sub(name, part))
    return ",".join(parts)


def sentences(text: str) -> list[str]:
    return [_name_changes(sentence) for sentence in SENTENCE.split(plain(text))]


# --- Shared by ecg_text.py and ecg_leads.py ---
PLACE = {lead.upper(): place for place, lead in enumerate(ECG_LEADS)}
_RANGE = re.compile(rf"({ONE_LEAD})\s*(?:-|–|—|\bto\b|\bthrough\b)\s*(?={ONE_LEAD})", re.I)
_BARE_DIGIT = re.compile(r"(?<=V[1-6])(?:\s?(?:,|/|&|and|-|–|—|to|through)\s?[1-6](?![\w.]|\s?mm))+", re.I)  # "V1-4"
_LIMB_DIGITS = re.compile(r"\bleads? [123](?:\s?(?:,|/|&|\band\b)\s?[123])*(?![\w.]|\s?mm)", re.I)
MEASURED = re.compile(r"(?<![\d.])(?!0+(?:\.0+)?\s*mm)\d+(?:\.\d+)?\s*mm\b", re.I)
TURN = re.compile(
    r"\b(?:but|however|except(?:ing| for)?|save for|with the exception of|although|though|apart from|aside from|other than|besides"
    r"|whereas|while|despite|yet|(?:outside|beyond)(?= (?:(?:of|that|those|the|already|previously|seen|noted|described|in|leads?) )*"
    rf"(?:{ONE_LEAD}|{REGION.pattern})))\b",
    re.I,
)
OR = re.compile(r"\bn?or\b", re.I)


def spell_out(text: str) -> str:
    """'L2' and 'leads 2, 3' as II, III. 'V1-4' and 'V1 to V4' as V1, V2, V3, V4."""
    text = _LIMB_DIGITS.sub(lambda m: re.sub(r"[123]", lambda d: "I" * int(d[0]), m[0]), text)
    text = re.sub(r"\bL(?:ead )?([123])\b", lambda m: "I" * int(m[1]), re.sub(r"[^\S\n]+", " ", text), flags=re.I)
    text = _BARE_DIGIT.sub(lambda m: re.sub(r"(?=[1-6])", "V", m[0]), text)

    def between(match: re.Match[str]) -> str:
        first, last = match[1], LEAD.match(text, match.end())
        ends = sorted(PLACE[lead.upper()] for lead in (first, last[0] if last else first))
        if last is None or min(ends[0] // 3, 2) != min(ends[1] // 3, 2):  # limb, augmented and chest leads
            return match[0]
        return " ".join([first, *ECG_LEADS[ends[0] + 1 : ends[1]], ""])

    return _RANGE.sub(between, text)
