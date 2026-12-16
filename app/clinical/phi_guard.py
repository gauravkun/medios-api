"""PHI guard — ENFORCED (not just "by design") before any knowledge ingestion or
embedding generation.

Knowledge collections are global/shared and may be embedded and sent to external
models, so they must contain no patient-identifying information. Two layers:
1. Structural: knowledge docs may not carry patient/tenant keys at all.
2. Content: every string value is scanned for identifier patterns and for the
   names of patients actually stored in MediOS.
Any hit raises PHIViolation; the write/embedding is refused.
"""

from __future__ import annotations
import re
from typing import Any, Iterable, List

FORBIDDEN_KEYS = {
    "patient_id",
    "owner_id",
    "encounter_id",
    "patient_name",
    "name_of_patient",
    "dob",
    "date_of_birth",
    "mrn",
    "phone",
    "email",
    "address",
    "national_id",
}

PATTERNS = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "phone": re.compile(r"(?<!\d)(?:\+?\d[\s-]?){10,13}(?!\d)"),
    "us_ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "aadhaar": re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b"),
    "nhs_number": re.compile(r"\b\d{3}\s\d{3}\s\d{4}\b"),
    "mrn": re.compile(r"\b(?:MRN|UHID|IP\s?No|Hosp(?:ital)?\s?No)\s*[:#]?\s*[A-Za-z0-9-]{3,}", re.I),
    "dob": re.compile(r"\b(?:DOB|D\.O\.B\.?|date of birth|born on)\b", re.I),
    "full_date": re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-](?:19|20)\d{2}\b"),
    "patient_label": re.compile(r"\b(?:patient|pt)\s*(?:name)?\s*[:\-]\s*[A-Z][a-z]+", re.I),
}


class PHIViolation(ValueError):
    def __init__(self, hits: List[dict]):
        self.hits = hits
        super().__init__("PHI detected; write refused: " + ", ".join(sorted({h["type"] for h in hits})))


def scan_text(text: str, known_identifiers: Iterable[str] = ()) -> List[dict]:
    hits: List[dict] = []
    if not text:
        return hits
    for kind, rx in PATTERNS.items():
        if rx.search(text):
            hits.append({"type": kind})
    low = text.lower()
    for ident in known_identifiers:
        ident = (ident or "").strip().lower()
        if len(ident) >= 4 and re.search(r"\b" + re.escape(ident) + r"\b", low):
            hits.append({"type": "known_patient_identifier"})
            break
    return hits


def _walk(obj: Any, path: str = "") -> Iterable[tuple[str, Any]]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in SYSTEM_FIELDS or k in ("source_version", "at", "by"):
                continue  # machine identifiers at any depth (e.g. evidence[].source_id)
            yield from _walk(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj


SYSTEM_FIELDS = {
    "id",
    "embedding",
    "created_at",
    "updated_at",
    "created_by",
    "updated_by",
    "source_id",
    "document_id",
    "template_id",
    "section_id",
    "item_id",
    "disease_id",
    "manifestation_id",
    "evidence_source_id",
    # Part 4 machine fields (hashes / ids / paths are not clinical text)
    "sha256",
    "content_hash",
    "text_hash",
    "storage_path",
    "record_id",
    "previous_version_id",
    "superseded_by",
    "approved_by",
    "chunk_id",
    "key",
    "source_key",
    "disease_key",
    "manifestation_key",
    "disease_keys",
    "differential_keys",
}


def scan_document(doc: dict, known_identifiers: Iterable[str] = ()) -> List[dict]:
    known = list(known_identifiers)
    hits = [{"type": "forbidden_key", "field": k} for k in doc if k.lower() in FORBIDDEN_KEYS]
    for field, text in _walk({k: v for k, v in doc.items() if k not in SYSTEM_FIELDS}):
        for h in scan_text(text, known):
            hits.append({**h, "field": field})
    return hits


def assert_no_phi(doc: dict, known_identifiers: Iterable[str] = ()) -> None:
    hits = scan_document(doc, known_identifiers)
    if hits:
        raise PHIViolation(hits)


async def known_patient_identifiers(db: Any) -> List[str]:
    """Full names + individual name tokens of every stored patient (all tenants), so
    real patient names can never leak into shared knowledge/embeddings."""
    out = set()
    # MediOS patients store first_name/last_name (legacy/synthetic docs may use `name`).
    async for p in db.patients.find({}, {"_id": 0, "name": 1, "first_name": 1, "last_name": 1}):
        name = (p.get("name") or f"{p.get('first_name') or ''} {p.get('last_name') or ''}").strip()
        if name:
            out.add(name)
            out.update(t for t in name.split() if len(t) >= 4)
    return sorted(out)


async def embedding_gate(db: Any, chunk: dict) -> None:
    """MUST be called immediately before generating an embedding for a knowledge chunk.
    Refuses unless (a) the chunk is PHI-clean and (b) its parent document is approved."""
    assert_no_phi(chunk, await known_patient_identifiers(db))
    parent = await db.knowledge_documents.find_one(
        {"id": chunk.get("document_id")}, {"_id": 0, "review_status": 1, "status": 1}
    )
    # Part 4 documents use `status`; Part 2 used `review_status`.
    if not parent or (parent.get("status") or parent.get("review_status")) != "approved":
        raise PermissionError("embedding refused: parent knowledge document is not approved")
