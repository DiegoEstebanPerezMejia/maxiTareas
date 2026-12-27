"""Modelos de base de datos (PostgreSQL en Neon, SQLite en local)."""
import copy
import json
import re
from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

# Ciclo de una tarea: pendiente -> en_proceso -> revision -> completada (aprobada por quien la asignó).
# Si no pasa la revisión queda en "correccion" y se puede volver a enviar las veces necesarias.
STATUSES = ("pendiente", "en_proceso", "revision", "correccion", "completada")
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
PRICE_LISTS = 8  # precios por producto; a cada cliente le corresponde uno
ORDER_STATUSES = ("recibido", "en_proceso", "completado")  # además de "cancelado"
DEFAULT_ORDER_CONFIG = {
    "auto_process": False,             # crear el proceso en cuanto llega el pedido
    "template_id": None,               # proceso preestablecido
    "process_name": "Pedido {folio} - {cliente}",
    "show_in_timeline": True,          # mostrar sus tareas en la línea de tiempo
    "fallback_assignee_id": None,      # responsable de los pasos sin responsable sugerido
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
    # Configuración de pedidos (JSON). None = valores por defecto.
    order_config = db.Column(db.Text, nullable=True)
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
    # La nota cambió después de enviarse a revisión (o de aprobarse) y falta que la revisen.
    note_changed = db.Column(db.Boolean, nullable=False, default=False)

    assigned_to = db.relationship("Member", foreign_keys=[assigned_to_id])
    created_by = db.relationship("Member", foreign_keys=[created_by_id])
    note_by = db.relationship("Member", foreign_keys=[note_by_id])
    process = db.relationship("Process", backref=db.backref("tasks", lazy="select"))
    reviews = db.relationship("TaskReview", order_by="TaskReview.id", cascade="all, delete-orphan",
                              lazy="selectin")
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
            "note_changed": self.note_changed,
            "needs_review": self.needs_review,
            "look": self.look,
            "reviews": [{"kind": r.kind, "by": r.by.display if r.by else company_name,
                         "comment": r.comment or "", "at": iso(r.created_at)} for r in self.reviews],
        }


class TaskReview(db.Model):
    """Historial de revisión: cada envío, aprobación o devolución de una tarea."""
    __tablename__ = "task_reviews"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = db.Column(db.String(12), nullable=False)  # enviada | aprobada | devuelta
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
    price_list = db.Column(db.Integer, nullable=False, default=1)  # 1 a 8
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    company = db.relationship("Company")

    def to_dict(self):
        return {"id": self.id, "name": self.name, "username": self.username,
                "price_list": self.price_list, "active": self.active}


class Product(db.Model):
    """Producto del catálogo de una empresa: clave, artículo y 8 precios."""
    __tablename__ = "products"
    __table_args__ = (db.UniqueConstraint("company_id", "sku_key", name="uq_product_company_sku"),)

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    sku = db.Column(db.String(60), nullable=False)
    sku_key = db.Column(db.String(60), nullable=False)  # clave en mayúsculas, para comparar
    name = db.Column(db.String(250), nullable=False)
    price1 = db.Column(db.Numeric(14, 4), nullable=True)
    price2 = db.Column(db.Numeric(14, 4), nullable=True)
    price3 = db.Column(db.Numeric(14, 4), nullable=True)
    price4 = db.Column(db.Numeric(14, 4), nullable=True)
    price5 = db.Column(db.Numeric(14, 4), nullable=True)
    price6 = db.Column(db.Numeric(14, 4), nullable=True)
    price7 = db.Column(db.Numeric(14, 4), nullable=True)
    price8 = db.Column(db.Numeric(14, 4), nullable=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    @staticmethod
    def price_column(number: int):
        return getattr(Product, f"price{number}")

    def price(self, number: int):
        """Precio de la lista indicada; None si está vacío o en cero (no se puede pedir)."""
        value = getattr(self, f"price{number}")
        return value if value else None

    def set_prices(self, values) -> None:
        for i in range(PRICE_LISTS):
            setattr(self, f"price{i + 1}", values[i])

    def to_dict(self):
        prices = [getattr(self, f"price{i + 1}") for i in range(PRICE_LISTS)]
        return {"id": self.id, "sku": self.sku, "name": self.name, "active": self.active,
                "prices": [None if p is None else float(p) for p in prices]}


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
    notes = db.Column(db.Text, default="")
    total = db.Column(db.Numeric(16, 2), nullable=False, default=0)
    process_id = db.Column(db.Integer, db.ForeignKey("processes.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    # Motivo por el que no se pudo crear el proceso automático.
    process_error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, index=True)

    customer = db.relationship("Customer")
    process = db.relationship("Process", backref=db.backref("order", uselist=False, lazy="selectin"))
    items = db.relationship("OrderItem", order_by="OrderItem.position", cascade="all, delete-orphan")

    @property
    def current_status(self) -> str:
        if self.cancelled_at:
            return "cancelado"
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
    ("processes", "show_in_timeline", "BOOLEAN NOT NULL DEFAULT TRUE"),
]

def migrate() -> None:
    with db.engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            # Gunicorn arranca varios procesos a la vez: solo uno migra, los demás esperan.
            conn.execute(text("SELECT pg_advisory_xact_lock(7291403)"))
        db.metadata.create_all(bind=conn)
        insp = inspect(conn)
        for table, column, ddl in NEW_COLUMNS:
            existing = {c["name"] for c in insp.get_columns(table)}
            if column not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_members_login_number ON members (login_number)"))
        # Miembros de versiones anteriores: su alias inicial es su usuario.
        conn.execute(text("UPDATE members SET alias = username WHERE alias IS NULL"))
