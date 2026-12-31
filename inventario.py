"""Inventario: almacenes, existencias y movimientos (compras, ajustes de entrada y de salida).

Las existencias se guardan por producto y almacén, en unidades de venta. Los movimientos no se
editan: un error se corrige con un ajuste. Lo surtido en pedidos también genera movimientos.
Cada movimiento es un documento con número propio (T001-0001) y pide la contraseña de quien lo hace.
"""
import re
import unicodedata
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
from functools import wraps
from zoneinfo import ZoneInfo

from flask import Response, abort, g, jsonify, request
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import selectinload

from csv_import import CsvError, parse_number, parse_order
from models import (Company, Member, Product, Stock, StockMovement, StockMovementItem, Warehouse, db,
                    document_number, iso)
from pdf_export import build_movement_pdf

PAGE_SIZE = 50
MAX_LINES = 1000
SUGGESTIONS = 12        # artículos que se sugieren al teclear una clave
SIMILAR_POOL = 3000     # candidatos que se comparan letra por letra
NUMBER_RE = re.compile(r"T?(\d{1,3})-(\d{1,4})", re.IGNORECASE)
CENT, MILLI, TENTH = Decimal("0.01"), Decimal("0.001"), Decimal("0.0001")
# tipo: (nombre, signo en el inventario). Los dos últimos los genera el surtido de pedidos.
KINDS = {"compra": ("Compra", 1), "entrada": ("Ajuste de entrada", 1), "salida": ("Ajuste de salida", -1),
         "pedido": ("Surtido de pedido", -1), "devolucion": ("Regreso de pedido", 1)}


