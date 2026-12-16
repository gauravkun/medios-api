"""Guideline logic maps: ICMR = chief guideline; hospitals overlay their own accepted differences.

Flow
1. Chief (ICMR) logic is AI-extracted from the ingested ICMR document pages, per syndrome.
   Every item must carry a page + a verbatim quote that is verified against that page's text;
   unverifiable items are dropped (counted, never shown). Status awaiting_review -> reviewer approves.
2. A hospital uploads its guideline; for each syndrome the AI compares the hospital pages with the
   approved ICMR logic and proposes differences (each with hospital page + verified quote).
3. A hospital admin accepts / rejects each difference one by one. Only accepted ones produce the
   hospital's logic version. ICMR logic is never modified.
Decision support only: the doctor decides; nothing is prescribed automatically.
"""

from __future__ import annotations
import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

FIELDS = {
    "criteria": "Clinical definition / when this syndrome is suspected",
    "workup": "Recommended investigations / workup",
    "first_line": "First-line (empirical) treatment as written in the guideline",
    "alternatives": "Alternative treatment / allergy or resistance options",
    "special_populations": "Pregnancy, children, renal/hepatic impairment, other populations",
    "duration": "Duration of treatment",
    "de_escalation": "De-escalation / switch / culture-directed changes",
    "escalation": "Red flags, severity criteria, escalation / referral",
    "notes": "Other important cautions in the guideline",
}

SYNDROMES: Dict[str, Dict[str, Any]] = {
    "sepsis": {
        "title": "Sepsis & septic shock",
        "presentations": ["fever", "breathlessness"],
        "kw": ["sepsis", "septic shock"],
        "icmr_pages": (34, 39),
    },
    "community_acquired_pneumonia": {
        "title": "Community-acquired pneumonia",
        "presentations": ["fever", "breathlessness", "chest_pain", "cough"],
        "kw": ["pneumonia", "community acquired"],
        "icmr_pages": (40, 49),
    },
    "copd_exacerbation": {
        "title": "Acute exacerbation of COPD",
        "presentations": ["breathlessness"],
        "kw": ["copd", "exacerbation", "chronic obstructive"],
        "icmr_pages": (40, 49),
    },
    "malaria": {
        "title": "Malaria",
        "presentations": ["fever"],
        "kw": ["malaria", "falciparum", "vivax"],
        "icmr_pages": (10, 33),
    },
    "dengue": {"title": "Dengue", "presentations": ["fever"], "kw": ["dengue"], "icmr_pages": (10, 33)},
    "enteric_fever": {
        "title": "Enteric fever",
        "presentations": ["fever"],
        "kw": ["enteric", "typhoid"],
        "icmr_pages": (10, 33),
    },
    "scrub_typhus": {
        "title": "Scrub typhus / rickettsial fever",
        "presentations": ["fever"],
        "kw": ["scrub", "rickettsial", "tsutsugamushi"],
        "icmr_pages": (10, 33),
    },
    "leptospirosis": {
        "title": "Leptospirosis",
        "presentations": ["fever"],
        "kw": ["leptospir"],
        "icmr_pages": (10, 33),
    },
    "urinary_tract_infection": {
        "title": "UTI / pyelonephritis",
        "presentations": ["fever"],
        "kw": ["urinary tract", "pyelonephritis", "cystitis"],
        "icmr_pages": (91, 97),
    },
    "meningitis": {
        "title": "Acute bacterial meningitis",
        "presentations": ["fever", "headache"],
        "kw": ["meningitis"],
        "icmr_pages": (80, 90),
    },
    # National programme guidelines lead for these (chief = the programme document, not ICMR)
    "tuberculosis": {
        "title": "Tuberculosis (drug-sensitive)",
        "presentations": ["fever", "cough", "breathlessness"],
        "chief": "ntep_modules_2020",
        "kw": [
            " tb ",
            "tuberculosis",
            "rifampicin",
            "isoniazid",
            "weight band",
            "intensive phase",
            "continuation phase",
            "presumptive",
        ],
        "icmr_pages": (95, 135),
    },
    "chikungunya": {
        "title": "Chikungunya",
        "presentations": ["fever"],
        "chief": "ncvbdc_chikungunya_2023",
        "kw": ["chikungunya", "arthralgia", "acute phase", "chronic phase", "paracetamol", "nsaid"],
    },
    "japanese_encephalitis": {
        "title": "Acute encephalitis syndrome / Japanese encephalitis",
        "presentations": ["fever", "headache"],
        "chief": "ncvbdc_aes_je",
        "kw": ["encephalitis", "convulsion", "seizure", "mannitol", "referral"],
    },
    "kala_azar": {
        "title": "Kala-azar (visceral leishmaniasis)",
        "presentations": ["fever"],
        "chief": "ncvbdc_kala_azar_2015",
        "kw": ["kala-azar", "visceral leishmaniasis", "amphotericin", "miltefosine", "rk39", "paromomycin", "pkdl"],
    },
    "lymphatic_filariasis": {
        "title": "Lymphatic filariasis",
        "presentations": ["fever"],
        "chief": "ncvbdc_elf_2024",
        "kw": [
            "lymphoedema",
            "lymphedema",
            "hydrocele",
            "adenolymphangitis",
            "diethylcarbamazine",
            "mmdp",
            "albendazole",
        ],
    },
}
DEFAULT_CHIEF = "icmr_amr_2019"


