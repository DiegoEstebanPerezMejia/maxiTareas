# Maxitareas

Sistema de administración de tareas multiempresa.

Flask + PostgreSQL (Neon) + JavaScript sin frameworks, listo para desplegar en Render.

## Acceso (un solo paso)

Todos entran por `/login` con **usuario y contraseña**; el sistema reconoce si es la cuenta de una empresa o un miembro. Por eso los usuarios son únicos en todo el sistema. Tras **5 intentos fallidos** ese usuario se bloquea 15 minutos (y una misma conexión, tras 30).

| Nivel | Qué puede hacer |
|---|---|
| **Cuenta maestra** (`/maestra/login`, credenciales en `MASTER_USERNAME` / `MASTER_PASSWORD`) | Crear empresas, **dar o quitar acceso**, cambiar sus contraseñas, tareas preestablecidas globales |
| **Cuenta de empresa** | Miembros (nombre, usuario, **alias**, contraseña), **transferir tareas pendientes**, equipos y **jerarquía**; **procesos preestablecidos**; **nombres y colores de los estados**; ver y editar **todas** las tareas |
| **Miembro** | Ver solo las tareas y procesos donde participa, asignar según la jerarquía, marcar sus tareas, **dejar una nota** en las suyas y editar las que él asignó |

**Alias (apodo).** Cada perfil tiene un alias único dentro de la empresa (sin espacios; si no se indica, se usa el usuario). Es el nombre que se ve en el tablero, los procesos y el PDF, y con el que se menciona a la persona (`@alias`). El nombre completo aparece debajo y en el detalle.

Si la cuenta maestra quita el acceso a una empresa, o la empresa desactiva a un miembro, la sesión se cierra en la siguiente acción.

## Transferir tareas pendientes (renuncias)

En **Administrar → Miembros y jerarquía**, la columna **Pendientes** muestra cuántas tareas sin completar tiene cada persona. **Transferir pendientes** pasa todas sus tareas *pendientes* y *en proceso* a otro miembro activo:

- Las que estaban *en proceso* regresan a *pendiente* para la nueva persona.
- Las *completadas* se quedan con quien las hizo, para conservar el historial.
- Los procesos preestablecidos que sugerían a esa persona como responsable pasan a sugerir a la nueva.
- Opcionalmente (marcado por defecto) se le quita el acceso a quien se va.
- La empresa puede transferir a cualquiera, sin importar la jerarquía.

## Jerarquía: quién asigna a quién

En **Administrar → Miembros y jerarquía** se elige el **equipo** y el **jefe directo** de cada persona:

- Cada miembro asigna a sí mismo y a **todas las personas que dependen de él** (directa o indirectamente).
- **“Asigna a todos”**: excepción para quien deba asignar a cualquiera (p. ej. coordinación).
- Opción de empresa: permitir asignar entre compañeros con el mismo jefe directo.
- No se permiten ciclos; hay un **organigrama** y la tabla muestra a quién puede asignar cada persona.

## Tablero: dos vistas

Un botón arriba cambia entre las dos (también se recuerda en la dirección: `/tablero#procesos`).

**Línea de tiempo.** Miembros en vertical y, a su lado, las tareas en el **orden en que se asignaron**, en cascada, con fecha y hora. Lo que se asignó en un mismo momento a varias personas comparte columna. Las flechas ligan cada tarea con la que la espera.

**Procesos (lineal).** Cada proceso se ve de izquierda a derecha **etapa por etapa**, con flechas, barra de avance y conteo por estado. También aparecen las **cadenas** (tareas ligadas con “→ Siguiente paso” sin ser proceso) y al final las **tareas sueltas**. Clic en el nombre de un paso → lo muestra en la línea de tiempo; clic en la etiqueta “Proceso: …” de una tarjeta → abre su proceso.

**Visibilidad.** Un miembro ve las tareas que tiene asignadas, las que asignó y donde lo **mencionan** (lista de menciones o `@usuario`). Si participa en un proceso ve el proceso completo; lo que no es suyo aparece en gris como **contexto** (sin detalles ni acciones). La empresa ve todo.

