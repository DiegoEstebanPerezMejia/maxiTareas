"""Exportación a PDF en formato lineal.

1. Procesos: cada proceso (o cadena de tareas ligadas) se dibuja de izquierda a derecha,
   etapa por etapa, con flechas de dependencia.
2. Tareas: lista en el orden en que se asignaron.
"""
from datetime import datetime, timezone
from io import BytesIO
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

PAGE_W, PAGE_H = landscape(letter)
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 36, 50, 40
FRAME_W = PAGE_W - 2 * MARGIN_X

BOX_W, BOX_H, COL_GAP, VGAP, CONT_W = 150, 56, 24, 8, 18
OUTLINED = ("revision", "correccion")
OVERDUE = "#c81e1e"  # vencidas: siempre en rojo, sin importar los colores de la empresa
MAX_STACK = 8  # pasos en paralelo que se dibujan por etapa antes de resumir con "+N"

MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
TEXT = colors.HexColor("#1d2433")
MUTED = colors.HexColor("#6b7385")
BORDER = colors.HexColor("#e2e6ee")


# --------------------------------------------------------------------------- utilidades

def plain(value) -> str:
    """Helvetica solo cubre la codificación Windows-1252 (español completo); lo demás se reemplaza."""
    return ("" if value is None else str(value)).encode("cp1252", "replace").decode("cp1252")


def para_text(value) -> str:
    return escape(plain(value)).replace("\n", "<br/>")


def as_utc(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def fmt_dt(dt, tz) -> str:
    if dt is None:
        return ""
    d = as_utc(dt).astimezone(tz)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}, {d:%H:%M}"


def fmt_date(dt, tz) -> str:
    if dt is None:
        return ""
    d = as_utc(dt).astimezone(tz)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def fmt_day(day) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}" if day else ""


def hex_color(value: str) -> colors.Color:
    return colors.HexColor(value)


def tint(value: str, amount: float) -> colors.Color:
    """Mezcla el color con blanco (amount = proporción del color)."""
    c = colors.HexColor(value)
    return colors.Color(1 - (1 - c.red) * amount, 1 - (1 - c.green) * amount, 1 - (1 - c.blue) * amount)


def fit(text: str, font: str, size: float, max_w: float) -> str:
    text = plain(text)
    if stringWidth(text, font, size) <= max_w:
        return text
    while text and stringWidth(text + "...", font, size) > max_w:
        text = text[:-1]
    return text.rstrip() + "..."


def wrap_lines(text: str, font: str, size: float, max_w: float, max_lines: int):
    """Reparte el texto en un máximo de líneas; si no cabe, la última termina en '...'."""
    words, lines, i = plain(text).split(), [], 0
    while i < len(words) and len(lines) < max_lines:
        line = fit(words[i], font, size, max_w)
        i += 1
        while i < len(words) and stringWidth(f"{line} {words[i]}", font, size) <= max_w:
            line = f"{line} {words[i]}"
            i += 1
        lines.append(line)
    if i < len(words) and lines:
        lines[-1] = fit(f"{lines[-1]} {words[i]}", font, size, max_w)
    return lines or [""]


# --------------------------------------------------------------------------- agrupación

def build_groups(visible, processes_by_id):
    """visible: lista [(task, es_contexto)] en orden cronológico.
    Devuelve procesos (por instancia) y cadenas (tareas ligadas sin proceso)."""
    groups = {}
    loose = []
    for task, ctx in visible:
        if task.process_id and task.process_id in processes_by_id:
            groups.setdefault(("p", task.process_id), []).append((task, ctx))
        else:
            loose.append((task, ctx))

    # Cadenas: componentes conectados por dependencias entre tareas sin proceso.
    parent = {t.id: t.id for t, _ in loose}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for task, _ in loose:
        for dep in task.depends_on:
            if dep.id in parent:
                parent[find(task.id)] = find(dep.id)
    comps = {}
    for task, ctx in loose:
        comps.setdefault(find(task.id), []).append((task, ctx))

    result = []
    for (_, pid), items in groups.items():
        proc = processes_by_id[pid]
        result.append({"kind": "process", "name": proc.name, "process": proc, "items": items})
    for items in comps.values():
        if len(items) > 1:
            result.append({"kind": "chain", "name": items[0][0].title, "process": None, "items": items})
    for g in result:
        g["first"] = min(as_utc(t.created_at) for t, _ in g["items"])
        g["done"] = all(t.status == "completada" for t, _ in g["items"])
    result.sort(key=lambda g: (g["done"], g["first"]))
    return result


