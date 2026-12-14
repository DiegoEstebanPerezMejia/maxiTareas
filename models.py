"""Modelos de base de datos (PostgreSQL en Neon, SQLite en local)."""
from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

STATUSES = ("pendiente", "en_proceso", "completada")


def utcnow():
    return datetime.now(timezone.utc)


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
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    members = db.relationship("Member", backref="company", lazy=True,
                              cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "username": self.username,
            "active": self.active,
            "allow_peer_assign": self.allow_peer_assign,
            "members": len(self.members),
            "active_members": sum(1 for m in self.members if m.active),
            "created_at": self.created_at.isoformat() if self.created_at else None,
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
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    team = db.relationship("Team")

    def to_dict(self):
        return {"id": self.id, "name": self.name, "username": self.username, "active": self.active,
                "team_id": self.team_id, "team_name": self.team.name if self.team else None,
                "manager_id": self.manager_id, "can_assign_all": self.can_assign_all}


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
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, index=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    assigned_to = db.relationship("Member", foreign_keys=[assigned_to_id])
    created_by = db.relationship("Member", foreign_keys=[created_by_id])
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
            "created_by_name": self.created_by.name if self.created_by else company_name,
            "mentions": [{"id": m.id, "name": m.name, "username": m.username} for m in self.mentions],
            "depends_on": [d.id for d in self.depends_on],
            "dependents": [d.id for d in self.dependents],
            "from_preset": self.preset_id is not None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


# --------------------------------------------------------------------------- migración
# db.create_all() crea tablas nuevas, pero no agrega columnas a tablas que ya existen.
# Esto permite actualizar una base de Neon que ya tenía la versión anterior.
NEW_COLUMNS = [
    ("companies", "allow_peer_assign", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("members", "team_id", "INTEGER REFERENCES teams(id) ON DELETE SET NULL"),
    ("members", "manager_id", "INTEGER REFERENCES members(id) ON DELETE SET NULL"),
    ("members", "can_assign_all", "BOOLEAN NOT NULL DEFAULT FALSE"),
]


def migrate() -> None:
    db.create_all()
    insp = inspect(db.engine)
    with db.engine.begin() as conn:
        for table, column, ddl in NEW_COLUMNS:
            existing = {c["name"] for c in insp.get_columns(table)}
            if column not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
