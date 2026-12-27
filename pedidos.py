"""Pedidos: clientes, catálogo de productos, pedidos y su conexión con los procesos.

- El cliente entra por /clientes/login, ve el catálogo con su lista de precios y pide a mano o por CSV.
- La empresa administra productos, clientes, pedidos y la configuración en /empresa/pedidos.
- Un pedido puede generar un proceso preestablecido (automático o elegido por la empresa).
"""
import csv
import io
import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import wraps
from zoneinfo import ZoneInfo

from flask import Response, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import selectinload

from csv_import import CsvError, parse_number, parse_order, parse_products
from models import (ORDER_STATUSES, PRICE_LISTS, Company, Customer, Member, Order, OrderItem, Process,
                    ProcessTemplate, Product, Task, db, iso, utcnow)

PAGE_SIZE = 50
MAX_ORDER_LINES = 1000
MAX_QUANTITY = Decimal(1000000)
CENT = Decimal("0.01")


def count_unattended(company) -> int:
    """Pedidos que esperan a la empresa: recibidos, sin proceso y sin cancelar."""
    return Order.query.filter_by(company_id=company.id, status="recibido", process_id=None,
                                 cancelled_at=None).count()


def status_filter(status):
    """Condición SQL equivalente a Order.current_status."""
    if status == "cancelado":
        return Order.cancelled_at.isnot(None)
    of_order = Task.process_id == Order.process_id
    has_tasks = exists().where(of_order)
    open_tasks = exists().where(of_order, Task.status != "completada")
    started = exists().where(of_order, Task.status != "pendiente")
    by_tasks = {"completado": ~open_tasks, "en_proceso": and_(open_tasks, started),
                "recibido": and_(open_tasks, ~started)}[status]
    return and_(Order.cancelled_at.is_(None),
                or_(and_(has_tasks, by_tasks), and_(~has_tasks, Order.status == status)))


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

    # ------------------------------------------------------------------ utilidades
    def uploaded_csv() -> bytes:
        file = request.files.get("archivo")
        if file is None or not file.filename:
            abort(400, "Elige un archivo CSV.")
        return file.read()

    def page_of(query, serialize):
        page = max(1, to_int(request.args.get("page")) or 1)
        total = query.order_by(None).count()
        rows = query.limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE).all()
        return jsonify(items=[serialize(r) for r in rows], total=total, page=page,
                       pages=max(1, -(-total // PAGE_SIZE)))

    def search_products(query):
        q = clean(request.args.get("q"), 100)
        for word in q.split():  # todas las palabras, en la clave o en el artículo
            query = query.filter(or_(Product.sku.icontains(word, autoescape=True),
                                     Product.name.icontains(word, autoescape=True)))
        return query.order_by(Product.name, Product.id)

    def customer_catalog():
        """Productos que el cliente puede pedir: activos y con precio en su lista."""
        return Product.query.filter(Product.company_id == g.company.id, Product.active.is_(True),
                                    Product.price_column(g.customer.price_list) > 0)

    def customer_product(product):
        return {"id": product.id, "sku": product.sku, "name": product.name,
                "price": float(product.price(g.customer.price_list))}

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
            price = product.price(g.customer.price_list)
            subtotal = (price * qty).quantize(CENT, ROUND_HALF_UP)
            total += subtotal
            lines.append({"product": product, "quantity": qty, "price": price, "subtotal": subtotal})
        return lines, total, [pid for pid in ids if pid not in found]

    def quote_payload(wanted):
        lines, total, missing = quote(wanted)
        return {"lines": [{**customer_product(ln["product"]), "quantity": float(ln["quantity"]),
                           "subtotal": float(ln["subtotal"])} for ln in lines],
                "total": str(total.quantize(CENT)), "missing": missing}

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
            selectinload(Order.customer), selectinload(Order.process).selectinload(Process.tasks))

    def order_summary(order):
        tasks = order.process.tasks if order.process else []
        data = {"id": order.id, "folio": order.folio, "status": order.current_status,
                "total": float(order.total), "created_at": iso(order.created_at), "notes": order.notes or "",
                "progress": {"done": sum(1 for t in tasks if t.status == "completada"),
                             "total": len(tasks)} if tasks else None}
        if g.is_admin:
            data.update(customer=order.customer.name, process_error=order.process_error,
                        process={"id": order.process.id, "name": order.process.name,
                                 "show_in_timeline": order.process.show_in_timeline} if order.process else None)
        return data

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

    def attach_process(order, template, assignees, name, show_in_timeline):
        process, _ = core.instantiate_process(g.company, template, assignees, name,
                                              show_in_timeline=show_in_timeline)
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

    @app.get("/pedidos/catalogo.csv")
    @customer_required
    def customer_catalog_csv():
        """Catálogo con la columna "cantidad" vacía: se llena y se sube como pedido."""
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["clave", "articulo", "precio", "cantidad"])
        for p in customer_catalog().order_by(Product.name, Product.id):
            # Un nombre que empieza como fórmula no debe ejecutarse al abrirlo en Excel.
            name = "'" + p.name if p.name[0] in "=+-@" else p.name
            writer.writerow([p.sku, name, f"{p.price(g.customer.price_list).normalize():f}", ""])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="catalogo.csv"'})

    # ================================================================== API del cliente
    @app.get("/api/cliente/productos")
    @customer_required
    def api_customer_products():
        return page_of(search_products(customer_catalog()), customer_product)

    @app.post("/api/cliente/cotizar")
    @customer_required
    def api_customer_quote():
        return jsonify(quote_payload(wanted_from(payload())))

    @app.post("/api/cliente/pedidos/csv")
    @customer_required
    def api_customer_order_csv():
        """Lee el archivo y devuelve los renglones para revisarlos; no crea el pedido."""
        try:
            rows, errors = parse_order(uploaded_csv())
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
                       .order_by(Order.folio.desc()), order_summary)

    @app.post("/api/cliente/pedidos")
    @customer_required
    def api_customer_create_order():
        data = payload()
        lines, total, missing = quote(wanted_from(data))
        if missing:
            abort(409, "Algún producto ya no está disponible. Revisa tu pedido y vuelve a enviarlo.")
        if not lines:
            abort(400, "El pedido está vacío.")
        if data.get("expected_total") is not None and str(data["expected_total"]) != str(total.quantize(CENT)):
            abort(409, "Los precios cambiaron. Revisa el nuevo total y vuelve a enviarlo.")

        # Se bloquea la empresa para que dos pedidos simultáneos no tomen el mismo folio.
        Company.query.filter_by(id=g.company.id).with_for_update().one()
        folio = (db.session.query(func.max(Order.folio)).filter_by(company_id=g.company.id).scalar() or 0) + 1
        order = Order(company_id=g.company.id, customer=g.customer, folio=folio, total=total,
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
                if without:
                    order.process_error = missing_message(without)
                else:
                    attach_process(order, template, assignees, process_name(cfg["process_name"], order, template),
                                   cfg["show_in_timeline"])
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
        if g.member:  # solo quien participa en el proceso del pedido
            own = {t.id for t, context in core.visible_tasks(g.company, g.member) if not context}
            if not order.process or not any(t.id in own for t in order.process.tasks):
                abort(404)
        data = order_summary(order)
        data["customer"] = order.customer.name
        data["items"] = [{"sku": i.sku, "name": i.name, "quantity": float(i.quantity),
                          "price": float(i.unit_price), "subtotal": float(i.subtotal)} for i in order.items]
        if g.member:  # el equipo ve qué surtir, no los precios
            data.pop("total")
            for item in data["items"]:
                item.pop("price")
                item.pop("subtotal")
        return jsonify(data)

    # ================================================================== panel de la empresa
    @app.get("/empresa/pedidos")
    @admin_required
    def company_orders():
        return render_template("company_orders.html", company=g.company, price_lists=PRICE_LISTS)

    @app.get("/api/empresa/pedidos")
    @admin_required
    def api_company_orders():
        query = order_query()
        status = request.args.get("estado")
        if status in ORDER_STATUSES + ("cancelado",):
            query = query.filter(status_filter(status))
        q = clean(request.args.get("q"), 100)
        if q:
            match = Order.customer.has(Customer.name.icontains(q, autoescape=True))
            folio = to_int(q.lstrip("#"))
            if folio is not None and 0 < folio < 2**31:
                match = or_(match, Order.folio == folio)
            query = query.filter(match)
        return page_of(query.order_by(Order.folio.desc()), order_summary)

    def company_order(order_id):
        return order_query().filter(Order.id == order_id).first_or_404()

    @app.patch("/api/empresa/pedidos/<int:order_id>")
    @admin_required
    def api_company_update_order(order_id):
        order = company_order(order_id)
        data = payload()
        if order.cancelled_at:
            abort(409, "El pedido está cancelado.")
        if "status" in data:
            if data["status"] not in ORDER_STATUSES:
                abort(400, "Estado inválido.")
            if order.process and order.process.tasks:
                abort(409, "El estado de este pedido se calcula con las tareas de su proceso.")
            order.status = data["status"]
        if "show_in_timeline" in data:
            if not order.process:
                abort(400, "El pedido no tiene proceso.")
            order.process.show_in_timeline = bool(data["show_in_timeline"])
        db.session.commit()
        return jsonify(order_summary(order))

    @app.post("/api/empresa/pedidos/<int:order_id>/cancelar")
    @admin_required
    def api_company_cancel_order(order_id):
        """Cancela el pedido y elimina las tareas de su proceso que no se hayan completado."""
        order = company_order(order_id)
        if order.cancelled_at:
            abort(409, "El pedido ya está cancelado.")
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
    @admin_required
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
        attach_process(order, template, assignees,
                       process_name(clean(data.get("name"), 150) or cfg["process_name"], order, template),
                       bool(data.get("show_in_timeline", cfg["show_in_timeline"])))
        db.session.commit()
        return jsonify(order_summary(order)), 201

    @app.delete("/api/empresa/pedidos/<int:order_id>/proceso")
    @admin_required
    def api_company_order_remove_process(order_id):
        order = company_order(order_id)
        if not order.process:
            abort(400, "El pedido no tiene proceso.")
        core.remove_process(order.process)
        db.session.commit()
        return jsonify(order_summary(company_order(order_id)))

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
                warning = missing_message(without) if without else None
        return {"config": cfg, "warning": warning,
                "templates": [t.to_dict() for t in templates if t.steps],
                "members": [m.to_dict() for m in core.company_members(g.company.id) if m.active]}

    @app.get("/api/empresa/pedidos/config")
    @admin_required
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
        for key in ("auto_process", "show_in_timeline"):
            if key in data:
                cfg[key] = bool(data[key])
        if cfg["auto_process"] and not cfg["template_id"]:
            abort(400, "Para crear el proceso automáticamente, elige un proceso preestablecido.")
        g.company.order_config = json.dumps(cfg, ensure_ascii=False)
        db.session.commit()
        return jsonify(order_config_payload())

    # ------------------------------------------------------------------ productos
    def product_fields(data, product=None):
        sku = clean(data.get("sku"), 60)
        name = clean(data.get("name"), 250)
        if not sku or not name:
            abort(400, "La clave y el artículo son obligatorios.")
        raw = data.get("prices")
        if not isinstance(raw, list) or len(raw) != PRICE_LISTS:
            abort(400, f"Se esperan {PRICE_LISTS} precios.")
        prices = []
        for i, value in enumerate(raw, start=1):
            try:
                prices.append(parse_number(value))
            except ValueError as exc:
                abort(400, f"El precio {i} {exc}.")
        repeated = Product.query.filter_by(company_id=g.company.id, sku_key=sku.upper()).first()
        if repeated and (product is None or repeated.id != product.id):
            abort(400, f"La clave {sku} ya existe ({repeated.name}).")
        return sku, name, prices

    @app.get("/api/empresa/productos")
    @admin_required
    def api_products():
        return page_of(search_products(Product.query.filter_by(company_id=g.company.id)), Product.to_dict)

    @app.post("/api/empresa/productos")
    @admin_required
    def api_create_product():
        sku, name, prices = product_fields(payload())
        product = Product(company_id=g.company.id, sku=sku, sku_key=sku.upper(), name=name)
        product.set_prices(prices)
        db.session.add(product)
        db.session.commit()
        return jsonify(product.to_dict()), 201

    @app.patch("/api/empresa/productos/<int:product_id>")
    @admin_required
    def api_update_product(product_id):
        product = Product.query.filter_by(id=product_id, company_id=g.company.id).first_or_404()
        data = payload()
        if {"sku", "name", "prices"} & data.keys():
            product.sku, product.name, prices = product_fields(data, product)
            product.sku_key = product.sku.upper()
            product.set_prices(prices)
        if "active" in data:
            product.active = bool(data["active"])
        db.session.commit()
        return jsonify(product.to_dict())

    @app.post("/api/empresa/productos/csv")
    @admin_required
    def api_import_products():
        """Sin confirmar=1 solo informa qué pasaría. Las claves existentes se actualizan."""
        try:
            rows, errors = parse_products(uploaded_csv(), PRICE_LISTS)
        except CsvError as exc:
            abort(400, str(exc))
        existing = {p.sku_key: p for p in Product.query.filter_by(company_id=g.company.id)}
        created = sum(1 for r in rows if r["sku"].upper() not in existing)
        confirmed = request.form.get("confirmar") == "1"
        if confirmed:
            for row in rows:
                key = row["sku"].upper()
                product = existing.get(key)
                if product is None:
                    product = Product(company_id=g.company.id, sku_key=key, active=True)
                    db.session.add(product)
                product.sku, product.name = row["sku"], row["name"]
                product.set_prices(row["prices"])
            db.session.commit()
        return jsonify(imported=confirmed, created=created, updated=len(rows) - created,
                       errors=errors[:100], error_count=len(errors),
                       sample=[{"sku": r["sku"], "name": r["name"],
                                "prices": [None if p is None else float(p) for p in r["prices"]]}
                               for r in rows[:5]])

    # ------------------------------------------------------------------ clientes
    def valid_price_list(raw):
        number = to_int(raw)
        if number is None or not 1 <= number <= PRICE_LISTS:
            abort(400, f"La lista de precios debe ser del 1 al {PRICE_LISTS}.")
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
                            price_list=valid_price_list(data.get("price_list", 1)))
        customer.set_password(core.validate_password(data.get("password")))
        db.session.add(customer)
        db.session.commit()
        return jsonify(customer.to_dict()), 201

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
        if "active" in data:
            customer.active = bool(data["active"])
        db.session.commit()
        return jsonify(customer.to_dict())
