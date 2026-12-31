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

En los tres inicios de sesión, **Mostrar / Ocultar** deja ver la contraseña que se está escribiendo.

## Clientes y pedidos

**Acceso.** Los clientes entran por `/clientes/login` (hay un botón en la pantalla de inicio). Solo ven el apartado de pedidos de su empresa: catálogo, pedido en curso y "Mis pedidos". La empresa crea sus cuentas; no hay registro abierto.

La empresa administra todo en **Pedidos** (`/empresa/pedidos`): Pedidos, Productos, Inventario, Clientes, Usuarios y Configuración. Los miembros autorizados en **Usuarios** entran a la misma página y solo ven lo que les toca.

**Productos.** A mano o con **Cargar archivo** (Excel `.xlsx` o CSV). Datos: clave, artículo, familia, subfamilia, categoría 1, categoría 2, tipo, unidad, costo y de **1 a 20 precios**.

- Las columnas se reconocen **por su nombre**, en cualquier orden. Antes de guardar se ve qué se entendió de cada una y se puede corregir. Las columnas numéricas con otro nombre ("Público", "Mayoreo") se toman como precios y ese nombre se conserva.
- El número de precios se toma del archivo cuando el catálogo está vacío. Si ya hay productos, solo aumenta; para bajarlo usa Configuración.
- Se muestra cuántos productos son nuevos, cuántos se actualizan y qué renglones tienen error (esos no se cargan). En los existentes cambian únicamente los datos que trae el archivo; los que no vienen no se tocan.
- El CSV acepta coma, punto y coma o tabulador; UTF-8 o el formato de Excel en Windows; y precios como `1234.5`, `$1,234.50` o `1.234,50`. `1,234` se lee como mil doscientos treinta y cuatro. Hasta 5 MB y 20,000 renglones.
- **Eliminar seleccionados** y **Eliminar todos** (o los que coincidan con la búsqueda) piden confirmación y no se pueden deshacer. Los pedidos y movimientos ya hechos se conservan; las existencias de esos productos se pierden.
- **Ocultar** quita un producto del catálogo sin borrarlo; volver a cargar el archivo no lo reactiva.

**Clientes.** A cada uno se le asigna una **lista de precios** y solo ve ese precio. Un precio vacío o en cero oculta el producto a los clientes de esa lista. Con **Ve precios** apagado (por cliente o para todos) puede pedir sin ver precios ni totales, tampoco en el catálogo que descarga ni en el ticket; el servidor no se los envía.

**Pedidos.** El cliente agrega productos del catálogo o sube un Excel o CSV con `clave` y `cantidad`. También puede descargar el catálogo, llenar la columna `cantidad` y subirlo. El archivo llena el pedido para revisarlo; no se envía solo. Cada pedido guarda los precios del momento. Los totales no calculan IVA.

Los pedidos pendientes se ven en **amarillo**: fuerte los recibidos y claro los que están en proceso.

**Estado del pedido.** El detalle muestra el recorrido con emojis: Recibido 📝, En preparación 📦📦, En tránsito 🚚, Entregado 📦✅, Firmado ✍️. Quien edita pedidos lo cambia ahí o en la lista; el cliente lo ve con fecha y hora. La **cuenta maestra** agrega, renombra, ordena y elige los emojis (valen para todas las empresas) y marca cuáles cuentan como terminado. El estado elegido manda sobre el avance del proceso.

**Surtido.** En **Ver y surtir** se palomea lo que se tuvo (✓), lo que no (✕) o se escribe la cantidad. Al guardar se descuenta del inventario (puede quedar negativo si la existencia no estaba capturada) y se habilita el **Ticket PDF** de 80 mm con lo que se tuvo. Los faltantes se pueden **asignar como tarea de compra** a un usuario con permiso de compras. Cancelar el pedido regresa lo surtido al inventario.

**Usuarios.** Por miembro: pedidos *sin acceso*, *ver* o *ver y editar*; permiso de **compras** y de **ajustes de inventario**. Catálogo, clientes, permisos y configuración son solo de la empresa.

**Configuración.**

