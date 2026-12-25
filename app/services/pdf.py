"""PDF rendering of generated documents (ReportLab).

A Paragraph reads its text as markup, so everything typed by a person goes through `_safe`: an unescaped "<" would
break the page, and `<img src="...">` would make the server open a file or a URL.
"""

from __future__ import annotations

import io
import json
import re
import unicodedata
from functools import lru_cache
from html import escape
from typing import Any, List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.clock import clinic_day

MISSING = "[?]"
MISSING_NOTE = f"Note: some characters could not be printed and are shown as {MISSING}. Read the full text in MediOS."

NAVY, MUTED, LINE = colors.HexColor("#0A192F"), colors.HexColor("#64748B"), colors.HexColor("#E2E8F0")
_BASE = getSampleStyleSheet()
BRAND = ParagraphStyle("brand", parent=_BASE["Title"], textColor=NAVY, fontSize=20, spaceAfter=2)
CLINIC = ParagraphStyle("clinic", parent=_BASE["Normal"], textColor=MUTED, fontSize=10)
META = ParagraphStyle("meta", parent=_BASE["Normal"], fontSize=10, leading=15)
TITLE = ParagraphStyle("title", parent=_BASE["Heading2"], textColor=NAVY, fontSize=14, spaceBefore=8)
RX = ParagraphStyle("rx", parent=_BASE["Heading1"], textColor=NAVY, fontSize=20, spaceAfter=8)
SECTION = ParagraphStyle("section", parent=_BASE["Heading3"], textColor=NAVY, fontSize=12, spaceBefore=12)
BODY = ParagraphStyle("body", parent=_BASE["Normal"], fontSize=11, leading=17)
BULLET = ParagraphStyle("bullet", parent=BODY, leftIndent=12, bulletIndent=0)
CELL = ParagraphStyle("cell", parent=_BASE["Normal"], fontSize=9.5, leading=12.5)
HEADER_CELL = ParagraphStyle("header_cell", parent=CELL, textColor=colors.white, fontName="Helvetica-Bold")
FOOTER = ParagraphStyle("footer", parent=_BASE["Normal"], fontSize=8, textColor=MUTED)
CELL_PADDING, TALLEST_WHOLE_ROW = 5, 600  # points; a page holds about 690 below the header row

# ---------------- characters the built-in fonts do not have ----------------
_INVISIBLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u200b-\u200f\u202a-\u202e\u2060\ufe00-\ufe0f\ufeff]")
# A run of superscripts the fonts lack at least one of; 1, 2 and 3 alone do print.
_SUPERSCRIPTS = re.compile("[\u00b9\u00b2\u00b3]*[\u2070\u2074-\u207e][\u00b9\u00b2\u00b3\u2070\u2074-\u207e]*")
_SPELLED = {"\u20b9": "Rs ", "\u211e": "Rx", **dict.fromkeys("\u2010\u2011\u2012\u2015", "-")}


@lru_cache(maxsize=2048)
def _has_glyph(ch: str) -> bool:
    helvetica = pdfmetrics.getFont("Helvetica")
    for font in (helvetica, *helvetica.substitutionFonts):  # Symbol and ZapfDingbats
        try:
            ch.encode(font.encName)
            return True
        except UnicodeEncodeError:
            continue
    return False


def _spell(ch: str) -> str:
    """Plain letters for one character without a glyph, or MISSING when its meaning would be a guess."""
    if ch in _SPELLED or ch.isspace():
        return _SPELLED.get(ch, " ")
    plain = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
    if "\u2044" in plain:
        plain = " " + plain.replace("\u2044", "/")  # two and a third must not become 21/3
    return plain if plain and all(_has_glyph(c) for c in plain) else MISSING


def printable(text: str) -> str:
    """Text the PDF can show. The built-in fonts hold Latin letters, Greek and common symbols; ReportLab prints a black
    box for the rest, which reads like a stain. Those are spelled out ("SpO2", "Rs 500") or marked with [?]."""
    text = _INVISIBLE.sub("", text)
    if text.isascii():
        return text
    text = _SUPERSCRIPTS.sub(lambda m: "^" + unicodedata.normalize("NFKC", m.group()), text)  # 10^9, not 109
    text = "".join(c if c == "\n" or _has_glyph(c) else _spell(c) for c in unicodedata.normalize("NFC", text))
    missing = re.escape(MISSING)
    return re.sub(rf"{missing}(?:\s*{missing})+", MISSING, text)


def _safe(value: Any) -> str:
    return escape(printable(str(value if value is not None else "")), quote=False).replace("\n", "<br/>")


