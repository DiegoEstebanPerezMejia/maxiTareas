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


def mk(name, alias, **kw):
    r = adm.post("/api/empresa/miembros", json={"name": name, "username": alias, "alias": alias, "password": "secreto1", **kw}, headers=H)
    assert r.status_code == 201, r.json
    return r.json["id"]


dir_ = mk("Diana Directora", "diana")
ger = mk("Gerardo Gerente", "gerardo", team_id=tv, manager_id=dir_)
ana = mk("Ana Vendedora", "ana", team_id=tv, manager_id=ger)
beto = mk("Beto Vendedor", "beto", team_id=tv, manager_id=ger)
coord = mk("Coco Coordinadora", "coco", can_assign_all=True)
ok(adm.post("/api/empresa/miembros", json={"name": "X", "username": "acme", "password": "secreto1"}, headers=H).status_code == 400, "usuario repetido con empresa rechazado")
ok(adm.post("/api/empresa/miembros", json={"name": "X", "username": "equis", "alias": "Ana", "password": "secreto1"}, headers=H).status_code == 400, "alias repetido (sin importar mayúsculas) rechazado")
ok(adm.post("/api/empresa/miembros", json={"name": "X", "username": "equis", "password": "123"}, headers=H).status_code == 400, "contraseña corta rechazada")
r = adm.post("/api/empresa/miembros", json={"name": "Sin Alias", "username": "sin.alias", "password": "secreto1"}, headers=H)
ok(r.status_code == 201 and r.json["alias"] == "sin.alias", "sin alias se usa el usuario")
r = adm.patch(f"/api/empresa/miembros/{coord}", json={"username": "coco.coord", "alias": "Coco.Coord"}, headers=H)
ok(r.status_code == 200 and r.json["username"] == "coco.coord" and r.json["alias"] == "Coco.Coord", "editar usuario y alias")
_, r = client("coco.coord", "secreto1"); ok(r.headers["Location"].endswith("/tablero"), "entra con el usuario nuevo")
adm.patch(f"/api/empresa/miembros/{coord}", json={"username": "coco"}, headers=H)
ok("username" not in adm.get("/api/tablero").json["members"][0], "el tablero no expone usuarios de acceso")

# Bloqueo por intentos fallidos
for _ in range(5):
    app.test_client().post("/login", data={"username": "beto", "password": "incorrecta"})
_, r = client("beto", "secreto1")
ok("/login" in r.headers["Location"], "tras 5 contraseñas incorrectas el usuario queda bloqueado")
from models import LoginFailure, db as _db  # noqa: E402
with app.app_context():
    _db.session.query(LoginFailure).delete(); _db.session.commit()
_, r = client("beto", "secreto1"); ok(r.headers["Location"].endswith("/tablero"), "al pasar el bloqueo vuelve a entrar")
ok(b'name="username"' in app.test_client().get("/login").data and b"keypad" not in app.test_client().get("/login").data, "acceso con usuario y contraseña")
ok(b"Maxitareas" in app.test_client().get("/login").data, "nombre Maxitareas en el acceso")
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
ok(r.json["created"][0]["blocked"] and r.json["created"][0]["mentions"][0]["alias"] == "diana", "dependencia + @mención")
ok(B.patch(f"/api/tareas/{t2}", json={"status": "en_proceso"}, headers=H).status_code == 409, "tarea bloqueada no inicia")

# ---------------------------------------------------------------- nota de la persona asignada
def note(c, tid, text):
    return c.post(f"/api/tareas/{tid}/notas", json={"text": text}, headers=H)


ok(A.post(f"/api/tareas/{t2}/notas", json={"text": "x"}, headers=H).status_code == 403, "quien no participa no deja notas")
r = note(B, t2, "Esperando la cotización de Ana")
ok(r.status_code == 201 and [(n["by"], n["role"]) for n in r.json["notes"]] == [("beto", "realiza")], "beto deja su nota")
r = note(G, t2, "Sin prisa, es para el viernes")
ok([n["role"] for n in r.json["notes"]] == ["realiza", "asigna"], "quien asignó también deja nota y ve las dos")
ok(len(next(t for t in B.get("/api/tablero").json["tasks"] if t["id"] == t2)["notes"]) == 2, "beto ve la nota de quien asignó")
ok(note(B, t2, "  ").status_code == 400, "nota vacía rechazada")
ok(B.delete(f"/api/tareas/{t2}/notas/{r.json['notes'][1]['id']}", headers=H).status_code == 403, "nadie borra la nota de otro")
ok(next(t for t in A.get("/api/tablero").json["tasks"] if t["id"] == t2)["notes"] == [], "en tareas de contexto las notas no se muestran")

