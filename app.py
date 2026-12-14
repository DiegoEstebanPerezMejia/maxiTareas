"""Sistema de administración de tareas multiempresa.

Niveles de acceso (todos entran por la misma pantalla, en un solo paso):
  1. Cuenta maestra  -> da o quita acceso a empresas (y por ende a sus miembros).
  2. Cuenta empresa  -> asocia a sus miembros, arma equipos y la jerarquía (quién asigna a quién)
                        y ve todas las tareas de la empresa.
  3. Miembro         -> ve solo las tareas donde participa (asignado, creador o mencionado).
"""
import hmac
import os
import re
from collections import defaultdict, deque
from datetime import timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from sqlalchemy import or_
from werkzeug.middleware.proxy_fix import ProxyFix

from models import (STATUSES, Company, Member, PresetTask, Task, Team, db, migrate,
                    utcnow)

MENTION_RE = re.compile(r"@([\w.\-]+)")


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
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=on_render or os.environ.get("COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )

    db.init_app(app)
    with app.app_context():
        migrate()

    register_routes(app)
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


def int_list(values) -> set:
    out = set()
    for v in values or []:
        try:
            out.add(int(v))
        except (TypeError, ValueError):
            pass
    return out


def username_taken(username: str, exclude_member_id=None) -> bool:
    """Los usuarios son únicos en todo el sistema (empresas y miembros) para entrar en un solo paso."""
    if Company.query.filter_by(username=username).first():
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


# ---- visibilidad

def visible_tasks(company, member):
    """Lista ordenada por fecha de asignación. Un miembro ve las tareas donde participa
    (asignado, creador o mencionado) y, como contexto, las tareas ligadas por dependencia."""
    tasks = (Task.query.filter_by(company_id=company.id)
             .order_by(Task.created_at.asc(), Task.id.asc()).all())
    if member is None:
        return [(t, False) for t in tasks]

    own = {t.id for t in tasks
           if t.assigned_to_id == member.id or t.created_by_id == member.id
           or any(m.id == member.id for m in t.mentions)}
    related = set()
    for t in tasks:
        if t.id in own:
            related.update(d.id for d in t.depends_on)
            related.update(d.id for d in t.dependents)
    return [(t, t.id not in own) for t in tasks if t.id in own or t.id in related]


def serialize_task(task, company, context: bool):
    data = task.to_dict(company.name)
    data["context"] = context
    if context:  # de las tareas ajenas solo se muestra lo necesario para entender el proceso
        data["description"] = ""
        data["mentions"] = []
    return data


# --------------------------------------------------------------------------- rutas

def register_routes(app: Flask) -> None:

    @app.before_request
    def load_context():
        g.company = None
        g.member = None
        g.is_admin = False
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
    def handle_error(err):
        if is_api():
            return jsonify(error=getattr(err, "description", "Error")), err.code
        return err

    # ---------------------------------------------------------------- páginas
    @app.route("/")
    def index():
        if g.member or g.is_admin:
            return redirect(url_for("board"))
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        """Acceso único: sirve para la cuenta de empresa y para cada miembro."""
        if request.method == "POST":
            username = clean(request.form.get("username"), 80).lower()
            password = request.form.get("password") or ""

            company = Company.query.filter_by(username=username).first()
            if company and company.check_password(password):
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
            flash("Usuario o contraseña incorrectos.", "error")
        return render_template("login.html")

    @app.route("/tablero")
    @login_required
    def board():
        return render_template("board.html", company=g.company, me=g.member, is_admin=g.is_admin)

    @app.route("/empresa/admin")
    @company_admin_required
    def company_admin():
        return render_template("company_admin.html", company=g.company)

    @app.route("/salir")
    def logout():
        reset_session()
        return redirect(url_for("login"))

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
        members = Member.query.filter_by(company_id=company.id).order_by(Member.name).all()
        visible = visible_tasks(company, g.member)
        tasks = [serialize_task(t, company, ctx) for t, ctx in visible]

        # Filas del tablero: miembros activos (empresa) o quienes aparecen en mis tareas (miembro).
        in_tasks = {t["assigned_to_id"] for t in tasks}
        if g.is_admin:
            rows = [m for m in members if m.active or m.id in in_tasks]
        else:
            rows = [m for m in members if m.id in in_tasks or m.id == g.member.id]

        return jsonify(
            viewer={"type": "admin", "id": None, "name": company.name} if g.is_admin
            else {"type": "member", **g.member.to_dict()},
            company={"name": company.name},
            rows=[m.to_dict() for m in rows],
            members=[m.to_dict() for m in members if m.active],
            assignable=sorted(assignable_ids(g.member, company, members)),
            teams=[t.to_dict() for t in Team.query.filter_by(company_id=company.id).order_by(Team.name)],
            presets=[p.to_dict() for p in presets_for(company.id)],
            tasks=tasks,
        )

    @app.post("/api/tareas")
    @login_required
    def api_create_task():
        data = payload()
        company = g.company
        members = Member.query.filter_by(company_id=company.id).all()
        by_id = {m.id: m for m in members}

        try:
            assignee_id = int(data.get("assigned_to"))
        except (TypeError, ValueError):
            abort(400, "Elige a quién asignar la tarea.")
        assignee = by_id.get(assignee_id)
        if not assignee or not assignee.active:
            abort(400, "El miembro no existe o está inactivo.")
        if assignee_id not in assignable_ids(g.member, company, members):
            abort(403, f"Por la jerarquía de la empresa no puedes asignar tareas a {assignee.name}.")

        preset = None
        if data.get("preset_id"):
            preset = PresetTask.query.filter(
                PresetTask.id == int(data["preset_id"]),
                or_(PresetTask.company_id.is_(None), PresetTask.company_id == company.id),
            ).first()
            if not preset:
                abort(400, "La tarea preestablecida no existe.")
            title = preset.title
            description = clean(data.get("description"), 2000) or (preset.description or "")
        else:
            title = clean(data.get("title"), 200)
            description = clean(data.get("description"), 2000)
            if not title:
                abort(400, "Escribe el título de la tarea.")

        # Menciones: las elegidas en la lista + las escritas como @usuario en el texto.
        mention_ids = int_list(data.get("mentions"))
        by_username = {m.username: m for m in members}
        for name in MENTION_RE.findall(f"{title} {description}"):
            m = by_username.get(name.lower().rstrip("."))
            if m:
                mention_ids.add(m.id)
        mentions = [by_id[i] for i in mention_ids if i in by_id and by_id[i].active]

        # Dependencias: solo tareas que quien asigna puede ver.
        dep_ids = int_list(data.get("depends_on"))
        visible_ids = {t.id for t, _ in visible_tasks(company, g.member)}
        if dep_ids - visible_ids:
            abort(400, "Alguna tarea de la que depende no existe o no la puedes ver.")
        deps = Task.query.filter(Task.id.in_(dep_ids)).all() if dep_ids else []

        task = Task(company_id=company.id, title=title, description=description,
                    assigned_to_id=assignee.id,
                    created_by_id=g.member.id if g.member else None,
                    preset_id=preset.id if preset else None)
        task.mentions = mentions
        task.depends_on = deps
        db.session.add(task)
        db.session.commit()
        return jsonify(serialize_task(task, company, False)), 201

    @app.patch("/api/tareas/<int:task_id>")
    @login_required
    def api_update_task(task_id):
        task = Task.query.filter_by(id=task_id, company_id=g.company.id).first_or_404()
        if not g.member or task.assigned_to_id != g.member.id:
            abort(403, "Solo la persona asignada puede cambiar el estado.")
        status = payload().get("status")
        if status not in STATUSES:
            abort(400, "Estado inválido.")
        if status != "pendiente" and task.blocked:
            waiting = ", ".join(f"#{d.id} {d.title}" for d in task.depends_on if d.status != "completada")
            abort(409, f"Esta tarea está bloqueada hasta que se complete: {waiting}.")
        task.status = status
        task.completed_at = utcnow() if status == "completada" else None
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

    # ---------------------------------------------------------------- API: admin empresa
    def member_payload(company):
        members = Member.query.filter_by(company_id=company.id).order_by(Member.name).all()
        out = []
        for m in members:
            d = m.to_dict()
            d["can_assign_to"] = sorted(assignable_ids(m, company, members) - {m.id})
            out.append(d)
        return out

    @app.get("/api/empresa/config")
    @company_admin_required
    def api_company_config():
        return jsonify(name=g.company.name, allow_peer_assign=g.company.allow_peer_assign)

    @app.patch("/api/empresa/config")
    @company_admin_required
    def api_update_company_config():
        data = payload()
        if "allow_peer_assign" in data:
            g.company.allow_peer_assign = bool(data["allow_peer_assign"])
        db.session.commit()
        return jsonify(name=g.company.name, allow_peer_assign=g.company.allow_peer_assign)

    @app.get("/api/empresa/miembros")
    @company_admin_required
    def api_list_members():
        return jsonify(member_payload(g.company))

    @app.post("/api/empresa/miembros")
    @company_admin_required
    def api_create_member():
        data = payload()
        name = clean(data.get("name"), 120)
        username = clean(data.get("username"), 80).lower()
        password = str(data.get("password") or "")
        if not name or not username:
            abort(400, "Nombre y usuario son obligatorios.")
        if not re.fullmatch(r"[a-z0-9._\-]+", username):
            abort(400, "El usuario solo puede tener letras, números, punto, guion y guion bajo.")
        if len(password) < 6:
            abort(400, "La contraseña debe tener al menos 6 caracteres.")
        if username_taken(username):
            abort(400, "Ese usuario ya está en uso. Prueba con otro (p. ej. nombre.empresa).")
        member = Member(company_id=g.company.id, name=name, username=username)
        member.set_password(password)
        apply_org_fields(member, data)
        db.session.add(member)
        db.session.commit()
        return jsonify(member.to_dict()), 201

    def apply_org_fields(member, data):
        """Equipo, jefe directo y permiso global, con validaciones de jerarquía."""
        company_id = g.company.id
        if "team_id" in data:
            tid = data["team_id"]
            if tid in (None, "", 0):
                member.team_id = None
            else:
                team = Team.query.filter_by(id=int(tid), company_id=company_id).first()
                if not team:
                    abort(400, "El equipo no existe.")
                member.team_id = team.id
        if "manager_id" in data:
            mid = data["manager_id"]
            if mid in (None, "", 0):
                member.manager_id = None
            else:
                mid = int(mid)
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
        if data.get("password"):
            if len(str(data["password"])) < 6:
                abort(400, "La contraseña debe tener al menos 6 caracteres.")
            member.set_password(str(data["password"]))
        apply_org_fields(member, data)
        db.session.commit()
        return jsonify(member.to_dict())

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

    @app.get("/healthz")
    def healthz():
        return "ok"


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
