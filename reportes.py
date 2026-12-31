"""Reporte de rendimiento por empresa: tareas a tiempo contra tareas fuera de tiempo.

Calificación = 100 x a tiempo / (a tiempo + fuera de tiempo), según la fecha de término:
  - A tiempo: aprobada, y la persona la terminó a más tardar ese día (si pasa por revisión cuenta
    el día en que la envió, no lo que tarde quien revisa).
  - Fuera de tiempo: se terminó después de su fecha, o ya venció y sigue sin terminarse.
  - No cuentan: las que no tienen fecha de término y las que todavía están en plazo o en revisión.
La cuenta maestra ve todas las empresas y decide quién más ve el reporte de cada una.
"""
from datetime import date

from flask import Response, abort, g, jsonify, render_template, request, session

from models import Company, Member, Task, db, iso, local_date
from pdf_export import build_report_pdf

MAX_LATE_ROWS = 300


def outcome(task):
    """"on_time", "late", "waiting" (en plazo o en revisión) o None si no tiene fecha de término."""
    if task.due_on is None:
        return None
    if task.late:
        return "late"
    return "on_time" if task.status == "completada" else "waiting"


def summarize(tasks) -> dict:
    counts = {"on_time": 0, "late": 0, "waiting": 0, "undated": 0}
    for task in tasks:
        counts[outcome(task) or "undated"] += 1
    counts["overdue"] = sum(1 for t in tasks if t.overdue)  # de las tardías, las que siguen abiertas
    rated = counts["on_time"] + counts["late"]
    counts["score"] = round(100 * counts["on_time"] / rated) if rated else None
    counts["total"] = len(tasks)
    return counts


def in_period(task, start, end) -> bool:
    """El periodo se compara con la fecha de término; sin ella, con el día en que se asignó."""
    day = task.due_on or local_date(task.created_at)
    return (start is None or day >= start) and (end is None or day <= end)


def company_report(company, start=None, end=None) -> dict:
    tasks = [t for t in Task.query.filter_by(company_id=company.id).all() if in_period(t, start, end)]
    by_member = {}
    for t in tasks:
        by_member.setdefault(t.assigned_to_id, []).append(t)
    members = []
    for m in Member.query.filter_by(company_id=company.id).order_by(Member.name):
        if m.id in by_member:
            members.append({"id": m.id, "name": m.name, "display": m.display, "color": m.color, "active": m.active,
                            "team": m.team.name if m.team else None, **summarize(by_member[m.id])})
    members.sort(key=lambda m: (m["score"] is None, -(m["score"] or 0), -m["on_time"], m["name"].lower()))
    late = sorted((t for t in tasks if t.late), key=lambda t: (t.status == "completada", t.due_on, t.id))
    today = local_date()
    return {
        "company": {"id": company.id, "name": company.name},
        "start": start.isoformat() if start else None, "end": end.isoformat() if end else None,
        **summarize(tasks), "members": members,
        "late_tasks": [{"id": t.id, "title": t.title, "who": t.assigned_to.display,
                        "by": t.created_by.display if t.created_by else company.name,
                        "due_on": t.due_on.isoformat(), "finished_at": iso(t.finished_at),
                        "days": ((local_date(t.finished_at) if t.finished_at else today) - t.due_on).days,
                        "open": t.status != "completada"} for t in late[:MAX_LATE_ROWS]],
    }


def register(app, core):
    def period():
        out = []
        for key in ("desde", "hasta"):
            raw = request.args.get(key)
            try:
                out.append(date.fromisoformat(raw) if raw else None)
            except ValueError:
                abort(400, "Las fechas del periodo no son válidas.")
        if out[0] and out[1] and out[0] > out[1]:
            abort(400, "La fecha inicial es posterior a la final.")
        return out

    def report_company():
        """Empresa del reporte. Con ?empresa=ID solo entra la cuenta maestra; sin él, quien ella autorizó."""
        if request.args.get("empresa"):
            if not session.get("master"):
                abort(403, "Solo la cuenta maestra puede ver el reporte de cualquier empresa.")
            return db.get_or_404(Company, core.to_int(request.args["empresa"]) or 0)
        if g.company and ((g.is_admin and g.company.report_admin) or (g.member and g.member.can_report)):
            return g.company
        abort(403, "No tienes permiso para ver el reporte. Lo decide la cuenta maestra.")

    @app.get("/reporte")
    @core.login_required
    def performance_report():
        if not ((g.is_admin and g.company.report_admin) or (g.member and g.member.can_report)):
            return core.deny("No tienes permiso para ver el reporte. Lo decide la cuenta maestra.", 403, "board")
        return render_template("report.html", company=g.company, me=g.member, master=False)

    @app.get("/maestra/reportes")
    @core.master_required
    def master_reports():
        return render_template("report.html", company=None, me=None, master=True)

    @app.get("/api/reporte")
    def api_report():
        return jsonify(company_report(report_company(), *period()))

    @app.get("/reporte.pdf")
    def report_pdf():
        company = report_company()
        pdf = build_report_pdf(company_report(company, *period()), core.DEFAULT_TZ)
        return Response(pdf, mimetype="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="rendimiento-{core.slugify(company.name)}-{local_date()}.pdf"'})

    @app.get("/api/maestra/reportes")
    @core.master_required
    def api_master_reports():
        """Comparativo: la calificación de cada empresa en el periodo."""
        start, end = period()
        rows = []
        for c in Company.query.order_by(Company.name):
            tasks = [t for t in Task.query.filter_by(company_id=c.id) if in_period(t, start, end)]
            rows.append({"id": c.id, "name": c.name, "active": c.active, **summarize(tasks)})
        rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["name"].lower()))
        return jsonify(rows)

    def viewers(company):
        return {"company": company.report_admin,
                "members": [{"id": m.id, "name": m.name, "display": m.display, "active": m.active,
                             "can_report": m.can_report}
                            for m in core.company_members(company.id) if m.active or m.can_report]}

    @app.get("/api/maestra/empresas/<int:company_id>/reporte-acceso")
    @core.master_required
    def api_report_viewers(company_id):
        return jsonify(viewers(db.get_or_404(Company, company_id)))

    @app.put("/api/maestra/empresas/<int:company_id>/reporte-acceso")
    @core.master_required
    def api_save_report_viewers(company_id):
        company = db.get_or_404(Company, company_id)
        data = core.payload()
        chosen = set(core.int_list(data.get("members") or []))
        company.report_admin = bool(data.get("company"))
        for m in company.members:
            m.can_report = m.id in chosen
        db.session.commit()
        return jsonify(viewers(company))