# ------------------------------------------------------------------ utilidades compartidas con pedidos.py
def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def page_of(query, serialize_all):
    """Respuesta paginada; serialize_all recibe la lista completa de la página."""
    page = max(1, to_int(request.args.get("page")) or 1)
    total = query.order_by(None).count()
    rows = query.limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE).all()
    return jsonify(items=serialize_all(rows), total=total, page=page, pages=max(1, -(-total // PAGE_SIZE)))


def search_products(query, q):
    """Todas las palabras deben aparecer en la clave, el artículo o su clasificación."""
    for word in str(q or "")[:100].split():
        query = query.filter(or_(*[column.icontains(word, autoescape=True) for column in (
            Product.sku, Product.name, Product.family, Product.subfamily, Product.category1,
            Product.category2, Product.kind)]))
    return query


def plain_text(value) -> str:
    return unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().upper()


def pieces(word):
    """Tres trozos de la palabra: con un error de dedo, al menos uno queda intacto."""
    size = -(-len(word) // 3)
    return [word[i:i + size] for i in range(0, len(word), size)]


def suggest_products(base, q, limit=SUGGESTIONS):
    """[(producto, motivo)] del más al menos parecido: clave exacta, claves que empiezan así, claves
    que lo contienen, coincidencias por nombre y, si faltan, claves y nombres con letras cambiadas."""
    key = q.upper()
    found, seen = [], set()

    def add(products, reason):
        for p in products:
            if p.id not in seen and len(found) < limit:
                seen.add(p.id)
                found.append((p, reason))

    add(base.filter_by(sku_key=key).all(), "exacta")
    by_key = (func.length(Product.sku_key), Product.sku_key)
    add(base.filter(Product.sku_key.startswith(key, autoescape=True)).order_by(*by_key).limit(limit).all(), "clave")
    if len(found) < limit:
        add(base.filter(Product.sku_key.contains(key, autoescape=True)).order_by(*by_key).limit(limit).all(), "clave")
    if len(found) < limit:
        add(search_products(base, q).order_by(Product.name, Product.id).limit(limit).all(), "nombre")
    if len(found) >= limit or len(key) < 3:
        return found

    # Parecidas: se piden a la base solo las que comparten un trozo y aquí se mide qué tanto coinciden.
    close_key = and_(func.length(Product.sku_key).between(len(key) - 2, len(key) + 2),
                     or_(*[Product.sku_key.contains(p, autoescape=True) for p in pieces(key)]))
    words = [w for w in plain_text(q).split() if len(w) >= 4 and not w.isdigit()]
    close_name = [Product.name.icontains(p, autoescape=True) for w in words for p in pieces(w)]
    pool = base.with_entities(Product.id, Product.sku_key, Product.name).filter(
        or_(close_key, *close_name)).limit(SIMILAR_POOL).all()

    def ratio(matcher, text, least):
        matcher.set_seq1(text)
        return matcher.ratio() if matcher.real_quick_ratio() >= least and matcher.quick_ratio() >= least else 0

    key_matcher = SequenceMatcher(None, b=key, autojunk=False)
    word_matchers = [SequenceMatcher(None, b=w, autojunk=False) for w in words]
    scored = []
    for pid, sku, name in pool:
        if pid in seen:
            continue
        score = ratio(key_matcher, sku, 0.7)
        if word_matchers:
            parts = plain_text(name).split()
            each = [max((ratio(m, part, 0.75) for part in parts), default=0) for m in word_matchers]
            score = max(score, sum(each) / len(each) if all(each) else 0)
        if score:
            scored.append((-score, sku, pid))
    best = [pid for _, _, pid in sorted(scored)[:limit - len(found)]]
    by_id = {p.id: p for p in base.filter(Product.id.in_(best))} if best else {}
    add([by_id[i] for i in best], "parecida")
    return found


def uploaded_file() -> bytes:
    file = request.files.get("archivo")
    if file is None or not file.filename:
        abort(400, "Elige un archivo de Excel o CSV.")
    return file.read()


def lock_company(company_id) -> None:
    """Un solo cambio de folios o existencias a la vez por empresa."""
    Company.query.filter_by(id=company_id).with_for_update().one()


def next_folio(model, company_id) -> int:
    return (db.session.query(func.max(model.folio)).filter_by(company_id=company_id).scalar() or 0) + 1


def chunks(values, size=500):
    values = list(values)
    return [values[i:i + size] for i in range(0, len(values), size)]


def stock_of(product_ids, warehouse_id=None) -> dict:
    """{producto: existencia} en un almacén o en todos."""
    found = {}
    for part in chunks(product_ids):
        query = db.session.query(Stock.product_id, func.sum(Stock.quantity)).filter(Stock.product_id.in_(part))
        if warehouse_id:
            query = query.filter(Stock.warehouse_id == warehouse_id)
        found.update({pid: Decimal(qty or 0) for pid, qty in query.group_by(Stock.product_id)})
    return found


def order_warehouse(company) -> Warehouse:
    """Almacén configurado para pedidos, o el primero activo (se crea si no hay ninguno)."""
    active = Warehouse.query.filter_by(company_id=company.id, active=True).order_by(Warehouse.id).all()
    chosen = company.order_settings()["warehouse_id"]
    warehouse = next((w for w in active if w.id == chosen), active[0] if active else None)
    if warehouse is None:
        warehouse = Warehouse(company_id=company.id, name="Principal")
        db.session.add(warehouse)
        db.session.flush()
    return warehouse


def today(core):
    return datetime.now(ZoneInfo(core.DEFAULT_TZ)).date()


def record_movement(core, kind, warehouse, lines, **fields) -> StockMovement:
    """Guarda el movimiento y actualiza existencias. lines: [{product, quantity, unit, factor, cost, ...}].
    Requiere lock_company. No hace commit."""
    sign = KINDS[kind][1]
    movement = StockMovement(company_id=g.company.id, folio=next_folio(StockMovement, g.company.id), kind=kind,
                             warehouse_id=warehouse.id, by_id=g.member.id if g.member else None,
                             **{"moved_on": today(core), **fields})
    stocks = {}
    for part in chunks({ln["product"].id for ln in lines}):
        stocks.update({s.product_id: s for s in Stock.query.filter(
            Stock.warehouse_id == warehouse.id, Stock.product_id.in_(part))})
    for i, ln in enumerate(lines):
        product, factor = ln["product"], ln.get("factor", Decimal(1))
        stock = stocks.get(product.id)
        if stock is None:
            stock = stocks[product.id] = Stock(product_id=product.id, warehouse_id=warehouse.id, quantity=Decimal(0))
            db.session.add(stock)
        stock.quantity = Decimal(stock.quantity) + sign * (ln["quantity"] * factor).quantize(MILLI, ROUND_HALF_UP)
        movement.items.append(StockMovementItem(
            position=i, product_id=product.id, sku=product.sku, name=product.name, quantity=ln["quantity"],
            unit=ln.get("unit") or product.unit, factor=factor, cost=ln.get("cost", Decimal(0)),
            amount=ln.get("amount", Decimal(0)), iva_rate=ln.get("iva_rate", Decimal(0)),
            ieps_rate=ln.get("ieps_rate", Decimal(0)), stock_after=stock.quantity))
    db.session.add(movement)
    return movement


def register(app, core):
    payload, clean = core.payload, core.clean

    def allowed_kinds():
        if g.is_admin:
            return ["compra", "entrada", "salida"]
        if not g.member:
            return []
        return (["compra"] if g.member.can_purchase else []) + (["entrada", "salida"] if g.member.can_adjust else [])

    def can_documents():
        return bool(g.is_admin or (g.member and g.member.can_documents))

    def permission(check, message):
        def decorator(f):
            @wraps(f)
            def wrapper(*a, **kw):
                if not g.company or not (g.member or g.is_admin):
                    return core.deny("Inicia sesión.")
                if not check():
                    return core.deny(message, 403, "board")
                return f(*a, **kw)
            return wrapper
        return decorator

    inventory_required = permission(allowed_kinds, "No tienes permiso para usar el inventario.")
    documents_required = permission(can_documents, "No tienes permiso para consultar los documentos de almacén.")

    def confirm_password(raw):
        """Cada movimiento pide la contraseña de quien tiene la sesión. Cinco errores lo bloquean 15 minutos."""
        keys = [f"mov:{g.company.id}:{g.member.id if g.member else 0}"]
        if core.is_locked(keys):
            abort(403, "Demasiados intentos con contraseña incorrecta. Espera 15 minutos.")
        if not raw:
            abort(403, "Escribe tu contraseña para registrar el movimiento.")
        if not (g.member or g.company).check_password(str(raw)):
            core.register_failure(keys)
            abort(403, "Contraseña incorrecta. El movimiento no se registró.")
        core.clear_failures(keys)

    def warehouses():
        order_warehouse(g.company)  # asegura que haya al menos uno
        db.session.commit()
        return Warehouse.query.filter_by(company_id=g.company.id).order_by(Warehouse.id).all()

    def find_warehouse(raw) -> Warehouse:
        warehouse = Warehouse.query.filter_by(id=to_int(raw), company_id=g.company.id, active=True).first()
        if warehouse is None:
            abort(400, "Elige un almacén.")
        return warehouse

    def number(raw, label, places, low=Decimal(0), high=Decimal("1e9"), strict=False):
        try:
            value = parse_number(raw) or Decimal(0)
        except ValueError as exc:
            abort(400, f"{label}: {exc}.")
        value = value.quantize(places, ROUND_HALF_UP)
        if value > high or value < low or (strict and value <= low):
            abort(400, f"{label}: está fuera de rango.")
        return value

    def article(product, stock):
        factor = Decimal(product.factor or 1)
        cost = Decimal(product.cost or 0) * factor
        return {"id": product.id, "sku": product.sku, "name": product.name, "unit": product.unit,
                "purchase_unit": product.purchase_unit or product.unit, "factor": float(factor),
                "cost": float(cost.quantize(TENTH, ROUND_HALF_UP)), "iva_rate": float(product.iva_rate),
                "ieps_rate": float(product.ieps_rate), "price": float(product.price1 or 0), "stock": float(stock)}

    def articles(products, warehouse_id):
        stock = stock_of([p.id for p in products], warehouse_id)
        return [article(p, stock.get(p.id, Decimal(0))) for p in products]

    @app.get("/api/inventario/config")
    @inventory_required
    def api_inventory_config():
        suppliers = (db.session.query(StockMovement.supplier_code, StockMovement.supplier_name)
                     .filter(StockMovement.company_id == g.company.id, StockMovement.kind == "compra",
                             StockMovement.supplier_name != "")
                     .order_by(StockMovement.id.desc()).limit(500).all())
        known = {}
        for code, name in suppliers:  # el nombre más reciente de cada clave
            known.setdefault(code or name, {"code": code or "", "name": name})
        return jsonify(kinds=[{"key": k, "label": KINDS[k][0]} for k in allowed_kinds()],
                       all_kinds={k: v[0] for k, v in KINDS.items()},
                       warehouses=[w.to_dict() for w in warehouses()], suppliers=list(known.values()),
                       user=g.member.display if g.member else g.company.name, today=today(core).isoformat(),
                       next_document=document_number(next_folio(StockMovement, g.company.id)),
                       can_documents=can_documents())

    @app.post("/api/inventario/almacenes")
    @core.company_admin_required
    def api_create_warehouse():
        name = clean(payload().get("name"), 120)
        if not name:
            abort(400, "Escribe el nombre del almacén.")
        warehouse = Warehouse(company_id=g.company.id, name=name)
        db.session.add(warehouse)
        db.session.commit()
        return jsonify(warehouse.to_dict()), 201

    @app.patch("/api/inventario/almacenes/<int:warehouse_id>")
    @core.company_admin_required
    def api_update_warehouse(warehouse_id):
        warehouse = Warehouse.query.filter_by(id=warehouse_id, company_id=g.company.id).first_or_404()
        name = clean(payload().get("name"), 120)
        if not name:
            abort(400, "Escribe el nombre del almacén.")
        warehouse.name = name
        db.session.commit()
        return jsonify(warehouse.to_dict())

    @app.get("/api/inventario/existencias")
    @inventory_required
    def api_stock():
        warehouse_id = to_int(request.args.get("almacen"))
        query = search_products(Product.query.filter_by(company_id=g.company.id), request.args.get("q"))
        level = request.args.get("nivel")
        if level in ("con", "sin", "negativo"):
            amount = db.select(func.coalesce(func.sum(Stock.quantity), 0)).where(Stock.product_id == Product.id)
            if warehouse_id:
                amount = amount.where(Stock.warehouse_id == warehouse_id)
            amount = amount.correlate(Product).scalar_subquery()
            query = query.filter({"con": amount > 0, "sin": amount == 0, "negativo": amount < 0}[level])

        def rows(products):
            stock = stock_of([p.id for p in products], warehouse_id)
            return [{"id": p.id, "sku": p.sku, "name": p.name, "family": p.family or "", "unit": p.unit,
                     "cost": float(p.cost or 0), "stock": float(stock.get(p.id, 0)),
                     "value": float((Decimal(p.cost or 0) * stock.get(p.id, Decimal(0))).quantize(CENT))}
                    for p in products]
        return page_of(query.order_by(Product.name, Product.id), rows)

    @app.get("/api/inventario/articulos")
    @inventory_required
    def api_articles():
        """clave=exacta (un artículo) o parecida=lo tecleado (sugerencias, de la más a la menos parecida)."""
        warehouse_id = to_int(request.args.get("almacen"))
        base = Product.query.filter_by(company_id=g.company.id)
        sku = clean(request.args.get("clave"), 60)
        if sku:
            return jsonify(articles(base.filter_by(sku_key=sku.upper()).all(), warehouse_id))
        q = clean(request.args.get("parecida"), 60)
        found = suggest_products(base, q) if q else []
        rows = articles([p for p, _ in found], warehouse_id)
        return jsonify([{**row, "match": reason} for row, (_, reason) in zip(rows, found)])

    @app.post("/api/inventario/archivo")
    @inventory_required
    def api_movement_file():
        """Lee clave, cantidad y costo de un Excel o CSV para llenar la ventana; no guarda nada."""
        try:
            rows, errors = parse_order(uploaded_file())
        except CsvError as exc:
            abort(400, str(exc))
        if len(rows) > MAX_LINES:
            abort(400, f"Un movimiento puede tener hasta {MAX_LINES} renglones.")
        products = {}
        for part in chunks(r["sku"].upper() for r in rows):
            products.update({p.sku_key: p for p in Product.query.filter(
                Product.company_id == g.company.id, Product.sku_key.in_(part))})
        info = {a["id"]: a for a in articles(list(products.values()), to_int(request.form.get("almacen")))}
        lines = []
        for r in rows:
            product = products.get(r["sku"].upper())
            if product is None:
                errors.append({"line": r["line"], "error": f"la clave {r['sku'][:60]} no existe"})
                continue
            line = {**info[product.id], "quantity": float(r["quantity"])}
            if r["cost"] is not None:
                line["cost"] = float(r["cost"])
            lines.append(line)
        return jsonify(lines=lines, errors=sorted(errors, key=lambda e: e["line"])[:100], error_count=len(errors))

    @app.post("/api/inventario/movimientos")
    @inventory_required
    def api_create_movement():
        data = payload()
        kind = data.get("kind")
        if kind not in allowed_kinds():
            abort(403, "No tienes permiso para registrar ese tipo de movimiento.")
        confirm_password(data.get("password"))
        warehouse = find_warehouse(data.get("warehouse_id"))
        try:
            moved_on = date.fromisoformat(data["date"]) if data.get("date") else today(core)
        except (TypeError, ValueError):
            abort(400, "La fecha no es válida.")
        raw_items = data.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            abort(400, "Agrega al menos un artículo.")
        if len(raw_items) > MAX_LINES:
            abort(400, f"Un movimiento puede tener hasta {MAX_LINES} renglones.")
        lock_company(g.company.id)
        products = {}
        for part in chunks({to_int(i.get("product_id")) for i in raw_items if isinstance(i, dict)} - {None}):
            products.update({p.id: p for p in Product.query.filter(
                Product.company_id == g.company.id, Product.id.in_(part))})

        purchase, lines = kind == "compra", []
        for n, item in enumerate(raw_items, start=1):
            product = products.get(to_int(item.get("product_id"))) if isinstance(item, dict) else None
            if product is None:
                abort(400, f"El artículo del renglón {n} ya no existe.")
            line = {"product": product, "unit": clean(item.get("unit"), 20).upper() or product.unit,
                    "quantity": number(item.get("quantity"), f"Cantidad de {product.sku}", MILLI, high=Decimal(10**6), strict=True),
                    "factor": number(item.get("factor", 1), f"Relación compra-venta de {product.sku}", TENTH, high=Decimal(10**6), strict=True),
                    "cost": number(item.get("cost"), f"Costo de {product.sku}", TENTH),
                    "iva_rate": number(item.get("iva_rate") if purchase else 0, "IVA", CENT, high=Decimal(100)),
                    "ieps_rate": number(item.get("ieps_rate") if purchase else 0, "IEPS", CENT, high=Decimal(1000))}
            line["amount"] = (line["quantity"] * line["cost"]).quantize(CENT, ROUND_HALF_UP)
            lines.append(line)

        if kind == "salida":  # no se puede sacar más de lo que hay
            available = stock_of([ln["product"].id for ln in lines], warehouse.id)
            wanted = {}
            for ln in lines:
                pid = ln["product"].id
                wanted[pid] = wanted.get(pid, Decimal(0)) + ln["quantity"] * ln["factor"]
                if wanted[pid] > available.get(pid, Decimal(0)):
                    abort(409, f"Solo hay {available.get(pid, Decimal(0)).normalize():f} de {ln['product'].sku} "
                          f"en {warehouse.name}.")

        subtotal = sum((ln["amount"] for ln in lines), Decimal(0))
        discount = number(data.get("discount") if purchase else 0, "Descuento", CENT)
        fpgc = number(data.get("fpgc") if purchase else 0, "FPGC", CENT)
        if discount > subtotal:
            abort(400, "El descuento no puede ser mayor al subtotal.")
        # El descuento se reparte entre los renglones; el IVA se calcula sobre el importe más IEPS.
        ratio = (subtotal - discount) / subtotal if subtotal else Decimal(0)
        ieps = iva = Decimal(0)
        for ln in lines:
            base = ln["amount"] * ratio
            line_ieps = base * ln["ieps_rate"] / 100
            ieps += line_ieps
            iva += (base + line_ieps) * ln["iva_rate"] / 100
        ieps, iva = ieps.quantize(CENT, ROUND_HALF_UP), iva.quantize(CENT, ROUND_HALF_UP)

        movement = record_movement(
            core, kind, warehouse, lines, moved_on=moved_on,
            reference=clean(data.get("reference"), 60), register=clean(data.get("register"), 20),
            supplier_code=clean(data.get("supplier_code"), 40) if purchase else "",
            supplier_name=clean(data.get("supplier_name"), 150) if purchase else "",
            notes=clean(data.get("notes"), 2000), subtotal=subtotal, discount=discount, ieps=ieps, iva=iva,
            fpgc=fpgc, total=subtotal - discount + ieps + iva + fpgc)
        if purchase:
            for ln in lines:  # último costo y datos de compra, para la próxima vez
                product = ln["product"]
                if ln["cost"]:
                    product.cost = (ln["cost"] / ln["factor"]).quantize(TENTH, ROUND_HALF_UP)
                product.purchase_unit, product.factor = ln["unit"], ln["factor"]
                product.iva_rate, product.ieps_rate = ln["iva_rate"], ln["ieps_rate"]
        db.session.commit()
        return jsonify(movement_dict(movement)), 201

    def movement_dict(m, detail=False):
        data = {"id": m.id, "folio": m.folio, "number": m.number, "kind": m.kind, "label": KINDS[m.kind][0], "date": m.moved_on.isoformat(),
                "warehouse": m.warehouse.name, "document": m.document or "", "reference": m.reference or "",
                "register": m.register or "", "supplier_code": m.supplier_code or "",
                "supplier_name": m.supplier_name or "", "notes": m.notes or "",
                "order_folio": m.order.folio if m.order else None, "by": m.by.display if m.by else g.company.name,
                "created_at": iso(m.created_at),
                **{f: float(getattr(m, f)) for f in ("subtotal", "discount", "ieps", "iva", "fpgc", "total")}}
        if detail:
            data["items"] = [{"sku": i.sku, "name": i.name, "unit": i.unit, **{f: float(getattr(i, f)) for f in (
                "quantity", "factor", "cost", "amount", "iva_rate", "ieps_rate", "stock_after")}} for i in m.items]
        return data

    # ------------------------------------------------------------------ documentos
    def parse_day(key):
        try:
            return date.fromisoformat(request.args[key]) if request.args.get(key) else None
        except ValueError:
            abort(400, "La fecha no es válida.")

    @app.get("/api/inventario/documentos/filtros")
    @documents_required
    def api_document_filters():
        used = db.session.query(StockMovement.by_id).filter_by(company_id=g.company.id).distinct()
        users = Member.query.filter(Member.company_id == g.company.id, Member.id.in_(used)).order_by(Member.name)
        return jsonify(kinds={k: v[0] for k, v in KINDS.items()}, warehouses=[w.to_dict() for w in warehouses()],
                       users=[{"id": 0, "name": g.company.name}] + [{"id": m.id, "name": m.display} for m in users])

    @app.get("/api/inventario/movimientos")
    @documents_required
    def api_movements():
        query = StockMovement.query.filter_by(company_id=g.company.id).options(
            selectinload(StockMovement.warehouse), selectinload(StockMovement.order), selectinload(StockMovement.by))
        if request.args.get("tipo") in KINDS:
            query = query.filter_by(kind=request.args["tipo"])
        if to_int(request.args.get("almacen")):
            query = query.filter_by(warehouse_id=to_int(request.args["almacen"]))
        user = to_int(request.args.get("usuario"))
        if user is not None:
            query = query.filter(StockMovement.by_id == user if user else StockMovement.by_id.is_(None))
        start, end = parse_day("desde"), parse_day("hasta")
        if start:
            query = query.filter(StockMovement.moved_on >= start)
        if end:
            query = query.filter(StockMovement.moved_on <= end)
        q = clean(request.args.get("q"), 100)
        number = NUMBER_RE.fullmatch(q)
        if number:
            query = query.filter(StockMovement.folio == (int(number[1]) - 1) * 9999 + int(number[2]))
        elif q:
            has = lambda column: column.icontains(q, autoescape=True)  # noqa: E731
            query = query.filter(or_(
                has(StockMovement.supplier_name), has(StockMovement.supplier_code), has(StockMovement.reference),
                has(StockMovement.document), has(StockMovement.notes),
                StockMovement.items.any(or_(has(StockMovementItem.sku), has(StockMovementItem.name)))))
        return page_of(query.order_by(StockMovement.folio.desc()), lambda rows: [movement_dict(m) for m in rows])

    @app.get("/empresa/documentos/<int:movement_id>.pdf")
    @documents_required
    def movement_pdf(movement_id):
        m = StockMovement.query.filter_by(id=movement_id, company_id=g.company.id).first_or_404()
        pdf = build_movement_pdf(movement_dict(m, detail=True), g.company.name, core.DEFAULT_TZ)
        return Response(pdf, mimetype="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{m.number}.pdf"'})

    @app.get("/api/inventario/movimientos/<int:movement_id>")
    @documents_required
    def api_movement(movement_id):
        return jsonify(movement_dict(StockMovement.query.filter_by(
            id=movement_id, company_id=g.company.id).first_or_404(), detail=True))
