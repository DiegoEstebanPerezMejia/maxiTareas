"""Pedidos: clientes, catálogo de productos, pedidos y su conexión con los procesos.

- El cliente entra por /clientes/login, ve el catálogo con su lista de precios y pide a mano o por CSV.
- La empresa administra productos, clientes, pedidos, permisos y la configuración en /empresa/pedidos.
- Los usuarios que la empresa elige pueden ver o editar pedidos; surtir descuenta del inventario.
- Un pedido puede generar un proceso preestablecido (automático o elegido por la empresa).
"""
import csv
import io
import json
import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import wraps
from zoneinfo import ZoneInfo

from flask import Response, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import and_, exists, false, func, or_
from sqlalchemy.orm import selectinload

from openpyxl import Workbook
from openpyxl.styles import Font

from csv_import import CsvError, parse_number, parse_order, parse_products
from inventario import (chunks, lock_company, next_folio, order_warehouse, page_of, record_movement,
                        search_products, stock_of, uploaded_file)
from models import (ORDER_STATUSES, PRICE_LISTS, PRODUCT_TEXTS, Customer, Member, Order, OrderItem,
                    OrderStage, OrderStageLog,
                    Process, ProcessTemplate, Product, Stock, StockMovementItem, Task, Warehouse, db, iso,
                    local_date, utcnow)
from ticket import build_ticket

MAX_ORDER_LINES = 1000
MAX_QUANTITY = Decimal(1000000)
CENT = Decimal("0.01")
PLAIN_PRICE = re.compile(r"(?:precio|price|lista|pvp|pv|p)?[ ._#-]*\d*")


def count_unattended(company) -> int:
    """Pedidos que esperan a la empresa: recibidos, sin proceso y sin cancelar."""
    return Order.query.filter_by(company_id=company.id, status="recibido", process_id=None, stage_id=None,
                                 cancelled_at=None).count()


def status_filter(status):
    """Condición SQL equivalente a Order.current_status."""
    if status == "cancelado":
        return Order.cancelled_at.isnot(None)
    # Un estado elegido a mano (en tránsito, entregado...) manda sobre el avance del proceso.
    closed = exists().where(OrderStage.id == Order.stage_id, OrderStage.closes.is_(True))
    by_stage = {"completado": closed, "en_proceso": and_(Order.stage_id.isnot(None), ~closed),
                "recibido": false()}[status]
    of_order = Task.process_id == Order.process_id
    has_tasks = exists().where(of_order)
    open_tasks = exists().where(of_order, Task.status != "completada")
    started = exists().where(of_order, Task.status != "pendiente")
    by_tasks = {"completado": ~open_tasks, "en_proceso": and_(open_tasks, started),
                "recibido": and_(open_tasks, ~started)}[status]
    return and_(Order.cancelled_at.is_(None),
                or_(by_stage, and_(Order.stage_id.is_(None),
                                   or_(and_(has_tasks, by_tasks), and_(~has_tasks, Order.status == status)))))