**Comprimir / desplegar.** Cada tarjeta de la línea de tiempo tiene un botón ▾/▸ para comprimirla (solo número, estado y nombre) o desplegarla, y la barra tiene **Comprimir todas / Desplegar todas**. El navegador recuerda qué tarjetas dejaste comprimidas.

**Notas y detalle.** La persona asignada puede escribir una **nota o comentario** en cada una de sus tareas (**+ Agregar nota**). Las tarjetas muestran una vista previa de la descripción y de la nota; **Ver nota completa** (línea de tiempo) y **Ver detalle** (esquina superior derecha en la vista de procesos) abren el detalle con la descripción y la nota completas, de qué depende, quién la espera y las acciones disponibles. En la vista de procesos la vista previa usa el mismo tamaño de letra que la línea "Asignó …".

**Dependencias.** Una tarea que depende de otra queda **🔒 Bloqueada**: no puede pasar a *en proceso* ni *completada* hasta que se completen las previas (lo valida el servidor). Flecha continua = previa ya completada; punteada = pendiente.

## Asignar tareas

- **Asignar a varias personas** con **Seleccionar todos** o por equipo (botones “+ Ventas”, etc.). Se crea una tarea por persona.
- **Preestablecidas:** se pueden marcar varias, o **Seleccionar todas**, con buscador. Se crea una tarea por cada combinación persona × tarea (máximo 100 por asignación; el diálogo muestra cuántas se crearán).
- **Texto libre:** un título propio.
- **Mencionar** y **Depende de** también tienen **Seleccionar todas** (la de dependencias actúa sobre lo que muestra el buscador).
- **→ Siguiente paso** en una tarjeta crea una tarea que depende de ella; si la previa pertenece a un proceso, la nueva se une a ese proceso.

## Procesos preestablecidos

En **Administrar → Procesos preestablecidos** la empresa define secuencias de pasos:

- Cada paso tiene nombre, detalles opcionales y un **responsable sugerido** (opcional). El nombre puede tomarse de las tareas preestablecidas.
- Los pasos se agrupan en **etapas**: una etapa empieza cuando se completa toda la anterior. Marca **“En paralelo con el paso anterior”** para que dos pasos ocurran a la vez. Se pueden reordenar con ↑ ↓.
- **“Espera al paso anterior”** (activado por defecto): si lo desmarcas, ese paso no depende del anterior y puede empezar de inmediato. Al agregar el proceso a la línea de tiempo también se puede activar o quitar por paso.
- Con **+ Agregar proceso** (en el tablero) o **Agregar a la línea de tiempo** (en Administración) se elige el proceso, el nombre con que aparecerá y el responsable de cada paso (o **Asignar todos los pasos a…**). Opcionalmente la primera etapa puede depender de tareas existentes.
- Los responsables respetan la jerarquía. Si el sugerido no está dentro de lo que puedes asignar, se propone otro y se avisa.
- Quien agregó el proceso (o la empresa) puede **renombrarlo** o **eliminarlo** (con sus tareas) desde la vista de procesos. Editar o borrar la plantilla no afecta a los procesos ya agregados.

## Estados con nombre y color propios

En **Administrar → Estados de las tareas** se cambian los nombres (“Pendiente”, “En proceso”, “Completada”) y sus colores, con vista previa. Se aplican al tablero, a la vista de procesos y al PDF. **Restablecer valores originales** vuelve a rojo, ámbar y verde. El texto de las etiquetas se pone negro o blanco según el color elegido para que siempre se lea.

## Editar tareas ya asignadas

**Editar** (en la tarjeta o en el detalle) permite cambiar **nombre, detalles, a quién está asignada y de qué tareas depende** (desmarca una para quitar la dependencia; solo se puede depender de tareas asignadas antes, así nunca se forman ciclos). Puede hacerlo quien la asignó o la empresa; la nueva persona debe estar dentro de su jerarquía. Si la tarea estaba *en proceso* y cambia de persona, regresa a *pendiente*, porque la nueva persona aún no la empieza.

## Descargar en PDF

**Descargar PDF** genera un reporte horizontal con:

1. **Procesos (vista lineal):** cada proceso o cadena dibujado etapa por etapa, con flechas, responsable, estado y avance.
2. **Tareas en orden de asignación:** lista cronológica con fecha, responsable, quién asignó, proceso, dependencias y estado.

