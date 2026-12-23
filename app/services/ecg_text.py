"""What a text about an ECG says is there. Models answer in free wording: a finding that is denied must not raise an alarm,
and one that is stated must never be lost. Where the wording leaves room for doubt, the finding counts as stated."""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache

from app.services.ecg_wordings import LEAD, MEASURED, ONE_LEAD, OR, REGION, TURN, plain, sentences, spell_out

# --- Is a finding stated or denied? ---------------------------------------------------------------------------
_NOT_A_NO = (  # "no change in ST…", "no doubt about…", "no previous ECG to…"
    r"(?:(?:signs?|evidence) of )?(?:\w+ )?(?:changes? (?:in|from|since)"
    r"|(?:resolution|recovery|improvement|reduction|progression|normali[sz]ation) (?:in|of))\b"
    r"|doubt\b|other (?:cause|reason) (?:for|of)|(?:\w+ )?(?:prior|previous|old|earlier|baseline) (?:ecg|ekg|tracing|recording)"
)
_SEE = (  # "cannot see", "fails to show", but not "failed to resolve"
    r"(?= (?:be |\w+ly )*(?:see|show|demonstrat|reveal|identif|detect|find|appreciat|discern|suggest|indicat|support|meet|assess"
    r"|evaluat|determin|measur|interpret|comment|judge))"
)
_DENIAL = re.compile(
    rf"\bno\b(?! (?:{_NOT_A_NO}))|\b(?:cannot|unable to|fail(?:s|ed)? to|nothing to)\b{_SEE}"
    r"|\bnot\b(?! (?:only|just|simply|merely|sure|certain|clear|normal|significant and|(?:be )?exclu\w+|(?:be )?rule\w*"
    r"|(?:possible|able) to (?:exclude|rule out))\b)|\b(?:without|neither|nor|never(?! seen before)|absent|absence of|negative for|free (?:of|from)|denies"
    r"|nil|zero|(?:(?<=t wave: )|(?<=upright, )|(?<=polarity, )|(?<=amplitude, ))none(?= (?:(?:are|is|were|flattened|or) )*$)|lack(?:s|ing)?|none of(?! (?:the |these )?(?:prior|previous|old|earlier)\b| [^,;]{0,60}\b(?:exclude|rule)))\b"
)
_LIFTED = re.compile(  # "has not resolved …" and "absence of … does not exclude …" leave the finding standing
    r"\b(?:resol(?:v|ut)|normali[sz]|improv|settl|recover|regress|expla(?:in|nation)|causes?\b|reasons?\b|spar(?:ed|ing)\b"
    r"|(?:not|cannot) (?:exclude|rule out))"
)
_LOOKED_FOR = re.compile(  # "checked for ST elevation in V1-V4": without an answer nothing is said
    r"(?<!be )(?<!being )(?<!patient )(?<!patient was )\b(?:looked|checked|searched|screened|assessed|examined)(?: [\w-]+){0,4}? for"
    r" (?:(?:any|acute|significant|reciprocal|new|signs? of|evidence of|st|t wave|elevation|depression|inversion|and|or"
    rf"|{REGION.pattern})[ /])*$"
)
_BREAK = re.compile(  # what follows is a new statement
    rf"(?i){TURN.pattern}|[:()]|\s[-–—]\s|(?<!lead )(?<!leads )(?<!consistent )(?<!compatible )(?<!keeping )\bwith\b"
    r"|(?<!meet )\b(?:the|this|these)\s+$"
)
_JOINED = re.compile(r"\b(?:and|plus|as well as)\b")
_ONLY_DESCRIBES = re.compile(
    r"(?:\W|\b(?:evidence|signs?|of|an?|acute|significant|clear|definite|convincing|obvious|new|abnormal|pathological)\b)*"
)
_SAME_KIND = re.compile(r"\bst\b|\bt wave\b|\bstemi\b|isch")
_STRESSED = re.compile(r"\b(?:marked|prominent|new|persistent)\b")
_SERIOUS = re.compile(r"\b(?:acute|evolving|severe|massive|extensive)\b")
_BEYOND = re.compile(
    r"\b(?:onwards?|beyond|through|adjacent|extend\w*|spread\w*|deep(?:ly)?|elsewhere|others?|remaining|also|not (?:only|limited))\b"
)
_NOT_NORMAL = re.compile(  # T-wave inversion in V1 is normal, unless the text says otherwise
    r"\b(?:patholog\w*|(?<!not )(?<!no )abnormal|dynamic|concern\w*|suspicio\w*|strain|neighbou?ring"
    r"|(?<!not )(?<!non)(?<!non-)isch\w*)\b"
)
_EARLIER = re.compile(r"\b(?:previous\w*|prior|earlier|before|last)\b")  # "in V1, upright on the prior tracing" is new
_UNCHANGED = re.compile(r"\b(?:unchanged|no change|same|similar|stable|known|as (?:on|in|before|previously))\b")
_AVR = r"(?:avr|v1)(?![a-z0-9])"
_AVRS = rf"(?:leads? )?{_AVR}(?:(?:\s*(?:,|/|&|\band\b|\bor\b)\s*)+(?:leads? )?{_AVR})*"
_IN_AVR = re.compile(  # what follows "T wave inversion": "in aVR and V1", "is normal in aVR"
    rf"\s*[(:]?\s*(?:(?:is|are|was|were|seen|present|noted|limited|confined|only|isolated|normal|expected|to|in) )*{_AVRS}(?P<rest>.*)"
)
_OF_AVR = re.compile(
    rf"\W*(?:(?:st|t wave):? )*(?:in )?{_AVRS}\s*(?:[:=–-]|shows?\b|has\b|the\b|,? ?where\b|$)(?P<rest>.*)"
)  # "V1: ST isoelectric, T inverted"
_ALL_BUT = re.compile(r"\(|\bexcept(?: for| in)? |\b(?:apart|aside) from |\bother than |\bsave for ")
_UPRIGHT = re.compile(r"\bupright\b(?! (?:[pqr] wave|qrs))|\bnormal in (?!avr|v1)")
_ASIDE = re.compile(r"\b(?:no|st|(?:upright )?(?:[pqr] waves?|qrs))\b")  # something else is described from here on ...
_ALSO = re.compile(  # ... and then more leads with the inversion
    rf"(?i)\b(?:also|plus|and in|extend\w*|as well as)\b,? ?(?:(?:in|to|into|the|leads?|and) )*(?!{_AVR})"
    rf"(?:{ONE_LEAD}|{REGION.pattern})"
)
_OTHER_LEADS = re.compile(r"(?:[\s,]|\b(?:and|with|in|the|all|others?|remaining|rest|leads?|are|is)\b)*$")
_SAME_THERE = re.compile(r"\b(?:also|similar\w*|same|likewise|too|as well)\b|^\W*(?:(?:st|t wave): )?less\b")
_UNLIKE = re.compile(r"\b(?:upright|normal|isoelectric|flat|[pqr] waves?|qrs)\b")
_PRESENT = re.compile(r"\b(?:present|noted|evident|seen|visible|elevated|marked|prominent|new|persist\w*|remains?)\b")
_GOES_ON = re.compile(  # "… is no longer seen in V5-V6 and persists in V2-V4"
    r"\W*(?:(?:it|is|are|now|only) )*(?:still|persist\w*|remains?|confined|limited|present|seen|evident|visible)\b"
)
_MARKED_THERE = re.compile(  # "… is absent inferiorly and prominent anteriorly"
    rf"(?i)\W*(?:(?:it|is|are|now) )*(?:marked|prominent|new|obvious|{MEASURED.pattern})"
    rf"(?:\W|\d|{ONE_LEAD}|{REGION.pattern}|\b(?:in|the|leads?|and|mm|of|to|up|only|now)\b)*+"
)
_THEN = re.compile(
    r"\b(?:previous\w*|prior|earlier|before|last|old|baseline|yesterday|today|now|currently|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|initial\w*|first|arrival|admission|presentation|ago|\d{1,2}[:.]\d\d|(?:19|20)\d\d)\b"
)
_NEW = re.compile(r"\b(?:new|today|now|currently|since)\b")
_LATER = re.compile(r"\b(?:then|later|develop\w*|appear\w*|second|repeat\w*|subsequent\w*|after|here)\b")
_BEFORE = re.compile(r"\b(?:previous\w*|prior|earlier|before|last|old|baseline)\b")
_GONE = (
    r"(?:none\b|nil\b|absent\b|negative\b|0+(?:\.0+)? ?mm\b(?! in (?!all|any|every))"
    r"|(?:no|unlikely|false|resolved|excluded|ruled out)(?=\s*(?:$|[,()]))|(?:cannot|could not) be (?:assessed|evaluated|determined|measured)\b"
    r"|(?:not|no longer(?! \w+ in\b)) (?:met|seen|present|identified|evident|noted|found|detected|appreciated|visible|observed|apparent"
    r"|demonstrated|fulfilled|reported|assessable|suggested|a feature)\b)"
)
_DENIED_AFTER = re.compile(
    r"(?i)(?P<gap>[a-z]*(?:[\s,/]|\b(?:criteria|or|and|st|(?:t )?wave|elevation|depression|inversion|changes?|pattern|features|is"
    r"|are|was|were|has|have|had|been|both|all|now|completely|fully|clearly|definitely|significant)\b)*)"
    rf"(?!\s*\((?:none|nil|absent) in (?:leads? )?(?:{ONE_LEAD}|{REGION.pattern}))"  # "ST elevation (none in V5-V6)" is stated
    rf"[\s:=(–—-]*(?<!and )(?<!or ){_GONE}(?P<rest>.*)"  # not "ST elevation and absent R waves"
)
_WHERE = rf"(?: in (?:(?:the|contiguous|leads?|any|and|or|to|{ONE_LEAD}|{REGION.pattern})(?:[\s,/]|[-–](?=\S)|$)*)++)"
_DENIED_THERE = re.compile(  # "ST elevation in II, III, aVF: none"
    rf"(?i)[a-z]*(?: wave| changes?)?{_WHERE}(?:(?:is|are|was|were|has)(?: now)? |[:=–-] ?|(?=cannot|could))"
    rf"(?:(?:both|completely) )?{_GONE}\s*(?:$|,)"
)
_NO_ANSWER = re.compile(
    r"(?i)[a-z]*(?: wave| changes?)?(?: (?:and|or) (?:st )?(?:elevation|depression|t wave inversion))?"
    rf"{_WHERE}?[\s,:]*(?:and (?:found|saw) )?(?:$|(?:none|nil|no|isoelectric|flat|normal(?! variant))\b"
    rf"|(?:(?:{ONE_LEAD}|{REGION.pattern})(?: leads?)?:? (?:none|nil|no|absent|isoelectric|normal)\b[\s,]*(?:and )?)+$)"
)
_UNMET = re.compile(  # "criteria for STEMI (>=1 mm in >=2 contiguous leads) not met"
    r"\s*\(?(?:of )?(?:>=?|≥|at least|more than|over) ?\d+(?:\.\d+)? ?mm(?: in (?:>=?|≥|at least)? ?(?:\d|two|three) ?(?:\+ |or more )?"
    r"(?:contiguous|adjacent|consecutive) leads)?\)? ?(?:(?:is|are) )?not (?:met|seen|present|fulfilled|reached)\s*(?:$|,)"
)
_DENIED_TOGETHER = re.compile(  # "ST elevation and pauses are not seen", but "… and P waves are absent" does not deny it
    r"[a-z]* (?:and|or) (?:(?!reciprocal)[a-z-]+ ){0,3}?(?:ectop\w*|pauses?|arrhythmias?|blocks?|hypertrophy|(?:pathological|abnormal)"
    rf" [a-z]+ waves?|st elevation|st depression|t wave inversions?|isch\w*) (?:are|were) (?:both )?{_GONE}\s*(?:$|,)"
)
_LISTED = re.compile(r"^ (?:[a-z-]+ ){0,3}(?:features|findings|signs|abnormalities) \(")
_BARE = re.compile(  # a finding with no lead, size or "new" to it
    r"(?:\W|\b(?:evidence|signs?|of|an?|any|acute|significant|clear|definite|obvious|abnormal|hyperacute|such as|in|leads?"
    r"|features|st|t wave|elevation|depression|inversion|stemi|isch\w*|changes?|seen|noted|present|identified)\b)*"
)
_ONLY_WHERE = re.compile(  # "it is present in V2-V4", "V2-V4 demonstrate 3 mm"
    rf"(?i)(?=.*(?: in |\d ?mm))(?:\W|\d|{ONE_LEAD}|{REGION.pattern}|\b(?:it|they|is|are|was|were|present|seen|noted"
    r"|evident|visible|in|the|leads?|of|about|up|to|and|only|also|now|clearly|however|but|there|st|elevation|shows?"
    r"|demonstrates?|with|mm)\b)*+"
)
_NORMAL_T_WAVE = re.compile(r"[^,]*?(?:\b(?:is|are) (?:an? )?|\()(?:normal|physiologic\w*)\b(?! variant| in )")
_NEAR = 500  # characters looked at on each side of a finding, so that a long text does not block the server
_FINDING = re.compile(
    r"\b[qrp] wave|\bt wave|depression|elevation|inversion|\bqtc?\b|\bpr\b|axis|block|ectop|rhythm|\brate\b|hypertroph"
    r"|art[ei]fact|wander|fibrillation|flutter|cardia"
)


