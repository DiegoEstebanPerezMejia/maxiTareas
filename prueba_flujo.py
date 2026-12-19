# Prueba de punta a punta: python prueba_flujo.py (usa una base SQLite temporal)
import os
import sys
import tempfile

os.environ.update(MASTER_USERNAME="admin", MASTER_PASSWORD="maestra123",
                  DATABASE_URL="sqlite:///" + os.path.join(tempfile.mkdtemp(), "prueba.db"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app import app  # noqa: E402

H = {"X-Requested-With": "fetch"}


def ok(cond, msg):
    print(("OK  " if cond else "FAIL"), msg)
    assert cond, msg


def client(u, p):
    c = app.test_client()
    r = c.post("/login", data={"username": u, "password": p})
    return c, r


# ---------------------------------------------------------------- maestra y empresa
m = app.test_client()
m.post("/maestra/login", data={"username": "admin", "password": "maestra123"})
ok(m.post("/api/maestra/empresas", json={"name": "Acme", "username": "acme", "password": "acme12345"}, headers=H).status_code == 201, "crear empresa")
cid = m.get("/api/maestra/empresas").json[0]["id"]
gp = m.post("/api/maestra/preestablecidas", json={"title": "Revisar inventario"}, headers=H).json["id"]

adm, r = client("acme", "acme12345")
ok(r.headers["Location"].endswith("/empresa/admin"), "empresa entra en un paso")
tv = adm.post("/api/empresa/equipos", json={"name": "Ventas"}, headers=H).json["id"]


def mk(name, u, **kw):
    r = adm.post("/api/empresa/miembros", json={"name": name, "username": u, "password": "secreto1", **kw}, headers=H)
    assert r.status_code == 201, r.json
    return r.json["id"]


dir_ = mk("Diana Directora", "diana")
ger = mk("Gerardo Gerente", "gerardo", team_id=tv, manager_id=dir_)
ana = mk("Ana Vendedora", "ana", team_id=tv, manager_id=ger)
beto = mk("Beto Vendedor", "beto", team_id=tv, manager_id=ger)
coord = mk("Coco Coordinadora", "coco", can_assign_all=True)
ok(adm.post("/api/empresa/miembros", json={"name": "X", "username": "acme", "password": "secreto1"}, headers=H).status_code == 400, "usuario repetido con empresa rechazado")
r = adm.patch(f"/api/empresa/miembros/{dir_}", json={"manager_id": ana}, headers=H)
ok(r.status_code == 400 and "ciclo" in r.json["error"], "ciclo en jerarquía impedido")
cp1 = adm.post("/api/empresa/preestablecidas", json={"title": "Llamar a cliente"}, headers=H).json["id"]
cp2 = adm.post("/api/empresa/preestablecidas", json={"title": "Enviar cotización"}, headers=H).json["id"]

A, _ = client("ana", "secreto1"); D, _ = client("diana", "secreto1"); G, _ = client("gerardo", "secreto1")
B, _ = client("beto", "secreto1"); C, _ = client("coco", "secreto1")

# ---------------------------------------------------------------- estados configurables
r = adm.patch("/api/empresa/config", json={"statuses": {"pendiente": {"label": "Por hacer", "color": "#FF0000"},
              "en_proceso": {"label": "Trabajando", "color": "#0000ff"}, "completada": {"label": "Listo", "color": "#00aa00"}}}, headers=H)
ok(r.status_code == 200 and r.json["statuses"]["pendiente"] == {"label": "Por hacer", "color": "#ff0000"}, "estados personalizados guardados")
ok(A.get("/api/tablero").json["statuses"]["completada"]["label"] == "Listo", "miembros reciben los nombres de estado")
bad = adm.patch("/api/empresa/config", json={"statuses": {"pendiente": {"label": "A", "color": "rojo"},
                "en_proceso": {"label": "B", "color": "#000000"}, "completada": {"label": "C", "color": "#000000"}}}, headers=H)
ok(bad.status_code == 400, "color inválido rechazado")
dup = adm.patch("/api/empresa/config", json={"statuses": {"pendiente": {"label": "Igual", "color": "#000000"},
                "en_proceso": {"label": "igual", "color": "#000000"}, "completada": {"label": "C", "color": "#000000"}}}, headers=H)
ok(dup.status_code == 400, "nombres repetidos rechazados")
ok(A.patch("/api/empresa/config", json={"reset_statuses": True}, headers=H).status_code == 403, "un miembro no cambia los estados")

# ---------------------------------------------------------------- asignación múltiple
r = G.post("/api/tareas", json={"assignees": [ana, beto], "preset_ids": [cp1, cp2, gp]}, headers=H)
ok(r.status_code == 201 and r.json["count"] == 6, "2 personas x 3 preestablecidas = 6 tareas")
ok(G.post("/api/tareas", json={"assignees": [ana, dir_], "title": "x"}, headers=H).status_code == 403, "no asigna hacia arriba aunque sea en grupo")
ok(A.post("/api/tareas", json={"assignees": [beto], "title": "x"}, headers=H).status_code == 403, "jerarquía: ana no asigna a beto")
big = C.post("/api/tareas", json={"assignees": [dir_, ger, ana, beto, coord], "preset_ids": [cp1, cp2, gp] * 1, "title": ""}, headers=H)
ok(big.status_code == 201 and big.json["count"] == 15, "coordinadora asigna a todos (15)")
r = G.post("/api/tareas", json={"assigned_to": ana, "title": "Cotizar cliente"}, headers=H)
ok(r.status_code == 201 and r.json["count"] == 1, "compatibilidad: assigned_to + title")
t1 = r.json["created"][0]["id"]
r = G.post("/api/tareas", json={"assignees": [beto], "title": "Enviar propuesta a @diana", "depends_on": [t1]}, headers=H)
t2 = r.json["created"][0]["id"]
ok(r.json["created"][0]["blocked"] and r.json["created"][0]["mentions"][0]["username"] == "diana", "dependencia + @mención")
ok(B.patch(f"/api/tareas/{t2}", json={"status": "en_proceso"}, headers=H).status_code == 409, "tarea bloqueada no inicia")

# ---------------------------------------------------------------- edición
r = A.patch(f"/api/tareas/{t1}", json={"title": "Hackeo"}, headers=H)
ok(r.status_code == 403, "la persona asignada no edita el nombre")
r = G.patch(f"/api/tareas/{t1}", json={"title": "Cotizar a Grupo Norte", "description": "Urgente"}, headers=H)
ok(r.status_code == 200 and r.json["title"] == "Cotizar a Grupo Norte", "quien asignó edita nombre y detalles")
A.patch(f"/api/tareas/{t1}", json={"status": "en_proceso"}, headers=H)
r = G.patch(f"/api/tareas/{t1}", json={"assigned_to": beto}, headers=H)
ok(r.status_code == 200 and r.json["assigned_to_id"] == beto and r.json["status"] == "pendiente", "reasignar regresa 'en proceso' a pendiente")
ok(G.patch(f"/api/tareas/{t1}", json={"assigned_to": dir_}, headers=H).status_code == 403, "no reasigna fuera de su jerarquía")
ok(adm.patch(f"/api/tareas/{t1}", json={"assigned_to": ana}, headers=H).status_code == 200, "la empresa reasigna a cualquiera")

# ---------------------------------------------------------------- procesos preestablecidos
steps = [{"title": "Recibir solicitud"},
         {"title": "Cotizar", "default_assignee_id": ana},
         {"title": "Revisar crédito", "parallel": True, "default_assignee_id": beto},
         {"title": "Firmar contrato", "default_assignee_id": ger}]
r = adm.post("/api/empresa/procesos", json={"name": "Alta de cliente", "steps": steps}, headers=H)
ok(r.status_code == 201 and r.json["stages"] == 3 and r.json["steps"][2]["parallel"], "plantilla con 3 etapas (una en paralelo)")
tpl = r.json
ok(adm.post("/api/empresa/procesos", json={"name": "Vacío", "steps": []}, headers=H).status_code == 400, "plantilla sin pasos rechazada")
ok(A.post("/api/empresa/procesos", json={"name": "x", "steps": steps}, headers=H).status_code == 403, "miembro no crea plantillas")
ok(len(B.get("/api/tablero").json["templates"]) == 1, "miembros ven las plantillas para agregarlas")

sid = {s["title"]: s["id"] for s in tpl["steps"]}
r = A.post("/api/procesos", json={"template_id": tpl["id"]}, headers=H)
ok(r.status_code == 403, "ana no puede agregar un proceso con responsables fuera de su jerarquía")
r = G.post("/api/procesos", json={"template_id": tpl["id"], "name": "Alta Grupo Norte",
           "assignees": {str(sid["Recibir solicitud"]): ger, str(sid["Firmar contrato"]): ger}, "depends_on": [t1]}, headers=H)
ok(r.status_code == 201 and len(r.json["created"]) == 4, "gerente agrega el proceso: 4 tareas")
proc = r.json["process"]
by_title = {t["title"]: t for t in r.json["created"]}
ok(by_title["Recibir solicitud"]["depends_on"] == [t1], "la primera etapa depende de lo elegido")
ok(set(by_title["Firmar contrato"]["depends_on"]) == {by_title["Cotizar"]["id"], by_title["Revisar crédito"]["id"]}, "la etapa 3 espera a los dos pasos en paralelo")
ok(by_title["Cotizar"]["depends_on"] == [by_title["Recibir solicitud"]["id"]], "etapas encadenadas")

# Visibilidad: beto participa en el proceso -> ve todos sus pasos (los ajenos como contexto)
bb = B.get("/api/tablero").json
proc_tasks = {t["id"]: t["context"] for t in bb["tasks"] if t["process_id"] == proc["id"]}
ok(len(proc_tasks) == 4 and proc_tasks[by_title["Revisar crédito"]["id"]] is False and proc_tasks[by_title["Cotizar"]["id"]] is True,
   "beto ve el proceso completo (lo ajeno como contexto)")
ok(any(p["id"] == proc["id"] and not p["can_manage"] for p in bb["processes"]), "beto no administra el proceso")
cb = C.get("/api/tablero").json
ok(not any(t["process_id"] == proc["id"] for t in cb["tasks"]), "quien no participa no ve el proceso")

# "Siguiente paso" desde un paso del proceso se une al proceso
r = G.post("/api/tareas", json={"assignees": [ana], "title": "Dar la bienvenida", "depends_on": [by_title["Firmar contrato"]["id"]]}, headers=H)
ok(r.json["created"][0]["process_id"] == proc["id"], "la tarea siguiente hereda el proceso")

ok(B.patch(f"/api/procesos/{proc['id']}", json={"name": "x"}, headers=H).status_code == 403, "solo quien lo agregó renombra")
ok(G.patch(f"/api/procesos/{proc['id']}", json={"name": "Alta Grupo Norte S.A."}, headers=H).json["name"] == "Alta Grupo Norte S.A.", "renombrar proceso")

# Editar y borrar plantilla no afecta procesos ya agregados
r = adm.put(f"/api/empresa/procesos/{tpl['id']}", json={"name": "Alta de cliente v2", "steps": steps[:2]}, headers=H)
ok(r.status_code == 200 and len(r.json["steps"]) == 2, "editar plantilla")
ok(adm.delete(f"/api/empresa/procesos/{tpl['id']}", headers=H).status_code == 200, "eliminar plantilla")
ok(sum(1 for t in G.get("/api/tablero").json["tasks"] if t["process_id"] == proc["id"]) == 5, "el proceso agregado sigue en la línea de tiempo")

# ---------------------------------------------------------------- PDF
for who, c in [("empresa", adm), ("gerente", G), ("beto", B)]:
    r = c.get("/exportar.pdf?completadas=1&tz=America/Mexico_City")
    ok(r.status_code == 200 and r.data[:4] == b"%PDF" and "attachment" in r.headers["Content-Disposition"], f"PDF de {who}")
r = adm.get(f"/exportar.pdf?completadas=0&equipo={tv}&tz=Zona/Invalida")
ok(r.status_code == 200 and r.data[:4] == b"%PDF", "PDF con filtros y zona horaria inválida")
ok(app.test_client().get("/exportar.pdf").status_code == 302, "PDF requiere sesión")

# ---------------------------------------------------------------- borrar proceso y revocar
ok(B.delete(f"/api/procesos/{proc['id']}", headers=H).status_code == 403, "beto no borra el proceso")
ok(G.delete(f"/api/procesos/{proc['id']}", headers=H).status_code == 200, "gerente borra el proceso")
ok(not any(t["process_id"] == proc["id"] for t in adm.get("/api/tablero").json["tasks"]), "sus tareas se eliminaron")
m.patch(f"/api/maestra/empresas/{cid}", json={"active": False}, headers=H)
ok(A.get("/api/tablero").status_code == 401 and adm.get("/api/tablero").status_code == 401, "revocar empresa expulsa a todos")
m.patch(f"/api/maestra/empresas/{cid}", json={"active": True}, headers=H)
adm, _ = client("acme", "acme12345"); A, _ = client("ana", "secreto1")
for c, p in [(adm, "/tablero"), (adm, "/empresa/admin"), (A, "/tablero")]:
    ok(c.get(p).status_code == 200, f"página {p}")
print("ALL PASSED")
