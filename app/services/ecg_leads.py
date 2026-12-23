"""The leads in whatever shape the model gave them: a list, an object, or a text such as "II, III, aVF: none". Used for the
lists of leads with ST elevation, ST depression and T-wave inversion."""

from __future__ import annotations

import re
from typing import Any

from app.services.ecg_wordings import ECG_LEADS, LEAD, MEASURED, ONE_LEAD, OR, PLACE, REGION, SENTENCE, TURN, spell_out

_CLAUSE = re.compile(rf"{SENTENCE.pattern}|[()\[\]]|\s[-–—]\s|\band (?=no(?:ne|t)?\b)|{TURN.pattern}", re.I)
_STARTS_DENIED = re.compile(
    r"(?i)\W*(?:there (?:is|are) )?(?:no|none|nil|not(?! only)|absent|false|negative|without|n/?a|null|never|neither|isoelectric"
    r"|normal(?! (?:variant|early|physio))|unknown|unclear|unable|cannot)\b"
)
_FILLER = re.compile(
    r"(?i)\b(?:st|segments?|elevation|leads?|in|and|the|is|are|all|others?|rest|remaining|to|through)\b"
)
_NOT_THERE = r"not (?:elevated|seen|present|involved|assessable)"
_NOTHING_THERE = re.compile(
    r"(?i)\W*(?:none|nil|no|0+(?:\.0+)?\s*(?:mm|mv)?|absent|isoelectric|normal|flat|false|null"
    rf"|{_NOT_THERE}|(?:cannot|could not) be (?:assessed|evaluated|determined|measured))\W*"
)
_NOT_SEEN = re.compile(
    r"(?i)\b(?:normal|isoelectric|unknown|unclear|cannot|unable|poor|blurr\w*|unreadable|illegible)\b"
)
# For each list: its own change, the changes whose leads never belong to it, and those that can share its leads.
_CHANGES = {
    "st_elevation_leads": ("elevat", r"\breciprocal|\bdepress", r"\binver|\bt[- ]wave"),
    "st_depression_leads": ("depress", r"\belevat", r"\binver|\bt[- ]wave"),
    "t_inversion_leads": ("inver", r"\breciprocal (?:st )?(?:elevat|depress)", r"\belevat|\bdepress"),
}
_DASH_NONE = re.compile(rf"\s[-–—]\s(?=(?:none|nil|no|absent|isoelectric|{_NOT_THERE})\s*(?:$|[;,.\n]))", re.I)
_ALL_BUT = re.compile(  # "all leads except aVR and V1", and what is said after that
    rf"([^;.()]*?)\b(?:all|every)(?: (?:the|12|of|leads?))* (?:but|{TURN.pattern})"
    rf" ((?:(?:{ONE_LEAD}|{REGION.pattern}|the|leads?|and|or|in|for)\b|[\s,/&–-])+)([^;.()]*)",
    re.I,
)


def _rest(item: str) -> str:
    return _FILLER.sub(" ", REGION.sub(" ", LEAD.sub(" ", item)))


def _nothing(amount: Any) -> bool:
    if isinstance(amount, (list, dict)):
        return all(_nothing(x) for x in (amount.values() if isinstance(amount, dict) else amount))
    text = str(amount or "")
    return not amount or bool(_STARTS_DENIED.match(text) or _NOTHING_THERE.fullmatch(_rest(text)))


def _own_part(item: str, key: str) -> str:
    """'V2-V4 with reciprocal depression in III': the text up to the other change. 'ST elevation with T wave inversion in V2-V4'
    is about both, so there the leads stay."""
    own, opposite, beside = _CHANGES[key]

    def without(change: str, text: str) -> str:
        cut = re.sub(rf"(?:{change}).*?(?=\b{own}|$)", "", text, flags=re.I)
        # "V2-V4 no reciprocal changes": the "no" goes with what it denies
        bare = re.sub(r"\b(?:no|nil|absent|normal|without)(?: st| significant)*\W*$", "", cut, flags=re.I)
        return bare if cut != text and LEAD.search(bare) else cut

    item = without(rf"(?:\bst )?(?:{opposite})", item)
    if not (other := re.search(beside, item, re.I)):
        return item
    before = item[: other.start()]
    both = own in before.lower() or (
        other[0][0] in "tT" and not re.search("inver", item, re.I)
    )  # "Hyperacute T waves V2-V4"
    if both and not LEAD.search(before):
        return item
    return without(beside, item)


_AMOUNT = re.compile(
    r"(?<![a-z])m[mv](?![a-z])|amount|size|height|depth|elevat|depress|inver|deviat|magnitude|value|present|severity|degree|change|status|finding|result",
    re.I,
)
_THE_REST = re.compile(rf"({ONE_LEAD})(?=,? ?(?:(?:and|with|all|the|in) )*(?:others?|remaining|rest)\b)", re.I)


