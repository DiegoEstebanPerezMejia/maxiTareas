"""Sistema de administración de tareas multiempresa.

Niveles de acceso:
  1. Cuenta maestra  -> da o quita acceso a empresas (y por ende a sus miembros).
  2. Cuenta empresa  -> abre la sesión de la empresa y administra miembros/tareas preestablecidas.
  3. Miembro         -> dentro de la sesión de la empresa, entra con su propio usuario.
"""
import hmac
import os
from datetime import timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from sqlalchemy import or_
from werkzeug.middleware.proxy_fix import ProxyFix

from models import STATUSES, Company, Member, PresetTask, Task, db, utcnow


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
        db.create_all()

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


def master_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not session.get("master"):
            return deny("Inicia sesión como cuenta maestra.", endpoint="master_login")
        return f(*a, **kw)
    return wrapper


def company_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not g.company:
            return deny("Inicia sesión con la cuenta de la empresa.")
        return f(*a, **kw)
    return wrapper


def company_admin_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not g.company:
            return deny("Inicia sesión con la cuenta de la empresa.")
        if not session.get("company_admin"):
            return deny("Confirma la contraseña de la empresa para administrar.", 403, "company_admin_access")
        return f(*a, **kw)
    return wrapper


def member_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if not g.company:
            return deny("Inicia sesión con la cuenta de la empresa.")
        if not g.member:
            return deny("Inicia sesión con tu usuario.", endpoint="member_login")
        return f(*a, **kw)
    return wrapper


def payload() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "Se esperaba JSON.")
    return data


def clean(value, max_len: int) -> str:
    return (str(value or "")).strip()[:max_len]


def presets_for(company_id: int):
    return (PresetTask.query
            .filter(or_(PresetTask.company_id.is_(None), PresetTask.company_id == company_id))
            .order_by(PresetTask.company_id.isnot(None), PresetTask.title)
            .all())


# --------------------------------------------------------------------------- rutas

