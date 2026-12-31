# Prueba de catálogo por archivo, permisos, surtido e inventario: python prueba_inventario.py
# Usa SQLite temporal, o la base vacía indicada en TEST_DATABASE_URL.
import io
import json
import os
import sys
import tempfile

os.environ.update(MASTER_USERNAME="admin", MASTER_PASSWORD="maestra123",
                  DATABASE_URL=os.environ.get("TEST_DATABASE_URL")
                  or "sqlite:///" + os.path.join(tempfile.mkdtemp(), "prueba.db"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from openpyxl import Workbook, load_workbook  # noqa: E402

from app import app  # noqa: E402
from models import document_number  # noqa: E402

H = {"X-Requested-With": "fetch"}
P, E, K, INV = "/api/empresa/productos", "/api/empresa/pedidos", "/api/empresa/clientes", "/api/inventario"


def ok(cond, msg):
    print(("OK  " if cond else "FAIL"), msg)
    assert cond, msg


def client(u, p, path="/login"):
    c = app.test_client()
    c.post(path, data={"username": u, "password": p})
    return c


def xlsx(rows):
    book, out = Workbook(), io.BytesIO()
    for r in rows:
        book.active.append(r)
    book.save(out)
    return out.getvalue()


def upload(c, url, raw, name="datos.xlsx", **extra):
    return c.post(url, data={"archivo": (io.BytesIO(raw), name), **extra}, headers=H)


m = client("admin", "maestra123", "/maestra/login")
for name, user in [("Acme", "acme"), ("Rival", "rival")]:
    m.post("/api/maestra/empresas", json={"name": name, "username": user, "password": "clave1234"}, headers=H)
adm, riv = client("acme", "clave1234"), client("rival", "clave1234")
ids = {n: adm.post("/api/empresa/miembros", json={"name": n.title(), "username": n, "password": "secreto1"}, headers=H).json["id"]
       for n in ("ana", "beto", "caro")}
ana, beto, caro = (client(n, "secreto1") for n in ("ana", "beto", "caro"))

# ---------------------------------------------------------------- archivo de productos
book = xlsx([["Artículo", "Nombre", "Familia", "Sub familia", "Categoría 1", "Categoria 2", "Tipo", "Costo", "Público", "Mayoreo", "Distribuidor"],
             ["001", "Refresco 600", "Bebidas", "Gaseosas", "Fría", "Cola", "PT", 10, 18, 16.5, 15],
             [1002, "Papas 45 g", "Botanas", "Papas", "Sal", "", "PT", 8, 15, 14, 13],
             ["A-3", "Agua 1 L", "Bebidas", "Agua", "", "", "PT", 5, 12, 11, 10]])
r = upload(adm, P + "/archivo", book).json
ok(r["created"] == 3 and r["price_count"] == 3 and [c["field"] for c in r["columns"]] ==
   ["sku", "name", "family", "subfamily", "category1", "category2", "kind", "cost", "price1", "price2", "price3"], "Excel: columnas por nombre y 3 precios")
upload(adm, P + "/archivo", book, confirmar="1")
cfg = adm.get(E + "/config").json["config"]
ok(cfg["price_count"] == 3 and cfg["price_names"]["2"] == "Mayoreo", "guarda cuántos precios hay y su nombre")
prod = {p["sku"]: p for p in adm.get(P).json["items"]}
ok(prod["001"]["prices"] == [18, 16.5, 15] and prod["001"]["cost"] == 10 and prod["001"]["subfamily"] == "Gaseosas" and "1002" in prod, "datos guardados y ceros a la izquierda")
r = upload(adm, P + "/archivo", xlsx([["clave", "x"], ["001", 21]]), confirmar="1", columnas=json.dumps({"0": "sku", "1": "price2"}))
p1 = [p for p in adm.get(P).json["items"] if p["sku"] == "001"][0]
ok(r.json["updated"] == 1 and p1["prices"] == [18, 21, 15] and p1["family"] == "Bebidas", "columnas corregidas a mano; lo que no trae el archivo no cambia")
ten = xlsx([["clave", "articulo"] + [f"precio {i}" for i in range(1, 11)], ["T1", "Diez precios"] + list(range(1, 11))])
ok(upload(adm, P + "/archivo", ten, confirmar="1").json["price_count"] == 10, "también más de 8 precios")
adm.patch(E + "/config", json={"price_count": 3}, headers=H)

# ---------------------------------------------------------------- eliminar productos
t1 = [p["id"] for p in adm.get(P + "?q=T1").json["items"]]
ok(riv.post(P + "/eliminar", json={"ids": t1}, headers=H).json.get("deleted", 0) == 0 and adm.get(P + "?q=T1").json["total"] == 1, "otra empresa no puede eliminar")
ok(adm.post(P + "/eliminar", json={"ids": t1}, headers=H).json["deleted"] == 1, "eliminar seleccionados")
ok(adm.post(P + "/eliminar", json={"all": True, "q": "", "expected": 99}, headers=H).status_code == 409, "si la lista cambió, no elimina")

# ---------------------------------------------------------------- ocultar precios
for u, lst in (("lopez", 1), ("sosa", 2)):
    adm.post(K, json={"name": u.title(), "username": u, "password": "secreto1", "price_list": lst}, headers=H)
lopez, sosa = (client(u, "secreto1", "/clientes/login") for u in ("lopez", "sosa"))
cust = {c["username"]: c["id"] for c in adm.get(K).json}
adm.patch(f"{K}/{cust['sosa']}", json={"hide_prices": True}, headers=H)
raw = sosa.get("/api/cliente/productos").data
ok(b"price" not in raw and b"price" in lopez.get("/api/cliente/productos").data, "precios ocultos solo para ese cliente")
line = lambda sku, n: {"product_id": prod[sku]["id"], "quantity": n}  # noqa: E731
o1 = lopez.post("/api/cliente/pedidos", json={"items": [line("001", 10), line("1002", 4), line("A-3", 2)]}, headers=H).json
o2 = sosa.post("/api/cliente/pedidos", json={"items": [line("001", 1)]}, headers=H).json
det = sosa.get(f"/api/pedidos/{o2['id']}").json
ok("total" not in o2 and "total" not in det and "price" not in det["items"][0] and "stock" not in det["items"][0], "sin precios, totales ni existencias en sus pedidos")
ok(adm.get(f"/api/pedidos/{o2['id']}").json["total"] == 21, "la empresa sí los ve")
cat = load_workbook(io.BytesIO(sosa.get("/pedidos/catalogo.xlsx").data)).active
ok(all("recio" not in str(c.value) for c in cat[1]), "el catálogo en Excel tampoco trae precios")
sheet = xlsx([["clave", "cantidad"], ["001", 3], ["zzz", 1]])
r = upload(lopez, "/api/cliente/pedidos/csv", sheet).json
ok(len(r["lines"]) == 1 and r["error_count"] == 1, "pedido desde Excel")
adm.post(K + "/precios", json={"hide": True}, headers=H)
ok(b"price" not in lopez.get("/api/cliente/productos").data, "ocultar precios a todos")
adm.post(K + "/precios", json={"hide": False}, headers=H)

# ---------------------------------------------------------------- permisos
ok(ana.get("/empresa/pedidos").status_code != 200 and ana.get(E).status_code == 403, "sin permiso no entra a pedidos")
PM = "/api/empresa/permisos/"
adm.patch(f"{PM}{ids['ana']}", json={"order_access": "ver"}, headers=H)
adm.patch(f"{PM}{ids['beto']}", json={"order_access": "editar"}, headers=H)
adm.patch(f"{PM}{ids['caro']}", json={"can_purchase": True}, headers=H)
ok(ana.get("/empresa/pedidos").status_code == 200 and len(ana.get(E).json["items"]) == 2, "ver: consulta pedidos")
items = {i["sku"]: i["id"] for i in adm.get(f"/api/pedidos/{o1['id']}").json["items"]}
S = f"{E}/{o1['id']}/surtido"
body = {"items": [{"id": items["001"], "supplied": "6"}, {"id": items["1002"], "supplied": "0"}, {"id": items["A-3"], "supplied": None}]}
ok(ana.put(S, json=body, headers=H).status_code == 403 and ana.post(f"{E}/{o1['id']}/cancelar", json={}, headers=H).status_code == 403, "ver: no puede editar")
ok(beto.get(P).status_code == 403 and beto.get(K).status_code == 403 and beto.patch(E + "/config", json={}, headers=H).status_code == 403, "editar: sin catálogo, clientes ni configuración")
ok(ana.patch(f"{PM}{ids['ana']}", json={"order_access": "editar"}, headers=H).status_code == 403, "nadie se da permisos solo")
ok(riv.get(f"/api/pedidos/{o1['id']}").status_code == 404, "otra empresa no ve el pedido")

# ---------------------------------------------------------------- compras y ajustes
ok(ana.get(INV + "/config").status_code == 403 and [k["key"] for k in caro.get(INV + "/config").json["kinds"]] == ["compra"], "compras solo para quien tiene permiso")
wh = adm.get(INV + "/config").json["warehouses"][0]["id"]
MV = INV + "/movimientos"
buy = {"kind": "compra", "warehouse_id": wh, "date": "2026-12-28", "document": "F-10", "supplier_code": "P1", "supplier_name": "Refresquera", "password": "secreto1",
       "discount": "24", "fpgc": "1.50", "items": [
           {"product_id": prod["001"]["id"], "quantity": "2", "unit": "CAJA", "factor": "12", "cost": "120", "iva_rate": "16", "ieps_rate": "8"}]}
r = caro.post(MV, json=buy, headers=H)
# importe 240 − 24 = 216; IEPS 17.28; IVA 16 % de 233.28 = 37.32; FPGC 1.50
ok(r.status_code == 201 and (r.json["subtotal"], r.json["ieps"], r.json["iva"], r.json["total"]) == (240, 17.28, 37.32, 272.1), "compra: descuento, IEPS, IVA y total")
stock = lambda sku: {p["sku"]: p["stock"] for p in adm.get(INV + "/existencias").json["items"]}[sku]  # noqa: E731
ok(stock("001") == 24, "2 cajas de 12 suman 24 piezas")
ok(caro.post(MV, json={**buy, "kind": "salida"}, headers=H).status_code == 403, "quien compra no ajusta")
adj = lambda kind, n: adm.post(MV, json={"kind": kind, "warehouse_id": wh, "date": "2026-12-28", "password": "clave1234", "items": [{"product_id": prod["001"]["id"], "quantity": n, "factor": "1"}]}, headers=H)  # noqa: E731
ok(adj("entrada", "1").status_code == 201 and adj("salida", "5").status_code == 201 and stock("001") == 20, "ajuste de entrada y de salida")
ok(adj("salida", "21").status_code == 409 and stock("001") == 20, "una salida no puede dejar existencia negativa")
ok(adj("salida", "-1").status_code == 400 and adj("salida", "0").status_code == 400, "cantidades inválidas rechazadas")
ok(riv.post(MV, json={**buy, "password": "clave1234"}, headers=H).status_code == 400, "otra empresa no usa este almacén")
ok(adm.get(MV + "?tipo=compra").json["items"][0]["supplier_name"] == "Refresquera", "historial con proveedor")
docs = adm.get(MV).json["items"]
ok([d["number"] for d in docs] == ["T001-0003", "T001-0002", "T001-0001"] and adm.get(INV + "/config").json["next_document"] == "T001-0004", "número de documento consecutivo")
ok([document_number(n) for n in (9999, 10000, 19998, 19999)] == ["T001-9999", "T002-0001", "T002-9999", "T003-0001"], "después de T001-9999 sigue T002-0001")
ok(caro.post(MV, json={**buy, "password": "otra"}, headers=H).status_code == 403 and caro.post(MV, json={**buy, "password": ""}, headers=H).status_code == 403
   and caro.post(MV, json={**buy, "password": "clave1234"}, headers=H).status_code == 403 and stock("001") == 20, "sin su propia contraseña no se registra")
ok(caro.post(MV, json={**buy, "document": "INVENTADO"}, headers=H).json["number"] == "T001-0004", "con su contraseña sí, y nadie elige el número")
adj("salida", "24")
for _ in range(5):
    r = beto.post(MV, json={**buy, "password": "mal"}, headers=H)
ok("permiso" in r.json["error"], "sin permiso no se llega a pedir contraseña")
adm.patch(f"{PM}{ids['beto']}", json={"can_adjust": True}, headers=H)
for _ in range(5):
    beto.post(MV, json={**buy, "kind": "entrada", "password": "mal"}, headers=H)
ok("15 minutos" in beto.post(MV, json={**buy, "kind": "entrada"}, headers=H).json["error"], "cinco contraseñas incorrectas bloquean 15 minutos")
ok(client("beto", "secreto1").get("/tablero").status_code == 200, "ese bloqueo no impide iniciar sesión")
adm.patch(f"{PM}{ids['beto']}", json={"can_adjust": False}, headers=H)

# ---------------------------------------------------------------- documentos
first = docs[-1]["id"]
ok(caro.get(MV).status_code == 403 and caro.get(f"{MV}/{first}").status_code == 403 and caro.get(f"/empresa/documentos/{first}.pdf").status_code != 200, "hacer movimientos no da acceso a los documentos")
adm.patch(f"{PM}{ids['ana']}", json={"can_documents": True}, headers=H)
ok(ana.get(MV).json["total"] == 5 and ana.get(f"/empresa/documentos/{first}.pdf").data[:4] == b"%PDF" and ana.post(MV, json=buy, headers=H).status_code == 403, "consultar no permite hacer movimientos")
ok(riv.get(f"{MV}/{first}").status_code == 404 and riv.get(MV).json["total"] == 0, "otra empresa no ve los documentos")
hits = lambda **k: [d["number"] for d in ana.get(MV, query_string=k).json["items"]]  # noqa: E731
ok(hits(q="t001-0002") == ["T001-0002"] and hits(q="refresquera") == ["T001-0004", "T001-0001"], "buscar por número y por proveedor")
ok(len(hits(q="Refresco")) == 5 and hits(usuario=ids["caro"]) == ["T001-0004", "T001-0001"] and len(hits(usuario=0)) == 3, "buscar por artículo y por usuario")
ok(hits(desde="2026-12-29") == [] and len(hits(hasta="2026-12-28")) == 5 and ana.get(MV + "?desde=ayer").status_code == 400, "filtro por fechas")

# ---------------------------------------------------------------- claves parecidas
near = lambda q: [(a["sku"], a["match"]) for a in caro.get(INV + "/articulos", query_string={"parecida": q}).json]  # noqa: E731
ok(near("001")[0] == ("001", "exacta") and near("10")[0] == ("1002", "clave"), "clave exacta y claves que empiezan igual")
ok(near("1020") == [("1002", "parecida")] and near("1003") == [("1002", "parecida")], "clave con números cambiados")
ok(near("refesco")[0] == ("001", "parecida") and near("papas")[0] == ("1002", "nombre"), "por nombre, aun con un error de dedo")
ok(near("zzzz") == [] and near("%") == [] and ana.get(INV + "/articulos?parecida=001").status_code == 403, "sin parecidos no inventa; pide permiso")

w2 = adm.post(INV + "/almacenes", json={"name": "Bodega"}, headers=H)
ok(w2.status_code == 201 and beto.post(INV + "/almacenes", json={"name": "X"}, headers=H).status_code == 403, "varios almacenes, solo la empresa los crea")

# ---------------------------------------------------------------- surtido, faltantes y ticket
r = beto.put(S, json=body, headers=H).json
ok(r["supplied_total"] == 108 and [i["supplied"] for i in r["items"]] == [6, 0, None] and stock("001") == 14, "surtido parcial: 6 de 10 y descuenta inventario")
ok(beto.put(S, json=body, headers=H).status_code == 200 and stock("001") == 14, "guardar dos veces no descuenta doble")
ok(beto.put(S, json={"items": [{"id": items["001"], "supplied": "11"}]}, headers=H).status_code == 400, "no se surte más de lo pedido")
ok(adm.get(E).json["items"][1]["supply"] == {"reviewed": 2, "lines": 3, "complete": 0}, "avance del surtido en la lista")
pdf = ana.get(f"/empresa/pedidos/{o1['id']}/ticket.pdf")
ok(pdf.data[:4] == b"%PDF" and riv.get(f"/empresa/pedidos/{o1['id']}/ticket.pdf").status_code == 404, "ticket en PDF")
ok(beto.post(f"{E}/{o1['id']}/faltantes", json={"assigned_to": ids["ana"]}, headers=H).status_code == 400, "la compra solo va a quien puede comprar")
r = beto.post(f"{E}/{o1['id']}/faltantes", json={"assigned_to": ids["caro"]}, headers=H)
task = [t for t in caro.get("/api/tablero").json["tasks"] if t["id"] == r.json["task_id"]][0]
ok("Refresco 600" in task["description"] + str(task.get("details", "")) and "Agua" not in str(task), "tarea de compra con los faltantes")
adm.post(f"{E}/{o1['id']}/cancelar", json={}, headers=H)
ok(stock("001") == 20 and beto.put(S, json=body, headers=H).status_code == 409, "cancelar regresa lo surtido al inventario")

# ---------------------------------------------------------------- eliminar conserva historial; filtros del PDF
ok(adm.post(P + "/eliminar", json={"all": True, "q": "", "expected": 3}, headers=H).json["deleted"] == 3 and adm.get(P).json["total"] == 0, "eliminar todos")
ok(len(adm.get(f"/api/pedidos/{o1['id']}").json["items"]) == 3 and adm.get(MV).json["total"] >= 4, "pedidos y movimientos se conservan")
ok(all(adm.get(u).data[:4] == b"%PDF" for u in ("/exportar.pdf?procesos=0", "/exportar.pdf?solo_procesos=1", "/exportar.pdf?procesos=1,0")), "PDF con filtro de procesos")
print("ALL PASSED")