# ---------------- parts ----------------
def _table(header: List[str], rows: List[List[Any]], widths: List[int]) -> Table:
    """Cells are Paragraphs so long text wraps. One medicine stays on one page unless it is taller than the page."""
    cells = [[Paragraph(h, HEADER_CELL) for h in header]]
    cells += [[Paragraph(_safe(v or "-"), CELL) for v in row] for row in rows]
    tallest = max(cell.wrap(w - 2 * CELL_PADDING, 0)[1] for row in cells for cell, w in zip(row, widths))
    table = Table(cells, colWidths=widths, repeatRows=1, splitInRow=int(tallest > TALLEST_WHOLE_ROW))
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), CELL_PADDING),
                ("RIGHTPADDING", (0, 0), (-1, -1), CELL_PADDING),
                ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return table


def _joined(*parts: Any, sep: str = " ") -> str:
    return sep.join(str(p) for p in parts if p)


def _hub_prescription(doc: dict) -> list:
    """Prescription made from an encounter (ADR-030): amendments first, so an amended copy is recognised at once."""
    story: list = []
    for a in doc.get("amendments") or []:
        line = f"Amended (addendum {a.get('seq')}), {clinic_day(a.get('at'))} - version {a.get('version')}"
        story.append(Paragraph(_safe(line), META))
    medicines = doc.get("medications") or []
    if medicines:
        rows = [
            [
                n,
                _joined(m.get("generic_name"), m.get("strength")),
                m.get("frequency"),
                m.get("duration"),
                ", ".join(str(t).capitalize() for t in m.get("time_of_day") or []),
                m.get("instructions"),
            ]
            for n, m in enumerate(medicines, 1)
        ]
        header = ["No.", "Medicine", "Frequency", "Duration", "Time of day", "How to take"]
        story += [Paragraph("Rx", RX), _table(header, rows, [28, 130, 78, 60, 66, 119])]
    else:
        story += [Spacer(1, 6), Paragraph("No medicines prescribed.", BODY)]
    instructions = [i["text"] for i in doc.get("general_instructions") or [] if i.get("text")]
    if instructions:
        story.append(Paragraph("General instructions", SECTION))
        story += [Paragraph(_safe(t), BULLET, bulletText="\u2022") for t in instructions]
    return story


def _patient_list_prescription(medicines: List[dict]) -> list:
    """Prescription of the earlier form: the patient's long-term medicine list."""
    rows = [
        [
            n,
            m.get("brand_name") or m.get("generic_name") or "Medication",
            m.get("strength"),
            _joined(m.get("route"), m.get("frequency"), m.get("duration"), sep=" / "),
        ]
        for n, m in enumerate(medicines, 1)
    ]
    return [
        Paragraph("Rx", RX),
        _table(["#", "Medication", "Strength", "Route / Frequency / Duration"], rows, [28, 175, 90, 188]),
    ]


def _body(doc: dict) -> list:
    if doc.get("type") == "prescription":
        if doc.get("source") == "hub":
            return _hub_prescription(doc)
        if doc.get("medications"):
            return _patient_list_prescription(doc["medications"])
    lines = (doc.get("content") or "").split("\n")
    return [Paragraph(_safe(t), BODY) if t.strip() else Spacer(1, 6) for t in lines]


def build_pdf(doc: dict, patient: Optional[dict], user: dict) -> bytes:
    patient, prof = patient or {}, user.get("profile") or {}
    title = doc.get("title") or "Document"
    name = _joined(patient.get("first_name"), patient.get("last_name"))
    clinic = prof.get("clinic") or "MediOS Clinic"
    meta = (
        f"<b>Doctor:</b> {_safe(user.get('name'))} &nbsp;&nbsp; "
        f"<b>Reg No:</b> {_safe(prof.get('registration_number') or '-')}<br/>"
        f"<b>Patient:</b> {_safe(name)} &nbsp;&nbsp; <b>MRN:</b> {_safe(patient.get('mrn') or '-')}<br/>"
        f"<b>Date:</b> {_safe(clinic_day(doc.get('created_at')))}"
    )
    story = [
        Paragraph("MediOS", BRAND),
        Paragraph(_safe(clinic), CLINIC),
        Spacer(1, 6),
        HRFlowable(width="100%", thickness=1, color=NAVY),
        Spacer(1, 10),
        Paragraph(meta, META),
        Spacer(1, 8),
        Paragraph(_safe(title), TITLE),
        Spacer(1, 4),
    ]
    if doc.get("ai_generated") and doc.get("source") == "hub":
        story.append(Paragraph("Drafted with AI. Check before use.", META))
    printed = [meta, clinic, title, *(doc.get(k) for k in ("content", "medications", "general_instructions"))]
    if MISSING in printable(json.dumps(printed, ensure_ascii=False, default=str)):
        story.append(Paragraph(f"<b>{MISSING_NOTE}</b>", META))
    story += _body(doc)
    story += [
        Spacer(1, 16),
        HRFlowable(width="100%", thickness=0.5, color=MUTED),
        Spacer(1, 4),
        Paragraph("Generated using MediOS", FOOTER),
    ]
    buf = io.BytesIO()
    pdf = SimpleDocTemplate(
        buf,
        pagesize=A4,
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        title=printable(title),
        lang="en",
    )
    pdf.build(story)
    return buf.getvalue()