def register_routes(app: Flask) -> None:

    @app.before_request
    def load_context():
        g.company = None
        g.member = None
        if request.endpoint == "static":
            return None

        # Protección CSRF para la API: los fetch() propios envían este encabezado,
        # un formulario de otro sitio no puede hacerlo.
        if is_api() and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("X-Requested-With") != "fetch":
                return jsonify(error="Solicitud no permitida."), 400

        cid = session.get("company_id")
        if not cid:
            return None
        company = db.session.get(Company, cid)
        if company is None or not company.active:
            # La cuenta maestra revocó el acceso: se expulsa a todos los de la empresa.
            master = session.get("master")
            session.clear()
            if master:
                session["master"] = True
            return deny("El acceso de esta empresa fue desactivado. Contacta al administrador.")
        g.company = company

        mid = session.get("member_id")
        if mid:
            member = db.session.get(Member, mid)
            if member is None or not member.active or member.company_id != company.id:
                session.pop("member_id", None)
                return deny("Tu usuario fue desactivado.", endpoint="member_login")
            g.member = member
        return None

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def handle_error(err):
        if is_api():
            return jsonify(error=getattr(err, "description", "Error")), err.code
        return err

    # ---------------------------------------------------------------- páginas
    @app.route("/")
    def index():
        if g.member:
            return redirect(url_for("board"))
        if g.company:
            return redirect(url_for("member_login"))
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        """Paso 1: acceso de la empresa."""
        if request.method == "POST":
            username = clean(request.form.get("username"), 80).lower()
            company = Company.query.filter_by(username=username).first()
            if company and company.check_password(request.form.get("password")):
                if not company.active:
                    flash("Esta empresa no tiene acceso activo. Contacta al administrador.", "error")
                    return redirect(url_for("login"))
                master = session.get("master")
                session.clear()
                if master:
                    session["master"] = True
                session.permanent = True
                session["company_id"] = company.id
                session["company_admin"] = True  # quien conoce la clave de empresa la administra
                return redirect(url_for("member_login"))
            flash("Usuario o contraseña de empresa incorrectos.", "error")
        return render_template("login_company.html")

    @app.route("/miembros/login", methods=["GET", "POST"])
    @company_required
    def member_login():
        """Paso 2: dentro de la sesión de la empresa, cada miembro entra con su usuario."""
        if g.member:
            return redirect(url_for("board"))
        if request.method == "POST":
            username = clean(request.form.get("username"), 80).lower()
            member = Member.query.filter_by(company_id=g.company.id, username=username).first()
            if member and member.check_password(request.form.get("password")):
                if not member.active:
                    flash("Tu usuario está desactivado.", "error")
                    return redirect(url_for("member_login"))
                session["member_id"] = member.id
                session.pop("company_admin", None)  # un miembro no hereda permisos de admin
                return redirect(url_for("board"))
            flash("Usuario o contraseña incorrectos.", "error")
        return render_template("login_member.html", company=g.company,
                               is_admin=bool(session.get("company_admin")))

    @app.route("/empresa/acceso", methods=["GET", "POST"])
    @company_required
    def company_admin_access():
        """Volver a pedir la clave de empresa para entrar a la administración."""
        if request.method == "POST":
            if g.company.check_password(request.form.get("password")):
                session["company_admin"] = True
                return redirect(url_for("company_admin"))
            flash("Contraseña de empresa incorrecta.", "error")
        return render_template("company_access.html", company=g.company)

    @app.route("/empresa/admin")
    @company_admin_required
    def company_admin():
        return render_template("company_admin.html", company=g.company)

    @app.route("/tablero")
    @member_required
    def board():
        return render_template("board.html", company=g.company, me=g.member)

    @app.route("/salir")
    def logout_member():
        session.pop("member_id", None)
        session.pop("company_admin", None)
        return redirect(url_for("member_login") if g.company else url_for("login"))

    @app.route("/salir-empresa")
    def logout_company():
        master = session.get("master")
        session.clear()
        if master:
            session["master"] = True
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
    @member_required
    def api_board():
        members = (Member.query.filter_by(company_id=g.company.id, active=True)
                   .order_by(Member.name).all())
        tasks = (Task.query.filter_by(company_id=g.company.id)
                 .order_by(Task.created_at.desc()).all())
        by_member = {m.id: [] for m in members}
        for t in tasks:
            if t.assigned_to_id in by_member:
                by_member[t.assigned_to_id].append(t.to_dict())
        # El usuario actual aparece primero.
        members.sort(key=lambda m: (m.id != g.member.id, m.name.lower()))
        return jsonify(
            me=g.member.to_dict(),
            members=[{**m.to_dict(), "tasks": by_member[m.id]} for m in members],
            presets=[p.to_dict() for p in presets_for(g.company.id)],
        )

    @app.post("/api/tareas")
    @member_required
    def api_create_task():
        data = payload()
        try:
            assignee_id = int(data.get("assigned_to"))
        except (TypeError, ValueError):
            abort(400, "Elige a quién asignar la tarea.")
        assignee = Member.query.filter_by(id=assignee_id, company_id=g.company.id, active=True).first()
        if not assignee:
            abort(400, "El miembro no existe o está inactivo.")

        preset = None
        if data.get("preset_id"):
            preset = PresetTask.query.filter(
                PresetTask.id == int(data["preset_id"]),
                or_(PresetTask.company_id.is_(None), PresetTask.company_id == g.company.id),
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

        task = Task(company_id=g.company.id, title=title, description=description,
                    assigned_to_id=assignee.id, created_by_id=g.member.id,
                    preset_id=preset.id if preset else None)
        db.session.add(task)
        db.session.commit()
        return jsonify(task.to_dict()), 201

    @app.patch("/api/tareas/<int:task_id>")
    @member_required
    def api_update_task(task_id):
        task = Task.query.filter_by(id=task_id, company_id=g.company.id).first_or_404()
        if task.assigned_to_id != g.member.id:
            abort(403, "Solo la persona asignada puede cambiar el estado.")
        status = payload().get("status")
        if status not in STATUSES:
            abort(400, "Estado inválido.")
        task.status = status
        task.completed_at = utcnow() if status == "completada" else None
        db.session.commit()
        return jsonify(task.to_dict())

    @app.delete("/api/tareas/<int:task_id>")
    @member_required
    def api_delete_task(task_id):
        task = Task.query.filter_by(id=task_id, company_id=g.company.id).first_or_404()
        if g.member.id not in (task.created_by_id, task.assigned_to_id):
            abort(403, "Solo quien la creó o la persona asignada puede eliminarla.")
        db.session.delete(task)
        db.session.commit()
        return jsonify(ok=True)

    # ---------------------------------------------------------------- API: admin empresa
    @app.get("/api/empresa/miembros")
    @company_admin_required
    def api_list_members():
        members = Member.query.filter_by(company_id=g.company.id).order_by(Member.name).all()
        return jsonify([m.to_dict() for m in members])

    @app.post("/api/empresa/miembros")
    @company_admin_required
    def api_create_member():
        data = payload()
        name = clean(data.get("name"), 120)
        username = clean(data.get("username"), 80).lower()
        password = str(data.get("password") or "")
        if not name or not username:
            abort(400, "Nombre y usuario son obligatorios.")
        if len(password) < 6:
            abort(400, "La contraseña debe tener al menos 6 caracteres.")
        if Member.query.filter_by(company_id=g.company.id, username=username).first():
            abort(400, "Ese usuario ya existe en la empresa.")
        member = Member(company_id=g.company.id, name=name, username=username)
        member.set_password(password)
        db.session.add(member)
        db.session.commit()
        return jsonify(member.to_dict()), 201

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
        db.session.commit()
        return jsonify(member.to_dict())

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
        if Company.query.filter_by(username=username).first():
            abort(400, "Ese usuario de empresa ya existe.")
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