def _bare_list(text: str) -> bool:
    *_, joined, last = [",", *re.split(r"(,|\band\b|\bor\b)", text)]
    items = re.split(r",|\band\b|\bor\b", text)
    if joined == "and" and re.search(r"\b(?:seen|noted|present|identified)\b", last):
        return False  # "No ST elevation, ST depression and T wave inversion present" can mean both
    if len(items) < 3 or not all(_SAME_KIND.search(item) and _BARE.fullmatch(item) for item in items):
        return False
    # "No ST depression, ST elevation present, …" and "…, acute STEMI, …" are statements between the commas
    return not any(re.search(r"\b(?:seen|noted|present|identified)\b", item) for item in items[1:-1]) and not any(
        re.search(r"\b(?:(?:acute|definite|clear|significant|obvious)\b|isch\w* (?:st|t)\b)", item)
        for item in items[1:]
    )


@lru_cache(maxsize=64)  # a model that repeats itself asks the same thing hundreds of times
def _only_avr(text: str) -> bool:
    """T-wave inversion in aVR, or in V1 with or without it, is normal."""
    leads = {lead.upper() for lead in LEAD.findall(spell_out(text))}
    more = any(odd.search(text) for odd in (REGION, _STRESSED, _BEYOND, _NOT_NORMAL, MEASURED))
    return bool(leads) and leads <= {"AVR", "V1"} and not more


