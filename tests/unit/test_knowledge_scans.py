"""Scanned guideline pages: what happens when the AI service fails half way, and what counts towards the page limit.

The real PDF reader runs; only the model is a stand-in. No network and no database.
"""

from __future__ import annotations

import asyncio
import os
import pathlib
import subprocess
import sys

import pymupdf
import pytest
from fastapi import HTTPException

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.clinical import knowledge_ingest as KI  # noqa: E402
from app.services.ai import AIUnavailable  # noqa: E402

pytestmark = pytest.mark.unit
REPO = pathlib.Path(__file__).resolve().parents[2]
TEXT = "Give oral rehydration salts to every child with diarrhoea and review after four hours."
OUTAGE = AIUnavailable(502, "AI service unavailable, please try again")


def scan(answers: list, typed_pages: int = 0) -> tuple[dict, int]:
    """A PDF with typed pages first, then one page without text per answer. Returns the result and the calls made."""
    pdf = pymupdf.open()
    for _ in range(typed_pages):
        pdf.new_page().insert_text((72, 72), TEXT)
    for _ in answers:
        pdf.new_page()
    calls = 0

    async def ocr(png_b64: str) -> str:
        nonlocal calls
        calls += 1
        said = answers[calls - 1]
        if isinstance(said, Exception):
            raise said
        return said

    return asyncio.run(KI.extract(".pdf", pdf.tobytes(), ocr)), calls


def test_a_scan_interrupted_by_an_outage_is_an_error_not_a_finished_document():
    with pytest.raises(KI.IngestError, match="stopped at scanned page 3: AI service unavailable"):
        scan([TEXT, OUTAGE, TEXT], typed_pages=1)


def test_one_page_the_model_cannot_read_is_listed_and_the_rest_is_read():
    incomplete = HTTPException(502, "The AI answer was incomplete, please try again")
    result, calls = scan([TEXT, incomplete, TEXT])
    assert (result["ocr_pages"], result["ocr_failed_pages"], calls) == ([1, 3], [2], 3)


def test_blank_and_failed_pages_count_towards_the_limit(monkeypatch):
    """Every page sent is paid for, so a long scan of empty pages must stop at the limit too."""
    monkeypatch.setattr(KI, "OCR_MAX_PAGES", 3)
    result, calls = scan(["[NO TEXT]", HTTPException(502, "x"), TEXT, TEXT, TEXT])
    assert (result["ocr_pages"], result["ocr_failed_pages"], calls) == ([3], [1, 2, 4, 5], 3)


def test_the_process_that_reads_a_pdf_does_not_load_the_ai_client():
    """Each PDF is read in a new process that imports this module first; the AI client made that six times slower."""
    code = "import sys, app.clinical.knowledge_ingest; sys.exit('anthropic' in sys.modules)"
    program = [sys.executable, "-c", code]
    assert subprocess.run(program, cwd=REPO, timeout=60).returncode == 0  # noqa: S603 - a fixed program of our own