def register(app, core):
    """core = módulo principal: comparte validaciones, sesión y creación de procesos."""
    payload, clean, to_int = core.payload, core.clean, core.to_int
    admin_required = core.company_admin_required

    def customer_required(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if not g.customer:
                return core.deny("Inicia sesión como cliente.", endpoint="customer_login")
            return f(*a, **kw)
        return wrapper

    def order_access():
        """"editar", "ver" o None según la cuenta."""
        if g.is_admin:
            return "editar"
        return g.member.order_access if g.member and g.member.order_access in ("ver", "editar") else None

    def staff_required(level):
        """Cuenta de empresa o miembro con permiso de ver (o editar) pedidos."""
        def decorator(f):
            @wraps(f)
            def wrapper(*a, **kw):
                if not g.company or not (g.member or g.is_admin):
                    return core.deny("Inicia sesión.")
                access = order_access()
                if access is None or (level == "editar" and access != "editar"):
                    return core.deny("No tienes permiso para " + level + " pedidos.", 403, "board")
                return f(*a, **kw)
            return wrapper
        return decorator

    can_view, can_edit = staff_required("ver"), staff_required("editar")

    # ------------------------------------------------------------------ utilidades
    def save_order_config(**changes):
        g.company.order_config = json.dumps({**g.company.order_settings(), **changes}, ensure_ascii=False)

    def customer_catalog():
        """Productos que el cliente puede pedir: activos y con precio en su lista.
        Si no ve precios, se muestran todos los activos."""
        query = Product.query.filter(Product.company_id == g.company.id, Product.active.is_(True))
        return query if g.customer.hide_prices else query.filter(Product.price_column(g.customer.price_list) > 0)

    def customer_product(product):
        data = {"id": product.id, "sku": product.sku, "name": product.name}
        if not g.customer.hide_prices:
            data["price"] = float(product.price(g.customer.price_list))
        return data

    def quote(wanted):
        """wanted: {product_id: cantidad}. Precios siempre calculados en el servidor."""
        found = {}
        ids = list(wanted)
        for i in range(0, len(ids), 500):
            found.update({p.id: p for p in customer_catalog().filter(Product.id.in_(ids[i:i + 500]))})
        lines, total = [], Decimal(0)
        for pid, qty in wanted.items():
            product = found.get(pid)
            if product is None:
                continue
            price = product.price(g.customer.price_list) or Decimal(0)
            subtotal = (price * qty).quantize(CENT, ROUND_HALF_UP)
            total += subtotal
            lines.append({"product": product, "quantity": qty, "price": price, "subtotal": subtotal})
        return lines, total, [pid for pid in ids if pid not in found]

    def quote_payload(wanted):
        lines, total, missing = quote(wanted)
        rows = [{**customer_product(ln["product"]), "quantity": float(ln["quantity"])} for ln in lines]
        if g.customer.hide_prices:
            return {"lines": rows, "missing": missing}
        for row, ln in zip(rows, lines):
            row["subtotal"] = float(ln["subtotal"])
        return {"lines": rows, "total": str(total.quantize(CENT)), "missing": missing}

    def valid_quantity(raw):
        try:
            qty = parse_number(raw)
        except ValueError:
            abort(400, "Hay una cantidad que no es un número.")
        qty = qty.quantize(Decimal("0.001"), ROUND_HALF_UP) if qty else None
        if not qty or qty > MAX_QUANTITY:
            abort(400, "Las cantidades deben ser mayores a cero y menores a un millón.")
        return qty

    def wanted_from(data):
        items = data.get("items")
        if not isinstance(items, list):
            abort(400, "El pedido está vacío.")
        if len(items) > MAX_ORDER_LINES:
            abort(400, f"Un pedido puede tener hasta {MAX_ORDER_LINES} renglones.")
        wanted = {}
        for item in items:
            pid = to_int(item.get("product_id")) if isinstance(item, dict) else None
            if pid is None:
                abort(400, "Hay un renglón inválido en el pedido.")
            wanted[pid] = wanted.get(pid, Decimal(0)) + valid_quantity(item.get("quantity"))
        return wanted

    def order_query():
        return Order.query.filter(Order.company_id == g.company.id).options(
            selectinload(Order.customer), selectinload(Order.items),
            selectinload(Order.process).selectinload(Process.tasks))

    def order_summary(order):
        tasks = order.process.tasks if order.process else []
        data = {"id": order.id, "folio": order.folio, "status": order.current_status,
                "total": float(order.total), "created_at": iso(order.created_at), "notes": order.notes or "",
                "progress": {"done": sum(1 for t in tasks if t.status == "completada"),
                             "total": len(tasks)} if tasks else None}
        data["stage"] = order.stage.to_dict() if order.stage else None
        if g.customer and g.customer.hide_prices:
            data.pop("total")
        reviewed = [i for i in order.items if i.supplied is not None]
        data["supply"] = {"reviewed": len(reviewed), "lines": len(order.items),
                          "complete": sum(1 for i in reviewed if i.supplied >= i.quantity)}
        if order_access():
            data.update(customer=order.customer.name, process_error=order.process_error,
                        process={"id": order.process.id, "name": order.process.name,
                                 "show_in_timeline": order.process.show_in_timeline} if order.process else None)
        return data

    def supplied_lines(order):
        """[(renglón, importe)] de lo que sí se tuvo."""
        return [(i, (i.unit_price * i.supplied).quantize(CENT, ROUND_HALF_UP)) for i in order.items if i.supplied]

    # ------------------------------------------------------------------ proceso del pedido
    def process_name(pattern, order, template):
        today = datetime.now(ZoneInfo(core.DEFAULT_TZ)).strftime("%d/%m/%Y")
        name = pattern or "Pedido {folio} - {cliente}"
        for token, value in {"{folio}": str(order.folio), "{proceso}": template.name,
                             "{fecha}": today, "{cliente}": order.customer.name}.items():
            name = name.replace(token, value)
        return name.strip()[:150] or template.name

    def find_template(template_id):
        template = ProcessTemplate.query.filter_by(id=to_int(template_id), company_id=g.company.id).first()
        return template if template and template.steps else None

    def resolve_assignees(template, fallback_id, chosen=None):
        """Responsable de cada paso: el elegido, el sugerido o el responsable general de pedidos."""
        active = {m.id for m in Member.query.filter_by(company_id=g.company.id, active=True)}
        chosen = chosen if isinstance(chosen, dict) else {}
        result, missing = {}, []
        for step in template.steps:
            options = [to_int(chosen.get(str(step.id))), step.default_assignee_id, fallback_id]
            pick = next((i for i in options if i in active), None)
            if pick is None:
                missing.append(step.title)
            result[step.id] = pick
        return result, missing

    def missing_message(missing):
        return ("Falta responsable en: " + ", ".join(f"“{t}”" for t in missing)
                + ". Asígnalo en el proceso preestablecido o elige un responsable general.")

    def active_stages():
        return OrderStage.query.filter_by(active=True).order_by(OrderStage.position, OrderStage.id).all()

    def undated_message(undated):
        return core.missing_due_message(undated) + " Ponle un plazo en días a cada paso del proceso preestablecido."

    def attach_process(order, template, assignees, name, show_in_timeline, due):
        process, _ = core.instantiate_process(g.company, template, assignees, name,
                                              show_in_timeline=show_in_timeline, due=due)
        order.process = process
        order.process_error = None

    # ================================================================== acceso de clientes
    @app.route("/clientes/login", methods=["GET", "POST"])
    def customer_login():
        if request.method == "POST":
            username = clean(request.form.get("username"), 80).lower()
            keys = [f"ip:{request.remote_addr or '?'}", f"user:{username}"]
            if core.is_locked(keys):
                flash("Demasiados intentos fallidos. Espera 15 minutos e inténtalo de nuevo.", "error")
                return redirect(url_for("customer_login"))
            customer = Customer.query.filter_by(username=username).first()
            if customer and customer.check_password(request.form.get("password") or ""):
                core.clear_failures(keys[1:])
                if not customer.active or not customer.company.active:
                    flash("Tu cuenta no tiene acceso activo. Contacta a la empresa.", "error")
                    return redirect(url_for("customer_login"))
                core.reset_session()
                session.permanent = True
                session["company_id"] = customer.company_id
                session["customer_id"] = customer.id
                return redirect(url_for("customer_portal"))
            core.register_failure(keys)
            flash("Usuario o contraseña incorrectos.", "error")
            return redirect(url_for("customer_login"))
        return render_template("customer_login.html")

    @app.get("/pedidos")
    @customer_required
    def customer_portal():
        return render_template("customer_orders.html", company=g.company, customer=g.customer)

    def catalog_rows():
        priced = not g.customer.hide_prices
        yield ["clave", "articulo"] + (["precio"] if priced else []) + ["cantidad"]
        for p in customer_catalog().order_by(Product.name, Product.id):
            yield [p.sku, p.name] + ([p.price(g.customer.price_list)] if priced else []) + [""]

    @app.get("/pedidos/catalogo.xlsx")
    @customer_required
    def customer_catalog_xlsx():
        """Igual que el CSV, en Excel."""
        book = Workbook()
        sheet = book.active
        sheet.title = "Pedido"
        for row in catalog_rows():
            sheet.append(row)
            for cell in sheet[sheet.max_row][:2]:
                cell.data_type = "s"  # texto siempre: ni fórmulas ni claves convertidas en número
                cell.number_format = "@"
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.column_dimensions["A"].width, sheet.column_dimensions["B"].width = 18, 50
        sheet.freeze_panes = "A2"
        out = io.BytesIO()
        book.save(out)
        return Response(out.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="catalogo.xlsx"'})

    @app.get("/pedidos/catalogo.csv")
    @customer_required
    def customer_catalog_csv():
        """Catálogo con la columna "cantidad" vacía: se llena y se sube como pedido."""
        out = io.StringIO()
        writer = csv.writer(out)
        for row in catalog_rows():
            # Un nombre que empieza como fórmula no debe ejecutarse al abrirlo en Excel.
            row[1] = "'" + row[1] if row[1][0] in "=+-@" else row[1]
            writer.writerow([f"{c.normalize():f}" if isinstance(c, Decimal) else c for c in row])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="catalogo.csv"'})

    # ================================================================== API del cliente
    @app.get("/api/cliente/productos")
    @customer_required
    def api_customer_products():
        query = search_products(customer_catalog(), request.args.get("q")).order_by(Product.name, Product.id)
        return page_of(query, lambda rows: [customer_product(p) for p in rows])

    @app.post("/api/cliente/cotizar")
    @customer_required
    def api_customer_quote():
        return jsonify(quote_payload(wanted_from(payload())))

    @app.post("/api/cliente/pedidos/csv")
    @customer_required
    def api_customer_order_csv():
        """Lee el archivo y devuelve los renglones para revisarlos; no crea el pedido."""
        try:
            rows, errors = parse_order(uploaded_file())
        except CsvError as exc:
            abort(400, str(exc))
        by_key = {}
        keys = [r["sku"].upper() for r in rows]
        for i in range(0, len(keys), 500):
            by_key.update({p.sku_key: p for p in customer_catalog().filter(Product.sku_key.in_(keys[i:i + 500]))})
        wanted = {}
        for row in rows:
            product = by_key.get(row["sku"].upper())
            qty = row["quantity"].quantize(Decimal("0.001"), ROUND_HALF_UP)
            if product is None:
                errors.append({"line": row["line"], "error": f"la clave {row['sku'][:60]} no está en tu catálogo"})
            elif not 0 < qty <= MAX_QUANTITY:
                errors.append({"line": row["line"], "error": "la cantidad está fuera de rango"})
            else:
                wanted[product.id] = qty
        if len(wanted) > MAX_ORDER_LINES:
            abort(400, f"Un pedido puede tener hasta {MAX_ORDER_LINES} renglones.")
        errors.sort(key=lambda e: e["line"])
        return jsonify(**quote_payload(wanted), errors=errors[:100], error_count=len(errors))

    @app.get("/api/cliente/pedidos")
    @customer_required
    def api_customer_orders():
        return page_of(order_query().filter(Order.customer_id == g.customer.id)
                       .order_by(Order.folio.desc()), lambda rows: [order_summary(o) for o in rows])

    @app.post("/api/cliente/pedidos")
    @customer_required
    def api_customer_create_order():
        data = payload()
        lines, total, missing = quote(wanted_from(data))
        if missing:
            abort(409, "Algún producto ya no está disponible. Revisa tu pedido y vuelve a enviarlo.")
        if not lines:
            abort(400, "El pedido está vacío.")
        if not g.customer.hide_prices and data.get("expected_total") is not None and str(data["expected_total"]) != str(total.quantize(CENT)):
            abort(409, "Los precios cambiaron. Revisa el nuevo total y vuelve a enviarlo.")

        # Se bloquea la empresa para que dos pedidos simultáneos no tomen el mismo folio.
        lock_company(g.company.id)
        order = Order(company_id=g.company.id, customer=g.customer, folio=next_folio(Order, g.company.id), total=total,
                      notes=clean(data.get("notes"), 2000))
        for i, ln in enumerate(lines):
            order.items.append(OrderItem(position=i, product_id=ln["product"].id, sku=ln["product"].sku,
                                         name=ln["product"].name, quantity=ln["quantity"],
                                         unit_price=ln["price"], subtotal=ln["subtotal"]))
        db.session.add(order)

        # Proceso automático. Si no se puede crear, el pedido se guarda igual y la empresa ve el motivo.
        cfg = g.company.order_settings()
        if cfg["auto_process"]:
            template = find_template(cfg["template_id"])
            if template is None:
                order.process_error = "El proceso configurado para los pedidos ya no existe. Elige otro en Configuración."
            else:
                assignees, without = resolve_assignees(template, cfg["fallback_assignee_id"])
                due, undated = core.step_due_dates(g.company, template)
                if without or undated:
                    order.process_error = missing_message(without) if without else undated_message(undated)
                else:
                    attach_process(order, template, assignees, process_name(cfg["process_name"], order, template),
                                   cfg["show_in_timeline"], due)
        db.session.commit()
        return jsonify(order_summary(order)), 201

    # ================================================================== detalle (cliente, empresa y miembros)
    @app.get("/api/pedidos/<int:order_id>")
    def api_order_detail(order_id):
        if not g.company or not (g.customer or g.member or g.is_admin):
            return core.deny("Inicia sesión.")
        order = order_query().filter(Order.id == order_id).first_or_404()
        if g.customer and order.customer_id != g.customer.id:
            abort(404)
        access = order_access()
        if g.member and not access:  # sin permiso de pedidos, solo si participa en su proceso
            own = {t.id for t, context in core.visible_tasks(g.company, g.member) if not context}
            if not order.process or not any(t.id in own for t in order.process.tasks):
                abort(404)
        priced = bool(access) or (g.customer is not None and not g.customer.hide_prices)
        data = order_summary(order)
        data["customer"] = order.customer.name
        stages = active_stages()
        if order.stage and order.stage not in stages:  # estado retirado por la cuenta maestra
            stages = sorted(stages + [order.stage], key=lambda s: (s.position, s.id))
        data["stages"] = [s.to_dict() for s in stages]
        data["stage_log"] = [{"stage_id": e.stage_id, "at": iso(e.created_at),
                              **({"by": e.by.display if e.by else g.company.name} if access else {})}
                             for e in order.stage_log]
        stock = stock_of([i.product_id for i in order.items if i.product_id],
                         order_warehouse(g.company).id) if access else {}
        data["items"] = []
        for i in order.items:
            row = {"id": i.id, "sku": i.sku, "name": i.name, "quantity": float(i.quantity),
                   "supplied": None if i.supplied is None else float(i.supplied)}
            if priced:
                row.update(price=float(i.unit_price), subtotal=float(i.subtotal))
            if access:
                row["stock"] = float(stock.get(i.product_id, 0)) if i.product_id else None
            data["items"].append(row)
        if priced:
            data["supplied_total"] = float(sum(amount for _, amount in supplied_lines(order)))
        else:
            data.pop("total", None)  # el equipo sin permiso ve qué surtir, no los precios
        if access:
            data["require_due"], data["today"] = g.company.require_due, local_date().isoformat()
            data["can_edit"] = access == "editar" and not order.cancelled_at
            data["ticket_prices"] = not order.customer.hide_prices
            task = db.session.get(Task, order.purchase_task_id) if order.purchase_task_id else None
            data["purchase_task"] = {"id": task.id, "who": task.assigned_to.display} if task else None
            data["buyers"] = [{"id": m.id, "name": m.display} for m in core.company_members(g.company.id)
                              if m.active and m.can_purchase] if data["can_edit"] else []
        db.session.commit()  # el almacén inicial se crea la primera vez
        return jsonify(data)

    # ================================================================== panel de la empresa
    @app.context_processor
    def inject_access():
        """Permisos del usuario actual, para mostrar solo los accesos que puede usar."""
        member = getattr(g, "member", None)
        admin = getattr(g, "is_admin", False)
        return {"access": {"admin": admin, "orders": order_access() if member or admin else None,
                           "inventory": bool(admin or (member and (member.can_purchase or member.can_adjust))),
                           "documents": bool(admin or (member and member.can_documents)),
                           "report": bool((admin and g.company.report_admin) or (member and member.can_report))}}

    @app.get("/empresa/pedidos")
    def company_orders():
        if not g.company or not (order_access() or (g.member and (
                g.member.can_purchase or g.member.can_adjust or g.member.can_documents))):
            return core.deny("No tienes permiso para ver pedidos.", 403, "board" if g.member else "login")
        return render_template("company_orders.html", company=g.company, me=g.member, max_prices=PRICE_LISTS)

    @app.get("/api/empresa/pedidos")
    @can_view
    def api_company_orders():
        query = order_query()
        status = request.args.get("estado")
        if status in ORDER_STATUSES + ("cancelado",):
            query = query.filter(status_filter(status))
        elif status and status.startswith("etapa:"):
            query = query.filter(Order.stage_id == (to_int(status[6:]) or 0), Order.cancelled_at.is_(None))
        q = clean(request.args.get("q"), 100)
        if q:
            match = Order.customer.has(Customer.name.icontains(q, autoescape=True))
            folio = to_int(q.lstrip("#"))
            if folio is not None and 0 < folio < 2**31:
                match = or_(match, Order.folio == folio)
            query = query.filter(match)
        return page_of(query.order_by(Order.folio.desc()), lambda rows: [order_summary(o) for o in rows])

    def company_order(order_id):
        return order_query().filter(Order.id == order_id).first_or_404()

    @app.patch("/api/empresa/pedidos/<int:order_id>")
    @can_edit
    def api_company_update_order(order_id):
        order = company_order(order_id)
        data = payload()
        if order.cancelled_at:
            abort(409, "El pedido está cancelado.")
        if "stage_id" in data:  # en preparación, en tránsito...; None = recibido (o lo que diga su proceso)
            stage = db.session.get(OrderStage, to_int(data["stage_id"])) if data["stage_id"] else None
            if data["stage_id"] and (stage is None or not (stage.active or stage.id == order.stage_id)):
                abort(400, "Ese estado del pedido ya no existe. Actualiza la página.")
            if stage is not order.stage:
                order.stage = stage
                order.status = "recibido"
                order.stage_log.append(OrderStageLog(stage_id=stage.id if stage else None,
                                                     by_id=g.member.id if g.member else None))
        if "status" in data:
            if data["status"] not in ORDER_STATUSES:
                abort(400, "Estado inválido.")
            if order.process and order.process.tasks:
                abort(409, "El estado de este pedido se calcula con las tareas de su proceso.")
            order.status = data["status"]
            order.stage = None
        if "show_in_timeline" in data:
            if not order.process:
                abort(400, "El pedido no tiene proceso.")
            order.process.show_in_timeline = bool(data["show_in_timeline"])
        db.session.commit()
        return jsonify(order_summary(order))

    @app.post("/api/empresa/pedidos/<int:order_id>/cancelar")
    @can_edit
    def api_company_cancel_order(order_id):
        """Cancela el pedido y elimina las tareas de su proceso que no se hayan completado."""
        order = company_order(order_id)
        if order.cancelled_at:
            abort(409, "El pedido ya está cancelado.")
        lock_company(g.company.id)
        move_supply(order, {i.id: Decimal(0) for i in order.items})  # lo surtido regresa al inventario
        order.cancelled_at = utcnow()
        process = order.process
        if process:
            if any(t.status == "completada" for t in process.tasks):  # se conserva lo ya hecho
                for task in [t for t in process.tasks if t.status != "completada"]:
                    db.session.delete(task)
            else:
                core.remove_process(process)
        db.session.commit()
        return jsonify(order_summary(company_order(order_id)))

    @app.post("/api/empresa/pedidos/<int:order_id>/proceso")
    @can_edit
    def api_company_order_process(order_id):
        order = company_order(order_id)
        data = payload()
        if order.cancelled_at:
            abort(409, "El pedido está cancelado.")
        if order.process:
            abort(409, "El pedido ya tiene un proceso. Quítalo primero.")
        template = find_template(data.get("template_id"))
        if template is None:
            abort(400, "Elige un proceso preestablecido.")
        cfg = g.company.order_settings()
        assignees, without = resolve_assignees(template, cfg["fallback_assignee_id"], data.get("assignees"))
        if without:
            abort(400, missing_message(without))
        due, undated = core.step_due_dates(g.company, template, data.get("due_dates"))
        if undated:
            abort(400, core.missing_due_message(undated))
        attach_process(order, template, assignees,
                       process_name(clean(data.get("name"), 150) or cfg["process_name"], order, template),
                       bool(data.get("show_in_timeline", cfg["show_in_timeline"])), due)
        db.session.commit()
        return jsonify(order_summary(order)), 201

    @app.delete("/api/empresa/pedidos/<int:order_id>/proceso")
    @can_edit
    def api_company_order_remove_process(order_id):
        order = company_order(order_id)
        if not order.process:
            abort(400, "El pedido no tiene proceso.")
        core.remove_process(order.process)
        db.session.commit()
        return jsonify(order_summary(company_order(order_id)))

    # ------------------------------------------------------------------ surtido
    def move_supply(order, targets):
        """Lleva el inventario de cada renglón a la cantidad indicada, moviendo solo la diferencia."""
        out, back = [], []
        for item in order.items:
            delta = targets.get(item.id, item.stock_taken) - item.stock_taken
            product = db.session.get(Product, item.product_id) if delta and item.product_id else None
            if product is None:
                continue
            (out if delta > 0 else back).append({"product": product, "quantity": abs(delta), "cost": product.cost or Decimal(0)})
            item.stock_taken += delta
        if not out and not back:
            return
        warehouse = db.session.get(Warehouse, order.warehouse_id) if order.warehouse_id else None
        warehouse = warehouse or order_warehouse(g.company)
        order.warehouse_id = warehouse.id
        for kind, lines in (("pedido", out), ("devolucion", back)):
            if lines:
                record_movement(core, kind, warehouse, lines, order_id=order.id)
                db.session.flush()

    @app.put("/api/empresa/pedidos/<int:order_id>/surtido")
    @can_edit
    def api_supply_order(order_id):
        """items: [{id, supplied}]: lo que se tuvo de cada producto; null = sin revisar."""
        lock_company(g.company.id)
        order = company_order(order_id)
        if order.cancelled_at:
            abort(409, "El pedido está cancelado.")
        raw = payload().get("items")
        if not isinstance(raw, list):
            abort(400, "Faltan los productos.")
        items = {i.id: i for i in order.items}
        targets = {}
        for entry in raw:
            item = items.get(to_int(entry.get("id"))) if isinstance(entry, dict) else None
            if item is None:
                abort(400, "Un producto no es de este pedido.")
            value = entry.get("supplied")
            if value is not None:
                try:
                    value = (parse_number(value) or Decimal(0)).quantize(Decimal("0.001"), ROUND_HALF_UP)
                except ValueError:
                    abort(400, f"La cantidad de {item.sku} no es un número.")
                if value > item.quantity:
                    abort(400, f"De {item.sku} se pidieron {item.quantity.normalize():f}; no puedes surtir más.")
            item.supplied = value
            targets[item.id] = value or Decimal(0)
        if g.company.order_settings()["deduct_stock"]:
            move_supply(order, targets)
        db.session.commit()
        return api_order_detail(order_id)

    @app.post("/api/empresa/pedidos/<int:order_id>/faltantes")
    @can_edit
    def api_order_missing(order_id):
        """Crea una tarea para que un comprador consiga lo que no se tuvo."""
        order = company_order(order_id)
        if order.cancelled_at:
            abort(409, "El pedido está cancelado.")
        if order.purchase_task_id and db.session.get(Task, order.purchase_task_id):
            abort(409, "Ya hay una tarea para comprar los faltantes de este pedido.")
        data = payload()
        buyer = Member.query.filter_by(id=to_int(data.get("assigned_to")), company_id=g.company.id,
                                       active=True, can_purchase=True).first()
        if buyer is None:
            abort(400, "Elige a un usuario con permiso de compras.")
        missing = [i for i in order.items if i.supplied is not None and i.supplied < i.quantity]
        if not missing:
            abort(400, "No hay faltantes registrados en este pedido.")
        task = Task(company_id=g.company.id, assigned_to_id=buyer.id, created_by_id=g.member.id if g.member else None,
                    due_on=core.parse_due(data.get("due_on"), g.company),
                    title=f"Comprar faltantes del pedido #{order.folio}",
                    description="\n".join(f"{(i.quantity - i.supplied).normalize():f} x {i.sku} {i.name}" for i in missing))
        db.session.add(task)
        db.session.flush()
        order.purchase_task_id = task.id
        db.session.commit()
        return jsonify(task_id=task.id, who=buyer.display), 201

    @app.get("/empresa/pedidos/<int:order_id>/ticket.pdf")
    @can_view
    def order_ticket(order_id):
        order = company_order(order_id)
        lines = supplied_lines(order)
        if not lines:
            abort(404, "Primero registra qué productos se tuvieron.")
        pdf = build_ticket(company=g.company, order=order, lines=lines, show_prices=not order.customer.hide_prices,
                           tz_name=core.DEFAULT_TZ)
        return Response(pdf, mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="ticket-pedido-{order.folio}.pdf"'})

    # ------------------------------------------------------------------ usuarios con acceso
    @app.patch("/api/empresa/permisos/<int:member_id>")
    @admin_required
    def api_member_access(member_id):
        member = Member.query.filter_by(id=member_id, company_id=g.company.id).first_or_404()
        data = payload()
        if "order_access" in data:
            if data["order_access"] not in ("no", "ver", "editar"):
                abort(400, "Permiso inválido.")
            member.order_access = data["order_access"]
        for key in ("can_purchase", "can_adjust", "can_documents"):
            if key in data:
                setattr(member, key, bool(data[key]))
        db.session.commit()
        return jsonify(member.to_dict(include_login=True))

    # ------------------------------------------------------------------ configuración
    def order_config_payload():
        templates = (ProcessTemplate.query.filter_by(company_id=g.company.id)
                     .order_by(ProcessTemplate.name).all())
        cfg = g.company.order_settings()
        warning = None
        if cfg["auto_process"]:
            template = find_template(cfg["template_id"])
            if template is None:
                warning = "El proceso configurado ya no existe. Elige otro."
            else:
                without = resolve_assignees(template, cfg["fallback_assignee_id"])[1]
                undated = core.step_due_dates(g.company, template)[1]
                warning = missing_message(without) if without else undated_message(undated) if undated else None
        return {"config": cfg, "warning": warning, "stages": [s.to_dict() for s in active_stages()],
                "require_due": g.company.require_due, "today": local_date().isoformat(),
                "templates": [t.to_dict() for t in templates if t.steps],
                "members": [m.to_dict() for m in core.company_members(g.company.id) if m.active],
                "warehouses": [w.to_dict() for w in Warehouse.query.filter_by(company_id=g.company.id, active=True)
                               .order_by(Warehouse.id)]}

    @app.get("/api/empresa/pedidos/config")
    @can_view
    def api_order_config():
        return jsonify(order_config_payload())

    @app.patch("/api/empresa/pedidos/config")
    @admin_required
    def api_update_order_config():
        data = payload()
        cfg = g.company.order_settings()
        if "template_id" in data:
            template = find_template(data["template_id"]) if data["template_id"] else None
            if data["template_id"] and template is None:
                abort(400, "Ese proceso preestablecido no existe.")
            cfg["template_id"] = template.id if template else None
        if "fallback_assignee_id" in data:
            mid = to_int(data["fallback_assignee_id"])
            if mid and not Member.query.filter_by(id=mid, company_id=g.company.id, active=True).first():
                abort(400, "El responsable elegido no existe o está inactivo.")
            cfg["fallback_assignee_id"] = mid or None
        if "process_name" in data:
            cfg["process_name"] = clean(data["process_name"], 150)
            if not cfg["process_name"]:
                abort(400, "Escribe el nombre que tendrá el proceso de cada pedido.")
        if "price_count" in data:
            count = to_int(data["price_count"])
            highest = db.session.query(func.max(Customer.price_list)).filter_by(company_id=g.company.id).scalar() or 1
            if count is None or not 1 <= count <= PRICE_LISTS:
                abort(400, f"Puedes manejar de 1 a {PRICE_LISTS} precios.")
            if count < highest:
                abort(400, f"Hay clientes con el Precio {highest}. Cámbialos antes de manejar solo {count}.")
            cfg["price_count"] = count
        if isinstance(data.get("price_names"), dict):
            cfg["price_names"] = {str(n): clean(data["price_names"].get(str(n)), 40) for n in range(1, PRICE_LISTS + 1)
                                  if clean(data["price_names"].get(str(n)), 40)}
        if "warehouse_id" in data:
            wid = to_int(data["warehouse_id"])
            if wid and not Warehouse.query.filter_by(id=wid, company_id=g.company.id, active=True).first():
                abort(400, "El almacén elegido no existe.")
            cfg["warehouse_id"] = wid or None
        for key in ("auto_process", "show_in_timeline", "deduct_stock"):
            if key in data:
                cfg[key] = bool(data[key])
        if cfg["auto_process"] and not cfg["template_id"]:
            abort(400, "Para crear el proceso automáticamente, elige un proceso preestablecido.")
        g.company.order_config = json.dumps(cfg, ensure_ascii=False)
        db.session.commit()
        return jsonify(order_config_payload())

    # ------------------------------------------------------------------ productos
    def price_count() -> int:
        return g.company.order_settings()["price_count"]

    def found_products(q):
        return search_products(Product.query.filter_by(company_id=g.company.id), q)

    def product_fields(data, product=None):
        sku = clean(data.get("sku"), 60)
        name = clean(data.get("name"), 250)
        if not sku or not name:
            abort(400, "La clave y el artículo son obligatorios.")
        raw = data.get("prices")
        if not isinstance(raw, list) or not len(raw) <= PRICE_LISTS:
            abort(400, f"Se esperan hasta {PRICE_LISTS} precios.")

        def amount(value, label):
            try:
                return parse_number(value)
            except ValueError as exc:
                abort(400, f"{label} {exc}.")
        values = {f"price{i}": amount(value, f"El precio {i}") for i, value in enumerate(raw, start=1)}
        if "cost" in data:
            values["cost"] = amount(data["cost"], "El costo")
        values.update({f: clean(data[f], 120) or None for f in PRODUCT_TEXTS if f in data})
        if clean(data.get("unit"), 20):
            values["unit"] = clean(data["unit"], 20).upper()
        repeated = Product.query.filter_by(company_id=g.company.id, sku_key=sku.upper()).first()
        if repeated and (product is None or repeated.id != product.id):
            abort(400, f"La clave {sku} ya existe ({repeated.name}).")
        return {**values, "sku": sku, "sku_key": sku.upper(), "name": name}

    @app.get("/api/empresa/productos")
    @admin_required
    def api_products():
        return page_of(found_products(request.args.get("q")).order_by(Product.name, Product.id),
                       lambda rows: [p.to_dict(price_count()) for p in rows])

    @app.post("/api/empresa/productos")
    @admin_required
    def api_create_product():
        product = Product(company_id=g.company.id, **product_fields(payload()))
        db.session.add(product)
        db.session.commit()
        return jsonify(product.to_dict(price_count())), 201

    @app.patch("/api/empresa/productos/<int:product_id>")
    @admin_required
    def api_update_product(product_id):
        product = Product.query.filter_by(id=product_id, company_id=g.company.id).first_or_404()
        data = payload()
        if {"sku", "name", "prices"} & data.keys():
            for field, value in product_fields(data, product).items():
                setattr(product, field, value)
        if "active" in data:
            product.active = bool(data["active"])
        db.session.commit()
        return jsonify(product.to_dict(price_count()))

    @app.post("/api/empresa/productos/archivo")
    @admin_required
    def api_import_products():
        """Excel o CSV. Sin confirmar=1 solo informa qué pasaría. "columnas" (JSON) corrige lo detectado.
        Las claves existentes se actualizan solo en los datos que trae el archivo."""
        try:
            mapping = json.loads(request.form["columnas"]) if request.form.get("columnas") else None
            if mapping is not None and not isinstance(mapping, dict):
                raise ValueError
        except ValueError:
            abort(400, "Las columnas indicadas no son válidas.")
        try:
            columns, rows, errors = parse_products(uploaded_file(), PRICE_LISTS, mapping)
        except CsvError as exc:
            abort(400, str(exc))
        existing = {p.sku_key: p for p in Product.query.filter_by(company_id=g.company.id)}
        ready, created = [], 0
        for row in rows:
            product = existing.get(row["values"]["sku"].upper())
            if product is None and "name" not in row["values"]:
                errors.append({"line": row["line"], "error": f"{row['values']['sku']} es nuevo y falta la columna del artículo"})
                continue
            created += product is None
            ready.append((product, row["values"]))
        errors.sort(key=lambda e: e["line"])
        numbers = {int(c["field"][5:]): c["header"] for c in columns if c["field"].startswith("price")}
        cfg = g.company.order_settings()
        highest = db.session.query(func.max(Customer.price_list)).filter_by(company_id=g.company.id).scalar() or 1
        # Con el catálogo vacío se manejan los precios del archivo; si no, se amplía cuando trae más.
        count = max([highest, *numbers] + ([cfg["price_count"]] if existing or not numbers else []))
        confirmed = request.form.get("confirmar") == "1"
        if confirmed and ready:
            for product, values in ready:
                if product is None:
                    product = Product(company_id=g.company.id, active=True)
                    db.session.add(product)
                for field, value in values.items():
                    if field == "unit":
                        value = value.upper() or product.unit or "PZA"
                    setattr(product, field, value if value != "" else None)
                product.sku_key = values["sku"].upper()
            names = dict(cfg["price_names"])
            for n, header in numbers.items():  # "Mayoreo" se conserva; "precio 3" no aporta un nombre
                if header and not PLAIN_PRICE.fullmatch(header.strip().lower()):
                    names[str(n)] = header[:40]
            save_order_config(price_count=count, price_names=names)
            db.session.commit()
        return jsonify(imported=confirmed, created=created, updated=len(ready) - created, columns=columns,
                       price_count=count, errors=errors[:100], error_count=len(errors))

    @app.post("/api/empresa/productos/eliminar")
    @admin_required
    def api_delete_products():
        """{ids: [...]} o {all: true, q, expected}: expected evita borrar más de lo confirmado."""
        data = payload()
        if data.get("all") is True:
            query = found_products(clean(data.get("q"), 100))
            ids = [pid for (pid,) in query.with_entities(Product.id)]
            if data.get("expected") != len(ids):
                abort(409, f"Ahora son {len(ids)} productos. Revisa y confirma de nuevo.")
        else:
            wanted = core.int_list(data.get("ids") or [])
            ids = [pid for part in chunks(wanted) for (pid,) in Product.query.filter(
                Product.company_id == g.company.id, Product.id.in_(part)).with_entities(Product.id)]
        if not ids:
            abort(400, "No hay productos que eliminar.")
        lock_company(g.company.id)
        for part in chunks(ids):  # pedidos y movimientos conservan clave, artículo y precio
            for model in (OrderItem, StockMovementItem):
                model.query.filter(model.product_id.in_(part)).update({"product_id": None}, synchronize_session=False)
            Stock.query.filter(Stock.product_id.in_(part)).delete(synchronize_session=False)
            Product.query.filter(Product.id.in_(part)).delete(synchronize_session=False)
        db.session.commit()
        return jsonify(deleted=len(ids))

    # ------------------------------------------------------------------ clientes
    def valid_price_list(raw):
        number = to_int(raw)
        if number is None or not 1 <= number <= price_count():
            abort(400, f"La lista de precios debe ser del 1 al {price_count()}.")
        return number

    @app.get("/api/empresa/clientes")
    @admin_required
    def api_customers():
        counts = dict(db.session.query(Order.customer_id, func.count(Order.id))
                      .filter(Order.company_id == g.company.id).group_by(Order.customer_id).all())
        customers = Customer.query.filter_by(company_id=g.company.id).order_by(Customer.name).all()
        return jsonify([{**c.to_dict(), "orders": counts.get(c.id, 0)} for c in customers])

    @app.post("/api/empresa/clientes")
    @admin_required
    def api_create_customer():
        data = payload()
        name = clean(data.get("name"), 150)
        if not name:
            abort(400, "Escribe el nombre del cliente.")
        customer = Customer(company_id=g.company.id, name=name, username=core.validate_username(data.get("username")),
                            price_list=valid_price_list(data.get("price_list", 1)),
                            hide_prices=g.company.order_settings()["hide_prices"])
        customer.set_password(core.validate_password(data.get("password")))
        db.session.add(customer)
        db.session.commit()
        return jsonify(customer.to_dict()), 201

    @app.post("/api/empresa/clientes/precios")
    @admin_required
    def api_customers_prices():
        """Oculta o muestra los precios a todos los clientes, y a los que se agreguen después."""
        hide = bool(payload().get("hide"))
        Customer.query.filter_by(company_id=g.company.id).update({"hide_prices": hide})
        save_order_config(hide_prices=hide)
        db.session.commit()
        return jsonify(hide_prices=hide)

    @app.patch("/api/empresa/clientes/<int:customer_id>")
    @admin_required
    def api_update_customer(customer_id):
        customer = Customer.query.filter_by(id=customer_id, company_id=g.company.id).first_or_404()
        data = payload()
        if "name" in data:
            customer.name = clean(data["name"], 150) or customer.name
        if "username" in data:
            with db.session.no_autoflush:
                customer.username = core.validate_username(data["username"], exclude_customer_id=customer.id)
        if "price_list" in data:
            customer.price_list = valid_price_list(data["price_list"])
        if data.get("password"):
            customer.set_password(core.validate_password(data["password"]))
        for key in ("active", "hide_prices"):
            if key in data:
                setattr(customer, key, bool(data[key]))
        db.session.commit()
        return jsonify(customer.to_dict())
