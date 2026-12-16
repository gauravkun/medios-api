"""Part 4 — Provider-independent knowledge retrieval (hybrid RAG foundation).

Methods:
- keyword : MongoDB $text index over chunk text + section heading (always available).
- semantic: local sentence-embedding model (BAAI/bge-small-en-v1.5, 384-d, ONNX via fastembed; runs
            on the server, no external API). Cosine similarity computed in-app over the filtered
            approved chunks (MongoDB here has no $vectorSearch; adequate for <~50k chunks).
- hybrid  : reciprocal-rank fusion of both.
If the embedding model cannot load, semantic is reported unavailable and keyword is used — results
are never labelled semantic unless they came from vectors.
Active clinical retrieval returns ONLY chunks whose document AND source are approved.
"""

from __future__ import annotations
import logging
import os
import re
import threading
from typing import Any, Dict, List, Optional

import numpy as np

from . import schema as S

log = logging.getLogger("knowledge.search")
MODEL_NAME = "BAAI/bge-small-en-v1.5"
DIM = 384
_MODEL_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".models"
)  # <repo>/.models
_model = None
_model_err: Optional[str] = None
_lock = threading.Lock()


def _load():
    global _model, _model_err
    with _lock:
        if _model is None and _model_err is None:
            try:
                from fastembed import TextEmbedding

                _model = TextEmbedding(MODEL_NAME, cache_dir=_MODEL_DIR)
            except Exception as ex:  # pragma: no cover - environment dependent
                _model_err = str(ex)[:300]
                log.warning("embedding model unavailable: %s", _model_err)
    return _model


def embed(texts: List[str], query: bool = False) -> Optional[np.ndarray]:
    m = _load()
    if m is None:
        return None
    if query:  # bge recommends an instruction prefix for short queries
        texts = ["Represent this sentence for searching relevant passages: " + t for t in texts]
    v = np.array(list(m.embed(texts)), dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True).clip(min=1e-9)


def status() -> Dict[str, Any]:
    _load()
    return {
        "semantic_available": _model is not None,
        "model": MODEL_NAME if _model is not None else None,
        "dimensions": DIM,
        "error": _model_err,
        "vector_store": "MongoDB documents + in-app cosine",
    }


def build_filter(f: Dict[str, Any], active_only: bool) -> Dict[str, Any]:
    # Hospital-scoped passages only for members of that hospital; global knowledge for everyone.
    q: Dict[str, Any] = {"org_id": {"$in": [None, f.get("org_scope") or "__none__"]}}
    if active_only:
        q["document_status"] = "approved"
        q["source_status"] = "approved"
    elif f.get("review_status"):
        q["document_status"] = {"$in": f["review_status"]}
    for fld, key in (("specialties", "specialty"), ("presentations", "presentation")):
        if f.get(key):
            q[fld] = f[key]
    for fld in ("source_type", "jurisdiction", "source_version"):
        if f.get(fld):
            q[fld] = {"$in": f[fld]} if isinstance(f[fld], list) else f[fld]
    if f.get("published_from"):
        q.setdefault("published_date", {})["$gte"] = f["published_from"]
    if f.get("published_to"):
        q.setdefault("published_date", {})["$lte"] = f["published_to"] + "\uffff"
    if f.get("source_keys"):
        q["source_key"] = {"$in": f["source_keys"]}
    return q


PROJ = {"_id": 0, "embedding": 0}


STOP = {
    "the",
    "and",
    "for",
    "with",
    "what",
    "are",
    "how",
    "from",
    "this",
    "that",
    "into",
    "when",
    "which",
    "signs",
    "sign",
}


def _terms(q: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9\-]+", q.lower()) if len(w) > 2 and w not in STOP]


