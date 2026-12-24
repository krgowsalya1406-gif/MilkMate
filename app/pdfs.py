import io
from decimal import Decimal
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

G = colors.HexColor("#1f7a4d")


def _table(rows, widths=None, head=True):
    t = Table(rows, colWidths=widths, repeatRows=1 if head else 0)
    st = [("GRID", (0, 0), (-1, -1), .25, colors.HexColor("#cfd8d2")), ("FONTSIZE", (0, 0), (-1, -1), 9),
          ("ALIGN", (1, 1), (-1, -1), "RIGHT")]
    if head:
        st += [("BACKGROUND", (0, 0), (-1, 0), G), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white)]
    t.setStyle(TableStyle(st))
    return t


def _doc(story):
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36).build(story)
    return buf.getvalue()


def invoice_pdf(org_name, c, inv, lines, paid):
    s = getSampleStyleSheet()
    due = inv.previous_balance + inv.total - paid
    rows = [["Milk", "Rate (Rs/L)", "Litres", "Amount (Rs)"]]
    for mt, rate, qty in lines:
        rows.append([mt.title(), f"{rate:.2f}", f"{qty:.2f}", f"{Decimal(rate) * Decimal(qty):.2f}"])
    sums = [["Milk total", f"{inv.subtotal:.2f}"], ["Discount", f"-{inv.discount:.2f}"], ["Tax", f"{inv.tax:.2f}"],
            ["Invoice total", f"{inv.total:.2f}"], ["Previous balance", f"{inv.previous_balance:.2f}"],
            ["Paid this month", f"-{paid:.2f}"], ["AMOUNT DUE", f"{due:.2f}"]]
    story = [Paragraph(org_name, s["Title"]), Paragraph(f"Invoice for {inv.month} - {c.name}", s["Heading3"]),
             Paragraph(c.address or "", s["Normal"]), Spacer(1, 12), _table(rows, [200, 100, 100, 110]), Spacer(1, 12),
             _table(sums, [350, 160], head=False), Spacer(1, 12),
             Paragraph("Computer-generated invoice. Rates are those recorded on each delivery date.", s["Italic"])]
    return _doc(story)


def table_pdf(title, headers, rows, note=None):
    s = getSampleStyleSheet()
    story = [Paragraph(title, s["Title"])]
    if note:
        story.append(Paragraph(note, s["Italic"]))
    story += [Spacer(1, 8), _table([headers] + [[str(x) for x in r] for r in rows])]
    return _doc(story)
