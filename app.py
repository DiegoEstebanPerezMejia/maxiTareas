"""Maxitareas: administración de tareas y pedidos multiempresa.

Niveles de acceso:
  1. Cuenta maestra  -> da o quita acceso a empresas (y por ende a sus miembros).
  2. Cuenta empresa  -> asocia a sus miembros, arma equipos, la jerarquía (quién asigna a quién),
                        procesos preestablecidos y los nombres/colores de los estados.
  3. Miembro         -> ve solo las tareas y procesos donde participa (asignado, creador o mencionado).
  4. Cliente         -> entra por /clientes/login y solo ve el apartado de pedidos (ver pedidos.py).
"""
import hmac
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from zoneinfo import ZoneInfo

from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from sqlalchemy import or_
from werkzeug.middleware.proxy_fix import ProxyFix

import inventario
import pedidos
import reportes
from models import (DEFAULT_TZ, HEX_COLOR, MAX_CUSTOM_STATUSES, Company, Customer, LoginFailure, Member,
                    OrderStage, PresetTask, Process, ProcessTemplate, ProcessTemplateStep, Tag, Task,
                    TaskNote, TaskReview, Team, db, iso, local_date, migrate, utcnow)
from pdf_export import build_pdf

MENTION_RE = re.compile(r"@([\w.\-]+)")
MAX_BATCH = 100          # tareas máximas creadas en una sola asignación
MAX_TEMPLATE_STEPS = 50
APP_NAME = "Maxitareas"
ALIAS_RE = re.compile(r"[\w.\-]{2,30}")
# Bloqueo por intentos fallidos: (intentos permitidos, minutos de bloqueo).
LOCK_RULES = {"ip": (30, 15), "user": (5, 15), "mov": (5, 15)}  # mov: contraseña al registrar un movimiento
USERNAME_RE = re.compile(r"[a-z0-9._\-]{2,80}")
MAX_TAGS = 60
CLOSING = ("revision", "completada")  # estados en los que la persona asignada ya terminó