async def keyword(db, query: str, flt: dict, limit: int) -> List[dict]:
    """$text (stemmed, OR semantics) then a coverage filter: with ≥2 terms at least half must appear,
    so a single shared word ('pain') cannot pull in unrelated passages."""
    cur = (
        db[S.KNOWLEDGE_CHUNKS]
        .find({**flt, "$text": {"$search": query}}, {**PROJ, "score": {"$meta": "textScore"}})
        .sort([("score", {"$meta": "textScore"})])
    )
    rows = await cur.limit(limit * 3).to_list(limit * 3)
    terms = _terms(query)
    if len(terms) >= 2:
        need = (len(terms) + 1) // 2
        rows = [
            r
            for r in rows
            if sum(1 for t in terms if t[:5] in (r["text"] + " " + (r.get("section_heading") or "")).lower()) >= need
        ]
    return rows[:limit]


async def semantic(db, query: str, flt: dict, limit: int, cap: int = 20000) -> Optional[List[dict]]:
    import asyncio

    qv = await asyncio.to_thread(embed, [query], True)
    if qv is None:
        return None
    rows = (
        await db[S.KNOWLEDGE_CHUNKS]
        .find({**flt, "embedding": {"$type": "array"}}, {"_id": 0, "id": 1, "embedding": 1})
        .to_list(cap)
    )
    if not rows:
        return []
    mat = np.array([r["embedding"] for r in rows], dtype=np.float32)
    sims = mat @ qv[0]
    top = np.argsort(-sims)[:limit]
    ids = [rows[i]["id"] for i in top]
    score = {rows[i]["id"]: float(sims[i]) for i in top}
    docs = {d["id"]: d for d in await db[S.KNOWLEDGE_CHUNKS].find({"id": {"$in": ids}}, PROJ).to_list(limit)}
    return [{**docs[i], "score": score[i]} for i in ids if i in docs]


async def search(
    db,
    query: str,
    f: Dict[str, Any],
    active_only: bool,
    method: str = "hybrid",
    limit: int = 8,
    min_similarity: float = 0.62,
) -> Dict[str, Any]:
    flt = build_filter(f, active_only)
    used, kw, sem = [], [], None
    if method in ("keyword", "hybrid"):
        kw = await keyword(db, query, flt, limit * 3)
        used.append("keyword")
    if method in ("semantic", "hybrid"):
        sem = await semantic(db, query, flt, limit * 3)
        if sem is not None:
            sem = [r for r in sem if r["score"] >= min_similarity]  # no low-similarity padding
            used.append("semantic")
    fused: Dict[str, Dict[str, Any]] = {}
    for lst, name in ((kw, "keyword"), (sem or [], "semantic")):
        for rank, r in enumerate(lst):
            e = fused.setdefault(r["id"], {"row": r, "rrf": 0.0, "methods": [], "scores": {}})
            e["rrf"] += 1.0 / (60 + rank)
            e["methods"].append(name)
            e["scores"][name] = round(r["score"], 4)
    ranked = sorted(fused.values(), key=lambda e: -e["rrf"])[:limit]
    results = []
    for e in ranked:
        r = e["row"]
        results.append(
            {
                "source_id": r["source_id"],
                "source_key": r.get("source_key"),
                "document_id": r["document_id"],
                "chunk_id": r["id"],
                "source_title": r.get("source_title"),
                "document_title": r.get("document_title"),
                "page": r.get("page_start"),
                "page_end": r.get("page_end"),
                "section": r.get("section_heading") or None,
                "kind": r.get("kind"),
                "text": r["text"],
                "publication_date": r.get("published_date"),
                "version": r.get("source_version"),
                "document_version": r.get("document_version"),
                "jurisdiction": r.get("jurisdiction"),
                "source_type": r.get("source_type"),
                "review_status": r.get("document_status"),
                "source_status": r.get("source_status"),
                "ocr": r.get("ocr", False),
                "retrieval_method": "+".join(sorted(set(e["methods"]))),
                "scores": e["scores"],
            }
        )
    juris = sorted({x["jurisdiction"] for x in results if x.get("jurisdiction")})
    return {
        "results": results,
        "methods_used": used,
        "semantic": status(),
        "active_only": active_only,
        "filters_applied": {k: v for k, v in f.items() if v and k != "org_scope"},
        "jurisdictions_in_results": juris,
        "note": (
            "Results come from more than one jurisdiction — recommendations are shown per source and are not merged."
            if len(juris) > 1
            else None
        ),
    }