- **Proceso preestablecido** de los pedidos y si se **crea automáticamente** al recibirlos. Si no, la empresa usa **Asignar proceso** en cada pedido.
- **Nombre del proceso** de cada pedido, con `{folio}`, `{cliente}`, `{proceso}` y `{fecha}`.
- **Agregar a la línea de tiempo** o no. Si no, las tareas se asignan igual pero solo se ven en la vista de Procesos (el tablero avisa cuántas hay). Se puede cambiar por pedido.
- **Almacén** del que salen los pedidos y si se descuenta lo surtido; **cuántos precios** se manejan y su nombre.
- **Responsable general** para los pasos sin responsable sugerido. Si aun así falta alguno, el pedido se guarda sin proceso y la empresa ve el motivo.

**Estados.** Con proceso, el estado (Recibido, En proceso, Completado) se calcula de sus tareas y el cliente ve el avance; sin proceso, lo cambia la empresa. **Cancelar** es definitivo: elimina las tareas sin completar y conserva las completadas. Los miembros que participan en el proceso pueden abrir el pedido y ven productos y cantidades, sin precios.

## Inventario y movimientos de almacén (Ctrl + M)

**Ctrl + M** (o **+ Movimiento**) abre la ventana desde el tablero, Pedidos o Administración, a quien tenga permiso:

La empresa decide en **Pedidos → Usuarios** quién hace compras, quién hace ajustes y quién consulta los documentos.

- **Sugerencias.** Al teclear una clave aparecen las que empiezan igual, las que la contienen y las parecidas (con números cambiados o un error de dedo), también por nombre. Si la clave no existe no se agrega nada: hay que elegir una sugerencia.
- **Número de documento.** Se asigna solo, consecutivo por empresa: `T001-0001` … `T001-9999`, `T002-0001`… El surtido de pedidos también toma número. El de la ventana es el que sigue; si alguien guarda antes, toma el siguiente.
- **Contraseña.** Cada movimiento pide la de quien tiene la sesión. Cinco errores lo bloquean 15 minutos (sin impedir que entre al sistema). Surtir un pedido no la pide.

- **Compra (C):** proveedor, documento, unidad de compra y **relación compra-venta** (una caja con 12 piezas = 12), descuento, IEPS, IVA y FPGC. Suma existencias y actualiza el costo del producto.
- **Ajuste de entrada (E)** y **ajuste de salida (S):** suman o restan. Una salida no puede dejar la existencia en negativo.

Todo se captura con teclado: clave, Enter (o flecha abajo para elegir una sugerencia), cantidad, Enter… y Enter en Costo agrega el renglón. Ctrl + G guarda y Esc sale. También se pueden cargar renglones desde Excel o CSV (`clave, cantidad, costo`).

Cálculo de una compra: el descuento se reparte entre los renglones, el IEPS va sobre el importe con descuento y el IVA sobre importe + IEPS. El FPGC es un importe que se escribe a mano y se suma al total.

La pestaña **Inventario** muestra existencias por almacén. La pestaña **Documentos** consulta todos los movimientos, con búsqueda (número, proveedor, referencia o artículo), filtros por tipo, almacén, usuario y fechas, y PDF de cada uno. Los movimientos no se editan ni se borran: un error se corrige con el ajuste contrario.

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

## Tablero: tres vistas

Un botón arriba cambia entre ellas (también se recuerda en la dirección: `/tablero#procesos`, `/tablero#lista`). La barra para deslizar a los lados queda siempre visible al pie de cada vista.

**Línea de tiempo.** Miembros en vertical y, a su lado, las tareas en el **orden en que se asignaron**, en cascada, con fecha y hora. Lo que se asignó en un mismo momento a varias personas comparte columna. Las flechas ligan cada tarea con la que la espera.

**Procesos (lineal).** Cada proceso se ve de izquierda a derecha **etapa por etapa**, con flechas, barra de avance y conteo por estado. Arriba van las **tareas sueltas** y las **cadenas** (tareas ligadas con “→ Siguiente paso” sin ser proceso); abajo, los **procesos**. Clic en el nombre de un paso → lo muestra en la línea de tiempo; clic en la etiqueta “Proceso: …” de una tarjeta → abre su proceso.

**Lista (vertical).** Como una hoja de cálculo, una tarea por renglón. Las tareas de un proceso van juntas, delimitadas por un **corchete** con el nombre del proceso. Columnas: botones (columna fija) → nombre → descripción → comentarios y notas. Cada celda muestra el texto que cabe; la línea de arriba muestra completa la celda elegida con clic o con las flechas del teclado. Doble clic o Enter abre el detalle.