def normalize_db_url(url: str) -> str:
    """Neon entrega 'postgresql://...'; SQLAlchemy + psycopg3 necesita 'postgresql+psycopg://'."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def create_app() -> Flask:
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)  # Render va detrás de un proxy

    on_render = bool(os.environ.get("RENDER"))
    secret = os.environ.get("SECRET_KEY")
    if not secret:
        if on_render:
            raise RuntimeError("Define SECRET_KEY en las variables de entorno de Render.")
        secret = "solo-para-desarrollo-local"

    app.config.update(
        SECRET_KEY=secret,
        SQLALCHEMY_DATABASE_URI=normalize_db_url(os.environ.get("DATABASE_URL", "sqlite:///local.db")),
        # Neon suspende conexiones inactivas: pre_ping evita errores "connection closed".
        SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True, "pool_recycle": 280},
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,  # archivos de hasta 5 MB
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=on_render or os.environ.get("COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )

    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql+psycopg"):
        # El pooler de Neon reparte conexiones por transacción: sin sentencias preparadas.
        app.config["SQLALCHEMY_ENGINE_OPTIONS"]["connect_args"] = {"prepare_threshold": None}

    app.json.sort_keys = False  # los estados se muestran en el orden en que los define la empresa
    db.init_app(app)
    with app.app_context():
        migrate()

    register_routes(app)
    pedidos.register(app, sys.modules[__name__])
    inventario.register(app, sys.modules[__name__])
    reportes.register(app, sys.modules[__name__])

    @app.context_processor
    def inject_app_name():
        return {"app_name": APP_NAME}

    return app


# --------------------------------------------------------------------------- helpers

def is_api() -> bool:
    return request.path.startswith("/api/")


def deny(message: str, code: int = 401, endpoint: str = "login"):
    if is_api():
        return jsonify(error=message), code
    flash(message, "error")
    return redirect(url_for(endpoint))


def reset_session(keep_master: bool = True) -> None:
    master = session.get("master") if keep_master else None
    session.clear()
    if master:
        session["master"] = True


def master_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not session.get("master"):
            return deny("Inicia sesión como cuenta maestra.", endpoint="master_login")
        return f(*a, **kw)
    return wrapper


def login_required(f):
    """Miembro o cuenta de empresa."""
    @wraps(f)
    def wrapper(*a, **kw):
        if not g.company or not (g.member or g.is_admin):
            return deny("Inicia sesión.")
        return f(*a, **kw)
    return wrapper


def company_admin_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not g.company or not g.is_admin:
            return deny("Esta sección es solo para la cuenta de la empresa.", 403 if g.member else 401)
        return f(*a, **kw)
    return wrapper


def payload() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "Se esperaba JSON.")
    return data


def clean(value, max_len: int) -> str:
    return (str(value or "")).strip()[:max_len]


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def int_list(values) -> list:
    """Enteros sin repetir, conservando el orden."""
    if not isinstance(values, (list, tuple)):
        values = [values]
    out = []
    for v in values:
        n = to_int(v)
        if n is not None and n not in out:
            out.append(n)
    return out


def valid_color(raw, optional=False):
    color = str(raw or "").strip().lower()
    if not color and optional:
        return None
    if not HEX_COLOR.fullmatch(color):
        abort(400, "El color no es válido (usa el formato #RRGGBB).")
    return color


def parse_due(raw, company, current=None):
    """Fecha de término (AAAA-MM-DD) o None. La cuenta maestra puede volverla obligatoria."""
    if not raw:
        if company.require_due:
            abort(400, "Indica la fecha de término: es obligatoria en todas las tareas.")
        return None
    try:
        due = date.fromisoformat(str(raw))
    except ValueError:
        abort(400, "La fecha de término no es válida.")
    if due != current and due < local_date():
        abort(400, "La fecha de término ya pasó. Elige hoy o un día posterior.")
    if due.year > local_date().year + 20:
        abort(400, "La fecha de término está demasiado lejos. Revisa el año.")
    return due


def step_due_dates(company, template, raw=None):
    """Fecha de término de cada paso: la elegida o, si no se indicó, la del plazo sugerido.
    Devuelve ({paso: fecha}, [pasos a los que les falta y es obligatoria])."""
    raw = raw if isinstance(raw, dict) else {}
    due, missing = {}, []
    for step in template.steps:
        if raw.get(str(step.id)):
            due[step.id] = parse_due(raw[str(step.id)], company)
        elif str(step.id) not in raw and step.due_days is not None:
            due[step.id] = local_date() + timedelta(days=step.due_days)
        else:
            due[step.id] = None
        if due[step.id] is None and company.require_due:
            missing.append(step.title)
    return due, missing


def missing_due_message(missing) -> str:
    return "Falta la fecha de término en: " + ", ".join(f"“{t}”" for t in missing) + "."


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-") or "empresa"


def username_taken(username: str, exclude_member_id=None, exclude_customer_id=None) -> bool:
    """Los usuarios son únicos en todo el sistema (empresas, miembros y clientes)."""
    if Company.query.filter_by(username=username).first():
        return True
    customer = Customer.query.filter_by(username=username).first()
    if customer and customer.id != exclude_customer_id:
        return True
    q = Member.query.filter_by(username=username)
    if exclude_member_id:
        q = q.filter(Member.id != exclude_member_id)
    return q.first() is not None


def presets_for(company_id: int):
    return (PresetTask.query
            .filter(or_(PresetTask.company_id.is_(None), PresetTask.company_id == company_id))
            .order_by(PresetTask.company_id.isnot(None), PresetTask.title)
            .all())


def company_members(company_id: int):
    return Member.query.filter_by(company_id=company_id).order_by(Member.name).all()


def as_aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_locked(keys) -> bool:
    now = utcnow()
    for key in keys:
        row = db.session.get(LoginFailure, key)
        if row and row.locked_until and as_aware(row.locked_until) > now:
            return True
    return False


def register_failure(keys) -> None:
    now = utcnow()
    for key in keys:
        limit, minutes = LOCK_RULES[key.split(":", 1)[0]]
        row = db.session.get(LoginFailure, key)
        if row is None:
            row = LoginFailure(key=key, count=0, first_at=now)
            db.session.add(row)
        elif as_aware(row.first_at) < now - timedelta(minutes=minutes):
            row.count, row.first_at, row.locked_until = 0, now, None
        row.count += 1
        if row.count >= limit:
            row.locked_until = now + timedelta(minutes=minutes)
    db.session.commit()


def clear_failures(keys) -> None:
    for key in keys:
        row = db.session.get(LoginFailure, key)
        if row:
            db.session.delete(row)
    db.session.commit()


def validate_password(raw) -> str:
    password = str(raw or "")
    if len(password) < 6:
        abort(400, "La contraseña debe tener al menos 6 caracteres.")
    return password


def validate_username(raw, exclude_member_id=None, exclude_customer_id=None) -> str:
    username = str(raw or "").strip().lower()
    if not USERNAME_RE.fullmatch(username):
        abort(400, "El usuario debe tener de 2 a 80 caracteres: letras, números, punto, guion o guion bajo.")
    if username_taken(username, exclude_member_id, exclude_customer_id):
        abort(400, "Ese usuario ya está en uso. Prueba con otro (p. ej. nombre.empresa).")
    return username


def validate_alias(raw, company_id, exclude_member_id=None) -> str:
    alias = str(raw or "").strip().lstrip("@")
    if not ALIAS_RE.fullmatch(alias):
        abort(400, "El alias debe tener de 2 a 30 caracteres, sin espacios (letras, números, punto o guion).")
    for m in Member.query.filter_by(company_id=company_id).all():
        if m.id != exclude_member_id and (m.alias or m.username or "").lower() == alias.lower():
            abort(400, f"El alias @{alias} ya lo usa {m.name}.")
    return alias


# ---- jerarquía

def children_map(members):
    children = defaultdict(list)
    for m in members:
        if m.manager_id:
            children[m.manager_id].append(m.id)
    return children


def descendants(member_id: int, children) -> set:
    seen, queue = set(), deque(children.get(member_id, []))
    while queue:
        mid = queue.popleft()
        if mid in seen:
            continue
        seen.add(mid)
        queue.extend(children.get(mid, []))
    return seen


def assignable_ids(actor, company, members) -> set:
    """A quién puede asignar tareas `actor` (None = cuenta de empresa)."""
    active = {m.id for m in members if m.active}
    if actor is None or actor.can_assign_all:
        return active
    children = children_map(members)
    allowed = {actor.id} | descendants(actor.id, children)
    if company.allow_peer_assign and actor.manager_id:
        allowed |= {m.id for m in members if m.manager_id == actor.manager_id}
    return allowed & active


def check_assignee(member_id, by_id, allowed, where=""):
    member = by_id.get(member_id)
    if member is None or not member.active:
        abort(400, f"La persona elegida{where} no existe o está inactiva.")
    if member_id not in allowed:
        abort(403, f"Por la jerarquía de la empresa no puedes asignar tareas a {member.name}{where}.")
    return member


# ---- visibilidad

def visible_tasks(company, member):
    """Lista ordenada por fecha de asignación. Un miembro ve las tareas donde participa
    (asignado, creador o mencionado) y, como contexto, las ligadas por dependencia y el resto
    de los pasos de los procesos en los que participa."""
    tasks = (Task.query.filter_by(company_id=company.id)
             .order_by(Task.created_at.asc(), Task.id.asc()).all())
    if member is None:
        return [(t, False) for t in tasks]

    own, processes = set(), set()
    for t in tasks:
        if (t.assigned_to_id == member.id or t.created_by_id == member.id
                or any(m.id == member.id for m in t.mentions)):
            own.add(t.id)
            if t.process_id:
                processes.add(t.process_id)
    processes |= {p.id for p in Process.query.filter_by(company_id=company.id, created_by_id=member.id)}

    related = set()
    for t in tasks:
        if t.id in own:
            related.update(d.id for d in t.depends_on)
            related.update(d.id for d in t.dependents)
        if t.process_id in processes:
            related.add(t.id)
    return [(t, t.id not in own) for t in tasks if t.id in own or t.id in related]


def serialize_task(task, company, context: bool):
    data = task.to_dict(company.name)
    data["context"] = context
    data["can_review"] = not context and can_review(task)
    data["can_note"] = not context and can_note(task)
    if context:  # de las tareas ajenas solo se muestra lo necesario para entender el proceso
        data["description"] = ""
        data["mentions"] = []
        data["notes"] = []
        data["tags"] = []
        data["due_on"] = None
        data["overdue"] = data["late"] = False
        data["note_changed"] = False
        data["look"] = task.status
        data["reviews"] = []
    return data


def can_review(task) -> bool:
    """Revisa quien asignó la tarea o la cuenta de la empresa."""
    return g.is_admin or (g.member is not None and task.created_by_id == g.member.id)


def can_note(task) -> bool:
    """Dejan notas quien asignó la tarea, quien la realiza y la cuenta de la empresa."""
    return g.is_admin or (g.member is not None and g.member.id in (task.created_by_id, task.assigned_to_id))


def can_manage_process(process) -> bool:
    return g.is_admin or (g.member is not None and process.created_by_id == g.member.id)


def serialize_process(process, company):
    return {
        "id": process.id,
        "name": process.name,
        "template_id": process.template_id,
        "template_name": process.template.name if process.template else None,
        "created_by_id": process.created_by_id,
        "created_by_name": process.created_by.display if process.created_by else company.name,
        "created_at": iso(process.created_at),
        "can_manage": can_manage_process(process),
        "show_in_timeline": process.show_in_timeline,
        "order": {"id": process.order.id, "folio": process.order.folio,
                  "customer": process.order.customer.name} if process.order else None,
    }


def instantiate_process(company, template, step_assignee, name, *, created_by_id=None, deps=(),
                        mentions=(), waits=None, show_in_timeline=True, due=None):
    """Crea el proceso y sus tareas ligadas etapa por etapa. No hace commit."""
    waits = waits or {}
    process = Process(company_id=company.id, template_id=template.id, name=name,
                      created_by_id=created_by_id, show_in_timeline=show_in_timeline)
    db.session.add(process)
    previous = list(deps)  # la primera etapa espera a las tareas elegidas en "Depende de"
    created = []
    for stage in sorted({s.stage for s in template.steps}):
        current = []
        for step in (s for s in template.steps if s.stage == stage):
            task = Task(company_id=company.id, title=step.title, description=step.description or "",
                        assigned_to_id=step_assignee[step.id], process=process,
                        created_by_id=created_by_id, due_on=(due or {}).get(step.id))
            override = waits.get(str(step.id), waits.get(step.id))
            requires = step.requires_previous if override is None else bool(override)
            task.depends_on = list(previous) if requires else []  # paso sin dependencia: inicia ya
            task.mentions = list(mentions)
            db.session.add(task)
            current.append(task)
        created += current
        previous = current
    return process, created


def remove_process(process) -> None:
    """Elimina el proceso con sus tareas. Si era de un pedido, este conserva su estado."""
    if process.order:
        order = process.order
        if not order.cancelled_at:
            order.status = order.current_status
        order.process = None
    for task in Task.query.filter_by(process_id=process.id).all():
        db.session.delete(task)
    db.session.delete(process)


def resolve_mentions(members, ids, texts):
    by_id = {m.id: m for m in members}
    by_username = {m.username.lower(): m for m in members}
    by_username.update({m.alias.lower(): m for m in members if m.alias})
    chosen = set(int_list(ids or []))
    for txt in texts:
        for name in MENTION_RE.findall(txt or ""):
            m = by_username.get(name.lower().rstrip("."))
            if m:
                chosen.add(m.id)
    return [by_id[i] for i in sorted(chosen) if i in by_id and by_id[i].active]


def resolve_dependencies(company, raw):
    dep_ids = set(int_list(raw or []))
    if not dep_ids:
        return []
    visible_ids = {t.id for t, _ in visible_tasks(company, g.member)}
    if dep_ids - visible_ids:
        abort(400, "Alguna tarea de la que depende no existe o no la puedes ver.")
    return Task.query.filter(Task.id.in_(dep_ids), Task.company_id == company.id).all()


def resolve_tags(company, raw):
    ids = int_list(raw or [])
    tags = Tag.query.filter(Tag.id.in_(ids), Tag.company_id == company.id).all() if ids else []
    if len(tags) != len(ids):
        abort(400, "Alguna etiqueta ya no existe. Actualiza la página.")
    return tags


def inherited_process_id(deps):
    """Si todas las tareas previas que pertenecen a un proceso son del mismo, la nueva se une a él."""
    pids = {d.process_id for d in deps if d.process_id}
    return pids.pop() if len(pids) == 1 else None


def validate_statuses(raw, current) -> dict:
    if not isinstance(raw, dict):
        abort(400, "Formato de estados inválido.")
    out = {}
    for key in current:
        item = raw.get(key, current[key])
        if not isinstance(item, dict):
            abort(400, "Faltan estados por configurar.")
        label = clean(item.get("label"), 30)
        color = str(item.get("color") or "").strip()
        if not label:
            abort(400, "Cada estado necesita un nombre.")
        if not HEX_COLOR.fullmatch(color):
            abort(400, f"El color de “{label}” no es válido (usa el formato #RRGGBB).")
        out[key] = {"label": label, "color": color.lower()}
    labels = [v["label"].lower() for v in out.values()]
    if len(set(labels)) != len(labels):
        abort(400, "Cada estado debe tener un nombre distinto.")
    return out


# --------------------------------------------------------------------------- rutas

def register_routes(app: Flask) -> None:

    @app.before_request
    def load_context():
        g.company = None
        g.member = None
        g.is_admin = False
        g.customer = None
        if request.endpoint == "static":
            return None

        # Protección CSRF para la API: los fetch() propios envían este encabezado.
        if is_api() and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("X-Requested-With") != "fetch":
                return jsonify(error="Solicitud no permitida."), 400

        cid = session.get("company_id")
        if not cid:
            return None
        company = db.session.get(Company, cid)
        if company is None or not company.active:
            reset_session()
            return deny("El acceso de esta empresa fue desactivado. Contacta al administrador.")
        g.company = company

        customer_id = session.get("customer_id")
        if customer_id:
            customer = db.session.get(Customer, customer_id)
            if customer is None or not customer.active or customer.company_id != company.id:
                reset_session()
                return deny("Tu cuenta de cliente fue desactivada. Contacta a la empresa.", endpoint="customer_login")
            g.customer = customer
            return None

        mid = session.get("member_id")
        if mid:
            member = db.session.get(Member, mid)
            if member is None or not member.active or member.company_id != company.id:
                reset_session()
                return deny("Tu usuario fue desactivado.")
            g.member = member
        else:
            g.is_admin = bool(session.get("company_admin"))
        return None

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(409)
    @app.errorhandler(413)
    def handle_error(err):
        if is_api():
            if err.code == 413:
                return jsonify(error="El archivo es demasiado grande (máximo 5 MB)."), 413
            return jsonify(error=getattr(err, "description", "Error")), err.code
        return err

    # ---------------------------------------------------------------- páginas
    @app.route("/")
    def index():
        if g.customer:
            return redirect(url_for("customer_portal"))
        if g.member or g.is_admin:
            return redirect(url_for("board"))
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        """Acceso único: sirve para la cuenta de empresa y para cada miembro."""
        if request.method == "POST":
            username = clean(request.form.get("username"), 80).lower()
            password = request.form.get("password") or ""
            keys = [f"ip:{request.remote_addr or '?'}", f"user:{username}"]
            if is_locked(keys):
                flash("Demasiados intentos fallidos. Espera 15 minutos e inténtalo de nuevo.", "error")
                return redirect(url_for("login"))

            company = Company.query.filter_by(username=username).first()
            if company and company.check_password(password):
                clear_failures(keys[1:])
                if not company.active:
                    flash("Esta empresa no tiene acceso activo. Contacta al administrador.", "error")
                    return redirect(url_for("login"))
                reset_session()
                session.permanent = True
                session["company_id"] = company.id
                session["company_admin"] = True
                return redirect(url_for("company_admin"))

            for member in Member.query.filter_by(username=username).all():
                if member.check_password(password):
                    clear_failures(keys[1:])
                    if not member.company.active:
                        flash("Tu empresa no tiene acceso activo. Contacta al administrador.", "error")
                    elif not member.active:
                        flash("Tu usuario está desactivado. Habla con tu empresa.", "error")
                    else:
                        reset_session()
                        session.permanent = True
                        session["company_id"] = member.company_id
                        session["member_id"] = member.id
                        return redirect(url_for("board"))
                    return redirect(url_for("login"))
            register_failure(keys)
            flash("Usuario o contraseña incorrectos.", "error")
            return redirect(url_for("login"))
        return render_template("login.html")

    @app.route("/tablero")
    @login_required
    def board():
        return render_template("board.html", company=g.company, me=g.member, is_admin=g.is_admin,
                               new_orders=pedidos.count_unattended(g.company) if g.is_admin else 0)

    @app.route("/empresa/admin")
    @company_admin_required
    def company_admin():
        return render_template("company_admin.html", company=g.company,
                               new_orders=pedidos.count_unattended(g.company))

    @app.route("/salir")
    def logout():
        target = "customer_login" if g.customer else "login"
        reset_session()
        return redirect(url_for(target))

    # ---------------------------------------------------------------- cuenta maestra
    @app.route("/maestra/login", methods=["GET", "POST"])
    def master_login():
        if request.method == "POST":
            expected_user = os.environ.get("MASTER_USERNAME", "")
            expected_pass = os.environ.get("MASTER_PASSWORD", "")
            user = request.form.get("username", "")
            pwd = request.form.get("password", "")
            if (expected_user and expected_pass
                    and hmac.compare_digest(user.encode(), expected_user.encode())
                    and hmac.compare_digest(pwd.encode(), expected_pass.encode())):
                session.permanent = True
                session["master"] = True
                return redirect(url_for("master_panel"))
            flash("Credenciales de la cuenta maestra incorrectas.", "error")
        return render_template("master_login.html")

    @app.route("/maestra")
    @master_required
    def master_panel():
        return render_template("master.html")

    @app.route("/maestra/salir")
    def master_logout():
        session.pop("master", None)
        return redirect(url_for("master_login"))

    # ---------------------------------------------------------------- API: tablero
    @app.get("/api/tablero")
    @login_required
    def api_board():
        company = g.company
        members = company_members(company.id)
        visible = visible_tasks(company, g.member)
        tasks = [serialize_task(t, company, ctx) for t, ctx in visible]
        proc_ids = {t.process_id for t, _ in visible if t.process_id}
        processes = Process.query.filter(Process.id.in_(proc_ids)).all() if proc_ids else []

        # Filas del tablero: miembros activos (empresa) o quienes aparecen en mis tareas (miembro).
        in_tasks = {t["assigned_to_id"] for t in tasks}
        if g.is_admin:
            rows = [m for m in members if m.active or m.id in in_tasks]
        else:
            rows = [m for m in members if m.id in in_tasks or m.id == g.member.id]

        templates = ProcessTemplate.query.filter_by(company_id=company.id).order_by(ProcessTemplate.name).all()
        return jsonify(
            viewer={"type": "admin", "id": None, "name": company.name} if g.is_admin
            else {"type": "member", **g.member.to_dict()},
            company={"name": company.name, "require_due": company.require_due, "today": local_date().isoformat()},
            tags=[t.to_dict() for t in Tag.query.filter_by(company_id=company.id).order_by(Tag.name)],
            statuses=company.statuses(),
            rows=[m.to_dict() for m in rows],
            members=[m.to_dict() for m in members if m.active],
            assignable=sorted(assignable_ids(g.member, company, members)),
            teams=[t.to_dict() for t in Team.query.filter_by(company_id=company.id).order_by(Team.name)],
            presets=[p.to_dict() for p in presets_for(company.id)],
            templates=[t.to_dict() for t in templates if t.steps],
            processes=[serialize_process(p, company) for p in processes],
            tasks=tasks,
        )

    @app.post("/api/tareas")
    @login_required
    def api_create_task():
        """Crea una tarea por cada combinación persona x tarea (texto libre o preestablecidas)."""
        data = payload()
        company = g.company
        members = company_members(company.id)
        by_id = {m.id: m for m in members}
        allowed = assignable_ids(g.member, company, members)

        assignee_ids = int_list(data.get("assignees", data.get("assigned_to")))
        if not assignee_ids:
            abort(400, "Elige al menos a una persona.")
        assignees = sorted((check_assignee(a, by_id, allowed) for a in assignee_ids), key=lambda m: m.name.lower())

        description = clean(data.get("description"), 2000)
        preset_ids = int_list(data.get("preset_ids") or ([data["preset_id"]] if data.get("preset_id") else []))
        if preset_ids:
            found = {p.id: p for p in PresetTask.query.filter(
                PresetTask.id.in_(preset_ids),
                or_(PresetTask.company_id.is_(None), PresetTask.company_id == company.id)).all()}
            if len(found) != len(preset_ids):
                abort(400, "Alguna tarea preestablecida no existe.")
            items = [(found[i].title, description or (found[i].description or ""), found[i].id) for i in preset_ids]
        else:
            title = clean(data.get("title"), 200)
            if not title:
                abort(400, "Escribe el título de la tarea o elige una preestablecida.")
            items = [(title, description, None)]

        total = len(items) * len(assignees)
        if total > MAX_BATCH:
            abort(400, f"Son {total} tareas; el máximo por asignación es {MAX_BATCH}.")

        due_on = parse_due(data.get("due_on"), company)
        tags = resolve_tags(company, data.get("tags"))
        mentions = resolve_mentions(members, data.get("mentions"), [description] + [i[0] for i in items])
        deps = resolve_dependencies(company, data.get("depends_on"))
        process_id = inherited_process_id(deps)

        created = []
        for assignee in assignees:
            for title, desc, preset_id in items:
                task = Task(company_id=company.id, title=title, description=desc,
                            assigned_to_id=assignee.id, preset_id=preset_id, process_id=process_id,
                            created_by_id=g.member.id if g.member else None, due_on=due_on)
                task.mentions = list(mentions)
                task.tags = list(tags)
                task.depends_on = list(deps)
                db.session.add(task)
                created.append(task)
        db.session.commit()
        return jsonify(count=len(created), created=[serialize_task(t, company, False) for t in created]), 201

    @app.patch("/api/tareas/<int:task_id>")
    @login_required
    def api_update_task(task_id):
        """Persona asignada: estado, con comentario opcional al terminar. Quien asignó (o la empresa):
        nombre, detalles, responsable, fecha de término, etiquetas y dependencias."""
        task = Task.query.filter_by(id=task_id, company_id=g.company.id).first_or_404()
        data = payload()
        editing = {"title", "description", "assigned_to", "depends_on", "due_on", "tags"} & data.keys()
        statuses = g.company.statuses()

        if editing and not (g.is_admin or (g.member and task.created_by_id == g.member.id)):
            abort(403, "Solo quien asignó la tarea (o la empresa) puede editarla.")
        if "status" in data:
            if not g.member or task.assigned_to_id != g.member.id:
                abort(403, "Solo la persona asignada puede cambiar el estado.")
            if data["status"] not in statuses or data["status"] == "correccion":
                abort(400, "Estado inválido.")
            if task.status == "completada" and task.needs_review:
                abort(409, "La tarea ya fue aprobada. Quien la asignó puede devolverla si hace falta un cambio.")
            if data["status"] != "pendiente" and task.blocked:
                waiting = ", ".join(f"#{d.id} {d.title}" for d in task.depends_on if d.status != "completada")
                abort(409, f"Esta tarea está bloqueada hasta que se complete: {waiting}.")

        if "title" in data:
            title = clean(data["title"], 200)
            if not title:
                abort(400, "La tarea necesita un nombre.")
            task.title = title
        if "description" in data:
            task.description = clean(data["description"], 2000)
        if "assigned_to" in data:
            new_id = to_int(data["assigned_to"])
            if new_id != task.assigned_to_id:
                members = company_members(g.company.id)
                check_assignee(new_id, {m.id: m for m in members}, assignable_ids(g.member, g.company, members))
                task.assigned_to_id = new_id
                if task.status not in ("correccion", *CLOSING):  # la nueva persona aún no la empieza
                    task.status = "pendiente"
        if "due_on" in data:
            task.due_on = parse_due(data["due_on"], g.company, current=task.due_on)
        if "tags" in data:
            task.tags = resolve_tags(g.company, data["tags"])
        if "depends_on" in data:
            dep_ids = int_list(data["depends_on"] or [])
            # Solo tareas asignadas antes que esta: así nunca se forman ciclos.
            if any(d >= task.id for d in dep_ids):
                abort(400, "Una tarea solo puede depender de tareas asignadas antes que ella.")
            task.depends_on = resolve_dependencies(g.company, dep_ids)
        if "status" in data:
            status = data["status"]
            if status in ("revision", "completada"):  # terminar = enviar a revisión, salvo en tareas propias
                status = "revision" if task.needs_review else "completada"
            comment = clean(data.get("comment"), 2000) or None
            if status == "revision" and (task.status != "revision" or task.note_changed):
                task.reviews.append(TaskReview(kind="enviada", by_id=g.member.id, comment=comment))
            elif status == "completada" and comment:
                task.reviews.append(TaskReview(kind="terminada", by_id=g.member.id, comment=comment))
            task.status = status
            task.note_changed = False
            task.completed_at = utcnow() if status == "completada" else None
        db.session.commit()
        result = serialize_task(task, g.company, False)
        result["status_label"] = statuses[task.status]["label"]
        return jsonify(result)

    @app.post("/api/tareas/<int:task_id>/notas")
    @login_required
    def api_add_note(task_id):
        task = Task.query.filter_by(id=task_id, company_id=g.company.id).first_or_404()
        if not can_note(task):
            abort(403, "Dejan notas quien asignó la tarea, quien la realiza o la empresa.")
        text = clean(payload().get("text"), 4000)
        if not text:
            abort(400, "Escribe la nota.")
        task.notes.append(TaskNote(by_id=g.member.id if g.member else None, text=text))
        flag_note_change(task)
        db.session.commit()
        return jsonify(serialize_task(task, g.company, False)), 201

    @app.delete("/api/tareas/<int:task_id>/notas/<int:note_id>")
    @login_required
    def api_delete_note(task_id, note_id):
        task = Task.query.filter_by(id=task_id, company_id=g.company.id).first_or_404()
        note = next((n for n in task.notes if n.id == note_id), None)
        if note is None:
            abort(404, "La nota ya no existe.")
        if not g.is_admin and note.by_id != g.member.id:
            abort(403, "Solo quien escribió la nota (o la empresa) puede eliminarla.")
        task.notes.remove(note)
        flag_note_change(task)
        db.session.commit()
        return jsonify(serialize_task(task, g.company, False))

    def flag_note_change(task):
        """Si quien la realiza cambia sus notas después de entregarla, se avisa a quien revisa."""
        if (g.member and task.assigned_to_id == g.member.id and task.needs_review and task.status in CLOSING):
            task.note_changed = True

    @app.patch("/api/mi-perfil")
    @login_required
    def api_my_profile():
        """Cada miembro elige el color de su icono."""
        if not g.member:
            abort(403, "La cuenta de empresa no tiene icono propio.")
        g.member.color = valid_color(payload().get("color"), optional=True)
        db.session.commit()
        return jsonify(g.member.to_dict())

    @app.post("/api/tareas/<int:task_id>/revision")
    @login_required
    def api_review_task(task_id):
        """Quien asignó la tarea (o la empresa) la aprueba o la devuelve para corregir."""
        task = Task.query.filter_by(id=task_id, company_id=g.company.id).first_or_404()
        if not can_review(task):
            abort(403, "Solo quien asignó la tarea (o la empresa) puede revisarla.")
        data = payload()
        if not isinstance(data.get("approved"), bool):
            abort(400, "Indica si la tarea pasó la revisión.")
        if task.status not in ("revision", "completada"):
            abort(409, "La tarea no está en revisión.")
        if data["approved"]:
            if task.status == "completada" and not task.note_changed:
                abort(409, "La tarea ya estaba aprobada.")
            task.status = "completada"
            task.completed_at = task.completed_at or utcnow()
        else:
            task.status = "correccion"
            task.completed_at = None
        task.note_changed = False
        task.reviews.append(TaskReview(kind="aprobada" if data["approved"] else "devuelta",
                                       by_id=g.member.id if g.member else None,
                                       comment=clean(data.get("comment"), 2000) or None))
        db.session.commit()
        return jsonify(serialize_task(task, g.company, False))

    @app.delete("/api/tareas/<int:task_id>")
    @login_required
    def api_delete_task(task_id):
        task = Task.query.filter_by(id=task_id, company_id=g.company.id).first_or_404()
        if not g.is_admin and task.created_by_id != g.member.id:
            abort(403, "Solo quien asignó la tarea (o la empresa) puede eliminarla.")
        db.session.delete(task)
        db.session.commit()
        return jsonify(ok=True)

    # ---------------------------------------------------------------- API: procesos en la línea de tiempo
    @app.post("/api/procesos")
    @login_required
    def api_create_process():
        """Agrega un proceso preestablecido: crea sus pasos como tareas ligadas etapa por etapa."""
        data = payload()
        company = g.company
        template = ProcessTemplate.query.filter_by(id=to_int(data.get("template_id")),
                                                   company_id=company.id).first()
        if template is None:
            abort(400, "Elige un proceso preestablecido.")
        if not template.steps:
            abort(400, "Ese proceso no tiene pasos.")

        members = company_members(company.id)
        by_id = {m.id: m for m in members}
        allowed = assignable_ids(g.member, company, members)
        chosen = data.get("assignees") if isinstance(data.get("assignees"), dict) else {}
        step_assignee = {}
        for step in template.steps:
            aid = to_int(chosen.get(str(step.id), chosen.get(step.id)))
            if aid is None:
                aid = step.default_assignee_id or (g.member.id if g.member else None)
            if aid is None:
                abort(400, f"Elige quién hará el paso “{step.title}”.")
            check_assignee(aid, by_id, allowed, where=f" (paso “{step.title}”)")
            step_assignee[step.id] = aid

        mentions = resolve_mentions(members, data.get("mentions"), [])
        deps = resolve_dependencies(company, data.get("depends_on"))
        waits = data.get("waits") if isinstance(data.get("waits"), dict) else {}
        due, missing = step_due_dates(company, template, data.get("due_dates"))
        if missing:
            abort(400, missing_due_message(missing))
        process, created = instantiate_process(
            company, template, step_assignee, clean(data.get("name"), 150) or template.name,
            created_by_id=g.member.id if g.member else None, deps=deps, mentions=mentions, waits=waits, due=due)
        db.session.commit()
        return jsonify(process=serialize_process(process, company),
                       created=[serialize_task(t, company, False) for t in created]), 201

    @app.patch("/api/procesos/<int:process_id>")
    @login_required
    def api_rename_process(process_id):
        process = Process.query.filter_by(id=process_id, company_id=g.company.id).first_or_404()
        if not can_manage_process(process):
            abort(403, "Solo quien agregó el proceso (o la empresa) puede cambiarlo.")
        name = clean(payload().get("name"), 150)
        if not name:
            abort(400, "El proceso necesita un nombre.")
        process.name = name
        db.session.commit()
        return jsonify(serialize_process(process, g.company))

    @app.delete("/api/procesos/<int:process_id>")
    @login_required
    def api_delete_process(process_id):
        process = Process.query.filter_by(id=process_id, company_id=g.company.id).first_or_404()
        if not can_manage_process(process):
            abort(403, "Solo quien agregó el proceso (o la empresa) puede eliminarlo.")
        remove_process(process)
        db.session.commit()
        return jsonify(ok=True)

    # ---------------------------------------------------------------- exportar a PDF
    @app.get("/exportar.pdf")
    @login_required
    def export_pdf():
        company = g.company
        members = company_members(company.id)
        visible = visible_tasks(company, g.member)
        proc_ids = {t.process_id for t, _ in visible if t.process_id}
        processes = Process.query.filter(Process.id.in_(proc_ids)).all() if proc_ids else []
        # Los mismos filtros de procesos que el tablero (0 = tareas sin proceso).
        only = set(int_list(request.args["procesos"].split(","))) if "procesos" in request.args else None
        visible = [(t, ctx) for t, ctx in visible if (only is None or (t.process_id or 0) in only)
                   and (t.process_id or request.args.get("solo_procesos") != "1")]
        statuses = company.statuses()
        state_filter = request.args.get("estado", "")
        special = {"vencida": ("Vencidas", lambda t: t.overdue), "bloqueada": ("Bloqueadas", lambda t: t.blocked),
                   "vencida_asigne": ("Vencidas que asignó", lambda t: t.overdue and (
                       t.created_by_id == (g.member.id if g.member else None)))}
        state_name, state_match = special.get(state_filter) or (
            (statuses[state_filter]["label"], lambda t: t.status == state_filter) if state_filter in statuses
            else (None, None))
        team = None
        if g.is_admin and request.args.get("equipo"):
            team = Team.query.filter_by(id=to_int(request.args["equipo"]), company_id=company.id).first()
        tz_name = request.args.get("tz") or DEFAULT_TZ
        pdf = build_pdf(
            company=company,
            viewer_name=g.member.display if g.member else f"Cuenta de empresa ({company.name})",
            is_admin=g.is_admin,
            visible=visible,
            processes_by_id={p.id: p for p in processes},
            members_by_id={m.id: m for m in members},
            statuses=statuses,
            state_name=state_name,
            state_match=state_match,
            include_done=request.args.get("completadas", "1") != "0",
            team_id=team.id if team else None,
            team_name=team.name if team else None,
            tz_name=tz_name,
        )
        try:
            today = datetime.now(ZoneInfo(tz_name)).date().isoformat()
        except Exception:
            today = datetime.now(timezone.utc).date().isoformat()
        filename = f"maxitareas-{slugify(company.name)}-{today}.pdf"
        return Response(pdf, mimetype="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    # ---------------------------------------------------------------- API: admin empresa
    def member_payload(company):
        members = company_members(company.id)
        pending = dict(db.session.query(Task.assigned_to_id, db.func.count(Task.id))
                       .filter(Task.company_id == company.id, Task.status != "completada")
                       .group_by(Task.assigned_to_id).all())
        out = []
        for m in members:
            d = m.to_dict(include_login=True)
            d["pending"] = pending.get(m.id, 0)
            d["can_assign_to"] = sorted(assignable_ids(m, company, members) - {m.id})
            out.append(d)
        return out

    def config_payload(company):
        return {"name": company.name, "allow_peer_assign": company.allow_peer_assign,
                "statuses": company.statuses()}

    @app.get("/api/empresa/config")
    @company_admin_required
    def api_company_config():
        return jsonify(config_payload(g.company))

    @app.patch("/api/empresa/config")
    @company_admin_required
    def api_update_company_config():
        data = payload()
        if "allow_peer_assign" in data:
            g.company.allow_peer_assign = bool(data["allow_peer_assign"])
        if data.get("reset_statuses"):
            own = {k: v for k, v in g.company.statuses().items() if v.get("custom")}  # los agregados se conservan
            g.company.status_config = json.dumps(own, ensure_ascii=False) if own else None
        elif "statuses" in data:
            g.company.status_config = json.dumps(validate_statuses(data["statuses"], g.company.statuses()), ensure_ascii=False)
        db.session.commit()
        return jsonify(config_payload(g.company))

    @app.post("/api/empresa/estados")
    @company_admin_required
    def api_create_status():
        """Agrega un estado propio: una etapa de trabajo más, entre "en proceso" y la revisión."""
        data = payload()
        current = g.company.statuses()
        own = [k for k, v in current.items() if v.get("custom")]
        if len(own) >= MAX_CUSTOM_STATUSES:
            abort(400, f"Puedes agregar hasta {MAX_CUSTOM_STATUSES} estados.")
        key = f"c{max([int(k[1:]) for k in own], default=0) + 1}"
        current[key] = {"label": data.get("label"), "color": data.get("color")}
        g.company.status_config = json.dumps(validate_statuses(current, current), ensure_ascii=False)
        db.session.commit()
        return jsonify(config_payload(g.company)), 201

    @app.delete("/api/empresa/estados/<key>")
    @company_admin_required
    def api_delete_status(key):
        current = g.company.statuses()
        if not current.get(key, {}).get("custom"):
            abort(400, "Los estados del sistema no se pueden eliminar, solo renombrar.")
        moved = Task.query.filter_by(company_id=g.company.id, status=key).update({"status": "en_proceso"})
        del current[key]
        g.company.status_config = json.dumps(validate_statuses(current, current), ensure_ascii=False)
        db.session.commit()
        return jsonify(**config_payload(g.company), moved=moved)

    # ---- etiquetas de las tareas
    def save_tag(tag, data):
        if "name" in data or tag.id is None:
            name = clean(data.get("name"), 40)
            if not name:
                abort(400, "Escribe el nombre de la etiqueta.")
            if any(t.id != tag.id and t.name.lower() == name.lower()
                   for t in Tag.query.filter_by(company_id=g.company.id)):
                abort(400, f"Ya existe la etiqueta “{name}”.")
            tag.name = name
        if "color" in data or tag.id is None:
            tag.color = valid_color(data.get("color"))
        db.session.add(tag)
        db.session.commit()
        return jsonify(tag.to_dict())

    @app.get("/api/empresa/etiquetas")
    @company_admin_required
    def api_list_tags():
        return jsonify([t.to_dict() for t in Tag.query.filter_by(company_id=g.company.id).order_by(Tag.name)])

    @app.post("/api/empresa/etiquetas")
    @company_admin_required
    def api_create_tag():
        if Tag.query.filter_by(company_id=g.company.id).count() >= MAX_TAGS:
            abort(400, f"Puedes tener hasta {MAX_TAGS} etiquetas.")
        return save_tag(Tag(company_id=g.company.id), payload()), 201

    @app.patch("/api/empresa/etiquetas/<int:tag_id>")
    @company_admin_required
    def api_update_tag(tag_id):
        return save_tag(Tag.query.filter_by(id=tag_id, company_id=g.company.id).first_or_404(), payload())

    @app.delete("/api/empresa/etiquetas/<int:tag_id>")
    @company_admin_required
    def api_delete_tag(tag_id):
        tag = Tag.query.filter_by(id=tag_id, company_id=g.company.id).first_or_404()
        for task in Task.query.filter(Task.company_id == g.company.id, Task.tags.any(Tag.id == tag.id)):
            task.tags.remove(tag)
        db.session.delete(tag)
        db.session.commit()
        return jsonify(ok=True)

    @app.get("/api/empresa/miembros")
    @company_admin_required
    def api_list_members():
        return jsonify(member_payload(g.company))

    @app.post("/api/empresa/miembros")
    @company_admin_required
    def api_create_member():
        data = payload()
        name = clean(data.get("name"), 120)
        if not name:
            abort(400, "Escribe el nombre completo.")
        username = validate_username(data.get("username"))
        alias = validate_alias(data.get("alias") or username, g.company.id)
        password = validate_password(data.get("password"))
        member = Member(company_id=g.company.id, name=name, alias=alias, username=username)
        member.set_password(password)
        apply_org_fields(member, data)
        db.session.add(member)
        db.session.commit()
        return jsonify(member.to_dict(include_login=True)), 201

    def apply_org_fields(member, data):
        """Equipo, jefe directo y permiso global, con validaciones de jerarquía."""
        company_id = g.company.id
        if "team_id" in data:
            tid = to_int(data["team_id"])
            if not tid:
                member.team_id = None
            else:
                team = Team.query.filter_by(id=tid, company_id=company_id).first()
                if not team:
                    abort(400, "El equipo no existe.")
                member.team_id = team.id
        if "manager_id" in data:
            mid = to_int(data["manager_id"])
            if not mid:
                member.manager_id = None
            else:
                manager = Member.query.filter_by(id=mid, company_id=company_id).first()
                if not manager:
                    abort(400, "El jefe elegido no existe.")
                if member.id:
                    if mid == member.id:
                        abort(400, "Un miembro no puede ser su propio jefe.")
                    members = Member.query.filter_by(company_id=company_id).all()
                    if mid in descendants(member.id, children_map(members)):
                        abort(400, f"{manager.name} depende de {member.name}; eso crearía un ciclo en la jerarquía.")
                member.manager_id = mid
        if "can_assign_all" in data:
            member.can_assign_all = bool(data["can_assign_all"])

    @app.patch("/api/empresa/miembros/<int:member_id>")
    @company_admin_required
    def api_update_member(member_id):
        member = Member.query.filter_by(id=member_id, company_id=g.company.id).first_or_404()
        data = payload()
        if "active" in data:
            member.active = bool(data["active"])
        if "name" in data and clean(data["name"], 120):
            member.name = clean(data["name"], 120)
        if "alias" in data:
            member.alias = validate_alias(data["alias"], g.company.id, exclude_member_id=member.id)
        if "username" in data:
            member.username = validate_username(data["username"], exclude_member_id=member.id)
        if "color" in data:
            member.color = valid_color(data["color"], optional=True)
        if data.get("password"):
            member.set_password(validate_password(data["password"]))
        apply_org_fields(member, data)
        db.session.commit()
        return jsonify(member.to_dict(include_login=True))

    @app.post("/api/empresa/miembros/<int:member_id>/transferir")
    @company_admin_required
    def api_transfer_member_tasks(member_id):
        """Pasa todas las tareas pendientes (y en proceso) de un miembro a otro, p. ej. si renuncia."""
        source = Member.query.filter_by(id=member_id, company_id=g.company.id).first_or_404()
        data = payload()
        target = Member.query.filter_by(id=to_int(data.get("to")), company_id=g.company.id).first()
        if target is None or not target.active:
            abort(400, "Elige a un miembro activo que recibirá las tareas.")
        if target.id == source.id:
            abort(400, "Elige a otra persona.")
        tasks = Task.query.filter(Task.company_id == g.company.id, Task.assigned_to_id == source.id,
                                  Task.status != "completada").all()
        for task in tasks:
            task.assigned_to_id = target.id
            if task.status not in ("correccion", *CLOSING):  # la nueva persona aún no la empieza
                task.status = "pendiente"
        # Los procesos preestablecidos que lo sugerían como responsable ahora sugieren a la nueva persona.
        steps = (ProcessTemplateStep.query.join(ProcessTemplate)
                 .filter(ProcessTemplate.company_id == g.company.id,
                         ProcessTemplateStep.default_assignee_id == source.id).all())
        for step in steps:
            step.default_assignee_id = target.id
        cfg = g.company.order_settings()
        if cfg["fallback_assignee_id"] == source.id:
            g.company.order_config = json.dumps({**cfg, "fallback_assignee_id": target.id}, ensure_ascii=False)
        if data.get("deactivate"):
            source.active = False
        db.session.commit()
        return jsonify(moved=len(tasks), template_steps=len(steps), deactivated=not source.active,
                       source=source.display, target=target.display)

    @app.get("/api/empresa/equipos")
    @company_admin_required
    def api_list_teams():
        return jsonify([t.to_dict() for t in Team.query.filter_by(company_id=g.company.id).order_by(Team.name)])

    @app.post("/api/empresa/equipos")
    @company_admin_required
    def api_create_team():
        name = clean(payload().get("name"), 120)
        if not name:
            abort(400, "Escribe el nombre del equipo.")
        team = Team(company_id=g.company.id, name=name)
        db.session.add(team)
        db.session.commit()
        return jsonify(team.to_dict()), 201

    @app.delete("/api/empresa/equipos/<int:team_id>")
    @company_admin_required
    def api_delete_team(team_id):
        team = Team.query.filter_by(id=team_id, company_id=g.company.id).first_or_404()
        Member.query.filter_by(team_id=team.id).update({"team_id": None})
        db.session.delete(team)
        db.session.commit()
        return jsonify(ok=True)

    @app.get("/api/empresa/preestablecidas")
    @company_admin_required
    def api_company_presets():
        return jsonify([p.to_dict() for p in presets_for(g.company.id)])

    @app.post("/api/empresa/preestablecidas")
    @company_admin_required
    def api_create_company_preset():
        data = payload()
        title = clean(data.get("title"), 200)
        if not title:
            abort(400, "Escribe el nombre de la tarea.")
        preset = PresetTask(company_id=g.company.id, title=title,
                            description=clean(data.get("description"), 2000))
        db.session.add(preset)
        db.session.commit()
        return jsonify(preset.to_dict()), 201

    @app.delete("/api/empresa/preestablecidas/<int:preset_id>")
    @company_admin_required
    def api_delete_company_preset(preset_id):
        preset = PresetTask.query.filter_by(id=preset_id, company_id=g.company.id).first_or_404()
        db.session.delete(preset)
        db.session.commit()
        return jsonify(ok=True)

    # ---- procesos preestablecidos (plantillas)
    def save_template(template, data):
        name = clean(data.get("name"), 150)
        if not name:
            abort(400, "Escribe el nombre del proceso.")
        steps = data.get("steps")
        if not isinstance(steps, list) or not steps:
            abort(400, "Agrega al menos un paso.")
        if len(steps) > MAX_TEMPLATE_STEPS:
            abort(400, f"Un proceso puede tener hasta {MAX_TEMPLATE_STEPS} pasos.")
        member_ids = {m.id for m in company_members(g.company.id)}
        parsed, stage = [], 0
        for i, raw in enumerate(steps):
            raw = raw if isinstance(raw, dict) else {}
            title = clean(raw.get("title"), 200)
            if not title:
                abort(400, f"El paso {i + 1} no tiene nombre.")
            if not (raw.get("parallel") and i > 0):
                stage += 1
            assignee = to_int(raw.get("default_assignee_id")) or None
            if assignee and assignee not in member_ids:
                abort(400, f"El responsable del paso {i + 1} no existe.")
            days = raw.get("due_days")
            if days in (None, ""):
                days = None
            elif to_int(days) is None or not 0 <= to_int(days) <= 3650:
                abort(400, f"El plazo del paso {i + 1} debe ser un número de días entre 0 y 3650.")
            requires = True if i == 0 else bool(raw.get("requires_previous", True))
            parsed.append(ProcessTemplateStep(position=i, stage=stage, title=title,
                                              description=clean(raw.get("description"), 2000),
                                              default_assignee_id=assignee, requires_previous=requires,
                                              due_days=to_int(days)))
        template.name = name
        template.description = clean(data.get("description"), 2000)
        template.steps.clear()
        template.steps.extend(parsed)

    @app.get("/api/empresa/procesos")
    @company_admin_required
    def api_list_templates():
        templates = ProcessTemplate.query.filter_by(company_id=g.company.id).order_by(ProcessTemplate.name).all()
        return jsonify([t.to_dict() for t in templates])

    @app.post("/api/empresa/procesos")
    @company_admin_required
    def api_create_template():
        template = ProcessTemplate(company_id=g.company.id, name="")
        save_template(template, payload())
        db.session.add(template)
        db.session.commit()
        return jsonify(template.to_dict()), 201

    @app.put("/api/empresa/procesos/<int:template_id>")
    @company_admin_required
    def api_update_template(template_id):
        template = ProcessTemplate.query.filter_by(id=template_id, company_id=g.company.id).first_or_404()
        save_template(template, payload())
        db.session.commit()
        return jsonify(template.to_dict())

    @app.delete("/api/empresa/procesos/<int:template_id>")
    @company_admin_required
    def api_delete_template(template_id):
        template = ProcessTemplate.query.filter_by(id=template_id, company_id=g.company.id).first_or_404()
        # Los procesos ya agregados a la línea de tiempo se conservan.
        Process.query.filter_by(template_id=template.id).update({"template_id": None})
        db.session.delete(template)
        db.session.commit()
        return jsonify(ok=True)

    # ---------------------------------------------------------------- API: cuenta maestra
    @app.get("/api/maestra/empresas")
    @master_required
    def api_list_companies():
        return jsonify([c.to_dict() for c in Company.query.order_by(Company.name).all()])

    @app.post("/api/maestra/empresas")
    @master_required
    def api_create_company():
        data = payload()
        name = clean(data.get("name"), 120)
        username = clean(data.get("username"), 80).lower()
        password = str(data.get("password") or "")
        if not name or not username:
            abort(400, "Nombre y usuario son obligatorios.")
        if len(password) < 8:
            abort(400, "La contraseña de empresa debe tener al menos 8 caracteres.")
        if username_taken(username):
            abort(400, "Ese usuario ya está en uso.")
        company = Company(name=name, username=username)
        company.set_password(password)
        db.session.add(company)
        db.session.commit()
        return jsonify(company.to_dict()), 201

    @app.patch("/api/maestra/empresas/<int:company_id>")
    @master_required
    def api_update_company(company_id):
        company = db.get_or_404(Company, company_id)
        data = payload()
        if "active" in data:
            company.active = bool(data["active"])
        if "require_due" in data:
            company.require_due = bool(data["require_due"])
        if "name" in data and clean(data["name"], 120):
            company.name = clean(data["name"], 120)
        if data.get("password"):
            if len(str(data["password"])) < 8:
                abort(400, "La contraseña de empresa debe tener al menos 8 caracteres.")
            company.set_password(str(data["password"]))
        db.session.commit()
        return jsonify(company.to_dict())

    @app.get("/api/maestra/preestablecidas")
    @master_required
    def api_global_presets():
        presets = PresetTask.query.filter(PresetTask.company_id.is_(None)).order_by(PresetTask.title).all()
        return jsonify([p.to_dict() for p in presets])

    @app.post("/api/maestra/preestablecidas")
    @master_required
    def api_create_global_preset():
        data = payload()
        title = clean(data.get("title"), 200)
        if not title:
            abort(400, "Escribe el nombre de la tarea.")
        preset = PresetTask(company_id=None, title=title, description=clean(data.get("description"), 2000))
        db.session.add(preset)
        db.session.commit()
        return jsonify(preset.to_dict()), 201

    @app.delete("/api/maestra/preestablecidas/<int:preset_id>")
    @master_required
    def api_delete_global_preset(preset_id):
        preset = PresetTask.query.filter(PresetTask.id == preset_id,
                                         PresetTask.company_id.is_(None)).first_or_404()
        db.session.delete(preset)
        db.session.commit()
        return jsonify(ok=True)

    # ---- estados del pedido (para todas las empresas)
    def stage_list():
        return [s.to_dict() for s in OrderStage.query.filter_by(active=True)
                .order_by(OrderStage.position, OrderStage.id)]

    @app.get("/api/maestra/estados-pedido")
    @master_required
    def api_order_stages():
        return jsonify(stage_list())

    @app.put("/api/maestra/estados-pedido")
    @master_required
    def api_save_order_stages():
        """Recibe la lista completa en orden. Los que ya no vienen se retiran, pero los pedidos
        que los tienen los conservan."""
        raw = payload().get("stages")
        if not isinstance(raw, list) or len(raw) > 20:
            abort(400, "Puede haber hasta 20 estados del pedido.")
        current = {s.id: s for s in OrderStage.query.filter_by(active=True)}
        names, kept = set(), set()
        for i, item in enumerate(raw):
            item = item if isinstance(item, dict) else {}
            name, emoji = clean(item.get("name"), 40), clean(item.get("emoji"), 32)
            if not name:
                abort(400, f"El estado {i + 1} no tiene nombre.")
            if name.lower() in names:
                abort(400, f"El estado “{name}” está repetido.")
            names.add(name.lower())
            stage = current.get(to_int(item.get("id")))
            if stage is None:
                stage = OrderStage()
                db.session.add(stage)
            else:
                kept.add(stage.id)
            stage.position, stage.name, stage.emoji, stage.closes = i, name, emoji, bool(item.get("closes"))
        for stage in current.values():
            if stage.id not in kept:
                stage.active = False
        db.session.commit()
        return jsonify(stage_list())

    @app.get("/healthz")
    def healthz():
        return "ok"


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