def _normal_inversion(before: str, after: str, following: str) -> bool:
    """The inversion itself is said to be in aVR or V1. A lead that is named for something else proves nothing."""
    if _EARLIER.search(after) and not _UNCHANGED.search(after):
        return False
    if aside := _ASIDE.search(after):
        after, rest = after[: aside.start()], after[aside.end() :]
        if not _UPRIGHT.search(after) and _ALSO.search(rest):
            return False
    if upright := _UPRIGHT.search(after):
        after = _OTHER_LEADS.sub("", after[: upright.start()])
    if _SAME_THERE.search(following) and not (_UNLIKE.search(following) or _DENIAL.search(following)):
        if REGION.search(following) or not _only_avr(following):  # "Similar changes in V2 and V3"
            return False
    before = _ALL_BUT.split(before)[-1]  # "upright, except aVR where it is inverted"
    of_lead = _OF_AVR.fullmatch(before)
    if not (_IN_AVR.fullmatch(after) or of_lead):
        return False
    own = before.rsplit(",", 1)[-1]  # "new", "deep"
    if any(odd.search(own) for odd in (_STRESSED, _BEYOND, _NOT_NORMAL)):
        return False
    return _only_avr(f"{before if of_lead else ''} {after}")


def _denied_before(before: str, finding: str, after: str) -> bool:
    if re.search(r"\bnon[- ]$", before) or (finding.startswith("t wave") and re.search(r"\bnormal\s+$", before)):
        return True
    if _LOOKED_FOR.search(before) and _NO_ANSWER.match(after):
        return True
    if not (denials := list(_DENIAL.finditer(before))):
        return False
    gap = before[denials[-1].end() :]
    if _LIFTED.search(gap):
        return False
    listed = _LISTED.sub("", gap)  # "no ST elevation, ST depression, T wave inversion", "no findings (ST elevation, …)"
    if not _BREAK.search(listed) and _bare_list(f"{listed}{finding}{after}".split(")")[0]):
        return True
    if _BREAK.search(gap):
        return False
    *_, own = OR.split(gap)
    if OR.search(gap) and not re.search(r",", own) and not _JOINED.search(own):
        return True  # "no … or ST elevation"
    joined = _JOINED.search(gap)
    if joined and not _ONLY_DESCRIBES.fullmatch(gap[: joined.start()]):
        return False  # "no ectopy and ST elevation"
    if "," not in gap:
        return not LEAD.search(gap)
    # "No ectopy, ST elevation in V2" states it; "no ectopy, ST elevation or pauses" denies it.
    items = f"{gap.split(',')[-1]}{finding}{after}".split(",")
    if MEASURED.search(items[0]) or _STRESSED.search(items[0]) or _DOUBT.search(items[0]):
        return False
    if OR.search(items[0]):
        return not LEAD.search(items[0]) or bool(_SAME_KIND.search(gap.split(",")[0]))
    telling = (x for x in items if OR.search(x) or LEAD.search(x) or MEASURED.search(x) or _PRESENT.search(x))
    return bool(OR.search(next(telling, "")))


