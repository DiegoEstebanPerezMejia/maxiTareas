"""Modelos de base de datos (PostgreSQL en Neon, SQLite en local)."""
import copy
import json
import re
from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

STATUSES = ("pendiente", "en_proceso", "completada")
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
DEFAULT_STATUS_CONFIG = {
    "pendiente": {"label": "Pendiente", "color": "#d64545"},
    "en_proceso": {"label": "En proceso", "color": "#c98a06"},
    "completada": {"label": "Completada", "color": "#1f9d55"},
}


def utcnow():
    return datetime.now(timezone.utc)


def iso(dt):
    """ISO 8601 siempre con zona: SQLite devuelve fechas sin zona y el navegador las tomaría como locales."""
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


class PasswordMixin:
    password_hash = db.Column(db.String(255), nullable=False)

    def set_password(self, raw: str) -> None:
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw: str) -> bool:
        return check_password_hash(self.password_hash, raw or "")


class Company(PasswordMixin, db.Model):
    """Cuenta de empresa. Si active=False, nadie de la empresa puede entrar."""
    __tablename__ = "companies"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    # Si es True, quienes comparten jefe directo pueden asignarse tareas entre sí.
    allow_peer_assign = db.Column(db.Boolean, nullable=False, default=False)
    # Nombres y colores propios de los estados (JSON). None = valores por defecto.
    status_config = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    members = db.relationship("Member", backref="company", lazy=True,
                              cascade="all, delete-orphan")

    def statuses(self) -> dict:
        cfg = copy.deepcopy(DEFAULT_STATUS_CONFIG)
        try:
            saved = json.loads(self.status_config) if self.status_config else {}
        except ValueError:
            saved = {}
        for key, item in cfg.items():
            custom = saved.get(key) if isinstance(saved, dict) else None
            if not isinstance(custom, dict):
                continue
            label = custom.get("label")
            color = custom.get("color")
            if isinstance(label, str) and label.strip():
                item["label"] = label.strip()[:30]
            if isinstance(color, str) and HEX_COLOR.fullmatch(color):
                item["color"] = color.lower()
        return cfg

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "username": self.username,
            "active": self.active,
            "allow_peer_assign": self.allow_peer_assign,
            "members": len(self.members),
            "active_members": sum(1 for m in self.members if m.active),
            "created_at": iso(self.created_at),
        }


class Team(db.Model):
    __tablename__ = "teams"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)

    def to_dict(self):
        return {"id": self.id, "name": self.name}


