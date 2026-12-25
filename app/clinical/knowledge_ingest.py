"""Part 4 — Controlled document ingestion: validation, extraction (text / OCR), sections, tables, chunks.

Pipeline: submit -> validate (type by magic bytes + extension, size, active-content scan) -> store
-> extract per page (PyMuPDF; OCR via vision model when a page has no text layer) -> heading
detection -> table extraction (kept as separate 'table' chunks, never discarded) -> chunking that
never crosses a page boundary -> duplicate detection (file sha256 + chunk hash) -> draft.
Extracted text is NEVER treated as verified knowledge: documents stay draft until a human approves.
"""

from __future__ import annotations
import asyncio
import base64
import hashlib
import io
import os
import re
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.services.isolated import isolated

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 600
OCR_MAX_PAGES = 40
ALLOWED = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
CHUNK_CHARS, OVERLAP = 1200, 150
MIN_TEXT_PER_PAGE = 25  # below this a PDF page is treated as scanned -> OCR
EXTRACT_SECONDS = 1800  # 600 pages of tables take several minutes
_slots = asyncio.Semaphore(1)


class IngestError(ValueError):
    pass


_ACTIVE_RX = re.compile(r"/(JavaScript|JS|Launch|EmbeddedFile)\b")


def pdf_has_active_content(data: bytes) -> bool:
    """Checks PDF object dictionaries (never compressed stream bytes, which give false positives)."""
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise IngestError("PDF could not be opened")
    try:
        for x in range(1, doc.xref_length()):
            try:
                if _ACTIVE_RX.search(doc.xref_object(x, compressed=True) or ""):
                    return True
            except Exception:
                continue
        return False
    finally:
        doc.close()


