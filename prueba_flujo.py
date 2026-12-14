# Prueba de punta a punta: python prueba_flujo.py (usa una base SQLite temporal)
import os, sys
os.environ.update(MASTER_USERNAME="admin", MASTER_PASSWORD="maestra123", DATABASE_URL="sqlite:///" + os.path.join(__import__("tempfile").mkdtemp(), "prueba.db"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app import app
H={"X-Requested-With":"fetch"}
def ok(c,msg): print(("OK  " if c else "FAIL"), msg); assert c, msg
def client(u,p):
    c=app.test_client(); r=c.post("/login",data={"username":u,"password":p}); return c,r

m=app.test_client(); m.post("/maestra/login",data={"username":"admin","password":"maestra123"})
ok(m.post("/api/maestra/empresas",json={"name":"Acme","username":"acme","password":"acme12345"},headers=H).status_code==201,"create company")
cid=m.get("/api/maestra/empresas").json[0]["id"]

adm,r=client("acme","acme12345"); ok(r.headers["Location"].endswith("/empresa/admin"),"company single-step login -> admin")
tv=adm.post("/api/empresa/equipos",json={"name":"Ventas"},headers=H).json["id"]
def mk(name,u,**kw):
    r=adm.post("/api/empresa/miembros",json={"name":name,"username":u,"password":"secreto1",**kw},headers=H); assert r.status_code==201,r.json; return r.json["id"]
dir_=mk("Diana Directora","diana")
ger=mk("Gerardo Gerente","gerardo",team_id=tv,manager_id=dir_)
ana=mk("Ana Vendedora","ana",team_id=tv,manager_id=ger)
beto=mk("Beto Vendedor","beto",team_id=tv,manager_id=ger)
coord=mk("Coco Coordinadora","coco",can_assign_all=True)
ok(adm.post("/api/empresa/miembros",json={"name":"X","username":"acme","password":"secreto1"},headers=H).status_code==400,"username clash with company rejected")
ok(adm.post("/api/empresa/miembros",json={"name":"X","username":"ana","password":"secreto1"},headers=H).status_code==400,"duplicate username rejected")
r=adm.patch(f"/api/empresa/miembros/{dir_}",json={"manager_id":ana},headers=H); ok(r.status_code==400 and "ciclo" in r.json["error"],"cycle prevented")
mem={x["username"]:x for x in adm.get("/api/empresa/miembros").json}
ok(set(mem["diana"]["can_assign_to"])=={ger,ana,beto},"director assigns to whole subtree")
ok(mem["ana"]["can_assign_to"]==[],"ana only self")

A,r=client("ana","secreto1"); ok(r.headers["Location"].endswith("/tablero"),"member single-step login")
ok(A.get("/empresa/admin").status_code==302 and A.get("/api/empresa/miembros").status_code==403,"member cannot access admin")
D,_=client("diana","secreto1"); G,_=client("gerardo","secreto1"); B,_=client("beto","secreto1"); C,_=client("coco","secreto1")

r=A.post("/api/tareas",json={"assigned_to":beto,"title":"x"},headers=H); ok(r.status_code==403,"ana cannot assign to peer beto")
r=A.post("/api/tareas",json={"assigned_to":ger,"title":"x"},headers=H); ok(r.status_code==403,"ana cannot assign upward")
t1=G.post("/api/tareas",json={"assigned_to":ana,"title":"Cotizar cliente"},headers=H).json["id"]
r=G.post("/api/tareas",json={"assigned_to":beto,"title":"Enviar cotización a @diana","depends_on":[t1]},headers=H); ok(r.status_code==201 and r.json["blocked"] and r.json["mentions"][0]["username"]=="diana","dependency + @mention parsed"); t2=r.json["id"]
t3=D.post("/api/tareas",json={"assigned_to":ger,"title":"Revisión trimestral","mentions":[coord]},headers=H).json["id"]
t4=C.post("/api/tareas",json={"assigned_to":dir_,"title":"Coordinadora asigna a directora"},headers=H); ok(t4.status_code==201,"can_assign_all works upward")
t5=A.post("/api/tareas",json={"assigned_to":ana,"title":"Nota personal"},headers=H).json["id"]

r=B.patch(f"/api/tareas/{t2}",json={"status":"en_proceso"},headers=H); ok(r.status_code==409,"blocked task cannot start")
bb=B.get("/api/tablero").json; vis={t["id"]:t["context"] for t in bb["tasks"]}
ok(vis=={t1:True,t2:False},"beto sees own task + prerequisite as context only")
ok(bb["tasks"][0]["description"]=="" ,"context task hides details")
ab=A.get("/api/tablero").json; ok({t["id"] for t in ab["tasks"]}=={t1,t2,t5},"ana sees own + dependent context")
db_=D.get("/api/tablero").json; ok({t["id"]:t["context"] for t in db_["tasks"]}=={t1:True,t2:False,t3:False,t4.json["id"]:False},"diana sees mention/created/assigned (+prereq as context)")
cb=C.get("/api/tablero").json; ok(t3 in {t["id"] for t in cb["tasks"]},"mentioned coord sees task")
ok(len(adm.get("/api/tablero").json["tasks"])==5,"company admin sees all")
ids=[t["id"] for t in adm.get("/api/tablero").json["tasks"]]; ok(ids==sorted(ids),"chronological order")
r=B.post("/api/tareas",json={"assigned_to":beto,"title":"x","depends_on":[t3]},headers=H); ok(r.status_code==400,"cannot depend on invisible task")

ok(A.patch(f"/api/tareas/{t1}",json={"status":"completada"},headers=H).status_code==200,"ana completes prerequisite")
ok(B.patch(f"/api/tareas/{t2}",json={"status":"en_proceso"},headers=H).status_code==200,"beto unblocked")
ok(A.delete(f"/api/tareas/{t1}",headers=H).status_code==403,"assignee can't delete boss's task")
adm.patch("/api/empresa/config",json={"allow_peer_assign":True},headers=H)
ok(A.post("/api/tareas",json={"assigned_to":beto,"title":"Entre pares"},headers=H).status_code==201,"peer assign when allowed")
adm.patch(f"/api/empresa/miembros/{beto}",json={"active":False},headers=H)
ok(B.get("/api/tablero").status_code==401,"deactivated member kicked out")
m.patch(f"/api/maestra/empresas/{cid}",json={"active":False},headers=H)
ok(A.get("/api/tablero").status_code==401 and adm.get("/api/tablero").status_code==401,"master revocation kicks everyone")
_,r=client("ana","secreto1"); ok(r.status_code==302 and r.headers["Location"].endswith("/login"),"revoked member can't log in")
m.patch(f"/api/maestra/empresas/{cid}",json={"active":True},headers=H)
adm,_=client("acme","acme12345"); A,_=client("ana","secreto1")
for c,p in [(adm,"/tablero"),(adm,"/empresa/admin"),(A,"/tablero")]:
    ok(c.get(p).status_code==200,f"render {p}")
print("ALL PASSED")
