"""IC note writers: Word (python-docx) and PDF (ReportLab)."""

import io
from datetime import datetime
from xml.sax.saxutils import escape

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

LEGEND = [
    ("[E]", "Extracted fact - cited to source file and page"),
    ("[C]", "System calculation - deterministic formula"),
    ("[AI]", "AI-generated narrative - numbers checked against cited facts; review required"),
    ("[T]", "System template narrative built only from cited facts"),
]
STATUS_TEXT = {"pass": "Pass", "fail": "Fail", "conditional": "Conditional", "manual_review": "Manual review"}
PURPLE = RGBColor(0x6B, 0x2C, 0x70)


def _meta_rows(note: dict) -> list[tuple[str, str]]:
    return [
        ("Issuer", note["issuer"]), ("Issue type", note["issue_type"]), ("Note version", f"v{note['version']} ({note['status']})"),
        ("Generated", note["generated_at"]), ("Prepared by", note["created_by"]),
        ("Approved by", note.get("approved_by") or "Not approved"), ("Investment Policy", note["policy"]),
        ("Data fingerprint", note["fingerprint"][:16]),
    ]


def _narr_tag(section: dict) -> str:
    return "[AI]" if section["narrative_source"] == "ai" else ("[H]" if section["narrative_source"] == "human" else "[T]")


def ic_note_docx(note: dict) -> bytes:
    doc = DocxDocument()
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Calibri", Pt(10)

    banner = doc.add_paragraph()
    banner.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = banner.add_run(("APPROVED - " if note["status"] == "approved" else "DRAFT - ")
                         + "FOR INVESTMENT COMMITTEE REVIEW - DECISION SUPPORT ONLY")
    run.bold, run.font.color.rgb = True, RGBColor(0xC0, 0x39, 0x2B) if note["status"] != "approved" else PURPLE

    h = doc.add_heading(note["title"], level=0)
    h.runs[0].font.color.rgb = PURPLE
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for k, v in _meta_rows(note):
        r = t.add_row().cells
        r[0].text, r[1].text = k, str(v)
        r[0].paragraphs[0].runs[0].bold = True

    doc.add_paragraph()
    p = doc.add_paragraph()
    p.add_run("Legend: ").bold = True
    p.add_run("; ".join(f"{a} {b}" for a, b in LEGEND) + "; [H] Human-edited narrative.")
    doc.add_paragraph(note["disclaimer"]).runs[0].italic = True

    for s in note["sections"]:
        hh = doc.add_heading(s["title"], level=1)
        hh.runs[0].font.color.rgb = PURPLE
        if s["key"] == "recommendation":
            rec = note.get("recommendation") or {}
            rt = doc.add_table(rows=0, cols=2)
            rt.style = "Table Grid"
            for label, key in (("Recommendation", "decision"), ("Proposed amount (₹ crore)", "amount_cr"),
                               ("Conditions", "conditions"), ("Rationale", "rationale"), ("Recorded by", "recorded_by")):
                c = rt.add_row().cells
                c[0].text, c[1].text = label, str(rec.get(key) or "To be completed by the reviewer")
            doc.add_paragraph("The system does not make or execute investment decisions.").runs[0].italic = True
            continue
        if s.get("narrative"):
            para = doc.add_paragraph()
            para.add_run(_narr_tag(s) + " ").bold = True
            para.add_run(s["narrative"])
            if s.get("unsupported_numbers"):
                w = doc.add_paragraph()
                wr = w.add_run("Review flag: numbers not found in cited facts: " + ", ".join(s["unsupported_numbers"]))
                wr.font.color.rgb, wr.italic = RGBColor(0xC0, 0x39, 0x2B), True
        facts = [f for f in s["facts"] if not f.get("items")]
        if facts:
            ft = doc.add_table(rows=1, cols=3)
            ft.style = "Table Grid"
            hdr = ft.rows[0].cells
            hdr[0].text, hdr[1].text, hdr[2].text = "[E] Item", "Value", "Source"
            for f in facts:
                c = ft.add_row().cells
                c[0].text, c[1].text, c[2].text = f["label"], f["value"], f.get("source") or "Not available"
        for f in (x for x in s["facts"] if x.get("items")):
            doc.add_paragraph().add_run(f"[E] {f['label']} - {f['source']}").bold = True
            for it in f["items"]:
                doc.add_paragraph(it, style="List Bullet")
        calcs = s["calculations"]
        if calcs:
            if s["key"] == "compliance_status":
                ct = doc.add_table(rows=1, cols=5)
                ct.style = "Table Grid"
                for i, h_ in enumerate(("[C] Check", "Policy clause", "Threshold", "Actual", "Status")):
                    ct.rows[0].cells[i].text = h_
                for c in calcs:
                    row = ct.add_row().cells
                    if c["kind"] == "compliance":
                        vals = (c["label"], c["clause"], c["threshold"], c["value"], STATUS_TEXT.get(c["status"], c["status"]))
                    else:
                        vals = (c["label"], "", "", c["value"], c["formula"])
                    for i, v in enumerate(vals):
                        row[i].text = str(v or "")
            else:
                ct = doc.add_table(rows=1, cols=3)
                ct.style = "Table Grid"
                hdr = ct.rows[0].cells
                hdr[0].text, hdr[1].text, hdr[2].text = "[C] Metric", "Value", "Formula"
                for c in calcs:
                    row = ct.add_row().cells
                    row[0].text, row[1].text = c["label"], c["value"]
                    row[2].text = c["formula"] + (f" - {c['message']}" if c.get("message") and c["status"] != "ok" else "")
        doc.add_paragraph()

    section = doc.sections[0]
    footer = section.footer.paragraphs[0]
    footer.text = f"{note['issuer']} - IC note v{note['version']} - offerNote - data {note['fingerprint'][:12]}"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _pdf_text(s: str) -> str:
    return escape(str(s or "")).replace("₹", "Rs. ").replace("≥", "&gt;=").replace("≤", "&lt;=").replace("≠", "!=")