class Member(PasswordMixin, db.Model):
    """Miembro del equipo. Su usuario es único en todo el sistema para poder entrar en un solo paso."""
    __tablename__ = "members"
    __table_args__ = (db.UniqueConstraint("company_id", "username", name="uq_member_company_username"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(80), nullable=False, index=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    team_id = db.Column(db.Integer, db.ForeignKey("teams.id", ondelete="SET NULL"), nullable=True)
    # Jefe directo: define la jerarquía (quién puede asignar a quién).
    manager_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"), nullable=True)
    # Excepción: puede asignar tareas a cualquier miembro de la empresa (p. ej. coordinación).
    can_assign_all = db.Column(db.Boolean, nullable=False, default=False)
    # Apodo visible en el tablero y usado para @menciones (único dentro de la empresa).
    alias = db.Column(db.String(40), nullable=True)
    # Número de acceso de una versión anterior (ya no se usa para entrar; se conserva).
    login_number = db.Column(db.String(12), nullable=True, unique=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    team = db.relationship("Team")

    @property
    def display(self) -> str:
        return self.alias or self.name

    def to_dict(self, include_login: bool = False):
        data = {"id": self.id, "name": self.name, "alias": self.alias or self.username,
                "display": self.display, "active": self.active,
                "team_id": self.team_id, "team_name": self.team.name if self.team else None,
                "manager_id": self.manager_id, "can_assign_all": self.can_assign_all}
        if include_login:  # el usuario de acceso solo lo ve la cuenta de la empresa
            data["username"] = self.username
        return data


class PresetTask(db.Model):
    """Tarea preestablecida. company_id=None => global (definida por la cuenta maestra)."""
    __tablename__ = "preset_tasks"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=True, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")

    def to_dict(self):
        return {"id": self.id, "title": self.title, "description": self.description or "",
                "scope": "global" if self.company_id is None else "empresa"}


class ProcessTemplate(db.Model):
    """Proceso preestablecido de una empresa: una secuencia de pasos agrupados en etapas.
    Los pasos de una etapa dependen de todos los pasos de la etapa anterior."""
    __tablename__ = "process_templates"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    steps = db.relationship("ProcessTemplateStep", order_by="ProcessTemplateStep.position",
                            cascade="all, delete-orphan", lazy="selectin")

    def to_dict(self):
        steps, prev_stage = [], None
        for s in self.steps:
            steps.append({**s.to_dict(), "parallel": prev_stage is not None and s.stage == prev_stage})
            prev_stage = s.stage
        return {"id": self.id, "name": self.name, "description": self.description or "",
                "stages": len({s.stage for s in self.steps}), "steps": steps}


class ProcessTemplateStep(db.Model):
    __tablename__ = "process_template_steps"

    id = db.Column(db.Integer, primary_key=True)
    template_id = db.Column(db.Integer, db.ForeignKey("process_templates.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    stage = db.Column(db.Integer, nullable=False, default=1)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    default_assignee_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"),
                                    nullable=True)
    # Si es False, el paso no espera a la etapa anterior (puede empezar de inmediato).
    requires_previous = db.Column(db.Boolean, nullable=False, default=True)

    def to_dict(self):
        return {"id": self.id, "position": self.position, "stage": self.stage, "title": self.title,
                "description": self.description or "", "default_assignee_id": self.default_assignee_id,
                "requires_previous": self.requires_previous}


class Process(db.Model):
    """Un proceso agregado a la línea de tiempo (instancia de una plantilla)."""
    __tablename__ = "processes"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    template_id = db.Column(db.Integer, db.ForeignKey("process_templates.id", ondelete="SET NULL"),
                            nullable=True)
    name = db.Column(db.String(150), nullable=False)
    created_by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    template = db.relationship("ProcessTemplate")
    created_by = db.relationship("Member")


task_mentions = db.Table(
    "task_mentions",
    db.Column("task_id", db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    db.Column("member_id", db.Integer, db.ForeignKey("members.id", ondelete="CASCADE"), primary_key=True),
)

task_dependencies = db.Table(
    "task_dependencies",
    db.Column("task_id", db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    db.Column("depends_on_id", db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
)


class Task(db.Model):
    __tablename__ = "tasks"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    status = db.Column(db.String(20), nullable=False, default="pendiente")
    assigned_to_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="CASCADE"),
                               nullable=False, index=True)
    # None => la asignó la cuenta de la empresa.
    created_by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"),
                              nullable=True)
    preset_id = db.Column(db.Integer, db.ForeignKey("preset_tasks.id", ondelete="SET NULL"),
                          nullable=True)
    process_id = db.Column(db.Integer, db.ForeignKey("processes.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, index=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # Nota o comentario de la persona asignada.
    note = db.Column(db.Text, nullable=True)
    note_by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"), nullable=True)
    note_updated_at = db.Column(db.DateTime(timezone=True), nullable=True)

    assigned_to = db.relationship("Member", foreign_keys=[assigned_to_id])
    created_by = db.relationship("Member", foreign_keys=[created_by_id])
    note_by = db.relationship("Member", foreign_keys=[note_by_id])
    process = db.relationship("Process", backref=db.backref("tasks", lazy="select"))
    mentions = db.relationship("Member", secondary=task_mentions, lazy="selectin")
    depends_on = db.relationship(
        "Task", secondary=task_dependencies,
        primaryjoin=id == task_dependencies.c.task_id,
        secondaryjoin=id == task_dependencies.c.depends_on_id,
        backref=db.backref("dependents", lazy="selectin"),
        lazy="selectin",
    )

    @property
    def blocked(self) -> bool:
        return any(d.status != "completada" for d in self.depends_on)

    def to_dict(self, company_name: str = "Empresa"):
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description or "",
            "status": self.status,
            "blocked": self.blocked,
            "assigned_to_id": self.assigned_to_id,
            "created_by_id": self.created_by_id,
            "created_by_name": self.created_by.display if self.created_by else company_name,
            "process_id": self.process_id,
            "mentions": [{"id": m.id, "name": m.name, "alias": m.alias or m.username} for m in self.mentions],
            "depends_on": [d.id for d in self.depends_on],
            "dependents": [d.id for d in self.dependents],
            "from_preset": self.preset_id is not None,
            "created_at": iso(self.created_at),
            "completed_at": iso(self.completed_at),
            "note": self.note or "",
            "note_by_name": self.note_by.display if self.note_by else None,
            "note_updated_at": iso(self.note_updated_at),
        }


class LoginFailure(db.Model):
    """Intentos fallidos de acceso por número/usuario y por IP (los PIN son cortos)."""
    __tablename__ = "login_failures"

    key = db.Column(db.String(120), primary_key=True)
    count = db.Column(db.Integer, nullable=False, default=0)
    first_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    locked_until = db.Column(db.DateTime(timezone=True), nullable=True)


# --------------------------------------------------------------------------- migración
# db.create_all() crea tablas nuevas, pero no agrega columnas a tablas que ya existen.
# Esto permite actualizar una base de Neon que ya tenía una versión anterior.
NEW_COLUMNS = [
    ("companies", "allow_peer_assign", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("companies", "status_config", "TEXT"),
    ("members", "team_id", "INTEGER REFERENCES teams(id) ON DELETE SET NULL"),
    ("members", "manager_id", "INTEGER REFERENCES members(id) ON DELETE SET NULL"),
    ("members", "can_assign_all", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("tasks", "process_id", "INTEGER REFERENCES processes(id) ON DELETE SET NULL"),
    ("members", "alias", "VARCHAR(40)"),
    ("members", "login_number", "VARCHAR(12)"),
    ("tasks", "note", "TEXT"),
    ("tasks", "note_by_id", "INTEGER REFERENCES members(id) ON DELETE SET NULL"),
    ("tasks", "note_updated_at", "TIMESTAMP WITH TIME ZONE"),
    ("process_template_steps", "requires_previous", "BOOLEAN NOT NULL DEFAULT TRUE"),
]

FIRST_LOGIN_NUMBER = 1001


def migrate() -> None:
    db.create_all()
    insp = inspect(db.engine)
    with db.engine.begin() as conn:
        for table, column, ddl in NEW_COLUMNS:
            existing = {c["name"] for c in insp.get_columns(table)}
            if column not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_members_login_number ON members (login_number)"))
        # Miembros de versiones anteriores: su alias inicial es su usuario.
        conn.execute(text("UPDATE members SET alias = username WHERE alias IS NULL"))