def chief_of(key: str) -> str:
    return SYNDROMES[key].get("chief", DEFAULT_CHIEF)


MAX_CHARS = 45000
MAX_PAGES = 10


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def pick_pages(pages: Dict[int, str], kw: List[str], rng: Optional[Tuple[int, int]] = None) -> List[int]:
    """Pages most about the syndrome (keyword frequency), optionally limited to a chapter range."""
    scored = []
    for p, t in pages.items():
        if rng and not (rng[0] <= p <= rng[1]):
            continue
        low = t.lower()
        s = sum(low.count(k) for k in kw)
        if s:
            scored.append((s, p))
    chosen, total = [], 0
    for s, p in sorted(scored, reverse=True):
        if len(chosen) >= MAX_PAGES or total + len(pages[p]) > MAX_CHARS:
            break
        chosen.append(p)
        total += len(pages[p])
    return sorted(chosen)


def _page_block(pages: Dict[int, str], nums: List[int]) -> str:
    rx = re.compile(r"[ \t]*\n[ \t]*")
    return "\n\n".join("=== PAGE %d ===\n%s" % (p, rx.sub(" ", pages[p])) for p in nums)


def _json(txt: str) -> Any:
    m = re.search(r"\{.*\}", txt, re.S)
    if not m:
        raise ValueError("AI did not return JSON")
    return json.loads(m.group(0))


def page_no(v: Any) -> Optional[int]:
    """AI may answer 38, "38" or "PAGE 38" — take the number, never guess."""
    m = re.search(r"\d+", str(v if v is not None else ""))
    return int(m.group(0)) if m else None


def verify(item: dict, pages: Dict[int, str], allowed: List[int]) -> bool:
    """Quote must be >=12 normalised chars and appear on the cited page (or its neighbour)."""
    item["quote"] = str(item.get("quote") or item.get("verbatim_quote") or item.get("quote_text") or "")
    q = norm(item["quote"])
    p = page_no(item.get("page"))
    if p is None:
        return False
    item["page"] = p
    if len(q) < 12 or p not in allowed:
        return False
    hay = "".join(norm(pages.get(x, "")) for x in (p - 1, p, p + 1))
    return q in hay


EXTRACT_SYS = (
    "You convert one clinical guideline into a structured logic map for ONE syndrome. Rules: use ONLY the pages "
    "given; never add knowledge; never invent doses or drugs; copy drug names exactly as written. Every item needs "
    "the page number from the '=== PAGE n ===' marker and a short VERBATIM quote (8-25 words, copied exactly from "
    "that page) that supports it. If the pages say nothing for a field, return an empty list. Output JSON only."
)


async def extract(
    ai: Callable, syndrome: str, pages: Dict[int, str], nums: List[int], doc_label: str
) -> Dict[str, Any]:
    spec = SYNDROMES[syndrome]
    schema = {k: [{"text": "concise statement", "page": 0, "quote": "verbatim words"}] for k in FIELDS}
    prompt = (
        f"Guideline: {doc_label}\nSyndrome: {spec['title']}\nFields: {json.dumps(FIELDS)}\n"
        f'Return JSON exactly shaped like: {json.dumps(schema)} plus "covered": true/false (does the text cover this syndrome?).\n\n'
        + _page_block(pages, nums)
    )
    data = _json(await ai(EXTRACT_SYS, prompt, None, 0))
    out, dropped = {}, 0
    for f in FIELDS:
        keep = []
        for it in data.get(f) or []:
            if isinstance(it, dict) and it.get("text") and verify(it, pages, nums):
                keep.append({"text": str(it["text"])[:600], "page": int(it["page"]), "quote": str(it["quote"])[:400]})
            else:
                dropped += 1
        out[f] = keep
    return {
        "fields": out,
        "covered": bool(data.get("covered")) and any(out.values()),
        "dropped_unverified": dropped,
        "pages_used": nums,
    }