# ---------------------------------------------------------------- quitar dependencia
ok(G.patch(f"/api/tareas/{t1}", json={"depends_on": [t2]}, headers=H).status_code == 400, "no puede depender de una tarea posterior (sin ciclos)")
ok(B.patch(f"/api/tareas/{t2}", json={"depends_on": []}, headers=H).status_code == 403, "la persona asignada no quita dependencias")
r = G.patch(f"/api/tareas/{t2}", json={"depends_on": []}, headers=H)
ok(r.status_code == 200 and not r.json["blocked"], "quien asignó quita la dependencia y la tarea se desbloquea")
ok(B.patch(f"/api/tareas/{t2}", json={"status": "en_proceso"}, headers=H).status_code == 200, "ya puede iniciar")
G.patch(f"/api/tareas/{t2}", json={"depends_on": [t1]}, headers=H)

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
         {"title": "Avisar a almacén", "requires_previous": False, "default_assignee_id": beto},
         {"title": "Cotizar", "default_assignee_id": ana},
         {"title": "Revisar crédito", "parallel": True, "default_assignee_id": beto},
         {"title": "Firmar contrato", "default_assignee_id": ger}]
r = adm.post("/api/empresa/procesos", json={"name": "Alta de cliente", "steps": steps}, headers=H)
ok(r.status_code == 201 and r.json["stages"] == 4 and r.json["steps"][3]["parallel"], "plantilla con 4 etapas (una en paralelo)")
ok(r.json["steps"][1]["requires_previous"] is False and r.json["steps"][0]["requires_previous"] is True, "paso que no espera al anterior")
tpl = r.json
ok(adm.post("/api/empresa/procesos", json={"name": "Vacío", "steps": []}, headers=H).status_code == 400, "plantilla sin pasos rechazada")
ok(A.post("/api/empresa/procesos", json={"name": "x", "steps": steps}, headers=H).status_code == 403, "miembro no crea plantillas")
ok(len(B.get("/api/tablero").json["templates"]) == 1, "miembros ven las plantillas para agregarlas")

sid = {s["title"]: s["id"] for s in tpl["steps"]}
r = A.post("/api/procesos", json={"template_id": tpl["id"]}, headers=H)
ok(r.status_code == 403, "ana no puede agregar un proceso con responsables fuera de su jerarquía")
r = G.post("/api/procesos", json={"template_id": tpl["id"], "name": "Alta Grupo Norte",
           "assignees": {str(sid["Recibir solicitud"]): ger, str(sid["Firmar contrato"]): ger}, "depends_on": [t1]}, headers=H)
ok(r.status_code == 201 and len(r.json["created"]) == 5, "gerente agrega el proceso: 5 tareas")
proc = r.json["process"]
by_title = {t["title"]: t for t in r.json["created"]}
ok(by_title["Recibir solicitud"]["depends_on"] == [t1], "la primera etapa depende de lo elegido")
ok(set(by_title["Firmar contrato"]["depends_on"]) == {by_title["Cotizar"]["id"], by_title["Revisar crédito"]["id"]}, "la etapa 3 espera a los dos pasos en paralelo")
ok(by_title["Avisar a almacén"]["depends_on"] == [] and not by_title["Avisar a almacén"]["blocked"], "el paso sin dependencia inicia de inmediato")
ok(by_title["Cotizar"]["depends_on"] == [by_title["Avisar a almacén"]["id"]], "la etapa siguiente sí espera")
r = G.post("/api/procesos", json={"template_id": tpl["id"], "waits": {str(sid["Cotizar"]): False},
           "assignees": {str(sid["Recibir solicitud"]): ger, str(sid["Firmar contrato"]): ger}}, headers=H)
cot = next(t for t in r.json["created"] if t["title"] == "Cotizar")
ok(cot["depends_on"] == [], "al agregar el proceso se puede quitar la espera de un paso")
G.delete(f"/api/procesos/{r.json['process']['id']}", headers=H)