**Filtros.** **Solo procesos preestablecidos** oculta las tareas que no vienen de un proceso, y **Filtrar procesos** deja elegir cuáles ver. Aplican a las tres vistas y al PDF.

En las tres vistas cada tarea lleva la inicial de la persona asignada, y cada botón explica qué hace al pasar el mouse.

**Visibilidad.** Un miembro ve las tareas que tiene asignadas, las que asignó y donde lo **mencionan** (lista de menciones o `@usuario`). Si participa en un proceso ve el proceso completo; lo que no es suyo aparece en gris como **contexto** (sin detalles ni acciones). La empresa ve todo.

**Comprimir / desplegar.** Cada tarjeta de la línea de tiempo tiene un botón ▾/▸ para comprimirla (solo número, estado y nombre) o desplegarla, y la barra tiene **Comprimir todas / Desplegar todas**. El navegador recuerda qué tarjetas dejaste comprimidas.

**Notas.** Cada tarea tiene una lista de notas. Las dejan, en cualquier momento, quien la asignó, quien la realiza y la empresa; todos ven las de todos, con autor y fecha. Cada quien puede eliminar las suyas. Si quien la realiza cambia sus notas después de entregarla, la tarea se marca en naranja ("Nota nueva") para quien revisa.

**Filtro de estado.** La lista "Todos los estados" muestra solo las tareas de un estado, las vencidas, las vencidas que asigné o las bloqueadas, con su conteo. Aplica a las tres vistas y al PDF.

**Color del icono.** Cada miembro pulsa su icono arriba a la derecha para elegir su color; la empresa también lo cambia en Administrar → Miembros.

**Dependencias.** Una tarea que depende de otra queda **🔒 Bloqueada**: no puede pasar a *en proceso* ni *completada* hasta que se completen las previas (lo valida el servidor). Flecha continua = previa ya completada; punteada = pendiente.

## Fecha de término, etiquetas y comentarios

- **Fecha de término (opcional).** Se pone al asignar o editar. En los procesos hay una por paso, y cada paso preestablecido puede tener un **plazo en días** que la sugiere.
- **Vencida.** Pasada su fecha, la tarea se ve con 🚩, etiqueta "Vencida", fondo y contorno rojos. No vence si se envió a revisión a tiempo; si se devuelve, vuelve a contar.
- **Aviso.** Quien asignó ve cuántas de sus tareas están vencidas; la empresa ve las de todos.
- **Obligatoria.** La cuenta maestra puede exigirla por empresa. Las tareas anteriores sin fecha se conservan. Si los pedidos crean su proceso automáticamente, cada paso necesita plazo.
- **Etiquetas.** La empresa las crea en Administrar → Etiquetas, con color de la paleta; las elige quien asigna.
- **Comentario al terminar.** Enviar a revisión, completar y aprobar abren un comentario opcional, igual que al devolver.

## Reporte de rendimiento

Calificación = 100 × a tiempo ÷ (a tiempo + fuera de tiempo), por empresa y por persona, con periodo y PDF.

- **A tiempo:** aprobada y terminada a más tardar en su fecha (cuenta el día en que se envió a revisión).
- **Fuera de tiempo:** terminada después, o vencida y sin terminar.
- **No cuentan:** sin fecha de término, en plazo o en revisión.

La cuenta maestra compara todas las empresas en `/maestra/reportes` y decide quién más ve el de cada una (la cuenta de la empresa y los miembros que elija). Por defecto, solo ella.

## Revisión de tareas

1. Al terminar, la persona asignada pulsa **Terminar y enviar a revisión**: contorno **azul** y fondo blanco (*Pendiente a revisión*).
2. Quien la asignó (o la cuenta de la empresa) pulsa **Aprobar** → **verde** (*Completada*), o **No pasó**, con un comentario opcional → contorno **naranja** y fondo blanco.
3. Se corrige y se envía de nuevo, las veces necesarias. El detalle guarda el historial.

- Si quien la realiza **cambia sus notas** mientras está en revisión, o después de aprobada, la tarea se ve en naranja con la etiqueta *Nota nueva* hasta que se revise o se vuelva a enviar.
- Las tareas que dependen de otra se desbloquean cuando la previa se **aprueba**.
- Lo que uno se asigna a sí mismo se completa directo, sin revisión.
- Una tarea aprobada solo la reabre quien la asignó o la empresa (**Devolver para corregir**, en el detalle).
- Las que ya estaban completadas antes de esta versión siguen completadas.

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

