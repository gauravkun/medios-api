"""PDF rendering of generated documents (ReportLab)."""

import io


def build_pdf(doc, patient, user) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

    buf = io.BytesIO()
    pdf = SimpleDocTemplate(
        buf, pagesize=A4, topMargin=20 * mm, bottomMargin=18 * mm, leftMargin=18 * mm, rightMargin=18 * mm
    )
    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0A192F")
    muted = colors.HexColor("#64748B")
    h_style = ParagraphStyle("hd", parent=styles["Title"], textColor=navy, fontSize=20, spaceAfter=2)
    clinic_style = ParagraphStyle("clinic", parent=styles["Normal"], textColor=muted, fontSize=10)
    meta_style = ParagraphStyle("meta", parent=styles["Normal"], fontSize=10, leading=15)
    title_style = ParagraphStyle("title", parent=styles["Heading2"], textColor=navy, fontSize=14, spaceBefore=8)
    body_style = ParagraphStyle("body", parent=styles["Normal"], fontSize=11, leading=17)
    footer_style = ParagraphStyle("footer", parent=styles["Normal"], fontSize=8, textColor=muted)

    prof = user.get("profile", {}) or {}
    clinic = prof.get("clinic") or "MediOS Clinic"
    story = [
        Paragraph("MediOS", h_style),
        Paragraph(clinic, clinic_style),
        Spacer(1, 6),
        HRFlowable(width="100%", thickness=1, color=navy),
        Spacer(1, 10),
    ]

    pname = f"{patient.get('first_name', '')} {patient.get('last_name', '') or ''}".strip() if patient else ""
    meta = (
        f"<b>Doctor:</b> {user.get('name', '')} &nbsp;&nbsp; "
        f"<b>Reg No:</b> {prof.get('registration_number') or '-'}<br/>"
        f"<b>Patient:</b> {pname} &nbsp;&nbsp; "
        f"<b>MRN:</b> {(patient or {}).get('mrn', '-')}<br/>"
        f"<b>Date:</b> {doc.get('created_at', '')[:10]}"
    )
    story += [
        Paragraph(meta, meta_style),
        Spacer(1, 8),
        Paragraph(doc.get("title", "Document"), title_style),
        Spacer(1, 4),
    ]

    if doc.get("type") == "prescription" and doc.get("medications"):
        from reportlab.platypus import Table, TableStyle

        rx_style = ParagraphStyle("rx", parent=styles["Title"], textColor=navy, fontSize=22, spaceAfter=6)
        story.append(Paragraph("&#8478;", rx_style))  # Rx symbol
        rows = [["#", "Medication", "Strength", "Route / Frequency / Duration"]]
        for i, m in enumerate(doc["medications"], 1):
            name = m.get("brand_name") or m.get("generic_name") or "Medication"
            detail = " / ".join([x for x in [m.get("route"), m.get("frequency"), m.get("duration")] if x]) or "-"
            rows.append([str(i), name, m.get("strength") or "-", detail])
        table = Table(rows, colWidths=[24, 150, 80, 170])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), navy),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 10),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(table)
    else:
        for para in (doc.get("content") or "").split("\n"):
            if para.strip():
                story.append(Paragraph(para.replace("<", "&lt;").replace(">", "&gt;"), body_style))
            else:
                story.append(Spacer(1, 6))

    story += [
        Spacer(1, 16),
        HRFlowable(width="100%", thickness=0.5, color=muted),
        Spacer(1, 4),
        Paragraph("Generated using MediOS", footer_style),
    ]
    pdf.build(story)
    return buf.getvalue()
