# Prueba de clientes, productos y pedidos: python prueba_pedidos.py
# Usa SQLite temporal, o la base vacía indicada en TEST_DATABASE_URL.
import io
import os
import sys
import tempfile

os.environ.update(MASTER_USERNAME="admin", MASTER_PASSWORD="maestra123",
                  DATABASE_URL=os.environ.get("TEST_DATABASE_URL")
                  or "sqlite:///" + os.path.join(tempfile.mkdtemp(), "prueba.db"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app import app  # noqa: E402

H = {"X-Requested-With": "fetch"}


def ok(cond, msg):
    print(("OK  " if cond else "FAIL"), msg)
    assert cond, msg


def client(u, p, path="/login"):
    c = app.test_client()
    return c, c.post(path, data={"username": u, "password": p}).headers["Location"]


def upload(c, url, content, **extra):
    raw = content if isinstance(content, bytes) else content.encode("utf-8")
    return c.post(url, data={"archivo": (io.BytesIO(raw), "datos.csv"), **extra}, headers=H)


m = app.test_client()
m.post("/maestra/login", data={"username": "admin", "password": "maestra123"})
for name, user in [("Acme", "acme"), ("Rival", "rival")]:
    assert m.post("/api/maestra/empresas", json={"name": name, "username": user, "password": "clave1234"}, headers=H).status_code == 201
adm, _ = client("acme", "clave1234")
riv, _ = client("rival", "clave1234")


def member(name, user, **kw):
    return adm.post("/api/empresa/miembros", json={"name": name, "username": user, "password": "secreto1", **kw}, headers=H).json["id"]


jefe = member("Jefa", "jefa")
ana = member("Ana", "ana", manager_id=jefe)
beto = member("Beto", "beto", manager_id=jefe)

# ---------------------------------------------------------------- productos
P = "/api/empresa/productos"
CSV = ("clave,articulo,p1,p2,p3,p4,p5,p6,p7,p8\n"
       'A1,"Tornillo, 1/4","$1,250.50",2,3,4,5,6,7,8\n'
       "A2,Tuerca ñandú,10,9.99,8,7,6,5,4,3\n"
       "A3,Solo lista uno,5,,0,,,,,\n"
       "A4,Precio malo,abc,1,1,1,1,1,1,1\n"
       "A5,Faltan columnas,1\n"
       "a1,Repetido,1,1,1,1,1,1,1,1\n")
r = upload(adm, P + "/archivo", CSV)
ok(r.json["created"] == 3 and r.json["error_count"] == 3 and not r.json["imported"], "revisión del CSV: 3 nuevos y 3 errores")
ok(adm.get(P).json["total"] == 0, "la revisión no guarda nada")
r = upload(adm, P + "/archivo", CSV, confirmar="1")
ok(r.json["imported"] and adm.get(P).json["total"] == 3, "carga confirmada")
prod = {p["sku"]: p for p in adm.get(P).json["items"]}
ok(prod["A1"]["prices"] == [1250.5, 2, 3, 4, 5, 6, 7, 8] and prod["A1"]["name"] == "Tornillo, 1/4", "10 campos: clave, artículo y 8 precios")
excel = "Clave;Artículo;1;2;3;4;5;6;7;8\r\na2;Tuerca de años;10,50;9;8;7;6;5;4;3\r\n".encode("cp1252")
r = upload(adm, P + "/archivo", excel, confirmar="1")
ok(r.json["updated"] == 1 and r.json["created"] == 0, "CSV de Excel en español (; y coma decimal) actualiza por clave")
p2 = adm.get(P + "?q=años").json["items"][0]
ok(p2["prices"][0] == 10.5 and p2["id"] == prod["A2"]["id"], "conserva acentos y el mismo producto")
ok(upload(adm, P + "/archivo", b"PK\x03\x04xxxx").status_code == 400, "un .xlsx se rechaza con explicación")
ok(upload(adm, P + "/archivo", b"").status_code == 400, "archivo vacío rechazado")
r = adm.post(P, json={"sku": "M1", "name": "Manual", "prices": ["20", "19", "", "", "", "", "", ""]}, headers=H)
ok(r.status_code == 201, "alta manual")
man = r.json["id"]
ok(adm.post(P, json={"sku": "m1", "name": "Otro", "prices": [""] * 8}, headers=H).status_code == 400, "clave repetida rechazada")
ok(adm.post(P, json={"sku": "M2", "name": "Otro", "prices": ["-5"] + [""] * 7}, headers=H).status_code == 400, "precio negativo rechazado")
ok(riv.get(P).json["total"] == 0 and riv.patch(f"{P}/{man}", json={"active": False}, headers=H).status_code == 404, "otra empresa no ve ni toca los productos")

# ---------------------------------------------------------------- clientes
K = "/api/empresa/clientes"
c1 = adm.post(K, json={"name": "Ferretería López", "username": "lopez", "password": "secreto1", "price_list": 1}, headers=H).json["id"]
c2 = adm.post(K, json={"name": "Cliente Dos", "username": "dos", "password": "secreto1", "price_list": 2}, headers=H).json["id"]
ok(adm.post(K, json={"name": "X", "username": "ana", "password": "secreto1"}, headers=H).status_code == 400, "usuario repetido con un miembro rechazado")
ok(adm.post("/api/empresa/miembros", json={"name": "X", "username": "lopez", "password": "secreto1"}, headers=H).status_code == 400, "y un miembro no repite el de un cliente")
ok(adm.post(K, json={"name": "X", "username": "xx", "password": "secreto1", "price_list": 9}, headers=H).status_code == 400, "lista de precios 9 rechazada")
ok(adm.patch(f"{K}/{c2}", json={"username": "dos"}, headers=H).status_code == 200, "guardar el mismo usuario no choca consigo")
L, to = client("lopez", "secreto1", "/clientes/login")
ok(to.endswith("/pedidos") and L.get("/pedidos").status_code == 200, "el cliente entra al apartado de pedidos")
S, _ = client("dos", "secreto1", "/clientes/login")
ok(client("lopez", "secreto1")[1].endswith("/login") and client("ana", "secreto1", "/clientes/login")[1].endswith("/clientes/login"), "cada acceso admite solo a los suyos")
ok(all(L.get(u).status_code in (401, 403) for u in ("/api/tablero", P, K, "/api/empresa/pedidos", "/api/empresa/miembros"))
   and L.get("/tablero").status_code == 302 and L.get("/exportar.pdf").status_code == 302, "el cliente no accede a tareas ni administración")
A, _ = client("ana", "secreto1")
ok(A.get("/api/empresa/pedidos").status_code == 403 and A.get("/api/cliente/productos").status_code == 401, "un miembro no entra al panel ni al portal")

# ---------------------------------------------------------------- catálogo y pedido
cat1 = {p["sku"]: p for p in L.get("/api/cliente/productos").json["items"]}
cat2 = {p["sku"]: p for p in S.get("/api/cliente/productos").json["items"]}
ok(cat1["A1"]["price"] == 1250.5 and cat2["A1"]["price"] == 2, "cada cliente ve el precio de su lista")
ok("A3" in cat1 and "A3" not in cat2 and "prices" not in cat1["A1"], "sin precio en su lista no aparece, y no ve las otras listas")
body = {"items": [{"product_id": cat1["A1"]["id"], "quantity": "2"}, {"product_id": man, "quantity": "1.5"}], "notes": "Urgente"}
q = L.post("/api/cliente/cotizar", json=body, headers=H).json
ok(q["total"] == "2531.00", "el servidor calcula el total")
ok(L.post("/api/cliente/pedidos", json={**body, "expected_total": "1.00"}, headers=H).status_code == 409, "si el precio cambió, avisa antes de crear")
r = L.post("/api/cliente/pedidos", json={**body, "expected_total": q["total"]}, headers=H)
ok(r.status_code == 201 and r.json["folio"] == 1 and "process" not in r.json, "pedido a mano: folio 1")
o1 = r.json["id"]
bad = [[], [{"product_id": man, "quantity": "0"}], [{"product_id": man, "quantity": "-1"}], [{"product_id": man, "quantity": "NaN"}], ["x"]]
ok(all(L.post("/api/cliente/pedidos", json={"items": i}, headers=H).status_code == 400 for i in bad), "pedidos vacíos o con cantidades inválidas rechazados")
ok(S.post("/api/cliente/pedidos", json={"items": [{"product_id": cat1["A3"]["id"], "quantity": "1"}]}, headers=H).status_code == 409, "no se pide un producto fuera de su lista")
ok(S.get(f"/api/pedidos/{o1}").status_code == 404 and riv.get(f"/api/pedidos/{o1}").status_code == 404, "otro cliente u otra empresa no ven el pedido")
r = upload(L, "/api/cliente/pedidos/csv", "clave,cantidad\na1,3\nA1,2\nA2,\nZZ,1\nM1,dos\n")
ok([(x["sku"], x["quantity"]) for x in r.json["lines"]] == [("A1", 5)] and r.json["error_count"] == 2, "CSV de pedido: suma repetidos, omite vacíos y reporta errores")
ok(L.get("/api/cliente/pedidos").json["total"] == 1, "leer el CSV no crea el pedido")
csv_text = L.get("/pedidos/catalogo.csv").data.decode("utf-8-sig")
filled = "\r\n".join(x + "4" if x.lower().startswith("a2,") else x for x in csv_text.splitlines())
r = upload(L, "/api/cliente/pedidos/csv", filled)
ok([(x["sku"].upper(), x["quantity"]) for x in r.json["lines"]] == [("A2", 4)] and not r.json["errors"], "el catálogo descargado se llena y se sube como pedido")
adm.patch(f"{P}/{man}", json={"sku": "M1", "name": "Manual v2", "prices": ["99"] + [""] * 7}, headers=H)
det = L.get(f"/api/pedidos/{o1}").json
ok(det["items"][1]["price"] == 20 and det["items"][1]["name"] == "Manual" and det["total"] == 2531, "un pedido conserva los precios con los que se hizo")

# ---------------------------------------------------------------- proceso del pedido
steps = [{"title": "Surtir", "default_assignee_id": ana}, {"title": "Facturar"}, {"title": "Entregar", "default_assignee_id": beto}]
tpl = adm.post("/api/empresa/procesos", json={"name": "Surtido", "steps": steps}, headers=H).json
E = "/api/empresa/pedidos"
ok(adm.post(f"{E}/{o1}/proceso", json={"template_id": tpl["id"]}, headers=H).status_code == 400, "pide responsable si falta en un paso")
sid = {s["title"]: str(s["id"]) for s in tpl["steps"]}
r = adm.post(f"{E}/{o1}/proceso", json={"template_id": tpl["id"], "assignees": {sid["Facturar"]: jefe}, "show_in_timeline": False}, headers=H)
ok(r.status_code == 201 and r.json["process"]["name"] == "Pedido 1 - Ferretería López" and not r.json["process"]["show_in_timeline"], "la empresa asigna el proceso a mano, fuera de la línea de tiempo")
ok(adm.post(f"{E}/{o1}/proceso", json={"template_id": tpl["id"]}, headers=H).status_code == 409, "no se duplica el proceso")

ok(adm.patch(E + "/config", json={"auto_process": True, "template_id": None}, headers=H).status_code == 400, "automático exige elegir proceso")
r = adm.patch(E + "/config", json={"auto_process": True, "template_id": tpl["id"], "process_name": "{proceso} #{folio} {cliente}"}, headers=H)
ok(r.status_code == 200 and "Facturar" in r.json["warning"], "la configuración avisa que falta responsable")
one = {"items": [{"product_id": prod["A2"]["id"], "quantity": "1"}]}
r = L.post("/api/cliente/pedidos", json=one, headers=H)
o2 = next(o for o in adm.get(E).json["items"] if o["folio"] == 2)
ok(r.status_code == 201 and o2["process"] is None and "Facturar" in o2["process_error"] and "process_error" not in r.json, "si no se puede crear el proceso, el pedido se guarda y la empresa ve el motivo")
r = adm.patch(E + "/config", json={"fallback_assignee_id": jefe, "show_in_timeline": True}, headers=H)
ok(r.json["warning"] is None, "con responsable general ya no hay aviso")
L.post("/api/cliente/pedidos", json=one, headers=H)
o3 = next(o for o in adm.get(E).json["items"] if o["folio"] == 3)
ok(o3["process"]["name"] == "Surtido #3 Ferretería López" and o3["process"]["show_in_timeline"] and o3["progress"]["total"] == 3, "proceso automático con el nombre configurado")

# ---------------------------------------------------------------- tablero, estados y visibilidad
board = A.get("/api/tablero").json
procs = {p["order"]["folio"]: p for p in board["processes"]}
ok(procs[1]["show_in_timeline"] is False and procs[3]["show_in_timeline"] is True, "el tablero sabe qué pedidos van en la línea de tiempo")
d = A.get(f"/api/pedidos/{o1}").json
ok(d["items"][0]["quantity"] == 2 and "total" not in d and "price" not in d["items"][0], "quien surte ve los productos, sin precios")
D, _ = client("jefa", "secreto1")
ok(A.get(f"/api/pedidos/{o2['id']}").status_code == 404, "un miembro no ve pedidos donde no participa")


def tasks_of(folio):
    pid = {p["order"]["folio"]: p["id"] for p in adm.get("/api/tablero").json["processes"] if p["order"]}[folio]
    return [t for t in adm.get("/api/tablero").json["tasks"] if t["process_id"] == pid]


def status_of(folio):
    return next(o for o in L.get("/api/cliente/pedidos").json["items"] if o["folio"] == folio)["status"]


ok(status_of(3) == "recibido", "estado inicial: recibido")
who = {ana: A, jefe: D, beto: client("beto", "secreto1")[0]}


def finish(c, tid):
    c.patch(f"/api/tareas/{tid}", json={"status": "completada"}, headers=H)
    return adm.post(f"/api/tareas/{tid}/revision", json={"approved": True}, headers=H).json["status"]


ok(finish(A, tasks_of(3)[0]["id"]) == "completada", "la empresa revisa y aprueba")
ok(status_of(3) == "en_proceso", "el cliente ve que su pedido avanza")
ok(adm.patch(f"{E}/{o3['id']}", json={"status": "completado"}, headers=H).status_code == 409, "con proceso, el estado no se cambia a mano")
for t in tasks_of(3)[1:]:
    finish(who[t["assigned_to_id"]], t["id"])
ok(status_of(3) == "completado", "al terminar las tareas, el pedido queda completado")
adm.patch(f"{E}/{o2['id']}", json={"status": "en_proceso"}, headers=H)
got = {s: sorted(o["folio"] for o in adm.get(f"{E}?estado={s}").json["items"]) for s in ("recibido", "en_proceso", "completado", "cancelado")}
ok(got == {"recibido": [1], "en_proceso": [2], "completado": [3], "cancelado": []}, "filtro por estado")
ok(adm.get(E + "?q=lópez").json["total"] in (0, 3) and adm.get(E + "?q=%232").json["items"][0]["folio"] == 2, "búsqueda por folio")
adm.patch(f"{E}/{o1}", json={"show_in_timeline": True}, headers=H)
ok({p["order"]["folio"]: p for p in A.get("/api/tablero").json["processes"]}[1]["show_in_timeline"], "se puede pasar a la línea de tiempo después")

# ---------------------------------------------------------------- quitar proceso, cancelar, transferir
pid3 = o3["process"]["id"]
ok(adm.delete(f"/api/procesos/{pid3}", headers=H).status_code == 200 and status_of(3) == "completado", "borrar el proceso desde el tablero conserva el pedido y su estado")
finish(A, tasks_of(1)[0]["id"])
r = adm.post(f"{E}/{o1}/cancelar", json={}, headers=H)
ok(r.json["status"] == "cancelado" and [t["status"] for t in tasks_of(1)] == ["completada"], "cancelar elimina lo pendiente y conserva lo hecho")
ok(adm.patch(f"{E}/{o1}", json={"status": "recibido"}, headers=H).status_code == 409, "un pedido cancelado ya no cambia")
adm.post(f"/api/empresa/miembros/{jefe}/transferir", json={"to": beto}, headers=H)
ok(adm.get(E + "/config").json["config"]["fallback_assignee_id"] == beto, "transferir pendientes actualiza al responsable general")
adm.delete(f"/api/empresa/procesos/{tpl['id']}", headers=H)
r = L.post("/api/cliente/pedidos", json=one, headers=H)
ok(r.status_code == 201 and "ya no existe" in adm.get(E).json["items"][0]["process_error"], "si se borra la plantilla, los pedidos siguen entrando")

# ---------------------------------------------------------------- acceso
for u in ("/empresa/pedidos", "/empresa/admin", "/tablero"):
    ok(adm.get(u).status_code == 200, f"página {u}")
ok(adm.get("/exportar.pdf").data[:4] == b"%PDF", "el PDF sigue funcionando")
adm.patch(f"{K}/{c1}", json={"active": False}, headers=H)
ok(L.get("/api/cliente/pedidos").status_code == 401 and client("lopez", "secreto1", "/clientes/login")[1].endswith("/clientes/login"), "cliente sin acceso queda fuera")
m.patch(f"/api/maestra/empresas/{m.get('/api/maestra/empresas').json[0]['id']}", json={"active": False}, headers=H)
ok(S.get("/api/cliente/productos").status_code == 401, "si la maestra quita el acceso a la empresa, sus clientes también lo pierden")
print("ALL PASSED")