**Estados nuevos.** En Administrar → Estados se agregan hasta 15. Son etapas de trabajo: la persona asignada los elige antes de enviar a revisión. Al eliminar uno, sus tareas pasan a "En proceso". Los colores se eligen de una paleta de 20.


En **Administrar → Estados de las tareas** se cambian los nombres (“Pendiente”, “En proceso”, “Pendiente a revisión”, “No pasó la revisión”, “Completada”) y sus colores, con vista previa. Se aplican al tablero, a la vista de procesos y al PDF. **Restablecer valores originales** vuelve a rojo, ámbar y verde. El texto de las etiquetas se pone negro o blanco según el color elegido para que siempre se lea.

## Editar tareas ya asignadas

**Editar** (en la tarjeta o en el detalle) permite cambiar **nombre, detalles, a quién está asignada y de qué tareas depende** (desmarca una para quitar la dependencia; solo se puede depender de tareas asignadas antes, así nunca se forman ciclos). Puede hacerlo quien la asignó o la empresa; la nueva persona debe estar dentro de su jerarquía. Si la tarea estaba *en proceso* y cambia de persona, regresa a *pendiente*, porque la nueva persona aún no la empieza.

## Descargar en PDF

**Descargar PDF** genera un reporte horizontal con:

1. **Procesos (vista lineal):** cada proceso o cadena dibujado etapa por etapa, con flechas, responsable, estado y avance.
2. **Tareas en orden de asignación:** lista cronológica con fecha, responsable, quién asignó, proceso, dependencias y estado.

Respeta lo que la persona puede ver y los filtros activos (equipo, procesos y si se incluyen las completadas). Usa la zona horaria del navegador; si no llega, `DEFAULT_TIMEZONE` (por defecto `America/Mexico_City`). La fuente del PDF cubre todo el español; caracteres fuera de ese alfabeto (p. ej. emojis) se reemplazan.

## Estructura

