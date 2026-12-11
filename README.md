# Gestor de tareas multiempresa

Flask + PostgreSQL (Neon) + JavaScript sin frameworks, listo para desplegar en Render.

## Cómo funciona el acceso

| Nivel | Cómo entra | Qué puede hacer |
|---|---|---|
| **Cuenta maestra** | `/maestra/login` con `MASTER_USERNAME` / `MASTER_PASSWORD` (variables de entorno) | Crear empresas, **dar o quitar acceso**, cambiar sus contraseñas y definir tareas preestablecidas globales |
| **Empresa** | `/login` (paso 1) con su usuario y contraseña | Abre la sesión de la empresa. Puede administrar miembros (alta, dar/quitar acceso, cambiar contraseña) y sus propias tareas preestablecidas |
| **Miembro** | Dentro de la sesión de la empresa (paso 2) con su usuario y contraseña | Ver el tablero, asignar tareas a cualquier miembro y marcar **sus** tareas como *en proceso* o *completada* |

- Si la cuenta maestra **quita el acceso a una empresa**, todos sus miembros quedan fuera de inmediato (se verifica en cada solicitud), y nadie puede volver a entrar hasta que se reactive.
- Cuando un miembro entra, la sesión pierde los permisos de administración de la empresa; para volver a administrar se pide de nuevo la contraseña de la empresa.
- Los datos de cada empresa están aislados: nadie ve ni modifica tareas de otra empresa.

## Tablero

- Lista vertical de miembros (tú apareces primero, resaltado) y, junto a cada uno, sus tareas en tarjetas.
- **Rojo** = pendiente · **Verde** = completada · **Ámbar** = en proceso (si prefieres que "en proceso" también se vea en rojo, cambia `--amber`, `--amber-bg` y `--amber-border` en `static/style.css` por los valores de rojo).
- Botón **+** en cada fila o **+ Asignar tarea**: se elige entre **tarea preestablecida** (lista global + lista de la empresa) o **texto libre**, más detalles opcionales.
- Solo la persona asignada cambia el estado; quien la creó o la persona asignada pueden eliminarla.
- El tablero se refresca solo cada 20 segundos.

## Estructura

```
app.py              Rutas, sesiones, permisos y API JSON
models.py           Tablas: companies, members, preset_tasks, tasks
templates/          Pantallas (Jinja2)
static/             style.css, common.js, board.js, company_admin.js, master.js
render.yaml         Blueprint de Render
requirements.txt
```

Las tablas se crean solas al arrancar (`db.create_all()`).

## Correr en local

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export MASTER_USERNAME=admin MASTER_PASSWORD=cambia-esto   # Windows: set VAR=valor
# Sin DATABASE_URL usa SQLite local; para probar con Neon:
# export DATABASE_URL="postgresql://...neon.tech/neondb?sslmode=require"
python app.py
```

Abre http://localhost:5000/maestra/login, crea una empresa y luego entra con ella en http://localhost:5000/login.

## Desplegar

### 1. Neon
1. Crea un proyecto en https://console.neon.tech.
2. En **Connection Details** copia la cadena de conexión **pooled** (el host contiene `-pooler`). Se ve así:
   `postgresql://usuario:password@ep-xxxx-pooler.region.aws.neon.tech/neondb?sslmode=require`

La app convierte automáticamente `postgresql://` al driver `psycopg` y usa `pool_pre_ping` para que no falle cuando Neon suspende la base por inactividad.

### 2. Render
1. Sube esta carpeta a un repositorio de GitHub.
2. En Render: **New → Blueprint**, elige el repositorio (usa `render.yaml`).
3. Llena las variables que pide:
   - `DATABASE_URL` → la cadena de Neon
   - `MASTER_USERNAME` y `MASTER_PASSWORD` → credenciales de la cuenta maestra
   - `SECRET_KEY` se genera sola.
4. Al terminar, entra a `https://tu-app.onrender.com/maestra/login`.

Alternativa sin Blueprint: **New → Web Service**, Build `pip install -r requirements.txt`, Start `gunicorn app:app --workers 2 --bind 0.0.0.0:$PORT`, y agrega las mismas variables.

> En el plan gratuito de Render el servicio se duerme tras unos minutos sin uso; la primera visita después tarda ~30–60 s.

## Seguridad incluida

- Contraseñas con hash (scrypt de Werkzeug); nunca se guardan en texto plano.
- Cookies de sesión `HttpOnly`, `SameSite=Lax` y `Secure` en Render; sesiones de 12 h.
- La API exige el encabezado `X-Requested-With` en escrituras (protección CSRF).
- El HTML se arma con `textContent`, así que un título de tarea no puede inyectar código.

**Recomendado antes de producción:** limitar intentos de login (p. ej. `Flask-Limiter`) y usar una contraseña maestra larga.

## API (por si quieres conectar otra app)

| Método | Ruta | Quién |
|---|---|---|
| GET | `/api/tablero` | miembro |
| POST | `/api/tareas` `{assigned_to, preset_id}` o `{assigned_to, title, description}` | miembro |
| PATCH | `/api/tareas/<id>` `{status: pendiente\|en_proceso\|completada}` | miembro asignado |
| DELETE | `/api/tareas/<id>` | creador o asignado |
| GET/POST | `/api/empresa/miembros` · PATCH `/api/empresa/miembros/<id>` `{active, password, name}` | admin empresa |
| GET/POST | `/api/empresa/preestablecidas` · DELETE `/<id>` | admin empresa |
| GET/POST | `/api/maestra/empresas` · PATCH `/api/maestra/empresas/<id>` `{active, password, name}` | maestra |
| GET/POST | `/api/maestra/preestablecidas` · DELETE `/<id>` | maestra |
