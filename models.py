"""Modelos de base de datos (PostgreSQL en Neon, SQLite en local)."""
import copy
import json
import os
import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

# Ciclo de una tarea: pendiente -> en_proceso -> revision -> completada (aprobada por quien la asignó).
# Si no pasa la revisión queda en "correccion" y se puede volver a enviar las veces necesarias.
STATUSES = ("pendiente", "en_proceso", "revision", "correccion", "completada")
# Entre "en_proceso" y "revision" cada empresa puede agregar estados propios (claves c1, c2...):
# son etapas de trabajo abiertas, con las mismas reglas que "en_proceso".
CUSTOM_STATUS = re.compile(r"c\d+")
MAX_CUSTOM_STATUSES = 15
DEFAULT_TZ = os.environ.get("DEFAULT_TIMEZONE", "America/Mexico_City")
# Estados del pedido iniciales; la cuenta maestra los cambia: (nombre, emoji, ¿cuenta como terminado?)
DEFAULT_ORDER_STAGES = (("En preparación", "📦📦", False), ("En tránsito", "🚚", False),
                        ("Entregado", "📦✅", True), ("Firmado", "✍️", True))
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
PRICE_LISTS = 20  # máximo de precios por producto; cada empresa usa los que necesite (price_count)
PRODUCT_TEXTS = ("family", "subfamily", "category1", "category2", "kind")
ORDER_STATUSES = ("recibido", "en_proceso", "completado")  # además de "cancelado"
DEFAULT_ORDER_CONFIG = {
    "auto_process": False,             # crear el proceso en cuanto llega el pedido
    "template_id": None,               # proceso preestablecido
    "process_name": "Pedido {folio} - {cliente}",
    "show_in_timeline": True,          # mostrar sus tareas en la línea de tiempo
    "fallback_assignee_id": None,      # responsable de los pasos sin responsable sugerido
    "price_count": 8,                  # cuántos precios maneja la empresa (1 a 20)
    "price_names": {},                 # nombre de cada precio: {"1": "Público"}
    "hide_prices": False,              # valor inicial para clientes nuevos
    "deduct_stock": True,              # lo surtido en un pedido sale del inventario
    "warehouse_id": None,              # almacén del que salen los pedidos
}
DEFAULT_STATUS_CONFIG = {
    "pendiente": {"label": "Pendiente", "color": "#d64545"},
    "en_proceso": {"label": "En proceso", "color": "#c98a06"},
    "revision": {"label": "Pendiente a revisión", "color": "#2f6fed"},
    "correccion": {"label": "No pasó la revisión", "color": "#f07f13"},
    "completada": {"label": "Completada", "color": "#1f9d55"},
}


def utcnow():
    return datetime.now(timezone.utc)


def iso(dt):
    """ISO 8601 siempre con zona: SQLite devuelve fechas sin zona y el navegador las tomaría como locales."""
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


def local_date(dt=None) -> date:
    """Día calendario en la zona horaria del sistema (hoy, si no se indica fecha)."""
    dt = dt or utcnow()
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(ZoneInfo(DEFAULT_TZ)).date()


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
    # Los decide la cuenta maestra: pedir siempre fecha de término y dejar ver el reporte de rendimiento.
    require_due = db.Column(db.Boolean, nullable=False, default=False)
    report_admin = db.Column(db.Boolean, nullable=False, default=False)
    # Configuración de pedidos (JSON). None = valores por defecto.
    order_config = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    members = db.relationship("Member", backref="company", lazy=True,
                              cascade="all, delete-orphan")

    def statuses(self) -> dict:
        """Estados en el orden en que se muestran, con los propios de la empresa después de "en_proceso"."""
        try:
            saved = json.loads(self.status_config) if self.status_config else {}
        except ValueError:
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        base = copy.deepcopy(DEFAULT_STATUS_CONFIG)
        own = {k: {"label": "Estado", "color": "#64748b", "custom": True} for k in saved if CUSTOM_STATUS.fullmatch(k)}
        cfg = {}
        for key, item in base.items():
            if key == "revision":
                cfg.update(own)
            cfg[key] = item
        for key, item in cfg.items():
            custom = saved.get(key)
            if not isinstance(custom, dict):
                continue
            label = custom.get("label")
            color = custom.get("color")
            if isinstance(label, str) and label.strip():
                item["label"] = label.strip()[:30]
            if isinstance(color, str) and HEX_COLOR.fullmatch(color):
                item["color"] = color.lower()
        return cfg

    def order_settings(self) -> dict:
        cfg = dict(DEFAULT_ORDER_CONFIG)
        try:
            saved = json.loads(self.order_config) if self.order_config else {}
        except ValueError:
            saved = {}
        if isinstance(saved, dict):
            cfg.update({k: v for k, v in saved.items() if k in cfg})
        return cfg

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "username": self.username,
            "active": self.active,
            "allow_peer_assign": self.allow_peer_assign,
            "require_due": self.require_due,
            "report_admin": self.report_admin,
            "report_members": sum(1 for m in self.members if m.can_report and m.active),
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
    # Permisos que da la empresa en Pedidos -> Usuarios.
    order_access = db.Column(db.String(10), nullable=False, default="no")  # no | ver | editar
    can_purchase = db.Column(db.Boolean, nullable=False, default=False)  # compras de inventario
    can_adjust = db.Column(db.Boolean, nullable=False, default=False)  # ajustes de entrada y salida
    can_documents = db.Column(db.Boolean, nullable=False, default=False)  # consultar documentos de almacén
    can_report = db.Column(db.Boolean, nullable=False, default=False)  # ver el reporte; lo da la cuenta maestra
    color = db.Column(db.String(7), nullable=True)  # color de su icono con iniciales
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
                "display": self.display, "active": self.active, "color": self.color,
                "team_id": self.team_id, "team_name": self.team.name if self.team else None,
                "manager_id": self.manager_id, "can_assign_all": self.can_assign_all}
        if include_login:  # el usuario de acceso solo lo ve la cuenta de la empresa
            data.update(username=self.username, order_access=self.order_access,
                        can_purchase=self.can_purchase, can_adjust=self.can_adjust,
                        can_documents=self.can_documents)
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
    # Plazo sugerido: días desde que se agrega el proceso hasta su fecha de término.
    due_days = db.Column(db.Integer, nullable=True)

    def to_dict(self):
        return {"id": self.id, "position": self.position, "stage": self.stage, "title": self.title,
                "description": self.description or "", "default_assignee_id": self.default_assignee_id,
                "requires_previous": self.requires_previous, "due_days": self.due_days}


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

    # False = sus tareas solo se ven en la vista de procesos, no en la línea de tiempo.
    show_in_timeline = db.Column(db.Boolean, nullable=False, default=True)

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