# Visibilidad: beto participa en el proceso -> ve todos sus pasos (los ajenos como contexto)
bb = B.get("/api/tablero").json
proc_tasks = {t["id"]: t["context"] for t in bb["tasks"] if t["process_id"] == proc["id"]}
ok(len(proc_tasks) == 5 and proc_tasks[by_title["Revisar crédito"]["id"]] is False and proc_tasks[by_title["Cotizar"]["id"]] is True,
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
ok(sum(1 for t in G.get("/api/tablero").json["tasks"] if t["process_id"] == proc["id"]) == 6, "el proceso agregado sigue en la línea de tiempo")

# ---------------------------------------------------------------- PDF
for who, c in [("empresa", adm), ("gerente", G), ("beto", B)]:
    r = c.get("/exportar.pdf?completadas=1&tz=America/Mexico_City")
    ok(r.status_code == 200 and r.data[:4] == b"%PDF" and "attachment" in r.headers["Content-Disposition"], f"PDF de {who}")
r = adm.get(f"/exportar.pdf?completadas=0&equipo={tv}&tz=Zona/Invalida")
ok(r.status_code == 200 and r.data[:4] == b"%PDF", "PDF con filtros y zona horaria inválida")
ok(app.test_client().get("/exportar.pdf").status_code == 302, "PDF requiere sesión")

# ---------------------------------------------------------------- revisión
rv = G.post("/api/tareas", json={"assignees": [ana], "title": "Informe"}, headers=H).json["created"][0]["id"]
nx = G.post("/api/tareas", json={"assignees": [ana], "title": "Publicar", "depends_on": [rv]}, headers=H).json["created"][0]["id"]


def put(c, tid, **body):
    return c.patch(f"/api/tareas/{tid}", json=body, headers=H)


def review(c, tid, approved, comment=""):
    return c.post(f"/api/tareas/{tid}/revision", json={"approved": approved, "comment": comment}, headers=H)


def see(c, tid):
    return next(t for t in c.get("/api/tablero").json["tasks"] if t["id"] == tid)


ok(review(G, rv, True).status_code == 409, "no se aprueba lo que no se ha enviado")
r = put(A, rv, status="completada")
ok(r.json["status"] == "revision" and not r.json["completed_at"], "completar deja la tarea pendiente a revisión")
ok(put(A, nx, status="en_proceso").status_code == 409, "la tarea siguiente espera la aprobación")
ok(review(A, rv, True).status_code == 403 and see(G, rv)["can_review"] and not see(A, rv)["can_review"], "revisa quien asignó, no quien la hizo")
r = review(G, rv, False, "Falta la gráfica")
ok(r.json["status"] == "correccion" and r.json["reviews"][-1]["comment"] == "Falta la gráfica", "no pasó la revisión, con comentario")
put(A, rv, status="completada")
r = note(A, rv, "Ya agregué la gráfica")
ok(r.json["status"] == "revision" and r.json["note_changed"] and r.json["look"] == "correccion", "una nota nueva durante la revisión se marca en naranja")
ok(note(G, rv, "La reviso hoy").json["note_changed"], "la nota de quien asignó no quita ni pone el aviso")
r = put(A, rv, status="completada")
ok(not r.json["note_changed"] and [x["kind"] for x in r.json["reviews"]].count("enviada") == 3, "se puede enviar varias veces a revisión")
r = review(G, rv, True)
ok(r.json["status"] == "completada" and r.json["completed_at"], "aprobada: queda completada")
ok(put(A, rv, status="pendiente").status_code == 409, "lo aprobado no lo reabre quien la hizo")
ok(put(A, nx, status="en_proceso").status_code == 200, "al aprobar se desbloquea la siguiente")
r = note(A, rv, "Cambio posterior")
ok(r.json["status"] == "completada" and r.json["look"] == "correccion", "cambiar la nota de algo aprobado también avisa")
ok(review(adm, rv, True).json["look"] == "completada" and review(adm, rv, True).status_code == 409, "la empresa también revisa")
ok(review(G, rv, False).json["status"] == "correccion", "quien asignó puede devolver algo ya aprobado")
own = A.post("/api/tareas", json={"assignees": [ana], "title": "Mía"}, headers=H).json["created"][0]["id"]
ok(put(A, own, status="completada").json["status"] == "completada", "lo que uno se asigna se completa sin revisión")
ok(put(A, nx, status="correccion").status_code == 400, "nadie se pone el estado de corrección a mano")
cfg = {k: v for k, v in adm.get("/api/empresa/config").json["statuses"].items()}
cfg["revision"] = {"label": "Por revisar", "color": "#0011ff"}
ok(adm.patch("/api/empresa/config", json={"statuses": cfg}, headers=H).json["statuses"]["revision"]["label"] == "Por revisar"
   and G.patch("/api/empresa/config", json={"statuses": cfg}, headers=H).status_code == 403, "solo la cuenta de la empresa cambia nombres y colores")
ok(adm.get("/exportar.pdf").data[:4] == b"%PDF", "PDF con tareas en revisión")

# ---------------------------------------------------------------- transferir pendientes (renuncia)
nuevo = mk("Nora Nueva", "nora", team_id=tv, manager_id=ger)
N, _ = client("nora", "secreto1")
pend = {t["id"]: t["status"] for t in adm.get("/api/tablero").json["tasks"] if t["assigned_to_id"] == beto}
done_before = [i for i, st in pend.items() if st == "completada"]
B.patch(f"/api/tareas/{t2}", json={"status": "en_proceso"}, headers=H) if not next(t for t in B.get("/api/tablero").json["tasks"] if t["id"] == t2)["blocked"] else None
ok(G.post(f"/api/empresa/miembros/{beto}/transferir", json={"to": nuevo}, headers=H).status_code == 403, "un miembro no puede transferir")
ok(adm.post(f"/api/empresa/miembros/{beto}/transferir", json={"to": beto}, headers=H).status_code == 400, "no se transfiere a la misma persona")
cnt = next(x for x in adm.get("/api/empresa/miembros").json if x["id"] == beto)["pending"]
r = adm.post(f"/api/empresa/miembros/{beto}/transferir", json={"to": nuevo, "deactivate": True}, headers=H)
ok(r.status_code == 200 and r.json["moved"] == cnt and cnt > 0 and r.json["deactivated"], f"se transfieren las {cnt} pendientes de beto y se le quita el acceso")
after = {t["id"]: t for t in adm.get("/api/tablero").json["tasks"]}
ok(all(after[i]["assigned_to_id"] == nuevo for i, st in pend.items() if st != "completada"), "las pendientes ahora son de nora")
ok(all(after[i]["status"] != "en_proceso" for i, st in pend.items() if st != "completada"), "las que estaban en proceso regresan a pendiente")
ok(all(after[i]["assigned_to_id"] == beto for i in done_before), "las completadas se quedan con beto (historial)")
ok(B.get("/api/tablero").status_code == 401, "beto ya no tiene acceso")
ok(len([t for t in N.get("/api/tablero").json["tasks"] if t["assigned_to_id"] == nuevo and not t["context"]]) == cnt, "nora ve sus nuevas tareas")
ok(next(x for x in adm.get("/api/empresa/miembros").json if x["id"] == beto)["pending"] == 0, "beto queda sin pendientes")

# ---------------------------------------------------------------- borrar proceso y revocar
ok(N.delete(f"/api/procesos/{proc['id']}", headers=H).status_code == 403, "quien no lo agregó no borra el proceso")
ok(G.delete(f"/api/procesos/{proc['id']}", headers=H).status_code == 200, "gerente borra el proceso")
ok(not any(t["process_id"] == proc["id"] for t in adm.get("/api/tablero").json["tasks"]), "sus tareas se eliminaron")
m.patch(f"/api/maestra/empresas/{cid}", json={"active": False}, headers=H)
ok(A.get("/api/tablero").status_code == 401 and adm.get("/api/tablero").status_code == 401, "revocar empresa expulsa a todos")
m.patch(f"/api/maestra/empresas/{cid}", json={"active": True}, headers=H)
adm, _ = client("acme", "acme12345"); A, _ = client("ana", "secreto1")
for c, p in [(adm, "/tablero"), (adm, "/empresa/admin"), (A, "/tablero")]:
    ok(c.get(p).status_code == 200, f"página {p}")
print("ALL PASSED")