def levels(items):
    """Etapa de cada tarea dentro de su grupo: 0 si no espera a nadie del grupo, si no 1 + la mayor previa."""
    ids = {t.id for t, _ in items}
    by_id = {t.id: t for t, _ in items}
    memo = {}

    def level(tid, trail=()):
        if tid in memo:
            return memo[tid]
        if tid in trail:  # protección ante ciclos (no deberían existir)
            return 0
        deps = [d.id for d in by_id[tid].depends_on if d.id in ids]
        memo[tid] = 0 if not deps else 1 + max(level(d, trail + (tid,)) for d in deps)
        return memo[tid]

    return {t.id: level(t.id) for t, _ in items}


# --------------------------------------------------------------------------- flowables

class ProgressBar(Flowable):
    def __init__(self, ratio, color, width=220, height=6):
        super().__init__()
        self.ratio, self.color, self.width, self.height = ratio, color, width, height

    def wrap(self, aw, ah):
        return self.width, self.height + 4

    def draw(self):
        c = self.canv
        c.setFillColor(colors.HexColor("#eef1f6"))
        c.roundRect(0, 2, self.width, self.height, 3, stroke=0, fill=1)
        if self.ratio > 0:
            c.setFillColor(hex_color(self.color))
            c.roundRect(0, 2, max(self.height, self.width * self.ratio), self.height, 3, stroke=0, fill=1)