def _denied_after(before: str, finding: str, after: str) -> bool:
    if hit := _DENIED_TOGETHER.match(after) or _DENIED_THERE.match(after):
        rest = after[hit.end() :]
        if re.search(r"\b(?:was|were)\b", hit[0]) and (
            _THEN.search(before) or _LATER.search(rest) or MEASURED.search(rest)
        ):
            return False  # "was absent yesterday" says nothing about today
        if hit.re is _DENIED_THERE:
            return not _NEW.search(rest)
        own = before.rsplit(",", 1)[-1]
        stated = (_STRESSED, MEASURED, _SERIOUS, LEAD, REGION)
        return finding != "stemi" and not any(pattern.search(own) for pattern in stated)
    if _UNMET.match(after):
        return True
    if finding.startswith("t wave") and _NORMAL_T_WAVE.match(after):
        return True
    denied = _DENIED_AFTER.match(after)
    if not denied or _BEFORE.search(denied["rest"]):  # "ST elevation not seen on the previous ECG" is new
        return False
    return "," not in denied["gap"] or bool(re.search(r"\b(?:or|and)\b", denied["gap"]))


def _stated_elsewhere(after: str, finding: str, following: str) -> bool:
    """'No ST elevation except in V2', 'ST elevation absent in limb leads, 3 mm in V2', 'No ST elevation. 3 mm in V2'."""
    turn = TURN.search(after)
    parts = [(after[turn.end() :], True)] if turn else []
    parts += [(item, False) for item in after.split(",")[1:]]
    parts += [(item, True) for item in re.split(r",|\band\b", after)[1:] if _GOES_ON.match(item)]
    parts += [(item, True) for item in re.split(r",|\band\b", after)[1:] if _MARKED_THERE.fullmatch(item)]
    parts += [(item, False) for item in following.split(",") if _ONLY_WHERE.fullmatch(item)]
    for part, turned in dict.fromkeys(parts):
        others = [name for name in _FINDING.findall(part) if name not in finding]
        if others or _DENIAL.search(part) or (finding.startswith("t wave") and _only_avr(part)):
            continue
        place = LEAD.search(part) or REGION.search(part)
        measured = MEASURED.search(part)
        if (place and (turned or measured or _PRESENT.search(part))) or (turned and measured):
            return True
    return False


