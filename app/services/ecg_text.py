"""What a text about an ECG says is there. Models answer in free wording: a finding that is denied must not raise an alarm,
and one that is stated must never be lost. Where the wording leaves room for doubt, the finding counts as stated."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# 12-lead order used across the structured entry + rendering.
ECG_LEADS = ["I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"]

_LEAD_NAMES = {lead.upper(): lead for lead in ECG_LEADS}
_ONE_LEAD = r"(?<![A-Za-z0-9])(?:V[1-6]|aV[RLF]|I{1,3})(?![A-Za-z0-9])"
_LEAD = re.compile(_ONE_LEAD, re.I)
_TO = r"\s*(?:-|–|—|\bto\b|\bthrough\b)\s*"
_RANGE = re.compile(rf"({_ONE_LEAD}){_TO}(?={_ONE_LEAD})", re.I)
_BARE_DIGIT = re.compile(r"(V[1-6]\s*(?:,|/|&|and|-|–|—|to|through)\s*)([1-6])(?![\w.]|\s*mm)", re.I)  # "V1-4", "V1, 2"
_REGION = re.compile(
    r"\b(?:antero\w*|anterior\w*|infero\w*|inferior\w*|lateral\w*|sept\w+|posterior\w*|precordial|chest|limb|diffuse\w*"
    r"|widespread|global\w*|(?:all|every|most|several|multiple) leads?)\b",
    re.I,
)
_MEASURED = re.compile(r"(?<![\d.])(?!0+(?:\.0+)?\s*mm)\d+(?:\.\d+)?\s*mm\b", re.I)
_SENTENCE = re.compile(r"[;\n]|\.(?!\d)")
_TURN = re.compile(
    r"\b(?:but|however|except(?:ing| for)?|although|though|apart from|aside from|other than|besides|whereas|while|despite"
    r"|yet)\b",
    re.I,
)
_OR = re.compile(r"\bn?or\b", re.I)

# --- Is a finding stated or denied? ---------------------------------------------------------------------------
_WORDINGS = [
    (re.compile(pattern), plain)
    for pattern, plain in (
        (r"’", "'"),
        (r"\bcan(?:'t| not)\b", "cannot"),
        (r"n't\b", " not"),
        (r"\bnon[- ]st(?:[- ]segment)?[- ]elevation\b", "nstemi"),
        (r"\bst[- ]segments?\b", "st"),
        (r"\b(?:elevated|elevation of(?: the)?) st\b", "st elevation"),
        (r"\b(?:depressed|depression of(?: the)?) st\b", "st depression"),
        (r"\bst[- ](?:(?:is|are|shows?|marked|mild|\d+(?:\.\d+)?|mm|of) )*elevat(?:ions?|ed)\b", "st elevation"),
        (r"\bst[- ](?:(?:is|are|shows?|marked|mild|\d+(?:\.\d+)?|mm|of) )*depress(?:ions?|ed)\b", "st depression"),
        (r"\bt[- ]waves?\b", "t wave"),
        (r"\bt wave (?:(?:is|are) )?inver(?:sions?|ted)\b|\binverted t wave\b", "t wave inversion"),
        (
            rf"(?<!st )(?<!point )\belevation (?=(?:of [^,]{{1,12}} )?in (?:the |leads? )*(?:{_ONE_LEAD}|{_REGION.pattern}))",
            "st elevation ",
        ),
    )
]
_NO_CHANGE = (
    r"(?:\w+ )?(?:changes? (?:in|from|since)|(?:resolution|improvement|reduction) (?:in|of))\b"  # "no change in ST…"
)
_DENIAL = re.compile(
    rf"\bno\b(?! (?:{_NO_CHANGE}|doubt\b))"
    r"|\bnot\b(?! (?:only|just|merely|sure|certain|clear|normal|(?:be )?exclu\w+|(?:be )?rule\w*|possible to exclude)\b)"
    r"|\b(?:without|neither|nor|never|absent|absence of|negative for|free (?:of|from)|denies)\b"
    r"|\b(?:cannot|unable to)\b(?! (?:be )?(?:exclu|rule|confirm))"
)
_BREAK = re.compile(  # what follows is a new statement
    rf"{_TURN.pattern}|[:()]|\s[-–—]\s|(?<!lead )(?<!leads )(?<!consistent )(?<!compatible )(?<!keeping )\bwith\b"
    r"|\b(?:the|this|these)\s+$"
)
_JOINED = re.compile(r"\b(?:and|plus|as well as)\b")
_ONLY_DESCRIBES = re.compile(
    r"(?:\W|\b(?:evidence|signs?|of|an?|acute|significant|clear|definite|convincing|obvious|new|abnormal|pathological)\b)*"
)
_SAME_KIND = re.compile(r"\bst\b|\bt wave\b|\bstemi\b|isch")
_STRESSED = re.compile(r"\b(?:marked|prominent|new|persistent)\b")
_PRESENT = re.compile(r"\b(?:present|noted|evident|seen|visible|elevated|marked|prominent|new|persistent)\b")
_BEFORE = re.compile(r"\b(?:previous\w*|prior|earlier|before|last|old|baseline)\b")
_DENIED_AFTER = re.compile(
    r"(?P<gap>(?:[\s,/]|\b(?:criteria|or|and|st|t wave|elevation|depression|inversion|changes?|pattern|features|is|are|was"
    r"|were|clearly|definitely|significant)\b)*)[\s:=(–—-]*"
    r"(?:none\b|nil\b|absent\b|negative\b|no(?=\s*(?:$|[,()]))|unlikely(?=\s*(?:$|[,()]))"
    r"|not (?:met|seen|present|identified|evident|noted|found|detected|appreciated|visible|observed|demonstrated|apparent"
    r"|fulfilled|reported|assessable)\b|(?:cannot|could not) be (?:assessed|evaluated|determined|measured)\b)(?P<rest>.*)"
)
_NORMAL_T_WAVE = re.compile(r"[^,]*?(?:\b(?:is|are) (?:an? )?|\()(?:normal|physiologic\w*)\b(?! variant)")
_FINDING = re.compile(
    r"\b[qrp] wave|\bt wave|depression|elevation|inversion|\bqtc?\b|\bpr\b|axis|block|ectop|rhythm|\brate\b|hypertroph"
    r"|art[ei]fact|wander|fibrillation|flutter|cardia"
)


def _plain(text: str) -> str:
    text = text.lower()
    for pattern, plain in _WORDINGS:
        text = pattern.sub(plain, text)
    return text


def _denied_before(before: str, finding: str, after: str) -> bool:
    if re.search(r"\bnon[- ]$", before) or (finding.startswith("t wave") and re.search(r"\bnormal\s+$", before)):
        return True
    denials = list(_DENIAL.finditer(before))
    if not denials or _BREAK.search(gap := before[denials[-1].end() :]):
        return False
    *_, own = _OR.split(gap)
    if _OR.search(gap) and not re.search(r",", own) and not _JOINED.search(own):
        return True  # "no … or ST elevation"
    joined = _JOINED.search(gap)
    if joined and not _ONLY_DESCRIBES.fullmatch(gap[: joined.start()]):
        return False  # "no ectopy and ST elevation"
    if "," not in gap:
        return not _LEAD.search(gap)
    # "No ectopy, ST elevation in V2" states it; "no ectopy, ST elevation or pauses" denies it.
    items = f"{gap.split(',')[-1]}{finding}{after}".split(",")
    if _MEASURED.search(items[0]) or _STRESSED.search(items[0]):
        return False
    if _OR.search(items[0]):
        return not _LEAD.search(items[0]) or bool(_SAME_KIND.search(gap.split(",")[0]))
    for item in items:
        if _OR.search(item):
            return True
        if _LEAD.search(item) or _MEASURED.search(item) or _PRESENT.search(item):
            return False
    return False


def _denied_after(after: str, finding: str) -> bool:
    if finding.startswith("t wave") and _NORMAL_T_WAVE.match(after):
        return True
    denied = _DENIED_AFTER.match(after)
    if not denied or _BEFORE.search(denied["rest"]):  # "ST elevation not seen on the previous ECG" is new
        return False
    return "," not in denied["gap"] or bool(re.search(r"\b(?:or|and)\b", denied["gap"]))


def _stated_elsewhere(after: str, finding: str) -> bool:
    """'No ST elevation except in V2', 'ST elevation absent in limb leads, 3 mm in V2'."""
    turn = _TURN.search(after)
    parts = [(after[turn.end() :], True)] if turn else []
    for part, turned in parts + [(item, False) for item in after.split(",")[1:]]:
        if any(name not in finding for name in _FINDING.findall(part)) or _DENIAL.search(part):
            continue
        place = _LEAD.search(part) or _REGION.search(part)
        measured = _MEASURED.search(part)
        if (place and (turned or measured or _PRESENT.search(part))) or (turned and measured):
            return True
    return False


def mentions(text: str, hints: Iterable[str]) -> bool:
    """True when the text states one of these findings somewhere, not when it only denies them."""
    wanted = re.compile("|".join(rf"(?<![a-z]){re.escape(_plain(hint).strip())}" for hint in hints))
    for sentence in _SENTENCE.split(_plain(text)):
        for hit in wanted.finditer(sentence):
            before, after = sentence[: hit.start()], sentence[hit.end() :]
            denied = _denied_before(before, hit[0], after) or _denied_after(after, hit[0])
            if not denied or _stated_elsewhere(after, hit[0]):
                return True
    return False


# --- Flags that say there is nothing to flag ------------------------------------------------------------------
_BLANK = re.compile(r"\W*(?:no|none|nil|n/?a|not applicable|nothing|false|null)?\W*", re.I)
_NONE_SEEN = re.compile(
    r"\W*(?:none|nil|nothing)(?: (?:identified|seen|noted|present|detected|found|reported|observed|urgent|acute))*\W*"
)
_ALARM = re.compile(
    r"urgent|acute|critical|life.?threatening|emergen|red.flag|\bflags?\b|findings?\b|abnormalit|\bst elevation|\bstemi"
    r"|\bst depression|\bt wave inversion|isch|arrhythmia|concern|danger|high.risk"
)
_MISSING_PART = re.compile(
    r"\b[pr] waves?\b|capture|conduction|pulse|sinus|activity|output"
)  # "no P waves" is a finding


def is_blank(text: str) -> bool:
    return bool(_BLANK.fullmatch(text))


def says_nothing(flag: str) -> bool:
    """'No urgent findings' in the list of urgent flags is not a flag."""

    def denies(part: str) -> bool:
        starts = re.match(rf"\W*(?:no\b(?! {_NO_CHANGE})|without\b|none\b|nil\b|nothing\b)", part)
        return bool(_NONE_SEEN.fullmatch(part) or (starts and _ALARM.search(part) and not _MISSING_PART.search(part)))

    text = _plain(flag)
    if is_blank(text):
        return True
    clauses = [c for s in _SENTENCE.split(text) for c in _BREAK.split(s) if c.strip()]
    for first, *more in (clause.split(",") for clause in clauses):
        rest = [part for part in more if not denies(part)]
        a_list = bool(rest) and bool(_OR.search(rest[-1])) and not re.search(r"\d", " ".join(rest))
        if not denies(first) or (rest and not a_list):
            return False
    return bool(clauses)


# --- Leads in whatever shape the model gave them --------------------------------------------------------------
_CLAUSE = re.compile(rf"{_SENTENCE.pattern}|[()\[\]]|\s[-–—]\s|{_TURN.pattern}", re.I)
_STARTS_DENIED = re.compile(
    r"\W*(?:there (?:is|are) )?(?:no|none|nil|not(?! only)|absent|false|negative|without|n/?a|null|never|neither|isoelectric"
    r"|normal(?! (?:variant|early|physio))|unknown|unclear|unable|cannot)\b",
    re.I,
)
_FILLER = re.compile(
    r"\b(?:st|segments?|elevation|leads?|in|and|the|is|are|all|other|others|rest|remaining|to|through)\b", re.I
)
_NOTHING_THERE = re.compile(
    r"\W*(?:none|nil|no|0+(?:\.0+)?\s*(?:mm|mv)?|absent|isoelectric|normal|flat|false|null|not (?:elevated|seen|present"
    r"|involved|assessable)|(?:cannot|could not) be (?:assessed|evaluated|determined|measured))\W*",
    re.I,
)
_NOT_SEEN = re.compile(
    r"\b(?:normal|isoelectric|unknown|unclear|cannot|unable|poor|blurr\w*|unreadable|illegible)\b", re.I
)


def _group(lead: str) -> int:
    return min(ECG_LEADS.index(_LEAD_NAMES[lead.upper()]) // 3, 2)  # limb, augmented and chest leads


def _spell_out(text: str) -> str:
    """'L2' as II, 'V1-4' and 'V1 to V4' as V1, V2, V3, V4."""
    text = re.sub(r"\bL(?:ead )?([123])\b", lambda m: "I" * int(m[1]), text, flags=re.I)
    while (longer := _BARE_DIGIT.sub(r"\1V\2", text)) != text:
        text = longer

    def between(match: re.Match[str]) -> str:
        first, last = match[1], _LEAD.match(text, match.end())
        if last is None or _group(first) != _group(last[0]):
            return match[0]
        ends = sorted(ECG_LEADS.index(_LEAD_NAMES[lead.upper()]) for lead in (first, last[0]))
        return " ".join([first, *ECG_LEADS[ends[0] + 1 : ends[1]], ""])

    return _RANGE.sub(between, text)


def _rest(item: str) -> str:
    return _FILLER.sub(" ", _REGION.sub(" ", _LEAD.sub(" ", item)))


def _nothing(amount: Any) -> bool:
    text = str(amount or "")
    return not amount or bool(_STARTS_DENIED.match(text) or _NOTHING_THERE.fullmatch(_rest(text)))


def _in_mapping(value: dict) -> list[str]:
    named = value.get("lead") or value.get("leads")
    if named:  # {"lead": "V2", "mm": 3}
        amounts = [x for x in value.values() if x is not named and x is not None and x != ""]
        return [] if amounts and all(_nothing(x) for x in amounts) else _leads(named)
    found: list[str] = []
    for name, amount in value.items():  # {"V2": 3}, {"anterior": ["V2", "V3"]}
        if isinstance(amount, (list, dict)) or _LEAD.search(str(amount)):
            found += _leads(amount)
        elif not _nothing(amount):
            found += _leads(str(name))
    return found


def _in_text(text: str) -> list[str]:
    kept: list[str] = []
    for clause in _CLAUSE.split(_spell_out(text)):
        denied = denied_leads = False
        for item in clause.split(","):
            named = bool(_LEAD.search(item))
            if _STARTS_DENIED.match(item):
                denied, denied_leads = True, named
            elif _NOTHING_THERE.fullmatch(_rest(item)):
                continue
            elif denied and (_OR.search(item) or (denied_leads and named and not _rest(item).strip())):
                continue  # "none in II, III, aVF": the last two belong to the "none"
            elif item.strip():
                denied = False
                kept.append(item)
    leads = [_LEAD_NAMES[match[0].upper()] for item in kept for match in _LEAD.finditer(item)]
    if leads or not kept:
        return leads
    return [text] if _REGION.search(" ".join(kept)) or not _NOT_SEEN.search(text) else []


def _leads(value: Any) -> list[str]:
    if isinstance(value, list):
        return [lead for item in value for lead in _leads(item)]
    if isinstance(value, dict):
        return _in_mapping(value)
    return ["leads not named"] if value is True else _in_text(str(value or "").strip())


def leads_in(value: Any) -> list[str]:
    """The leads in whatever the model wrote. Text that names none is kept as it is unless it says there is nothing:
    ST elevation in "inferior leads" must still raise the urgent flag."""
    return list(dict.fromkeys(_leads(value)))