class FlowRow(Flowable):
    """Una fila del flujo lineal: varias etapas (columnas) con sus pasos y flechas."""

    def __init__(self, columns, links, statuses, names, cont_in, cont_out):
        super().__init__()
        self.columns, self.links, self.statuses, self.names = columns, links, statuses, names
        self.cont_in, self.cont_out = cont_in, cont_out
        tallest = max(len(col) for col in columns)
        self.height = tallest * (BOX_H + VGAP) - VGAP

    def wrap(self, aw, ah):
        return aw, self.height

    def draw(self):
        c = self.canv
        pos = {}
        for ci, col in enumerate(self.columns):
            x = CONT_W + ci * (BOX_W + COL_GAP)
            for ri, node in enumerate(col):
                y = self.height - ri * (BOX_H + VGAP) - BOX_H
                if "more" in node:
                    self._more(c, x, y, node["more"])
                else:
                    self._box(c, x, y, node)
                    pos[node["task"].id] = (x, y)

        for dep_id, task_id in self.links:
            if dep_id in pos and task_id in pos:
                self._arrow(c, pos[dep_id], pos[task_id], self.statuses_of(dep_id))

        mid = self.height - BOX_H / 2
        c.setStrokeColor(MUTED)
        c.setFillColor(MUTED)
        c.setDash(2, 2)
        if self.cont_in:
            c.line(2, mid, CONT_W - 6, mid)
            self._head(c, CONT_W - 2, mid, MUTED)
        if self.cont_out:
            x0 = CONT_W + len(self.columns) * (BOX_W + COL_GAP) - COL_GAP
            c.line(x0 + 2, mid, x0 + COL_GAP - 4, mid)
            self._head(c, x0 + COL_GAP, mid, MUTED)
            c.setFont("Helvetica-Oblique", 6.5)
            c.drawString(x0 + 3, mid - 10, "sigue")
        c.setDash()

    def statuses_of(self, task_id):
        for col in self.columns:
            for node in col:
                if "task" in node and node["task"].id == task_id:
                    return node["task"].status
        return "pendiente"

    def _box(self, c, x, y, node):
        task, ctx = node["task"], node["context"]
        st = self.statuses[task.status]
        overdue = task.overdue and not ctx
        color = "#9aa1b2" if ctx else OVERDUE if overdue else self.statuses[task.look]["color"]
        outlined = not ctx and not overdue and task.look in OUTLINED  # contorno de color y fondo blanco
        c.setFillColor(colors.HexColor("#f4f5f8") if ctx else colors.white if outlined else tint(color, 0.12))
        c.setStrokeColor(hex_color(color) if outlined or overdue else tint(color, 0.55))
        c.setLineWidth(1.5 if outlined or overdue else 0.8)
        if task.blocked and not ctx:
            c.setDash(3, 2)
        c.roundRect(x, y, BOX_W, BOX_H, 4, stroke=1, fill=1)
        c.setDash()
        c.setFillColor(hex_color(color))
        c.rect(x, y, 3.5, BOX_H, stroke=0, fill=1)

        # Línea 1: número, estado, bloqueo/contexto
        c.setFillColor(hex_color(color))
        c.circle(x + 11, y + BOX_H - 10, 2.6, stroke=0, fill=1)
        extra = " - contexto" if ctx else " - VENCIDA" if overdue else " - Nota nueva" if task.note_changed else " - Bloqueada" if task.blocked else ""
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Bold", 6.8)
        c.drawString(x + 17, y + BOX_H - 12.3, fit(f"#{task.id}  {st['label']}{extra}", "Helvetica-Bold", 6.8, BOX_W - 24))
        # Título (2 líneas máx.)
        c.setFillColor(MUTED if ctx else TEXT)
        c.setFont("Helvetica-Bold", 8.3)
        for i, line in enumerate(wrap_lines(task.title, "Helvetica-Bold", 8.3, BOX_W - 16, 2)):
            c.drawString(x + 9, y + BOX_H - 24 - i * 9.6, line)
        # Responsable
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        who = self.names.get(task.assigned_to_id, "")
        due = f" - {fmt_day(task.due_on)}" if task.due_on and not ctx else ""
        c.drawString(x + 9, y + 6, fit(f"Resp.: {who}{due}", "Helvetica", 7, BOX_W - 16))

    def _more(self, c, x, y, count):
        c.setStrokeColor(BORDER)
        c.setFillColor(colors.white)
        c.roundRect(x, y, BOX_W, BOX_H, 4, stroke=1, fill=1)
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Oblique", 8)
        c.drawCentredString(x + BOX_W / 2, y + BOX_H / 2 - 3, f"+{count} pasos más en esta etapa")

    def _head(self, c, x, y, color):
        c.setFillColor(color)
        p = c.beginPath()
        p.moveTo(x, y)
        p.lineTo(x - 5, y + 3)
        p.lineTo(x - 5, y - 3)
        p.close()
        c.drawPath(p, stroke=0, fill=1)

    def _arrow(self, c, a, b, dep_status):
        done = dep_status == "completada"
        color = hex_color(self.statuses["completada" if done else "pendiente"]["color"])
        x1, y1 = a[0] + BOX_W, a[1] + BOX_H / 2
        x2, y2 = b[0], b[1] + BOX_H / 2
        dx = max(10, (x2 - x1) / 2)
        c.setStrokeColor(color)
        c.setLineWidth(1.1)
        if not done:
            c.setDash(3, 2)
        c.bezier(x1, y1, x1 + dx, y1, x2 - dx, y2, x2 - 4, y2)
        c.setDash()
        self._head(c, x2, y2, color)


# --------------------------------------------------------------------------- documento