Respeta lo que la persona puede ver y los filtros activos (equipo y si se incluyen las completadas). Usa la zona horaria del navegador; si no llega, `DEFAULT_TIMEZONE` (por defecto `America/Mexico_City`). La fuente del PDF cubre todo el español; caracteres fuera de ese alfabeto (p. ej. emojis) se reemplazan.

## Estructura

```
app.py                 Rutas, sesiones, jerarquía, visibilidad y API JSON
models.py              Tablas + migración automática
pdf_export.py          Reporte PDF lineal (reportlab)
templates/             login, board, company_admin, master
static/
  board.js             Estado, cambio de vista, línea de tiempo
  board_processes.js   Vista lineal de procesos
  board_dialogs.js     Asignar (con "Seleccionar todas"), agregar proceso, editar
  company_admin.js     Jerarquía, estados, procesos preestablecidos
prueba_flujo.py        Prueba de punta a punta
render.yaml            Blueprint de Render
```

### Actualizar una base que ya tenía una versión anterior

No hay que hacer nada: al arrancar, la app asigna como alias el usuario de los miembros existentes, crea las tablas nuevas (`processes`, `process_templates`, `process_template_steps`, etc.) y agrega las columnas que falten (`tasks.process_id`, `companies.status_config`, …). Las tareas existentes quedan como estaban.

## Correr en local

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
export MASTER_USERNAME=admin MASTER_PASSWORD=cambia-esto   # Windows: set VAR=valor
# Sin DATABASE_URL usa SQLite local; para Neon:
# export DATABASE_URL="postgresql://...neon.tech/neondb?sslmode=require"
python app.py
python prueba_flujo.py      # opcional: prueba todo el flujo con una base temporal
```

1. http://localhost:5000/maestra/login → crea una empresa.
2. http://localhost:5000/login con el usuario de la empresa → equipos, miembros, estados y procesos.
3. Cada miembro entra en http://localhost:5000/login con su propio usuario y contraseña.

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
- Jerarquía, visibilidad, edición y bloqueo por dependencias se validan en el servidor, no solo en la pantalla.
- Encabezado obligatorio en escrituras de la API (protección CSRF) y HTML armado con `textContent` (sin inyección).

**Recomendado antes de producción:** limitar intentos de login (p. ej. `Flask-Limiter`).

## API

| Método | Ruta | Quién |
|---|---|---|
| GET | `/api/tablero` | miembro o empresa |
| POST | `/api/tareas` `{assignees:[ids], preset_ids:[ids] \| title, description, mentions:[ids], depends_on:[ids]}` | según jerarquía |
| PATCH | `/api/tareas/<id>` `{status, note}` | persona asignada (409 si está bloqueada) |
| PATCH | `/api/tareas/<id>` `{title, description, assigned_to, depends_on}` | quien la asignó o la empresa |
| DELETE | `/api/tareas/<id>` | quien la asignó o la empresa |
| POST | `/api/procesos` `{template_id, name, assignees:{step_id: member_id}, waits:{step_id: bool}, mentions, depends_on}` | según jerarquía |
| PATCH / DELETE | `/api/procesos/<id>` `{name}` | quien lo agregó o la empresa |
| GET | `/exportar.pdf?completadas=1&equipo=<id>&tz=<zona>` | miembro o empresa |
| GET / PATCH | `/api/empresa/config` `{allow_peer_assign, statuses:{pendiente:{label,color},…}, reset_statuses}` | empresa |
| GET / POST / PUT / DELETE | `/api/empresa/procesos[/<id>]` `{name, description, steps:[{title, description, default_assignee_id, parallel, requires_previous}]}` | empresa |
| GET / POST / DELETE | `/api/empresa/equipos`, `/api/empresa/preestablecidas` | empresa |
| GET / POST / PATCH | `/api/empresa/miembros[/<id>]` `{name, username, alias, password, active, team_id, manager_id, can_assign_all}` | empresa |
| POST | `/api/empresa/miembros/<id>/transferir` `{to, deactivate}` | empresa |
| GET / POST / PATCH | `/api/maestra/empresas[/<id>]` | maestra |
| GET / POST / DELETE | `/api/maestra/preestablecidas` | maestra |