def validate_file(filename: str, data: bytes, max_bytes: int = MAX_BYTES) -> Tuple[str, str]:
    """Returns (ext, mime). Rejects unsupported types, size, extension/content mismatch and active content."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in ALLOWED:
        raise IngestError(f"Unsupported file type '{ext or 'none'}'. Allowed: PDF, TXT, MD, DOCX")
    if not data:
        raise IngestError("File is empty")
    if len(data) > max_bytes:
        raise IngestError(f"File too large ({len(data) // 1024 // 1024} MB); limit is {max_bytes // 1024 // 1024} MB")
    head = data[:8]
    if head.startswith(b"MZ") or head.startswith(b"\x7fELF") or head.startswith(b"#!"):
        raise IngestError("Executable content rejected")
    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise IngestError("File content is not a PDF")
        # Security check: refuse PDFs carrying JavaScript / auto-launch actions / embedded files.
        if pdf_has_active_content(data):
            raise IngestError("PDF contains active content (JavaScript/launch/embedded file) — rejected")
    elif ext == ".docx":
        if not data.startswith(b"PK"):
            raise IngestError("File content is not a DOCX")
        if b"vbaProject.bin" in data:
            raise IngestError("Macro-enabled document rejected")
    else:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise IngestError("Text file is not valid UTF-8")
        if b"\x00" in data:
            raise IngestError("Binary content in text file rejected")
    return ext, ALLOWED[ext]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_HEAD_RX = re.compile(
    r"^(\d+(\.\d+)*\.?\s+[A-Z].{2,80}|[A-Z][A-Z0-9 ,&/\-]{3,70}|(Chapter|Section|Recommendation)\s+\S+.*)$"
)


def _is_heading(line: str, size: float = 0, body: float = 0) -> bool:
    line = line.strip()
    if not 3 <= len(line) <= 90 or line.endswith((".", ",", ";")):
        return bool(size and body and size >= body + 1.5 and 3 <= len(line) <= 120)
    return bool(_HEAD_RX.match(line)) or bool(size and body and size >= body + 1.5)


def _pdf_pages(data: bytes) -> List[Dict[str, Any]]:
    import fitz  # PyMuPDF

    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as ex:
        raise IngestError(f"PDF could not be opened: {ex}")
    if doc.needs_pass:
        raise IngestError("PDF is password-protected")
    if doc.page_count > MAX_PAGES:
        raise IngestError(f"PDF has {doc.page_count} pages; limit is {MAX_PAGES}")
    pages = []
    for i, page in enumerate(doc):
        blocks = page.get_text("dict").get("blocks", [])
        sizes = [
            s["size"] for b in blocks for ln in b.get("lines", []) for s in ln.get("spans", []) if s["text"].strip()
        ]
        body = sorted(sizes)[len(sizes) // 2] if sizes else 0
        lines = []
        for b in blocks:
            for ln in b.get("lines", []):
                txt = "".join(s["text"] for s in ln.get("spans", [])).strip()
                if txt:
                    sz = max((s["size"] for s in ln.get("spans", [])), default=0)
                    lines.append((txt, _is_heading(txt, sz, body)))
        tables = []
        try:
            for t in page.find_tables().tables:
                rows = t.extract()
                if rows and len(rows) >= 2:
                    md = "\n".join(" | ".join((c or "").replace("\n", " ").strip() for c in r) for r in rows)
                    tables.append(md)
        except Exception:
            pass  # table detection unsupported for this page — text is still kept
        png = None
        if sum(len(t) for t, _ in lines) < MIN_TEXT_PER_PAGE:
            png = page.get_pixmap(dpi=150).tobytes("png")
        pages.append({"page": i + 1, "lines": lines, "tables": tables, "png": png, "ocr": False})
    return pages


def _text_pages(text: str) -> List[Dict[str, Any]]:
    # Plain text has no pages: form-feed separates pages when present, else one logical page.
    parts = text.split("\f") if "\f" in text else [text]
    out = []
    for i, p in enumerate(parts):
        lines = [
            (ln.strip().lstrip("#").strip(), ln.strip().startswith("#") or _is_heading(ln))
            for ln in p.splitlines()
            if ln.strip()
        ]
        out.append({"page": i + 1, "lines": lines, "tables": [], "png": None, "ocr": False})
    return out


def _docx_pages(data: bytes) -> List[Dict[str, Any]]:
    import docx

    try:
        d = docx.Document(io.BytesIO(data))
    except Exception as ex:
        raise IngestError(f"DOCX could not be opened: {ex}")
    lines = [
        (p.text.strip(), (p.style.name or "").lower().startswith("heading")) for p in d.paragraphs if p.text.strip()
    ]
    tables = ["\n".join(" | ".join(c.text.strip() for c in r.cells) for r in t.rows) for t in d.tables]
    # DOCX has no fixed pagination; everything is reported as logical page 1.
    return [{"page": 1, "lines": lines, "tables": tables, "png": None, "ocr": False}]


async def extract(ext: str, data: bytes, ocr: Optional[Callable] = None) -> Dict[str, Any]:
    from app.services.ai import AIUnavailable  # not at the top: the process that opens a PDF imports this module

    if ext == ".pdf":
        try:
            pages = await isolated(_slots, EXTRACT_SECONDS, _pdf_pages, data)
        except TimeoutError as ex:
            raise IngestError("PDF took too long to read; split it into smaller files") from ex
    elif ext == ".docx":
        pages = _docx_pages(data)
    else:
        pages = _text_pages(data.decode("utf-8"))
    ocr_pages, ocr_failed, asked = [], [], 0
    for p in pages:
        if p.get("png") is None:
            continue
        if ocr is None or asked >= OCR_MAX_PAGES:
            ocr_failed.append(p["page"])
        else:
            asked += 1  # blank and unreadable pages are paid for too
            try:
                txt = (await ocr(base64.b64encode(p["png"]).decode())).strip()
                if txt and txt.upper() != "[NO TEXT]":
                    p["lines"] = [(ln.strip(), _is_heading(ln)) for ln in txt.splitlines() if ln.strip()]
                    p["ocr"] = True
                    ocr_pages.append(p["page"])
                else:
                    ocr_failed.append(p["page"])
            except AIUnavailable as ex:  # every later page would fail too, and the document would look finished
                raise IngestError(f"Reading stopped at scanned page {p['page']}: {ex.detail}") from ex
            except Exception:
                ocr_failed.append(p["page"])
        p["png"] = None
    total = sum(len(t) for p in pages for t, _ in p["lines"]) + sum(len(t) for p in pages for t in p["tables"])
    if total == 0:
        raise IngestError("No text could be extracted" + (" (scanned pages and OCR failed)" if ocr_failed else ""))
    return {
        "pages": pages,
        "page_count": len(pages),
        "ocr_pages": ocr_pages,
        "ocr_failed_pages": ocr_failed,
        "char_count": total,
    }


def _split(text: str) -> List[str]:
    if len(text) <= CHUNK_CHARS:
        return [text]
    out, i = [], 0
    while i < len(text):
        j = min(len(text), i + CHUNK_CHARS)
        if j < len(text):  # prefer sentence/paragraph boundary
            k = max(text.rfind("\n", i, j), text.rfind(". ", i, j))
            if k > i + CHUNK_CHARS // 2:
                j = k + 1
        out.append(text[i:j].strip())
        if j >= len(text):
            break
        i = max(j - OVERLAP, i + 1)
    return [c for c in out if c]


def chunk(extracted: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Chunks never span pages; each carries page number, section heading and kind (text/table)."""
    chunks, heading, seen = [], "", set()
    for p in extracted["pages"]:
        buf: List[str] = []
        sec = heading

        def flush():
            nonlocal buf
            text = "\n".join(buf).strip()
            buf = []
            for piece in _split(text) if text else []:
                h = hashlib.sha256(re.sub(r"\s+", " ", piece.lower()).encode()).hexdigest()
                if h in seen:
                    continue  # duplicate passage inside the same document
                seen.add(h)
                chunks.append(
                    {
                        "page_start": p["page"],
                        "page_end": p["page"],
                        "section_heading": sec,
                        "kind": "text",
                        "text": piece,
                        "text_hash": h,
                        "ocr": p["ocr"],
                    }
                )

        for txt, is_head in p["lines"]:
            if is_head:
                flush()
                heading = sec = txt[:200]
            buf.append(txt)
        flush()
        for t in p["tables"]:
            h = hashlib.sha256(t.encode()).hexdigest()
            if h not in seen:
                seen.add(h)
                chunks.append(
                    {
                        "page_start": p["page"],
                        "page_end": p["page"],
                        "section_heading": heading,
                        "kind": "table",
                        "text": t[:6000],
                        "text_hash": h,
                        "ocr": False,
                    }
                )
    for i, c in enumerate(chunks):
        c["chunk_index"] = i
        c["id"] = str(uuid.uuid4())
        c["char_count"] = len(c["text"])
    return chunks


OCR_SYSTEM = (
    "You are an OCR engine. Transcribe ALL text on this document page verbatim, preserving line "
    "breaks, headings and table rows (use ' | ' between cells). Do not summarise, correct, translate "
    "or add anything. If the page has no readable text reply exactly [NO TEXT]."
)


def make_ocr(generate: Callable) -> Callable:
    """`generate` is the app's `ai_generate` already bound to the OCR model (see app/api/router.py)."""

    async def ocr(png_b64: str) -> str:
        resp = await generate(OCR_SYSTEM, "Transcribe this page.", image_b64=png_b64)
        return resp if isinstance(resp, str) else str(resp)

    return ocr