def build_pdf(*, company, viewer_name, is_admin, visible, processes_by_id, members_by_id,
              statuses, include_done, team_id, team_name, tz_name,
              state_name=None, state_match=None):
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # zona horaria inválida
        tz = ZoneInfo("America/Mexico_City")
    now = datetime.now(timezone.utc)
    names = {mid: m.display for mid, m in members_by_id.items()}

    base = ParagraphStyle("base", fontName="Helvetica", fontSize=8.5, leading=11, textColor=TEXT)
    small = ParagraphStyle("small", parent=base, fontSize=7.5, leading=9.5, textColor=MUTED)
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=17, leading=21, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=12.5, leading=16,
                        spaceBefore=10, spaceAfter=6)
    h3 = ParagraphStyle("h3", parent=base, fontName="Helvetica-Bold", fontSize=10.5, leading=13)
    cell = ParagraphStyle("cell", parent=base, fontSize=8, leading=10)
    cell_b = ParagraphStyle("cellb", parent=cell, fontName="Helvetica-Bold")

    own = [(t, ctx) for t, ctx in visible if not ctx]
    team_ids = None
    if team_id is not None:
        team_ids = {mid for mid, m in members_by_id.items() if m.team_id == team_id}

    def in_scope(task):
        return team_ids is None or task.assigned_to_id in team_ids

    include_done = include_done or state_match is not None  # el estado elegido manda sobre la casilla
    listed = [t for t, _ in own if in_scope(t) and (include_done or t.status != "completada")
              and (state_match is None or state_match(t))]

    story = [Paragraph(f"Maxitareas - Reporte de tareas - {para_text(company.name)}", h1)]
    scope = "todas las tareas de la empresa" if is_admin else "solo tareas donde participa o lo mencionan"
    filters = [f"Vista de: <b>{para_text(viewer_name)}</b> ({scope})",
               f"Generado: {fmt_dt(now, tz)}"]
    if team_id is not None:
        filters.append(f"Equipo: <b>{para_text(team_name)}</b>")
    if state_match is not None:
        filters.append(f"Solo: <b>{para_text(state_name)}</b>")
    else:
        filters.append("Incluye completadas" if include_done else f"Sin tareas en estado \"{para_text(statuses['completada']['label'])}\"")
    story.append(Paragraph(" - ".join(filters), small))
    story.append(Spacer(1, 8))

    # Resumen por estado
    counts = {k: sum(1 for t in listed if t.status == k) for k in statuses}
    summary = Table([[Paragraph(f"<b>{para_text(statuses[k]['label'])}</b><br/>{counts[k]}", cell) for k in statuses]
                     + [Paragraph(f"<b>Total</b><br/>{len(listed)}", cell)]],
                    colWidths=[min(120, FRAME_W / (len(statuses) + 1))] * (len(statuses) + 1))
    style = [("BOX", (0, 0), (-1, -1), 0.5, BORDER), ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
             ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
             ("LEFTPADDING", (0, 0), (-1, -1), 8)]
    for i, k in enumerate(statuses):
        style += [("BACKGROUND", (i, 0), (i, 0), colors.white if k in OUTLINED else tint(statuses[k]["color"], 0.14)),
                  ("LINEBEFORE", (i, 0), (i, 0), 3, hex_color(statuses[k]["color"]))]
    summary.setStyle(TableStyle(style))
    summary.hAlign = "LEFT"
    story.append(summary)

    # ---------------------------------------------------------------- 1. Procesos
    story.append(Paragraph("1. Procesos (vista lineal)", h2))
    groups = [g for g in build_groups(visible, processes_by_id)
              if any(not ctx for _, ctx in g["items"])
              and any(in_scope(t) for t, _ in g["items"])
              and (include_done or not g["done"])
              and (state_match is None or any(not ctx and state_match(t) for t, ctx in g["items"]))]
    if not groups:
        story.append(Paragraph("No hay procesos ni tareas ligadas por dependencias para mostrar.", small))

    per_row = max(1, int((FRAME_W - 2 * CONT_W + COL_GAP) // (BOX_W + COL_GAP)))
    for g in groups:
        items = g["items"]
        lv = levels(items)
        stages = {}
        for task, ctx in items:
            stages.setdefault(lv[task.id], []).append({"task": task, "context": ctx})
        cols = []
        for key in sorted(stages):
            col = stages[key]
            if len(col) > MAX_STACK:
                col = col[:MAX_STACK - 1] + [{"more": len(col) - (MAX_STACK - 1)}]
            cols.append(col)
        ids = {t.id for t, _ in items}
        links = [(d.id, t.id) for t, _ in items for d in t.depends_on if d.id in ids]

        done = sum(1 for t, _ in items if t.status == "completada")
        kind = "Proceso" if g["kind"] == "process" else "Cadena de tareas"
        meta = [kind]
        proc = g["process"]
        if proc is not None:
            if proc.template and proc.template.name != proc.name:
                meta.append(f"plantilla: {para_text(proc.template.name)}")
            meta.append(f"agregado por {para_text(proc.created_by.display if proc.created_by else company.name)}")
        meta.append(fmt_date(g["first"], tz))
        meta.append(f"{done} de {len(items)} en \"{para_text(statuses['completada']['label'])}\" ({round(100 * done / len(items))} %)")
        header = [Paragraph(para_text(g["name"]), h3), Paragraph(" - ".join(meta), small),
                  ProgressBar(done / len(items), statuses["completada"]["color"]), Spacer(1, 4)]

        rows = [cols[i:i + per_row] for i in range(0, len(cols), per_row)]
        flow = [FlowRow(r, links, statuses, names, cont_in=i > 0, cont_out=i < len(rows) - 1)
                for i, r in enumerate(rows)]
        story.append(CondPageBreak(BOX_H * 2))
        story.append(KeepTogether(header + flow[:1]))
        for f in flow[1:]:
            story += [Spacer(1, 10), f]
        story.append(Spacer(1, 14))

    # ---------------------------------------------------------------- 2. Tareas
    story.append(CondPageBreak(120))
    story.append(Paragraph("2. Tareas en orden de asignación", h2))
    if not listed:
        story.append(Paragraph("No hay tareas para mostrar.", small))
    else:
        head = ["#", "Asignada", "Término", "Tarea", "Responsable", "Asignó", "Proceso", "Depende de", "Estado"]
        data = [[Paragraph(f"<b>{h}</b>", cell) for h in head]]
        row_styles = []
        for i, t in enumerate(listed, start=1):
            st = statuses[t.status]
            title = f"<b>{para_text(t.title)}</b>"
            if t.description:
                title += f"<br/><font size=7 color='#6b7385'>{para_text(t.description[:400])}</font>"
            if t.tags:
                title += "<br/>" + " ".join(f"<font size=7 color='{tag.color}'><b>[{para_text(tag.name)}]</b></font>"
                                            for tag in t.tags)
            for n in t.notes[-5:]:
                author = para_text(n.by.display if n.by else company.name)
                title += (f"<br/><font size=7 color='#2249c7'><b>Nota de {author} ({fmt_dt(n.created_at, tz)}):</b> "
                          f"{para_text(n.text[:600])}</font>")
            last = t.reviews[-1] if t.reviews else None
            if last and last.comment:
                kind = {"devuelta": "Corrección de", "aprobada": "Aprobó"}.get(last.kind, "Al terminar,")
                title += (f"<br/><font size=7 color='#a04e00'><b>{kind} "
                          f"{para_text(last.by.display if last.by else company.name)}:</b> "
                          f"{para_text(last.comment[:600])}</font>")
            proc = processes_by_id.get(t.process_id)
            state = para_text(st["label"]) + ("<br/><font size=6.5>Bloqueada</font>" if t.blocked else "")
            if t.note_changed:
                state += "<br/><font size=6.5>Nota nueva</font>"
            if t.overdue:
                state += f"<br/><font size=7 color='{OVERDUE}'>VENCIDA</font>"
            elif t.late:
                state += f"<br/><font size=6.5 color='{OVERDUE}'>Terminada tarde</font>"
            data.append([
                Paragraph(str(t.id), cell),
                Paragraph(fmt_dt(t.created_at, tz), cell),
                Paragraph(fmt_day(t.due_on) or "-", cell),
                Paragraph(title, cell),
                Paragraph(para_text(names.get(t.assigned_to_id, "")), cell),
                Paragraph(para_text(t.created_by.display if t.created_by else company.name), cell),
                Paragraph(para_text(proc.name) if proc else "-", cell),
                Paragraph(", ".join(f"#{d.id}" for d in t.depends_on) or "-", cell),
                Paragraph(state, cell_b),
            ])
            look = OVERDUE if t.overdue else statuses[t.look]["color"]
            plain_box = t.look in OUTLINED and not t.overdue
            row_styles += [("BACKGROUND", (8, i), (8, i), colors.white if plain_box else tint(look, 0.16)),
                           ("LINEBEFORE", (8, i), (8, i), 3, hex_color(look))]
            if i % 2 == 0:
                row_styles.append(("BACKGROUND", (0, i), (7, i), colors.HexColor("#fafbfd")))
        table = Table(data, colWidths=[28, 66, 56, 196, 82, 76, 84, 52, 80], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f6")),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, MUTED),
            ("LINEBELOW", (0, 1), (-1, -1), 0.4, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ] + row_styles))
        story.append(table)

    return render_document(story, company.name, viewer_name, "Reporte de tareas", now, tz)


def render_document(story, company_name, author, title, now, tz) -> bytes:
    """Arma el documento con encabezado y número de página."""
    def on_page(c, doc):
        c.saveState()
        c.setFont("Helvetica-Bold", 8.5)
        c.setFillColor(TEXT)
        c.drawString(MARGIN_X, PAGE_H - 28, plain(company_name))
        c.setFont("Helvetica", 8)
        c.setFillColor(MUTED)
        c.drawRightString(PAGE_W - MARGIN_X, PAGE_H - 28, f"Maxitareas - {title} - {fmt_dt(now, tz)}")
        c.setStrokeColor(BORDER)
        c.line(MARGIN_X, PAGE_H - 34, PAGE_W - MARGIN_X, PAGE_H - 34)
        c.drawCentredString(PAGE_W / 2, 20, f"Página {doc.page}")
        c.restoreState()

    buf = BytesIO()
    doc = BaseDocTemplate(buf, pagesize=(PAGE_W, PAGE_H), title=plain(f"Maxitareas - {company_name}"),
                          author=plain(author), leftMargin=MARGIN_X, rightMargin=MARGIN_X,
                          topMargin=MARGIN_TOP, bottomMargin=MARGIN_BOTTOM)
    frame = Frame(MARGIN_X, MARGIN_BOTTOM, FRAME_W, PAGE_H - MARGIN_TOP - MARGIN_BOTTOM, id="f",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame], onPage=on_page)])
    doc.build(story)
    return buf.getvalue()