def mentions(text: str, hints: Iterable[str]) -> bool:
    """True when the text states one of these findings somewhere, not when it only denies them."""
    words = [plain(hint).strip() for hint in hints]
    wanted = re.compile("|".join(rf"(?<![a-z]){re.escape(w)}{r'(?![a-z])' if len(w) < 4 else ''}" for w in words))
    said = sentences(text)
    for sentence, following in zip(said, [*said[1:], ""]):
        for hit in wanted.finditer(sentence):
            start = sentence.find(" ", hit.start() - _NEAR) if hit.start() > _NEAR else 0
            before, after = sentence[start : hit.start()], sentence[hit.end() : hit.end() + _NEAR]
            denied = _denied_before(before, hit[0], after) or _denied_after(before, hit[0], after)
            if hit[0].startswith("t wave inversion") and not denied:
                denied = _normal_inversion(before, after, following[:_NEAR])
            if not denied or _stated_elsewhere(after, hit[0], following[:_NEAR]):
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
_STARTS_WITH_NO = re.compile(
    rf"\W*(?:no\b(?! (?:{_NOT_A_NO}))|without\b(?! (?:\w+ ){{0,2}}(?:treatment|therapy)\b)|none\b|nil\b|nothing\b)"
)
_DOUBT = re.compile(r"\b(?:suspect\w*|likely|possibl[ey]|probabl[ey])\b")
_MISSING_PART = re.compile(r"\b[pr] waves?\b|capture|conduction|pulse|sinus|activity|output")  # "no P waves" warns


def is_blank(text: str) -> bool:
    return bool(_BLANK.fullmatch(text))


def says_nothing(flag: str) -> bool:
    """'No urgent findings' in the list of urgent flags is not a flag."""

    def denies(part: str) -> bool:
        starts = _STARTS_WITH_NO.match(part)
        return bool(_NONE_SEEN.fullmatch(part) or (starts and _ALARM.search(part) and not _MISSING_PART.search(part)))

    if is_blank(flag):
        return True
    clauses = [c for s in sentences(flag) for c in _BREAK.split(s) if c.strip()]
    for first, *more in (clause.split(",") for clause in clauses):
        rest = [part for part in more if not denies(part)]
        said = " ".join(rest)
        a_list = bool(rest) and bool(OR.search(rest[-1])) and not re.search(r"\d", said) and not _DOUBT.search(said)
        if not denies(first) or (rest and not a_list):
            return False
    return bool(clauses)
