import io
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image as PDFImage, Paragraph, SimpleDocTemplate, Spacer

from . import biodata
from .models import Enrollment
from .report_pdf import fonts, NAVY


def individual_rows(target, kind):
    data = biodata.values_for(target, kind)
    if kind == "student":
        enrollment = Enrollment.objects.select_related("section", "term").filter(student=target, term__current=True).first()
        data = {"registration_number": target.username, "class": str(enrollment.section) if enrollment else "Not enrolled", **data}
        profile = biodata.profile_for(target, kind)
        if profile:
            for n, guardian in enumerate(profile.guardian_details.all(), 1):
                for key in ("name", "relationship", "phone", "email", "address"):
                    data[f"guardian_{n}_{key}"] = getattr(guardian, key)
            for contact in profile.emergency_contacts.all():
                for key in ("name", "relationship", "phone", "authorized_by_guardian"):
                    data[f"emergency_{contact.priority}_{key}"] = getattr(contact, key)
    return [(key.replace("_", " ").title(), value or "Not recorded") for key, value in data.items()]


def summary_rows(summary):
    rows = [("Total students", summary["students"]), ("Total staff", summary["staff"]),
            ("Incomplete student profiles", summary["student_incomplete"]),
            ("Incomplete staff profiles", summary["staff_incomplete"])]
    for key, label in (("classes", "Class"), ("genders", "Student gender"), ("departments", "Staff department")):
        rows.extend((f"{label} · {name}", count) for name, count in summary[key])
    return rows


def pdf_bytes(title, rows, photo=None):
    fonts()
    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, leftMargin=18*mm, rightMargin=18*mm, topMargin=16*mm, bottomMargin=16*mm)
    body = ParagraphStyle("BioBody", fontName="SchoolVera", fontSize=9, leading=14, textColor=NAVY, splitLongWords=True)
    heading = ParagraphStyle("BioHeading", parent=body, fontName="SchoolVeraBold", fontSize=16, leading=21)
    story = [Paragraph(escape(title), heading), Spacer(1, 4*mm)]
    if photo:
        story.extend([PDFImage(io.BytesIO(photo), width=25*mm, height=25*mm, kind="proportional"), Spacer(1, 3*mm)])
    for label, value in rows:
        story.append(Paragraph(escape(f"{label}: {value}").replace("\n", "<br/>"), body))
    doc.build(story)
    return output.getvalue()


def excel_bytes(title, rows, photo=None):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image
    from openpyxl.styles import Font
    output = io.BytesIO()
    book = Workbook()
    sheet = book.active
    sheet.title = "Biodata"
    def put(row, col, value):
        cell = sheet.cell(row, col)
        cell.value = str(value)
        cell.data_type = "s"  # Treat user supplied values as text, including leading =.
        return cell
    put(1, 1, title).font = Font(bold=True, size=14)
    for i, (label, value) in enumerate(rows, 3):
        put(i, 1, label).font = Font(bold=True)
        put(i, 2, value)
    sheet.column_dimensions["A"].width = 32
    sheet.column_dimensions["B"].width = 65
    if photo:
        image = Image(io.BytesIO(photo))
        image.width, image.height = 100, 100
        sheet.add_image(image, "D2")
    book.save(output)
    return output.getvalue()