def build_report_pdf(report, tz_name) -> bytes:
    """Reporte de rendimiento (ver reportes.py)."""
    tz, now = ZoneInfo(tz_name), datetime.now(timezone.utc)
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=12, textColor=TEXT)
    small = ParagraphStyle("small", parent=base, fontSize=8, leading=10.5, textColor=MUTED)
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=17, leading=21, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=12.5, leading=16, spaceBefore=12, spaceAfter=6)
    big = ParagraphStyle("big", parent=base, fontName="Helvetica-Bold", fontSize=30, leading=34)

    def day(value):
        return fmt_day(datetime.fromisoformat(value).date()) if value else None

    def score(value):
        return "Sin calificación" if value is None else f"{value} / 100"

    def grid(rows, widths):
        table = Table([[Paragraph(f"<b>{h}</b>", small) for h in rows[0]]]
                      + [[Paragraph(para_text(v), base) for v in r] for r in rows[1:]], colWidths=widths, repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f6")),
                                   ("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDER), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        table.hAlign = "LEFT"
        return table

    start, end = day(report["start"]), day(report["end"])
    span = f"del {start} al {end}" if start and end else f"desde el {start}" if start else f"hasta el {end}" if end else "todas las fechas"
    story = [Paragraph(f"Reporte de rendimiento - {para_text(report['company']['name'])}", h1),
             Paragraph(f"Periodo: {span} - Generado: {fmt_dt(now, tz)}", small), Spacer(1, 10),
             Paragraph(score(report["score"]), big), Spacer(1, 4),
             Paragraph(f"<b>{report['on_time']}</b> a tiempo - <b>{report['late']}</b> fuera de tiempo "
                       f"({report['overdue']} sin completar) - {report['waiting']} en plazo o en revisión - "
                       f"{report['undated']} sin fecha de término", base), Spacer(1, 4),
             Paragraph("Calificación = 100 x a tiempo / (a tiempo + fuera de tiempo). Si la tarea pasa por revisión cuenta "
                       "el día en que se envió. No cuentan las tareas sin fecha de término ni las que siguen en plazo o en revisión.", small),
             Paragraph("Por persona", h2)]
    if report["members"]:
        story.append(grid([["Persona", "Equipo", "Calificación", "A tiempo", "Fuera de tiempo", "En plazo o revisión", "Sin fecha"]]
                          + [[f"{m['display']} ({m['name']})", m["team"] or "-", score(m["score"]), m["on_time"], m["late"],
                              m["waiting"], m["undated"]] for m in report["members"]], [190, 100, 100, 70, 90, 100, 70]))
    else:
        story.append(Paragraph("No hay tareas en este periodo.", small))
    story.append(Paragraph("Tareas fuera de tiempo", h2))
    if report["late_tasks"]:
        story.append(grid([["#", "Tarea", "Responsable", "Asignó", "Fecha de término", "Se terminó", "Días tarde"]]
                          + [[t["id"], t["title"], t["who"], t["by"], day(t["due_on"]),
                              fmt_date(datetime.fromisoformat(t["finished_at"]), tz) if t["finished_at"] else "Sin terminar", t["days"]]
                             for t in report["late_tasks"]], [36, 240, 110, 100, 84, 84, 66]))
    else:
        story.append(Paragraph("Ninguna.", small))
    return render_document(story, report["company"]["name"], "Maxitareas", "Reporte de rendimiento", now, tz)


def build_movement_pdf(m, company_name, tz_name) -> bytes:
    """Documento de un movimiento de almacén."""
    tz, now = ZoneInfo(tz_name), datetime.now(timezone.utc)
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=12, textColor=TEXT)
    small = ParagraphStyle("small", parent=base, fontSize=8, leading=10.5, textColor=MUTED)
    right = ParagraphStyle("right", parent=base, alignment=2)
    head = ParagraphStyle("head", parent=small, alignment=2)
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=17, leading=21, spaceAfter=4)

    def money(value):
        return f"${value:,.2f}"

    def amount(value):
        return f"{value:,.3f}".rstrip("0").rstrip(".")

    supplier = " - ".join(x for x in (m["supplier_code"], m["supplier_name"]) if x)
    facts = [("Fecha", fmt_day(datetime.fromisoformat(m["date"]).date())), ("Almacén", m["warehouse"]),
             ("Registró", f"{m['by']}, {fmt_dt(datetime.fromisoformat(m['created_at']), tz)}"), ("Proveedor", supplier),
             ("Pedido", f"#{m['order_folio']}" if m["order_folio"] else ""), ("Referencia", m["reference"]),
             ("Documento del proveedor", m["document"]), ("Caja", m["register"]), ("Observaciones", m["notes"])]
    story = [Paragraph(f"{para_text(m['label'])} {m['number']}", h1)]
    story += [Paragraph(f"<b>{label}:</b> {para_text(value)}", base) for label, value in facts if value]
    story.append(Spacer(1, 10))
    purchase = m["kind"] == "compra"
    titles = ["Clave", "Artículo", "Cantidad", "Unidad", "Costo", "Importe"] + (["IEPS %", "IVA %"] if purchase else []) + ["Existencia final"]
    rows = [[Paragraph(f"<b>{t}</b>", small if t in ("Clave", "Artículo", "Unidad") else head) for t in titles]]
    for i in m["items"]:
        unit = i["unit"] if i["factor"] == 1 else f"{i['unit']} x {amount(i['factor'])}"
        rows.append([Paragraph(para_text(i["sku"]), base), Paragraph(para_text(i["name"]), base),
                     Paragraph(amount(i["quantity"]), right), Paragraph(para_text(unit), base),
                     Paragraph(money(i["cost"]), right), Paragraph(money(i["amount"]), right)]
                    + ([Paragraph(amount(i["ieps_rate"]), right), Paragraph(amount(i["iva_rate"]), right)] if purchase else [])
                    + [Paragraph(amount(i["stock_after"]), right)])
    widths = [90, 192, 60, 70, 72, 78, 44, 42, 72] if purchase else [100, 248, 66, 78, 76, 80, 72]
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f6")),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDER), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [table, Spacer(1, 8)]
    if purchase:
        story.append(Paragraph(" - ".join(f"{label} {money(m[key])}" for label, key in (
            ("Subtotal", "subtotal"), ("Descuento", "discount"), ("IEPS", "ieps"), ("IVA", "iva"), ("FPGC", "fpgc"))), right))
    if m["total"]:
        story.append(Paragraph(f"<b>Total {money(m['total'])}</b>", ParagraphStyle("t", parent=right, fontSize=12, leading=16)))
    return render_document(story, company_name, m["by"], f"Documento {m['number']}", now, tz)
