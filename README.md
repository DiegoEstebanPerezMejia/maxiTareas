# Gestor de tareas multiempresa

Flask + PostgreSQL (Neon) + JavaScript sin frameworks, listo para desplegar en Render.

## Acceso (un solo paso)

Todos entran por `/login` con **usuario y contraseña**; el sistema reconoce si es la cuenta de una empresa o un miembro. Por eso los usuarios son únicos en todo el sistema.

| Nivel | Qué puede hacer |
|---|---|
| **Cuenta maestra** (`/maestra/login`, credenciales en `MASTER_USERNAME` / `MASTER_PASSWORD`) | Crear empresas, **dar o quitar acceso**, cambiar sus contraseñas, tareas preestablecidas globales |
| **Cuenta de empresa** | Asociar a sus miembros (usuario y contraseña de cada uno), crear equipos, definir la **jerarquía**, ver **todas** las tareas de la empresa y asignar a cualquiera |
| **Miembro** | Ver solo las tareas donde participa, asignar según la jerarquía y marcar sus tareas como *en proceso* o *completada* |

Si la cuenta maestra quita el acceso a una empresa, o la empresa desactiva a un miembro, la sesión se cierra en la siguiente acción y no se puede volver a entrar.

## Jerarquía: quién asigna a quién

En **Administrar → Miembros y jerarquía** la empresa elige para cada persona su **equipo** y su **jefe directo**. Con eso:

- Cada miembro puede asignarse tareas a sí mismo y a **todas las personas que dependen de él** (directa o indirectamente).
- **“Asigna a todos”**: excepción para quien deba asignar a cualquiera (p. ej. coordinación).
- Opción de empresa: **permitir asignar entre compañeros con el mismo jefe directo**.
- No se permiten ciclos (alguien no puede ser jefe de su propio jefe).
- La tabla muestra a quién puede asignar cada persona y abajo hay un **organigrama**.

## Tablero en línea de tiempo

- Miembros en vertical; a su lado, las tareas **en el orden en que se asignaron**, una columna por asignación, con fecha y hora arriba. Así se forma la **cascada**.
- **Rojo** = pendiente · **Ámbar** = en proceso · **Verde** = completada.
- **Visibilidad:** un miembro solo ve las tareas que tiene asignadas, las que asignó y aquellas en las que lo **mencionan** (con la lista de menciones o escribiendo `@usuario` en el texto). Las tareas ligadas a esas por dependencia aparecen en gris como **contexto**, sin descripción ni acciones, para que entienda el proceso.
- **Dependencias:** al asignar se marca “Depende de”. Una **flecha** une la tarea previa con la que la espera (verde continua si la previa ya se completó; roja punteada si sigue pendiente). La tarea dependiente queda **🔒 Bloqueada**: no puede pasar a *en proceso* ni a *completada* hasta que se completen las previas (también lo valida el servidor).
- **→ Siguiente paso** en una tarjeta crea una tarea que depende de ella, para armar procesos rápido.
- Al pasar el mouse por una tarea se resalta su proceso completo.
- Para asignar se elige tarea **preestablecida** o **texto libre**.

## Estructura

```
app.py              Rutas, sesiones, jerarquía, visibilidad y API JSON
models.py           Tablas + migración automática
templates/          login, board (línea de tiempo), company_admin, master
static/             style.css, common.js, board.js, company_admin.js, master.js
render.yaml         Blueprint de Render
```

### Actualizar una base que ya tenía la versión anterior

No hay que hacer nada: al arrancar, la app crea las tablas nuevas (`teams`, `task_mentions`, `task_dependencies`) y agrega las columnas que falten. Si en la versión anterior dos empresas tenían miembros con el **mismo usuario**, cámbiale el usuario a uno de ellos para que el acceso en un solo paso no sea ambiguo (mientras tanto, cada uno entra con su propia contraseña).

## Correr en local

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export MASTER_USERNAME=admin MASTER_PASSWORD=cambia-esto   # Windows: set VAR=valor
# Sin DATABASE_URL usa SQLite local; para Neon:
# export DATABASE_URL="postgresql://...neon.tech/neondb?sslmode=require"
python app.py
```

1. http://localhost:5000/maestra/login → crea una empresa.
2. http://localhost:5000/login con el usuario de la empresa → crea equipos y miembros con su jefe directo.
3. Cada miembro entra en http://localhost:5000/login con su propio usuario.

## Desplegar

### Neon
1. Crea un proyecto en https://console.neon.tech.
2. Copia la cadena de conexión **pooled** (host con `-pooler`):
   `postgresql://usuario:password@ep-xxxx-pooler.region.aws.neon.tech/neondb?sslmode=require`

### Render
1. Sube esta carpeta a un repositorio de GitHub.
2. **New → Blueprint** y elige el repositorio (usa `render.yaml`).
3. Llena `DATABASE_URL`, `MASTER_USERNAME` y `MASTER_PASSWORD` (`SECRET_KEY` se genera sola).

Sin Blueprint: **New → Web Service**, Build `pip install -r requirements.txt`, Start `gunicorn app:app --workers 2 --bind 0.0.0.0:$PORT`, mismas variables.

> En el plan gratuito de Render el servicio se duerme tras unos minutos sin uso; la primera visita después tarda ~30–60 s.

## Seguridad incluida

- Contraseñas con hash (scrypt); cookies `HttpOnly`, `SameSite=Lax` y `Secure` en Render; sesiones de 12 h.
- Permisos de jerarquía, visibilidad y bloqueo por dependencias se validan en el servidor, no solo en la pantalla.
- Encabezado obligatorio en escrituras de la API (protección CSRF) y HTML armado con `textContent` (sin inyección).

**Recomendado antes de producción:** limitar intentos de login (p. ej. `Flask-Limiter`).

## API

| Método | Ruta | Quién |
|---|---|---|
| GET | `/api/tablero` | miembro o empresa |
| POST | `/api/tareas` `{assigned_to, preset_id \| title, description, mentions:[ids], depends_on:[ids]}` | según jerarquía |
| PATCH | `/api/tareas/<id>` `{status}` | persona asignada (409 si está bloqueada) |
| DELETE | `/api/tareas/<id>` | quien la asignó o la empresa |
| GET/PATCH | `/api/empresa/config` `{allow_peer_assign}` | empresa |
| GET/POST | `/api/empresa/equipos` · DELETE `/<id>` | empresa |
| GET/POST | `/api/empresa/miembros` · PATCH `/<id>` `{name, password, active, team_id, manager_id, can_assign_all}` | empresa |
| GET/POST | `/api/empresa/preestablecidas` · DELETE `/<id>` | empresa |
| GET/POST | `/api/maestra/empresas` · PATCH `/<id>` `{active, password, name}` | maestra |
| GET/POST | `/api/maestra/preestablecidas` · DELETE `/<id>` | maestra |