def _in_mapping(value: dict, key: str) -> list[str]:
    named = value.get("lead") or value.get("leads")
    if named:  # {"lead": "V2", "mm": 3}
        amounts = [  # a "none" for the reciprocal changes or the territory does not take the leads away
            x
            for label, x in value.items()
            if x is not named and x is not None and x != "" and _AMOUNT.search(_own_part(str(label), key))
        ]
        return [] if amounts and all(_nothing(x) for x in amounts) else leads_in(named, key)
    found: list[str] = []
    for label, amount in value.items():  # {"V2": 3}, {"V2": {"mm": 3}}, {"anterior": ["V2", "V3"]}
        if name := _own_part(str(label), key):  # not {"reciprocal": ["III"]}
            inside = isinstance(amount, (list, dict)) or LEAD.search(str(amount))
            found += leads_in(name if not _nothing(amount) and (not inside or LEAD.search(name)) else amount, key)
    return found


def _in_text(text: str, key: str) -> list[str]:
    spelled = _THE_REST.sub(r"\1;", spell_out(_DASH_NONE.sub(": ", text)))
    but = _ALL_BUT.match(spelled)
    if but and not _rest(but[1]).strip(" :") and not _nothing(but[2] + but[3]):
        excluded = {lead.upper() for lead in LEAD.findall(but[2])}
        return [lead for lead in ECG_LEADS if lead.upper() not in excluded]
    own = _CHANGES[key][0]
    kept: list[str] = []
    uncut: list[str] = []  # what stood in the kept items before the other change was cut out
    for clause in _CLAUSE.split(spelled):
        denied = denied_leads = cut = False
        bare = 0  # how many of the last items are a lead and nothing else
        for full in clause.split(","):
            item = _own_part(full, key)
            lead, rest, stated = LEAD.search(item), _rest(item), own in item.lower()
            only_lead = bool(lead) and not rest.strip() and not stated
            if not _STARTS_DENIED.match(full) and (cut or not denied):
                uncut.append(full)
            if _STARTS_DENIED.match(item):
                denied, denied_leads, cut = True, bool(lead), False
            elif _NOTHING_THERE.fullmatch(rest):
                if lead and _rest(item[: lead.start()]).strip():  # "absent in II, III"
                    denied = denied_leads = True
                elif lead and (bare == 1 or (bare and re.search(r"[:=]|\ball\b", item))):
                    # "II, III, aVF: none", "I, aVL isoelectric", but not "V2, V3, V4, V5 normal"
                    leads = [LEAD.findall(x) for x in [*kept[-bare:], item]]
                    groups = {PLACE[name.upper()] > 5 for x in leads for name in x}  # limb or chest leads
                    alike = len(groups) == 1 and all(len(x) == 1 for x in leads[:-1]) and not REGION.search(item)
                    del kept[len(kept) - bare * alike :]
                bare = 0
            elif denied and (
                (not stated and (OR.search(item) or (denied_leads and only_lead)))
                or (stated and OR.search(item) and not lead and not MEASURED.search(item))
            ):
                continue  # "none in II, III, aVF": the last two belong to the "none". "No Q waves or ST elevation"
            elif item.strip():
                denied = cut = False
                kept.append(item)
                bare = bare + 1 if only_lead else 0
            if len(LEAD.findall(full)) > len(LEAD.findall(item)) and full.split()[-1:] != item.split()[-1:]:
                denied = denied_leads = cut = True  # the leads that follow go with the change that was cut out
    if (found := [ECG_LEADS[PLACE[name.upper()]] for item in kept for name in LEAD.findall(item)]) or not kept:
        return found
    if named := [ECG_LEADS[PLACE[name.upper()]] for item in uncut for name in LEAD.findall(item)]:
        return named  # "ST elevation, T wave inversion in V2-V4" can mean both
    return [text] if REGION.search(" ".join(kept)) or not _NOT_SEEN.search(text) else []


def leads_in(value: Any, key: str = "st_elevation_leads") -> list[str]:
    """The leads in whatever the model wrote under this key. Text that names none is kept as it is unless it says there is
    nothing: ST elevation in "inferior leads" must still raise the urgent flag."""
    if isinstance(value, list):
        found = [lead for item in value for lead in leads_in(item, key)]
    elif isinstance(value, dict):
        found = _in_mapping(value, key)
    else:
        found = ["leads not named"] if value is True else _in_text(str(value or "").strip(), key)
    return list(dict.fromkeys(found))