COMPARE_SYS = (
    "You compare a HOSPITAL guideline with the approved national chief-guideline logic map (called 'ICMR' in the "
    "JSON keys) for ONE syndrome and list only REAL "
    "differences in what the hospital guideline says (different first-line drug, different workup, added "
    "population advice, different duration, etc.). Use ONLY the hospital pages given. For each difference give the "
    "field, type ('replace' an ICMR item, or 'add' a new item), icmr_index (index of the ICMR item replaced, else "
    "null), hospital_text (concise), page (hospital page marker) and a VERBATIM quote (8-25 words) from that page. "
    "Do not report wording-only differences. If the hospital pages do not address the syndrome, return no "
    'differences. Output JSON only: {"differences": [...], "covered": true/false}.'
)


async def compare(
    ai: Callable, syndrome: str, chief_fields: Dict[str, list], pages: Dict[int, str], nums: List[int], doc_label: str
) -> Dict[str, Any]:
    spec = SYNDROMES[syndrome]
    icmr = {f: [{"index": i, "text": it["text"]} for i, it in enumerate(chief_fields.get(f, []))] for f in FIELDS}
    example = {
        "differences": [
            {
                "field": "first_line",
                "type": "replace",
                "icmr_index": 0,
                "hospital_text": "...",
                "page": 12,
                "quote": "exact words copied from page 12",
            }
        ],
        "covered": True,
    }
    prompt = (
        f"Syndrome: {spec['title']}\nFields: {json.dumps(FIELDS)}\nChief guideline logic map: {json.dumps(icmr)}\n"
        f"Answer with JSON keys exactly as in this example (page = number only): {json.dumps(example)}\n"
        f"Hospital guideline: {doc_label}\n\n" + _page_block(pages, nums)
    )
    data = _json(await ai(COMPARE_SYS, prompt, None, 0))
    diffs, dropped = [], 0
    for d in data.get("differences") or []:
        f = d.get("field")
        if (
            f not in FIELDS
            or d.get("type") not in ("replace", "add")
            or not d.get("hospital_text")
            or not verify(d, pages, nums)
        ):
            dropped += 1
            continue
        idx = d.get("icmr_index")
        if d["type"] == "replace" and not (isinstance(idx, int) and 0 <= idx < len(chief_fields.get(f, []))):
            d["type"], idx = "add", None
        diffs.append(
            {
                "field": f,
                "type": d["type"],
                "icmr_index": idx,
                "icmr_text": chief_fields[f][idx]["text"] if idx is not None else None,
                "icmr_page": chief_fields[f][idx]["page"] if idx is not None else None,
                "hospital_text": str(d["hospital_text"])[:600],
                "page": int(d["page"]),
                "quote": str(d["quote"])[:400],
            }
        )
    return {
        "differences": diffs,
        "covered": bool(data.get("covered")),
        "dropped_unverified": dropped,
        "pages_used": nums,
    }


def apply(chief_fields: Dict[str, list], accepted: List[dict], hospital_doc: dict) -> Dict[str, list]:
    """Hospital fields = ICMR fields with accepted differences applied. Each item keeps its origin."""
    out = {f: [{**it, "origin": "icmr"} for it in chief_fields.get(f, [])] for f in FIELDS}
    for d in accepted:
        item = {
            "text": d["hospital_text"],
            "page": d["page"],
            "quote": d["quote"],
            "origin": "hospital",
            "document_id": hospital_doc["id"],
            "replaces_icmr": d.get("icmr_text"),
        }
        if d["type"] == "replace" and d.get("icmr_index") is not None and d["icmr_index"] < len(out[d["field"]]):
            out[d["field"]][d["icmr_index"]] = item
        else:
            out[d["field"]].append(item)
    return out