```
app.py                 Rutas, sesiones, jerarquía, visibilidad y API JSON
pedidos.py             Clientes, productos, pedidos, surtido, permisos y configuración
inventario.py          Almacenes, existencias, compras y ajustes
ticket.py              Ticket PDF de lo surtido
reportes.py            Reporte de rendimiento
csv_import.py          Lectura de Excel y CSV, con reconocimiento de columnas
models.py              Tablas + migración automática
pdf_export.py          Reporte PDF lineal (reportlab)
templates/             login, board, company_admin, master, customer_login, customer_orders, company_orders
static/
  board.js             Estado, cambio de vista, línea de tiempo
  board_processes.js   Vista lineal de procesos
  board_sheet.js       Lista vertical (hoja de cálculo)
  board_dialogs.js     Asignar (con "Seleccionar todas"), agregar proceso, editar
  company_admin.js     Jerarquía, estados, procesos preestablecidos
  company_orders.js    Pedidos (empresa y usuarios autorizados)
  company_catalog.js   Productos, clientes, usuarios y configuración
  inventory.js         Existencias e historial
  movements.js         Ventana de movimientos (Ctrl + M)
  documents.js         Consulta de documentos de almacén
  customer_orders.js   Portal del cliente
  orders_common.js     Funciones compartidas de pedidos
prueba_flujo.py        Prueba de punta a punta (tareas)
prueba_pedidos.py      Prueba de punta a punta (clientes, productos y pedidos)
prueba_inventario.py   Prueba de punta a punta (archivos, permisos, surtido e inventario)
prueba_avances.py      Prueba de punta a punta (estados, vencimientos, notas, reporte y estados del pedido)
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
| POST | `/api/tareas/<id>/revision` `{approved, comment}` | quien la asignó o la empresa |
| PATCH | `/api/tareas/<id>` `{title, description, assigned_to, depends_on}` | quien la asignó o la empresa |
| DELETE | `/api/tareas/<id>` | quien la asignó o la empresa |
| POST | `/api/procesos` `{template_id, name, assignees:{step_id: member_id}, waits:{step_id: bool}, mentions, depends_on}` | según jerarquía |
| PATCH / DELETE | `/api/procesos/<id>` `{name}` | quien lo agregó o la empresa |
| GET | `/exportar.pdf?completadas=1&equipo=<id>&procesos=<ids, 0 = sin proceso>&solo_procesos=1&tz=<zona>` | miembro o empresa |
| GET / PATCH | `/api/empresa/config` `{allow_peer_assign, statuses:{pendiente:{label,color},…}, reset_statuses}` | empresa |
| GET / POST / PUT / DELETE | `/api/empresa/procesos[/<id>]` `{name, description, steps:[{title, description, default_assignee_id, parallel, requires_previous}]}` | empresa |
| GET / POST / DELETE | `/api/empresa/equipos`, `/api/empresa/preestablecidas` | empresa |
| GET / POST / PATCH | `/api/empresa/miembros[/<id>]` `{name, username, alias, password, active, team_id, manager_id, can_assign_all}` | empresa |
| POST | `/api/empresa/miembros/<id>/transferir` `{to, deactivate}` | empresa |
| GET / POST / PATCH | `/api/empresa/productos[/<id>]` `{sku, name, family, subfamily, category1, category2, kind, unit, cost, prices:[…], active}` | empresa |
| POST | `/api/empresa/productos/archivo` (`archivo`; `columnas` = JSON para corregir; `confirmar=1` para guardar) | empresa |
| POST | `/api/empresa/productos/eliminar` `{ids}` o `{all:true, q, expected}` | empresa |
| PATCH | `/api/empresa/permisos/<id>` `{order_access: no\|ver\|editar, can_purchase, can_adjust, can_documents}` | empresa |
| POST | `/api/empresa/clientes/precios` `{hide}` | empresa |
| PUT | `/api/empresa/pedidos/<id>/surtido` `{items:[{id, supplied}]}` | puede editar pedidos |
| POST | `/api/empresa/pedidos/<id>/faltantes` `{assigned_to}` | puede editar pedidos |
| GET | `/empresa/pedidos/<id>/ticket.pdf` | puede ver pedidos |
| GET | `/api/inventario/config`, `/existencias`, `/articulos?parecida=` | compras o ajustes |
| GET | `/api/inventario/movimientos[/<id>]`, `/documentos/filtros`, `/empresa/documentos/<id>.pdf` | consultar documentos |
| POST | `/api/inventario/movimientos` `{password, kind, warehouse_id, date, …, items}`, `/api/inventario/archivo` | según el tipo |
| POST / PATCH | `/api/inventario/almacenes[/<id>]` `{name}` | empresa |
| GET / POST / PATCH | `/api/empresa/clientes[/<id>]` `{name, username, password, price_list, hide_prices, active}` | empresa |
| GET / PATCH | `/api/empresa/pedidos[/<id>]` `{status, show_in_timeline}` | empresa |
| POST | `/api/empresa/pedidos/<id>/cancelar` | empresa |
| POST / DELETE | `/api/empresa/pedidos/<id>/proceso` `{template_id, name, assignees, show_in_timeline}` | empresa |
| GET / PATCH | `/api/empresa/pedidos/config` | empresa |
| POST / DELETE | `/api/tareas/<id>/notas[/<nota>]` `{text}` | quien asignó, quien la realiza o la empresa |
| PATCH | `/api/mi-perfil` `{color}` | miembro |
| POST / DELETE | `/api/empresa/estados[/<clave>]` `{label, color}` | empresa |
| GET / POST / PATCH / DELETE | `/api/empresa/etiquetas[/<id>]` `{name, color}` | empresa |
| GET | `/api/reporte?desde&hasta&empresa`, `/reporte.pdf` | maestra o quien ella autorice |
| GET / PUT | `/api/maestra/empresas/<id>/reporte-acceso` `{company, members}` | maestra |
| GET / PUT | `/api/maestra/estados-pedido` `{stages:[{id, name, emoji, closes}]}` | maestra |
| GET / POST | `/api/cliente/productos`, `/api/cliente/cotizar`, `/api/cliente/pedidos`, `/api/cliente/pedidos/csv` | cliente |
| GET | `/api/pedidos/<id>` | su cliente, la empresa o quien participa en su proceso |
| GET / POST / PATCH | `/api/maestra/empresas[/<id>]` | maestra |
| GET / POST / DELETE | `/api/maestra/preestablecidas` | maestra |
