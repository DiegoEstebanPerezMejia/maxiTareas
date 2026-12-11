"""Modelos de base de datos (PostgreSQL en Neon, SQLite en local)."""
from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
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
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    members = db.relationship("Member", backref="company", lazy=True,
                              cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "username": self.username,
            "active": self.active,
            "members": len(self.members),
            "active_members": sum(1 for m in self.members if m.active),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Member(PasswordMixin, db.Model):
    """Miembro del equipo dentro de una empresa."""
    __tablename__ = "members"
    __table_args__ = (db.UniqueConstraint("company_id", "username", name="uq_member_company_username"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(80), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    def to_dict(self):
        return {"id": self.id, "name": self.name, "username": self.username, "active": self.active}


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
    created_by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"),
                              nullable=True)
    preset_id = db.Column(db.Integer, db.ForeignKey("preset_tasks.id", ondelete="SET NULL"),
                          nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    assigned_to = db.relationship("Member", foreign_keys=[assigned_to_id])
    created_by = db.relationship("Member", foreign_keys=[created_by_id])

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description or "",
            "status": self.status,
            "assigned_to_id": self.assigned_to_id,
            "created_by_id": self.created_by_id,
            "created_by_name": self.created_by.name if self.created_by else "—",
            "from_preset": self.preset_id is not None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }
