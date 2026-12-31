import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

from .report_pdf import fonts, NAVY, GOLD


def render_receipt(receipt, data, paper):
    fonts()
    thermal = paper == "thermal"
    width = 80 * mm if thermal else A4[0]
    margin = 5 * mm if thermal else 25 * mm
    content_width = width - 2 * margin
    body = ParagraphStyle("ReceiptBody", fontName="SchoolVera", fontSize=8 if thermal else 10,
                          leading=11 if thermal else 15, textColor=NAVY, splitLongWords=True)
    heading = ParagraphStyle("ReceiptHeading", parent=body, fontName="SchoolVeraBold",
                             fontSize=11 if thermal else 17, leading=15 if thermal else 21)

    def para(text, style=body):
        return Paragraph(escape(str(text)), style)

    rows = [("Receipt number", receipt.number), ("Student", data["student"]),
            ("Registration", data["registration"]), ("Class", data["class"]), ("Term", data["term"]),
            ("Payment date", data["date"]), ("Amount paid", data["amount_display"]),
            ("Method", data["method_label"]), ("Reference", data["reference"]),
            ("Balance after payment", data["balance_display"])]
    blocks = [para("Standard Height International School", heading), para("Fee payment receipt", heading)]
    if receipt.voided:
        blocks.append(para("VOID · Replaced receipt", heading))
    blocks.extend(para(f"{label}: {value}") for label, value in rows)
    if receipt.replaces_id:
        blocks.append(para(f"Replaces {receipt.replaces.number}"))
    heights = [block.wrap(content_width, 1000 * mm)[1] for block in blocks]
    logo_size = (16 if thermal else 27) * mm
    gap = (2 if thermal else 4) * mm
    needed = logo_size + sum(heights) + gap * (len(blocks) + 2) + 2 * margin
    height = max(needed, 100 * mm) if thermal else max(A4[1], needed)
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=(width, height), pageCompression=1)
    pdf.setTitle(f"Fee receipt {receipt.number}")
    y = height - margin
    pdf.drawImage(ImageReader(io.BytesIO(bytes(receipt.logo))), (width-logo_size)/2, y-logo_size,
                  logo_size, logo_size, preserveAspectRatio=True, mask="auto")
    y -= logo_size + gap
    for block, h in zip(blocks, heights):
        block.drawOn(pdf, margin, y-h)
        y -= h + gap
    pdf.setStrokeColor(GOLD)
    pdf.line(margin, max(y, margin / 2), width-margin, max(y, margin / 2))
    pdf.showPage()
    pdf.save()
    return output.getvalue()