task_tags = db.Table(
    "task_tags",
    db.Column("task_id", db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class Tag(db.Model):
    """Etiqueta de color para tareas (p. ej. prioridad). La define la empresa."""
    __tablename__ = "tags"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = db.Column(db.String(40), nullable=False)
    color = db.Column(db.String(7), nullable=False, default="#64748b")

    def to_dict(self):
        return {"id": self.id, "name": self.name, "color": self.color}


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
    due_on = db.Column(db.Date, nullable=True, index=True)  # fecha de término; None = sin vencimiento
    # Nota única de versiones anteriores: migrate() la pasa a TaskNote.
    note = db.Column(db.Text, nullable=True)
    note_by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"), nullable=True)
    note_updated_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # La persona asignada agregó o quitó una nota después de enviarse a revisión (o de aprobarse) y falta que la revisen.
    note_changed = db.Column(db.Boolean, nullable=False, default=False)

    assigned_to = db.relationship("Member", foreign_keys=[assigned_to_id])
    created_by = db.relationship("Member", foreign_keys=[created_by_id])
    process = db.relationship("Process", backref=db.backref("tasks", lazy="select"))
    reviews = db.relationship("TaskReview", order_by="TaskReview.id", cascade="all, delete-orphan",
                              lazy="selectin")
    notes = db.relationship("TaskNote", order_by="TaskNote.id", cascade="all, delete-orphan", lazy="selectin")
    tags = db.relationship("Tag", secondary=task_tags, order_by="Tag.name", lazy="selectin")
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

    @property
    def needs_review(self) -> bool:
        """Lo que alguien se asigna a sí mismo se completa directo; lo demás pasa por revisión."""
        return self.created_by_id != self.assigned_to_id

    @property
    def look(self) -> str:
        """Estado con el que se pinta: una nota modificada se ve como "correccion" (naranja)."""
        return "correccion" if self.note_changed else self.status

    @property
    def finished_at(self):
        """Cuándo terminó la persona asignada. Si pasa por revisión cuenta el envío, no lo que
        tarde quien revisa; si se devolvió, cuenta el primer envío posterior a la devolución."""
        if self.status not in ("revision", "completada"):
            return None
        sent = None
        for r in self.reviews:
            if r.kind == "devuelta":
                sent = None
            elif r.kind == "enviada" and sent is None:
                sent = r.created_at
        return sent or self.completed_at

    @property
    def late(self) -> bool:
        """Tiene fecha de término y se terminó después, o ya pasó y sigue sin terminarse."""
        if self.due_on is None:
            return False
        done = self.finished_at
        return local_date(done) > self.due_on

    @property
    def overdue(self) -> bool:
        """Vencida: tarde y todavía sin completar."""
        return self.status != "completada" and self.late

    def role_of(self, member_id) -> str:
        """Papel de quien escribe una nota: quien asignó, quien la realiza o la empresa."""
        if member_id == self.created_by_id:
            return "asigna"
        return "realiza" if member_id == self.assigned_to_id else "empresa" if member_id is None else "otro"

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
            "due_on": self.due_on.isoformat() if self.due_on else None,
            "overdue": self.overdue,
            "late": self.late,
            "tags": [t.to_dict() for t in self.tags],
            "notes": [{"id": n.id, "by_id": n.by_id, "by": n.by.display if n.by else company_name,
                       "role": self.role_of(n.by_id), "text": n.text, "at": iso(n.created_at)} for n in self.notes],
            "note_changed": self.note_changed,
            "needs_review": self.needs_review,
            "look": self.look,
            "reviews": [{"kind": r.kind, "by": r.by.display if r.by else company_name,
                         "comment": r.comment or "", "at": iso(r.created_at)} for r in self.reviews],
        }


class TaskNote(db.Model):
    """Nota en una tarea: la pueden dejar quien la asignó, quien la realiza o la empresa."""
    __tablename__ = "task_notes"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"), nullable=True)  # None = empresa
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    by = db.relationship("Member")


class TaskReview(db.Model):
    """Historial de revisión: cada envío, aprobación o devolución de una tarea."""
    __tablename__ = "task_reviews"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = db.Column(db.String(12), nullable=False)  # enviada | aprobada | devuelta | terminada
    by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"), nullable=True)  # None = empresa
    comment = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    by = db.relationship("Member")


class Customer(PasswordMixin, db.Model):
    """Cliente de una empresa: solo entra al apartado de pedidos."""
    __tablename__ = "customers"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = db.Column(db.String(150), nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    price_list = db.Column(db.Integer, nullable=False, default=1)  # 1 a 20
    hide_prices = db.Column(db.Boolean, nullable=False, default=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    company = db.relationship("Company")

    def to_dict(self):
        return {"id": self.id, "name": self.name, "username": self.username,
                "price_list": self.price_list, "hide_prices": self.hide_prices, "active": self.active}


class Product(db.Model):
    """Producto del catálogo de una empresa, con hasta 20 precios."""
    __tablename__ = "products"
    __table_args__ = (db.UniqueConstraint("company_id", "sku_key", name="uq_product_company_sku"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    sku = db.Column(db.String(60), nullable=False)
    sku_key = db.Column(db.String(60), nullable=False)  # clave en mayúsculas, para comparar
    name = db.Column(db.String(250), nullable=False)
    family = db.Column(db.String(120), nullable=True)
    subfamily = db.Column(db.String(120), nullable=True)
    category1 = db.Column(db.String(120), nullable=True)
    category2 = db.Column(db.String(120), nullable=True)
    kind = db.Column(db.String(120), nullable=True)  # tipo
    cost = db.Column(db.Numeric(14, 4), nullable=True)  # por unidad de venta, sin impuestos
    for _n in range(1, PRICE_LISTS + 1):  # price1 ... price20
        locals()[f"price{_n}"] = db.Column(db.Numeric(14, 4), nullable=True)
    del _n
    # Datos de compra: se recuerdan de la última compra para no volver a capturarlos.
    unit = db.Column(db.String(20), nullable=False, default="PZA")  # unidad de venta
    purchase_unit = db.Column(db.String(20), nullable=True)
    factor = db.Column(db.Numeric(14, 4), nullable=False, default=1)  # unidades de venta por unidad de compra
    iva_rate = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    ieps_rate = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    active = db.Column(db.Boolean, nullable=False, default=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    @staticmethod
    def price_column(number: int):
        return getattr(Product, f"price{number}")

    def price(self, number: int):
        """Precio de la lista indicada; None si está vacío o en cero (no se puede pedir)."""
        value = getattr(self, f"price{number}")
        return value if value else None

    def to_dict(self, price_count: int):
        prices = [getattr(self, f"price{i + 1}") for i in range(price_count)]
        return {"id": self.id, "sku": self.sku, "name": self.name, "active": self.active,
                **{f: getattr(self, f) or "" for f in PRODUCT_TEXTS}, "unit": self.unit,
                "cost": None if self.cost is None else float(self.cost),
                "prices": [None if p is None else float(p) for p in prices]}


class Warehouse(db.Model):
    """Almacén o tienda donde hay existencias."""
    __tablename__ = "warehouses"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)

    def to_dict(self):
        return {"id": self.id, "name": self.name, "active": self.active}


class Stock(db.Model):
    """Existencia de un producto en un almacén, en unidades de venta."""
    __tablename__ = "stock"

    product_id = db.Column(db.Integer, db.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("warehouses.id", ondelete="CASCADE"), primary_key=True)
    quantity = db.Column(db.Numeric(16, 3), nullable=False, default=0)


def document_number(folio: int) -> str:
    return f"T{(folio - 1) // 9999 + 1:03d}-{(folio - 1) % 9999 + 1:04d}"


class StockMovement(db.Model):
    """Movimiento de almacén: compra, ajuste de entrada o salida, o surtido de un pedido."""
    __tablename__ = "stock_movements"
    __table_args__ = (db.UniqueConstraint("company_id", "folio", name="uq_movement_company_folio"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    folio = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(12), nullable=False)
    warehouse_id = db.Column(db.Integer, db.ForeignKey("warehouses.id", ondelete="CASCADE"), nullable=False)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    moved_on = db.Column(db.Date, nullable=False)
    document = db.Column(db.String(60), default="")  # texto libre de versiones anteriores
    reference = db.Column(db.String(60), default="")
    register = db.Column(db.String(20), default="")  # caja
    supplier_code = db.Column(db.String(40), default="")
    supplier_name = db.Column(db.String(150), default="")
    notes = db.Column(db.Text, default="")
    subtotal = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    discount = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    ieps = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    iva = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    fpgc = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    total = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"), nullable=True)  # None = empresa
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, index=True)

    @property
    def number(self) -> str:
        """Número de documento: T001-0001 ... T001-9999, T002-0001... Sale del folio, así que es
        consecutivo, no se repite y también lo tienen los movimientos anteriores."""
        return document_number(self.folio)

    warehouse = db.relationship("Warehouse")
    order = db.relationship("Order")
    by = db.relationship("Member")
    items = db.relationship("StockMovementItem", order_by="StockMovementItem.position",
                            cascade="all, delete-orphan")


class StockMovementItem(db.Model):
    __tablename__ = "stock_movement_items"

    id = db.Column(db.Integer, primary_key=True)
    movement_id = db.Column(db.Integer, db.ForeignKey("stock_movements.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    sku = db.Column(db.String(60), nullable=False)
    name = db.Column(db.String(250), nullable=False)
    quantity = db.Column(db.Numeric(14, 3), nullable=False)
    unit = db.Column(db.String(20), nullable=False, default="PZA")
    factor = db.Column(db.Numeric(14, 4), nullable=False, default=1)
    cost = db.Column(db.Numeric(14, 4), nullable=False, default=0)
    amount = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    iva_rate = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    ieps_rate = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    stock_after = db.Column(db.Numeric(16, 3), nullable=False, default=0)


class OrderStage(db.Model):
    """Estado del pedido (en preparación, en tránsito...). Los define la cuenta maestra para todas las empresas."""
    __tablename__ = "order_stages"

    id = db.Column(db.Integer, primary_key=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    name = db.Column(db.String(40), nullable=False)
    emoji = db.Column(db.String(32), nullable=False, default="")
    closes = db.Column(db.Boolean, nullable=False, default=False)  # el pedido cuenta como terminado
    active = db.Column(db.Boolean, nullable=False, default=True)  # al eliminarlo se conserva para los pedidos que lo usan

    def to_dict(self):
        return {"id": self.id, "name": self.name, "emoji": self.emoji, "closes": self.closes}


class OrderStageLog(db.Model):
    """Cuándo pasó un pedido por cada estado y quién lo cambió."""
    __tablename__ = "order_stage_logs"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    stage_id = db.Column(db.Integer, db.ForeignKey("order_stages.id", ondelete="SET NULL"), nullable=True)
    by_id = db.Column(db.Integer, db.ForeignKey("members.id", ondelete="SET NULL"), nullable=True)  # None = empresa
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    by = db.relationship("Member")


class Order(db.Model):
    __tablename__ = "orders"
    __table_args__ = (db.UniqueConstraint("company_id", "folio", name="uq_order_company_folio"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    folio = db.Column(db.Integer, nullable=False)  # consecutivo por empresa
    # Estado manual; si el pedido tiene proceso, el estado se calcula de sus tareas.
    status = db.Column(db.String(20), nullable=False, default="recibido")
    cancelled_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # Estado elegido a mano (en preparación, en tránsito...); tiene prioridad sobre el avance del proceso.
    stage_id = db.Column(db.Integer, db.ForeignKey("order_stages.id", ondelete="SET NULL"), nullable=True)
    notes = db.Column(db.Text, default="")
    total = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    process_id = db.Column(db.Integer, db.ForeignKey("processes.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    # Motivo por el que no se pudo crear el proceso automático.
    process_error = db.Column(db.Text, nullable=True)
    # Almacén del que salió lo surtido y tarea para comprar los faltantes.
    warehouse_id = db.Column(db.Integer, db.ForeignKey("warehouses.id", ondelete="SET NULL"), nullable=True)
    purchase_task_id = db.Column(db.Integer, db.ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, index=True)

    stage = db.relationship("OrderStage", lazy="joined")
    stage_log = db.relationship("OrderStageLog", order_by="OrderStageLog.id", cascade="all, delete-orphan")
    customer = db.relationship("Customer")
    process = db.relationship("Process", backref=db.backref("order", uselist=False, lazy="selectin"))
    items = db.relationship("OrderItem", order_by="OrderItem.position", cascade="all, delete-orphan")

    @property
    def current_status(self) -> str:
        if self.cancelled_at:
            return "cancelado"
        if self.stage:
            return "completado" if self.stage.closes else "en_proceso"
        tasks = self.process.tasks if self.process else []
        if not tasks:
            return self.status
        if all(t.status == "completada" for t in tasks):
            return "completado"
        return "en_proceso" if any(t.status != "pendiente" for t in tasks) else "recibido"


class OrderItem(db.Model):
    """Renglón del pedido. Guarda clave, artículo y precio del momento en que se pidió."""
    __tablename__ = "order_items"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    sku = db.Column(db.String(60), nullable=False)
    name = db.Column(db.String(250), nullable=False)
    quantity = db.Column(db.Numeric(14, 3), nullable=False)
    unit_price = db.Column(db.Numeric(14, 4), nullable=False)
    subtotal = db.Column(db.Numeric(16, 2), nullable=False)
    supplied = db.Column(db.Numeric(14, 3), nullable=True)  # lo que se tuvo; None = sin revisar
    stock_taken = db.Column(db.Numeric(14, 3), nullable=False, default=0)  # lo ya descontado del inventario


class LoginFailure(db.Model):
    """Intentos fallidos de acceso por usuario y por IP."""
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
    ("companies", "order_config", "TEXT"),
    ("tasks", "note_changed", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("members", "order_access", "VARCHAR(10) NOT NULL DEFAULT 'no'"),
    ("members", "can_purchase", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("members", "can_adjust", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("customers", "hide_prices", "BOOLEAN NOT NULL DEFAULT FALSE"),
    *[("products", column, "VARCHAR(120)") for column in PRODUCT_TEXTS],
    ("products", "cost", "NUMERIC(14, 4)"),
    *[("products", f"price{n}", "NUMERIC(14, 4)") for n in range(9, PRICE_LISTS + 1)],
    ("products", "unit", "VARCHAR(20) NOT NULL DEFAULT 'PZA'"),
    ("products", "purchase_unit", "VARCHAR(20)"),
    ("products", "factor", "NUMERIC(14, 4) NOT NULL DEFAULT 1"),
    ("products", "iva_rate", "NUMERIC(5, 2) NOT NULL DEFAULT 0"),
    ("products", "ieps_rate", "NUMERIC(5, 2) NOT NULL DEFAULT 0"),
    ("orders", "warehouse_id", "INTEGER REFERENCES warehouses(id) ON DELETE SET NULL"),
    ("orders", "purchase_task_id", "INTEGER REFERENCES tasks(id) ON DELETE SET NULL"),
    ("order_items", "supplied", "NUMERIC(14, 3)"),
    ("order_items", "stock_taken", "NUMERIC(14, 3) NOT NULL DEFAULT 0"),
    ("companies", "require_due", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("companies", "report_admin", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("members", "can_documents", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("members", "can_report", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("members", "color", "VARCHAR(7)"),
    ("tasks", "due_on", "DATE"),
    ("process_template_steps", "due_days", "INTEGER"),
    ("orders", "stage_id", "INTEGER REFERENCES order_stages(id) ON DELETE SET NULL"),
    ("processes", "show_in_timeline", "BOOLEAN NOT NULL DEFAULT TRUE"),
]

def migrate() -> None:
    with db.engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            # Gunicorn arranca varios procesos a la vez: solo uno migra, los demás esperan.
            conn.execute(text("SELECT pg_advisory_xact_lock(7291403)"))
        db.metadata.create_all(bind=conn)
        insp = inspect(conn)
        had_documents = "can_documents" in {c["name"] for c in insp.get_columns("members")}
        for table, column, ddl in NEW_COLUMNS:
            existing = {c["name"] for c in insp.get_columns(table)}
            if column not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_members_login_number ON members (login_number)"))
        # Miembros de versiones anteriores: su alias inicial es su usuario.
        conn.execute(text("UPDATE members SET alias = username WHERE alias IS NULL"))
        if not had_documents:  # quien ya veía el historial de movimientos lo conserva
            conn.execute(text("UPDATE members SET can_documents = TRUE WHERE can_purchase OR can_adjust"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tasks_due_on ON tasks (due_on)"))
        # La nota única de cada tarea pasa a ser la primera de su lista de notas.
        conn.execute(text("INSERT INTO task_notes (task_id, by_id, text, created_at) "
                          "SELECT id, COALESCE(note_by_id, assigned_to_id), note, COALESCE(note_updated_at, created_at) "
                          "FROM tasks WHERE note IS NOT NULL AND note <> ''"))
        conn.execute(text("UPDATE tasks SET note = NULL WHERE note IS NOT NULL"))
        if not conn.execute(text("SELECT COUNT(*) FROM order_stages")).scalar():
            conn.execute(db.insert(OrderStage), [
                {"position": i, "name": name, "emoji": emoji, "closes": closes, "active": True}
                for i, (name, emoji, closes) in enumerate(DEFAULT_ORDER_STAGES)])
