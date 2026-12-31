# Prueba de estados propios, vencimientos, etiquetas, comentarios, reporte y estados del pedido:
#   python prueba_avances.py   (SQLite temporal, o la base vacía indicada en TEST_DATABASE_URL)
import os
import sys
import tempfile
from datetime import timedelta

os.environ.update(MASTER_USERNAME="admin", MASTER_PASSWORD="maestra123",
                  DATABASE_URL=os.environ.get("TEST_DATABASE_URL")
                  or "sqlite:///" + os.path.join(tempfile.mkdtemp(), "prueba.db"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app import app  # noqa: E402
from models import Task, TaskReview, db, local_date, utcnow  # noqa: E402

H = {"X-Requested-With": "fetch"}
TODAY = local_date()
day = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731


def ok(cond, msg):
    print(("OK  " if cond else "FAIL"), msg)
    assert cond, msg


def client(u, p, path="/login"):
    c = app.test_client()
    c.post(path, data={"username": u, "password": p})
    return c


m = client("admin", "maestra123", "/maestra/login")
comp = {u: m.post("/api/maestra/empresas", json={"name": u.title(), "username": u, "password": "clave1234"}, headers=H).json["id"]
        for u in ("acme", "rival")}
adm, riv = client("acme", "clave1234"), client("rival", "clave1234")
ids = {}
for n in ("jefa", "ana", "beto"):
    ids[n] = adm.post("/api/empresa/miembros", json={"name": n.title(), "username": n, "password": "secreto1",
                                                     "manager_id": ids.get("jefa")}, headers=H).json["id"]
jefa, ana, beto = (client(n, "secreto1") for n in ("jefa", "ana", "beto"))


def new(c, who, title="Tarea", **extra):
    r = c.post("/api/tareas", json={"assignees": [ids[who]], "title": title, **extra}, headers=H)
    return r.json["created"][0]["id"] if r.status_code == 201 else r


def put(c, tid, **body):
    return c.patch(f"/api/tareas/{tid}", json=body, headers=H)


def see(c, tid):
    return next(t for t in c.get("/api/tablero").json["tasks"] if t["id"] == tid)


def edit_db(tid, **values):
    with app.app_context():
        task = db.session.get(Task, tid)
        for k, v in values.items():
            setattr(task, k, v)
        db.session.commit()


# ---------------------------------------------------------------- estados propios
r = adm.post("/api/empresa/estados", json={"label": "En espera", "color": "#7c3aed"}, headers=H)
ok(r.status_code == 201 and list(r.json["statuses"]) == ["pendiente", "en_proceso", "c1", "revision", "correccion", "completada"], "estado nuevo, entre en proceso y revisión")
ok(adm.post("/api/empresa/estados", json={"label": "en espera", "color": "#7c3aed"}, headers=H).status_code == 400, "sin nombres repetidos")
ok(adm.post("/api/empresa/estados", json={"label": "Otro", "color": "rojo"}, headers=H).status_code == 400, "color inválido rechazado")
ok(ana.post("/api/empresa/estados", json={"label": "X", "color": "#7c3aed"}, headers=H).status_code == 403, "solo la empresa agrega estados")
t = new(jefa, "ana")
ok(put(ana, t, status="c1").json["status_label"] == "En espera", "la persona asignada usa el estado nuevo")
ok(put(ana, t, status="c9").status_code == 400 and put(ana, t, status="correccion").status_code == 400, "estados inexistentes o reservados no")
ok("c1" not in riv.get("/api/empresa/config").json["statuses"], "otra empresa no lo tiene")
ok(adm.get("/exportar.pdf?estado=c1").data[:4] == b"%PDF" and adm.get("/exportar.pdf?estado=vencida").data[:4] == b"%PDF", "PDF filtrado por estado")
ok(list(adm.patch("/api/empresa/config", json={"reset_statuses": True}, headers=H).json["statuses"])[2] == "c1", "restablecer conserva los agregados")
r = adm.delete("/api/empresa/estados/c1", headers=H)
ok(r.json["moved"] == 1 and see(ana, t)["status"] == "en_proceso", "al eliminarlo, sus tareas pasan a en proceso")
ok(adm.delete("/api/empresa/estados/pendiente", headers=H).status_code == 400, "los del sistema no se eliminan")

# ---------------------------------------------------------------- color del icono y etiquetas
ok(ana.patch("/api/mi-perfil", json={"color": "#1f9d55"}, headers=H).json["color"] == "#1f9d55", "cada quien elige el color de su icono")
ok(adm.patch(f"/api/empresa/miembros/{ids['beto']}", json={"color": "#d64545"}, headers=H).json["color"] == "#d64545", "la empresa también")
tag = adm.post("/api/empresa/etiquetas", json={"name": "Prioridad alta", "color": "#d64545"}, headers=H).json
other = riv.post("/api/empresa/etiquetas", json={"name": "Ajena", "color": "#d64545"}, headers=H).json
ok(jefa.post("/api/empresa/etiquetas", json={"name": "x", "color": "#d64545"}, headers=H).status_code == 403, "solo la empresa crea etiquetas")
t = new(jefa, "ana", tags=[tag["id"]])
ok(see(ana, t)["tags"][0]["name"] == "Prioridad alta", "tarea con etiqueta")
ok(new(jefa, "ana", tags=[other["id"]]).status_code == 400, "no se usan etiquetas de otra empresa")
ok(put(ana, t, tags=[]).status_code == 403 and put(jefa, t, tags=[]).json["tags"] == [], "las cambia quien asignó")
put(jefa, t, tags=[tag["id"]])
ok(adm.delete(f"/api/empresa/etiquetas/{tag['id']}", headers=H).status_code == 200 and see(ana, t)["tags"] == [], "eliminar la etiqueta la quita de las tareas")

# ---------------------------------------------------------------- comentario al terminar
t = new(jefa, "ana")
r = put(ana, t, status="completada", comment="Quedó en la carpeta compartida")
ok(r.json["status"] == "revision" and r.json["reviews"][-1]["comment"].startswith("Quedó"), "comentario al enviar a revisión")
r = jefa.post(f"/api/tareas/{t}/revision", json={"approved": True, "comment": "Muy bien"}, headers=H)
ok(r.json["reviews"][-1]["comment"] == "Muy bien", "comentario al aprobar")
own = new(ana, "ana")
r = put(ana, own, status="completada", comment="Listo")
ok(r.json["status"] == "completada" and r.json["reviews"][-1]["kind"] == "terminada", "comentario al completar una tarea propia")

# ---------------------------------------------------------------- vencimiento
ok(new(jefa, "ana", due_on=day(-1)).status_code == 400 and new(jefa, "ana", due_on="mañana").status_code == 400, "fechas pasadas o inválidas no")
t = new(jefa, "ana", due_on=day(0))
ok(see(ana, t)["due_on"] == day(0) and not see(ana, t)["overdue"], "vence hoy: aún no está vencida")
edit_db(t, due_on=TODAY - timedelta(days=2))
ok(see(jefa, t)["overdue"] and see(ana, t)["overdue"], "pasada la fecha queda vencida")
ok(put(jefa, t, title="Otro nombre", due_on=day(-2)).status_code == 200, "editar una vencida sin cambiar la fecha")
ok(put(ana, t, due_on=day(5)).status_code == 403, "la persona asignada no mueve su fecha")
r = put(jefa, t, due_on=day(3))
ok(not r.json["overdue"] and put(jefa, t, due_on=None).json["due_on"] is None, "ampliar o quitar la fecha")
t = new(jefa, "ana", due_on=day(0))
put(ana, t, status="completada")
edit_db(t, due_on=TODAY - timedelta(days=1))
with app.app_context():
    db.session.query(TaskReview).filter_by(task_id=t).update({"created_at": utcnow() - timedelta(days=2)})
    db.session.commit()
ok(not see(jefa, t)["overdue"], "entregada a tiempo: no vence aunque tarden en revisarla")
jefa.post(f"/api/tareas/{t}/revision", json={"approved": False}, headers=H)
ok(see(jefa, t)["overdue"], "devuelta y pasada de fecha: vencida")

# ---------------------------------------------------------------- fecha obligatoria (cuenta maestra)
C = f"/api/maestra/empresas/{comp['acme']}"
ok(adm.patch(C, json={"require_due": True}, headers=H).status_code == 401, "solo la cuenta maestra la vuelve obligatoria")
m.patch(C, json={"require_due": True}, headers=H)
ok(new(jefa, "ana").status_code == 400 and isinstance(new(jefa, "ana", due_on=day(1)), int), "sin fecha no se asigna")
ok(put(jefa, own, title="x").status_code == 403 and put(ana, own, title="Sigue editable").status_code == 200, "las anteriores sin fecha se pueden editar")
x = riv.post("/api/tareas", json={"assignees": [ids["ana"]], "title": "x"}, headers=H)
ok(x.status_code == 400 and "fecha" not in x.json["error"], "la otra empresa no exige fecha ni usa estos miembros")
steps = [{"title": "Uno", "default_assignee_id": ids["ana"], "due_days": 2}, {"title": "Dos", "default_assignee_id": ids["beto"]}]
tpl = adm.post("/api/empresa/procesos", json={"name": "P", "steps": steps}, headers=H).json
ok([s["due_days"] for s in tpl["steps"]] == [2, None], "plazo en días por paso")
r = adm.post("/api/procesos", json={"template_id": tpl["id"]}, headers=H)
ok(r.status_code == 400 and "Dos" in r.json["error"] and "Uno" not in r.json["error"], "el proceso avisa a qué paso le falta fecha")
r = adm.post("/api/procesos", json={"template_id": tpl["id"], "due_dates": {str(tpl["steps"][1]["id"]): day(4)}}, headers=H)
ok([t["due_on"] for t in r.json["created"]] == [day(2), day(4)], "plazo sugerido y fecha elegida")

# ---------------------------------------------------------------- reporte de rendimiento
A = C + "/reporte-acceso"
ok(adm.get("/api/reporte").status_code == 403 and adm.get("/reporte").status_code != 200, "por defecto solo la maestra ve el reporte")
ok(m.put(A, json={"company": True, "members": [ids["jefa"]]}, headers=H).json["company"], "la maestra decide quién lo ve")
ok(adm.get("/reporte").status_code == 200 and jefa.get("/api/reporte").status_code == 200 and ana.get("/api/reporte").status_code == 403, "lo ven la empresa y la jefa, no ana")
ok(adm.get(f"/api/reporte?empresa={comp['rival']}").status_code == 403 and adm.put(A, json={}, headers=H).status_code == 401, "nadie ve otra empresa ni cambia sus permisos")
with app.app_context():  # escenario limpio: 3 a tiempo, 1 terminada tarde, 1 vencida, 1 en plazo, 1 sin fecha
    for task in Task.query.all():
        db.session.delete(task)
    db.session.commit()
    now = utcnow()
    for who, due, done in (("ana", 0, 0), ("ana", 0, -1), ("beto", -3, -3), ("beto", -5, -1), ("beto", -1, None), ("ana", 5, None), ("ana", None, 0)):
        db.session.add(Task(company_id=comp["acme"], title="T", assigned_to_id=ids[who], created_by_id=ids[who],
                            due_on=None if due is None else TODAY + timedelta(days=due),
                            status="pendiente" if done is None else "completada",
                            completed_at=None if done is None else now + timedelta(days=done)))
    db.session.commit()
r = adm.get("/api/reporte").json
ok((r["score"], r["on_time"], r["late"], r["overdue"], r["waiting"], r["undated"]) == (60, 3, 2, 1, 1, 1), "3 a tiempo de 5: calificación 60")
ok({x["display"]: x["score"] for x in r["members"]} == {"ana": 100, "beto": 33}, "calificación por persona")
ok(sorted(t["days"] for t in r["late_tasks"]) == [1, 4], "días de retraso")
ok(adm.get(f"/api/reporte?desde={day(-1)}&hasta={day(0)}").json["score"] == 67, "por periodo, según la fecha de término")
rows = m.get("/api/maestra/reportes").json
ok([(x["name"], x["score"]) for x in rows] == [("Acme", 60), ("Rival", None)], "la maestra compara empresas; sin tareas no hay calificación")
ok(jefa.get("/reporte.pdf").data[:4] == b"%PDF" and m.get(f"/reporte.pdf?empresa={comp['rival']}").data[:4] == b"%PDF", "reporte en PDF")

# ---------------------------------------------------------------- estados del pedido
SP, E = "/api/maestra/estados-pedido", "/api/empresa/pedidos"
st = m.get(SP).json
ok([(s["name"], s["emoji"]) for s in st] == [("En preparación", "📦📦"), ("En tránsito", "🚚"), ("Entregado", "📦✅"), ("Firmado", "✍️")], "estados iniciales con emojis")
ok(adm.get(SP).status_code == 401 and adm.put(SP, json={"stages": []}, headers=H).status_code == 401, "solo la maestra los cambia")
st = m.put(SP, json={"stages": [st[0], {"name": "En aduana", "emoji": "🛃"}, *st[1:]]}, headers=H).json
ok([s["name"] for s in st][:3] == ["En preparación", "En aduana", "En tránsito"], "agregar un estado en medio")
ok(m.put(SP, json={"stages": [*st, {"name": "firmado"}]}, headers=H).status_code == 400, "sin repetidos")
prod = adm.post("/api/empresa/productos", json={"sku": "1", "name": "Caja", "prices": ["10"]}, headers=H).json["id"]
adm.post("/api/empresa/clientes", json={"name": "Cli", "username": "cli", "password": "secreto1", "price_list": 1}, headers=H)
cli = client("cli", "secreto1", "/clientes/login")
o = cli.post("/api/cliente/pedidos", json={"items": [{"product_id": prod, "quantity": 1}]}, headers=H).json
by = {s["name"]: s["id"] for s in st}
stage = lambda name: adm.patch(f"{E}/{o['id']}", json={"stage_id": by.get(name)}, headers=H)  # noqa: E731
ok(o["status"] == "recibido" and stage("En tránsito").json["status"] == "en_proceso", "en tránsito cuenta como en proceso")
d = cli.get(f"/api/pedidos/{o['id']}").json
ok(d["stage"]["emoji"] == "🚚" and len(d["stages"]) == 5 and d["stage_log"][0]["at"] and "by" not in d["stage_log"][0], "el cliente ve el estado y cuándo cambió")
ok(cli.patch(f"{E}/{o['id']}", json={"stage_id": by["Firmado"]}, headers=H).status_code in (401, 403), "el cliente no lo cambia")
ok(stage("Entregado").json["status"] == "completado" and [x["folio"] for x in adm.get(E + "?estado=completado").json["items"]] == [1], "entregado cuenta como completado")
ok(adm.get(f"{E}?estado=etapa:{by['Entregado']}").json["total"] == 1 and adm.get(f"{E}?estado=recibido").json["total"] == 0, "filtro por estado del pedido")
m.put(SP, json={"stages": [s for s in st if s["name"] != "Entregado"]}, headers=H)
d = cli.get(f"/api/pedidos/{o['id']}").json
ok(d["stage"]["name"] == "Entregado" and len(d["stages"]) == 5, "un estado retirado se conserva en los pedidos que lo tienen")
ok(stage(None).json["status"] == "recibido" and stage("Entregado").status_code == 400, "y ya no se puede elegir")
adm.patch(f"{E}/config", json={"template_id": tpl["id"], "auto_process": True}, headers=H)
o = cli.post("/api/cliente/pedidos", json={"items": [{"product_id": prod, "quantity": 1}]}, headers=H).json
row = adm.get(E).json["items"][0]
ok(row["process"] is None and "Dos" in row["process_error"], "proceso automático sin plazo y con fecha obligatoria: avisa, y el pedido se guarda")
print("ALL PASSED")
