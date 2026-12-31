import base64
import io
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#10254a")
GOLD = colors.HexColor("#ac761b")
PALE = colors.HexColor("#eef2f6")


def fonts():
    folder = Path(reportlab.__file__).parent / "fonts"
    if "SchoolVera" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("SchoolVera", str(folder / "Vera.ttf")))
        pdfmetrics.registerFont(TTFont("SchoolVeraBold", str(folder / "VeraBd.ttf")))


def render_pdf(result, release, student):
    fonts()
    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, rightMargin=16*mm, leftMargin=16*mm,
                            topMargin=16*mm, bottomMargin=18*mm, title="School report")
    width = A4[0] - 32*mm
    body = ParagraphStyle("SchoolBody", fontName="SchoolVera", fontSize=9, leading=13, textColor=NAVY,
                          spaceAfter=4, splitLongWords=True)
    heading = ParagraphStyle("SchoolHeading", parent=body, fontName="SchoolVeraBold", fontSize=13,
                             leading=17, spaceBefore=9, spaceAfter=6)
    centered = ParagraphStyle("SchoolCenter", parent=heading, alignment=TA_CENTER)
    small = ParagraphStyle("SchoolSmall", parent=body, fontSize=7, leading=10)

    def p(value, style=body):
        return Paragraph(escape(str(value if value is not None else "Pending")).replace("\n", "<br/>"), style)

    def image(data, w, h):
        return Image(io.BytesIO(base64.b64decode(data)), width=w, height=h, kind="proportional", mask="auto")

    pres = result.get("presentation")
    story = []
    if pres:
        logo = image(pres["logo"], 30*mm, 30*mm)
        logo.hAlign = "CENTER"
        story.extend([logo, p("Standard Height International Schools", centered)])
    else:
        story.append(p("Standard Height International Schools", centered))
    term_name = pres.get("term", str(release.term)) if pres else release.term
    story.append(p(f"Term report · {term_name} · Version {release.version}", heading))
    story.append(p(f"Student: {pres['student'] if pres else student.get_full_name() or student.username}"))
    story.append(p(f"Class: {pres['section'] if pres else release.section}"))
    if pres:
        story.append(p(f"Registration: {pres['registration']}"))
    if result.get("incomplete"):
        story.append(p("Incomplete · Required marks are pending."))
    rows = [[p(x, small) for x in ["Subject", "Test", "Note", "Exam", "Total", "Grade", "Pos."]]]
    for row in result.get("subjects", []):
        rows.append([p(row.get(key), small) for key in ("subject", "test", "note", "exam", "total", "grade", "position")])
    table = Table(rows, colWidths=[width*.30] + [width*.70/6]*6, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PALE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, 0), 1, GOLD), ("LINEBELOW", (0, 1), (-1, -1), .3, PALE),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    story.extend([Spacer(1, 4*mm), table, Spacer(1, 3*mm),
        p(f"Term average: {result.get('average') or 'Pending'}   ·   Class position: {result.get('position') or 'Pending'}")])
    if pres:
        if result.get("subject_remarks"):
            story.append(p("Subject teacher remarks", heading))
            for item in result["subject_remarks"]:
                story.append(p(f"{item['subject']} · {item['name']}", heading))
                story.append(p(item["text"]))
        attendance = pres["attendance"]
        story.append(p(f"Attendance through {attendance['through']}", heading))
        story.append(p(" · ".join(f"{label}: {attendance[key]}" for key, label in [
            ("school_days", "School days"), ("present", "Present"), ("absent", "Absent"), ("late", "Late"),
            ("excused", "Excused"), ("pending", "Pending"), ("not_recorded", "Not recorded")])))
        if result.get("conduct"):
            conduct = result["conduct"]
            story.append(p("Conduct", heading))
            for trait in conduct["traits"]:
                story.append(p(f"{trait['label']} · {trait['value']} / 5 · {trait['description']}"))
            story.extend([p(conduct["comment"]), p(f"{conduct['teacher']} · Updated {conduct['updated'][:10]}", small)])
        for label, comment, name, sig, date in [
            ("Class Teacher", "teacher_comment", "teacher", "teacher_image", "teacher_signed"),
            ("Principal", "principal_remark", "principal", "principal_image", "principal_signed")]:
            story.append(p(f"{label} comment", heading))
            story.append(p(pres[comment]))
            story.append(KeepTogether([image(pres[sig], 40*mm, 16*mm),
                p(f"{pres[name]} · {label}", small), p(f"Signed {pres[date][:10]}", small)]))

    def footer(canvas, document):
        canvas.setStrokeColor(GOLD)
        canvas.line(16*mm, 13*mm, A4[0]-16*mm, 13*mm)
        canvas.setFont("SchoolVera", 7)
        canvas.setFillColor(NAVY)
        canvas.drawRightString(A4[0]-16*mm, 9*mm, f"Page {document.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
