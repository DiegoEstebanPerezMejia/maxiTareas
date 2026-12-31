"""Ticket de 80 mm en PDF con lo que se surtió de un pedido."""
from io import BytesIO
from zoneinfo import ZoneInfo

from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from pdf_export import fit, fmt_dt, plain, wrap_lines

WIDTH, MARGIN = 80 * mm, 4 * mm
INNER = WIDTH - 2 * MARGIN


def money(value) -> str:
    return f"${value:,.2f}"


def quantity(value) -> str:
    return f"{value.normalize():f}"


def build_ticket(*, company, order, lines, show_prices, tz_name) -> bytes:
    """lines: [(renglón, importe)] de lo que sí se tuvo."""
    # Primero se arma el contenido para saber el alto; luego se dibuja en una sola hoja.
    ops, y = [], 0.0

    def text(value, size=8, bold=False, align="left", gap=1.35, x=0.0):
        nonlocal y
        y += size * gap
        ops.append((y, value, "Helvetica-Bold" if bold else "Helvetica", size, align, x))

    def rule():
        nonlocal y
        y += 5
        ops.append((y, None, None, 0, None, 0))
        y += 2

    for line in wrap_lines(company.name, "Helvetica-Bold", 12, INNER, 3):
        text(line, 12, True, "center")
    text(f"Pedido #{order.folio}", 10, True, "center")
    text(fmt_dt(order.created_at, ZoneInfo(tz_name)), 8, align="center")
    for line in wrap_lines(f"Cliente: {order.customer.name}", "Helvetica", 8, INNER, 3):
        text(line)
    rule()
    for item, amount in lines:
        for line in wrap_lines(item.name, "Helvetica-Bold", 8, INNER, 4):
            text(line, 8, True)
        left = f"{item.sku}   {quantity(item.supplied)}"
        if show_prices:
            left += f" x {money(item.unit_price or 0)}"
        amount_text = money(amount) if show_prices else ""
        text(fit(left, "Helvetica", 8, INNER - 60), 8)
        if amount_text:
            ops.append((y, amount_text, "Helvetica", 8, "right", 0))
        if item.supplied < item.quantity:
            text(f"Pedido: {quantity(item.quantity)}", 7)
        y += 2
    rule()
    text(f"Artículos: {len(lines)}", 8)
    if show_prices:
        text("TOTAL", 11, True)
        ops.append((y, money(sum(a for _, a in lines)), "Helvetica-Bold", 11, "right", 0))
    if order.notes:
        rule()
        for line in wrap_lines(f"Notas: {order.notes}", "Helvetica", 7.5, INNER, 12):
            text(line, 7.5)
    y += 14

    height = y + 2 * MARGIN
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(WIDTH, height))
    pdf.setTitle(plain(f"Ticket pedido {order.folio}"))
    for top, value, font, size, align, x in ops:
        base = height - MARGIN - top
        if value is None:
            pdf.setDash(2, 2)
            pdf.line(MARGIN, base, WIDTH - MARGIN, base)
            pdf.setDash()
            continue
        pdf.setFont(font, size)
        if align == "center":
            pdf.drawCentredString(WIDTH / 2, base, plain(value))
        elif align == "right":
            pdf.drawRightString(WIDTH - MARGIN, base, plain(value))
        else:
            pdf.drawString(MARGIN + x, base, plain(value))
    pdf.save()
    return buffer.getvalue()