def ic_note_pdf(note: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=8.5, leading=11)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, leading=9.5)
    h1 = ParagraphStyle("h1", parent=ss["Heading2"], textColor=colors.HexColor("#6b2c70"), spaceBefore=8)
    title = ParagraphStyle("t", parent=ss["Title"], textColor=colors.HexColor("#6b2c70"), fontSize=16)
    warn = ParagraphStyle("w", parent=body, textColor=colors.HexColor("#c0392b"))

    def table(rows, widths):
        data = [[Paragraph(_pdf_text(c), small) for c in r] for r in rows]
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3ecf4"))]))
        return t

    story = [Paragraph(("APPROVED - " if note["status"] == "approved" else "DRAFT - ")
                       + "FOR INVESTMENT COMMITTEE REVIEW - DECISION SUPPORT ONLY", warn),
             Paragraph(_pdf_text(note["title"]), title),
             table([("Item", "Detail")] + _meta_rows(note), [45 * mm, 125 * mm]), Spacer(1, 6),
             Paragraph("<b>Legend:</b> " + _pdf_text("; ".join(f"{a} {b}" for a, b in LEGEND)) + "; [H] Human-edited narrative.", small),
             Paragraph(f"<i>{_pdf_text(note['disclaimer'])}</i>", small)]
    for s in note["sections"]:
        story.append(Paragraph(_pdf_text(s["title"]), h1))
        if s["key"] == "recommendation":
            rec = note.get("recommendation") or {}
            story.append(table([("Field", "Value")] + [(lbl, rec.get(k) or "To be completed by the reviewer") for lbl, k in (
                ("Recommendation", "decision"), ("Proposed amount (Rs. crore)", "amount_cr"), ("Conditions", "conditions"),
                ("Rationale", "rationale"), ("Recorded by", "recorded_by"))], [50 * mm, 120 * mm]))
            continue
        if s.get("narrative"):
            story.append(Paragraph(f"<b>{_narr_tag(s)}</b> " + _pdf_text(s["narrative"]), body))
            if s.get("unsupported_numbers"):
                story.append(Paragraph("Review flag: numbers not found in cited facts: " + _pdf_text(", ".join(s["unsupported_numbers"])), warn))
        facts = [f for f in s["facts"] if not f.get("items")]
        if facts:
            story += [Spacer(1, 3), table([("[E] Item", "Value", "Source")] + [(f["label"], f["value"], f.get("source") or "Not available") for f in facts],
                                          [60 * mm, 45 * mm, 65 * mm])]
        for f in (x for x in s["facts"] if x.get("items")):
            story.append(Paragraph(f"<b>[E] {_pdf_text(f['label'])}</b> - {_pdf_text(f['source'])}", small))
            story.append(ListFlowable([ListItem(Paragraph(_pdf_text(it), small)) for it in f["items"]], bulletType="bullet"))
        if s["calculations"]:
            if s["key"] == "compliance_status":
                rows = [("[C] Check", "Clause", "Threshold", "Actual", "Status")]
                for c in s["calculations"]:
                    rows.append((c["label"], c.get("clause", ""), c.get("threshold", ""), c["value"],
                                 STATUS_TEXT.get(c["status"], c["status"])) if c["kind"] == "compliance"
                                else (c["label"], "", "", c["value"], c["formula"]))
                story += [Spacer(1, 3), table(rows, [42 * mm, 34 * mm, 34 * mm, 38 * mm, 22 * mm])]
            else:
                story += [Spacer(1, 3), table([("[C] Metric", "Value", "Formula")] + [
                    (c["label"], c["value"], c["formula"]) for c in s["calculations"]], [55 * mm, 30 * mm, 85 * mm])]

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(15 * mm, 8 * mm, f"{note['issuer']} - IC note v{note['version']} - data {note['fingerprint'][:12]}")
        canvas.drawRightString(195 * mm, 8 * mm, f"Page {doc_.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                      title=note["title"]).build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def now_text() -> str:
    return datetime.now().strftime("%d %b %Y %H:%M")
