// Núcleo del tablero: estado compartido, cambio de vista y la vista "Línea de tiempo".
// Miembros en vertical; las tareas avanzan a la derecha en el orden en que se asignaron
// (lo que se asignó en un mismo momento comparte columna) y las flechas ligan dependencias.
let STATUS_KEYS = []; // en el orden que manda el servidor, con los estados propios de la empresa
const VIEWS = { tiempo: "", procesos: "#procesos", lista: "#lista" };
const SVG_NS = "http://www.w3.org/2000/svg";

let state = null;
let view = Object.keys(VIEWS).find((v) => VIEWS[v] && VIEWS[v] === location.hash) || "tiempo";

const timelineEl = document.getElementById("timeline");
const processEl = document.getElementById("processView");
const showDone = document.getElementById("showDone");
const teamFilter = document.getElementById("teamFilter");
const statusFilter = document.getElementById("statusFilter");
const pdfBtn = document.getElementById("pdfBtn");

const byId = (list) => Object.fromEntries(list.map((x) => [x.id, x]));
const isAdmin = () => state.viewer.type === "admin";
const meId = () => state.viewer.id;
const statusLabel = (key) => state.statuses[key].label;
const personName = (id) => state.people[id]?.display || "—";
const canEdit = (t) => !t.context && (isAdmin() || t.created_by_id === meId());
// Procesos de pedidos que la empresa decidió no mostrar en la línea de tiempo.
const inTimeline = (t) => !t.process_id || state.processById[t.process_id]?.show_in_timeline !== false;
const anyDialogOpen = () => !!document.querySelector("dialog[open]");

async function load() {
  try {
    const first = !state;
    state = await api("/api/tablero");
    state.people = byId([...state.rows, ...state.members]);
    state.taskById = byId(state.tasks);
    state.processById = byId(state.processes);
    STATUS_KEYS = Object.keys(state.statuses);
    applyStatusTheme(state.statuses);
    if (first) fillTeamFilter();
    renderMyIcon();
    renderLegend();
    document.getElementById("newProcessBtn").hidden = !state.templates.length || !state.assignable.length;
    render();
    if (typeof refreshDetail === "function") refreshDetail();
  } catch (e) { toast(e.message, true); }
}

function fillTeamFilter() {
  teamFilter.replaceChildren(el("option", { value: "", text: "Todos los equipos" }),
    ...state.teams.map((t) => el("option", { value: t.id, text: t.name })));
}

// Mi icono en la barra: al pulsarlo se elige su color.
function renderMyIcon() {
  const box = document.getElementById("myIcon");
  if (!box || isAdmin()) return;
  const button = el("button", { class: "icon-btn", title: "Cambiar el color de tu icono", "aria-label": "Cambiar el color de tu icono",
    onclick: () => openPalette(button, state.viewer.color, async (color) => {
      try { await api("/api/mi-perfil", { method: "PATCH", body: { color } }); await load(); } catch (e) { toast(e.message, true); }
    }, { none: "Color original" }) }, avatar(state.viewer, "avatar-sm"));
  box.replaceChildren(button);
}

function renderLegend() {
  const legend = document.getElementById("legend");
  legend.replaceChildren(
    ...STATUS_KEYS.map((k) => el("span", {}, el("i", { class: `dot dot-${k}` }), statusLabel(k))),
    el("span", { text: "🔒 Bloqueada por una tarea previa" }),
    el("span", {}, el("i", { class: "dot dot-overdue" }), "🚩 Vencida"),
    el("span", {}, el("i", { class: "line-key" }), el("i", { class: "line-key line-done" }), "Dependencia"),
    el("span", { class: "muted", text: legend.dataset.scope === "admin"
      ? "Ves todas las tareas de la empresa."
      : "Solo ves las tareas y procesos donde participas o te mencionan." }));
  document.getElementById("showDoneLabel").textContent = `Mostrar “${statusLabel("completada")}”`;
}

// ------------------------------------------------------------------ vistas
function setView(next) {
  view = next;
  history.replaceState(null, "", location.pathname + location.search + VIEWS[next]);
  render();
}

function render() {
  document.querySelectorAll(".seg-btn").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === view)));
  timelineEl.hidden = view !== "tiempo";
  processEl.hidden = view !== "procesos";
  sheetEl.hidden = view !== "lista";
  updatePdfLink();
  renderHiddenHint();
  renderReviewHint();
  renderOverdueHint();
  renderStatusFilter();
  syncFilterButtons();
  const scroller = { tiempo: timelineEl, procesos: processEl, lista: sheetScroll }[view];
  const { scrollLeft, scrollTop } = scroller; // al refrescar no se pierde el lugar
  ({ tiempo: renderTimeline, procesos: renderProcesses, lista: renderSheet })[view]();
  scroller.scrollLeft = scrollLeft;
  scroller.scrollTop = scrollTop;
  updateCollapseAllBtn();
}

// Avisa de las tareas sin completar que solo aparecen en la vista de procesos.
function renderHiddenHint() {
  const hint = document.getElementById("hiddenHint");
  const n = state.tasks.filter((t) => !inTimeline(t) && !t.context && t.status !== "completada"
    && (isAdmin() || t.assigned_to_id === meId())).length;
  hint.hidden = view === "procesos" || !n;
  hint.replaceChildren(`${n} tarea${n === 1 ? "" : "s"} de pedidos ${n === 1 ? "está" : "están"} solo en la vista de procesos. `,
    el("button", { class: "link-btn", title: "Cambiar a la vista de procesos", onclick: () => setView("procesos") }, "Ver procesos"));
}

// Avisa a quien asignó que hay tareas esperando su revisión.
const awaitsReview = (t) => t.can_review && (t.status === "revision" || t.note_changed);
function renderReviewHint() {
  const hint = document.getElementById("reviewHint");
  const list = state.tasks.filter(awaitsReview);
  hint.hidden = !list.length;
  if (list.length) hint.replaceChildren(`${list.length} tarea${list.length === 1 ? " espera" : "s esperan"} tu revisión. `,
    el("button", { class: "link-btn", title: "Abrir la primera tarea que espera tu revisión", onclick: () => openDetail(list[0]) }, "Revisar"));
}

// Cuántas vencidas hay entre las que asignó esta persona (la empresa ve todas) y entre las suyas.
function renderOverdueHint() {
  const hint = document.getElementById("overdueHint");
  const all = state.tasks.filter((t) => t.overdue);
  const given = all.filter((t) => isAdmin() || t.created_by_id === meId()), mine = all.filter((t) => !isAdmin() && t.assigned_to_id === meId());
  const plural = (n) => `${n} tarea${n === 1 ? "" : "s"}`;
  const parts = [];
  if (given.length) parts.push(isAdmin() ? `Hay ${plural(given.length)} ${given.length === 1 ? "vencida" : "vencidas"} en la empresa` : `De las que asignaste, ${plural(given.length)} ${given.length === 1 ? "está vencida" : "están vencidas"}`);
  if (mine.length) parts.push(`Tienes ${plural(mine.length)} ${mine.length === 1 ? "vencida" : "vencidas"}`);
  hint.hidden = !parts.length;
  hint.replaceChildren(`🚩 ${parts.join(". ")}. `,
    el("button", { class: "link-btn", title: "Mostrar solo las tareas vencidas", onclick: () => {
      statusFilter.value = given.length && !isAdmin() ? "vencida_asigne" : "vencida";
      render();
    } }, "Ver vencidas"));
}

// ------------------------------------------------------------------ filtro de estado (en las tres vistas)
const STATE_FILTERS = { vencida: (t) => t.overdue, vencida_asigne: (t) => t.overdue && t.created_by_id === meId(), bloqueada: (t) => t.blocked };
const matchesState = (t) => !statusFilter.value || (!t.context && (STATE_FILTERS[statusFilter.value]?.(t) ?? t.status === statusFilter.value));
// Un estado elegido manda sobre la casilla "Mostrar completadas".
const passesState = (t) => statusFilter.value ? matchesState(t) : showDone.checked || t.status !== "completada";

function renderStatusFilter() {
  const own = state.tasks.filter((t) => !t.context);
  const count = (fn) => own.filter(fn).length;
  const current = statusFilter.value;
  const option = (value, label, n) => el("option", { value, text: n === undefined ? label : `${label} (${n})`, selected: value === current });
  statusFilter.replaceChildren(option("", "Todos los estados"),
    ...STATUS_KEYS.map((k) => option(k, statusLabel(k), count((t) => t.status === k))),
    option("vencida", "🚩 Vencidas", count(STATE_FILTERS.vencida)),
    ...(isAdmin() ? [] : [option("vencida_asigne", "🚩 Vencidas que asigné", count(STATE_FILTERS.vencida_asigne))]),
    option("bloqueada", "🔒 Bloqueadas", count(STATE_FILTERS.bloqueada)));
  statusFilter.classList.toggle("filter-on", !!statusFilter.value);
  showDone.disabled = !!statusFilter.value;
}

function updatePdfLink() {
  const params = new URLSearchParams({ completadas: showDone.checked ? "1" : "0" });
  if (teamFilter.value) params.set("equipo", teamFilter.value);
  if (statusFilter.value) params.set("estado", statusFilter.value);
  if (processFilter) params.set("procesos", [...processFilter].join(","));
  if (onlyProcesses) params.set("solo_procesos", "1");
  try { params.set("tz", Intl.DateTimeFormat().resolvedOptions().timeZone); } catch (_) { /* opcional */ }
  pdfBtn.href = `/exportar.pdf?${params}`;
}

// ------------------------------------------------------------------ filtro de procesos (en las tres vistas)
let onlyProcesses = false;
let processFilter = null; // null = todo; si no, conjunto de procesos (0 = tareas sin proceso)
const passesFilter = (t) => (!onlyProcesses || !!state.processById[t.process_id])
  && (!processFilter || processFilter.has(state.processById[t.process_id] ? t.process_id : 0));

function syncFilterButtons() {
  document.getElementById("onlyProcesses").setAttribute("aria-pressed", String(onlyProcesses));
  const btn = document.getElementById("filterProcesses");
  btn.setAttribute("aria-pressed", String(!!processFilter));
  btn.textContent = processFilter ? `Filtrar procesos (${processFilter.size})` : "Filtrar procesos";
}
document.getElementById("onlyProcesses").addEventListener("click", () => { onlyProcesses = !onlyProcesses; render(); });

// Filtros comunes a todas las vistas.
function rowsInScope() {
  const team = teamFilter.value;
  return state.rows.filter((m) => !team || String(m.team_id) === team);
}

// ------------------------------------------------------------------ línea de tiempo
function packColumns(tasks) {
  // Una columna por "momento de asignación". Tareas creadas juntas (misma persona, <5 s)
  // comparten columna si van a filas distintas y ninguna depende de otra de esa columna.
  const colOf = {};
  const cols = [];
  for (const t of tasks) {
    const minCol = Math.max(0, ...t.depends_on.filter((d) => d in colOf).map((d) => colOf[d] + 1));
    const last = cols[cols.length - 1];
    const time = Date.parse(t.created_at);
    if (last && cols.length - 1 >= minCol && last.creator === t.created_by_id
        && time - last.time < 5000 && !last.rows.has(t.assigned_to_id)) {
      last.rows.add(t.assigned_to_id);
    } else {
      cols.push({ creator: t.created_by_id, time, rows: new Set([t.assigned_to_id]) });
    }
    colOf[t.id] = cols.length - 1;
  }
  return { cols, colOf };
}

function renderTimeline() {
  let rows = rowsInScope();
  const rowIds = new Set(rows.map((m) => m.id));
  const tasks = state.tasks.filter((t) => inTimeline(t) && passesFilter(t) &&
    rowIds.has(t.assigned_to_id) && passesState(t));
  const { cols, colOf } = packColumns(tasks);

  // Orden de filas: yo primero; luego según su primera tarea (efecto cascada).
  const first = {};
  tasks.forEach((t) => { if (!(t.assigned_to_id in first)) first[t.assigned_to_id] = colOf[t.id]; });
  rows = rows.slice().sort((a, b) =>
    (b.id === meId()) - (a.id === meId()) ||
    (first[a.id] ?? 1e9) - (first[b.id] ?? 1e9) ||
    a.name.localeCompare(b.name));
  const rowIndex = Object.fromEntries(rows.map((m, i) => [m.id, i]));

  timelineEl.replaceChildren();
  if (!rows.length) {
    timelineEl.append(el("p", { class: "muted pad", text: "No hay tareas para mostrar todavía." }));
    return;
  }

  const grid = el("div", { class: "tl-grid" });
  grid.style.gridTemplateColumns = `var(--rowhead) repeat(${Math.max(cols.length, 1)}, var(--col))`;
  grid.append(el("div", { class: "tl-corner" }, el("span", { text: "Miembro" }), el("span", { class: "muted", text: "Asignación →" })));

  let lastDay = null;
  cols.forEach((c, i) => {
    const d = new Date(c.time);
    const raw = d.toLocaleDateString("es-MX", { weekday: "short", day: "numeric", month: "short" });
    const day = raw.charAt(0).toUpperCase() + raw.slice(1);
    const newDay = day !== lastDay;
    lastDay = day;
    const cell = el("div", { class: "tl-time" + (newDay ? " tl-newday" : "") },
      newDay ? el("strong", { text: day }) : el("span", { class: "muted", text: "\u00a0" }),
      el("span", { text: d.toLocaleTimeString("es-MX", { hour: "2-digit", minute: "2-digit" }) }));
    cell.style.gridColumn = i + 2;
    grid.append(cell);
  });
  if (!cols.length) grid.append(el("div", { class: "tl-time muted", text: "Sin tareas" }));

  rows.forEach((m, r) => {
    const bg = el("div", { class: "tl-rowbg" + (m.id === meId() ? " tl-me" : "") });
    bg.style.gridRow = r + 2;
    grid.append(bg);
    const head = el("div", { class: "tl-member" },
      avatar(m),
      el("div", { class: "member-info" },
        el("div", { class: "member-name", title: `${m.display} — ${m.name}`, text: m.display + (m.id === meId() ? " (tú)" : "") }),
        el("div", { class: "member-full", text: m.name }),
        m.team_name ? el("div", { class: "member-team", text: m.team_name }) : null,
        // En la vista de un miembro los conteos de otros serían parciales: solo se muestran los propios.
        (isAdmin() || m.id === meId()) ? statusCounts(state.tasks.filter((t) => t.assigned_to_id === m.id && !t.context && inTimeline(t))) : null),
      state.assignable.includes(m.id)
        ? el("button", { class: "btn btn-small", title: `Asignar tarea a ${m.display}`, onclick: () => openTaskDialog({ assignee: m.id }) }, "+")
        : null);
    head.style.gridRow = r + 2;
    grid.append(head);
  });

  for (const t of tasks) {
    const card = taskCard(t);
    card.style.gridColumn = colOf[t.id] + 2;
    card.style.gridRow = rowIndex[t.assigned_to_id] + 2;
    grid.append(card);
  }

  const svg = document.createElementNS(SVG_NS, "svg");
  svg.classList.add("tl-links");
  grid.append(svg);
  timelineEl.append(grid);
  requestAnimationFrame(() => drawLinks(grid, svg, tasks, ".task"));
  updateCollapseAllBtn();
}

const BASE_STATUSES = ["pendiente", "en_proceso", "completada"];
function statusCounts(tasks) {
  // Los estados de revisión y los propios de la empresa solo aparecen cuando hay tareas en ellos.
  const shown = STATUS_KEYS.filter((k) => BASE_STATUSES.includes(k) || tasks.some((t) => t.status === k));
  const overdue = tasks.filter((t) => t.overdue).length;
  return el("div", { class: "counts" }, ...shown.map((k) =>
    el("span", { title: statusLabel(k) }, el("i", { class: `dot dot-${k}` }), String(tasks.filter((t) => t.status === k).length))),
    overdue ? el("span", { class: "count-overdue", title: "Vencidas", text: `🚩 ${overdue}` }) : null);
}

function taskCard(t) {
  const mine = t.assigned_to_id === meId();
  const waiting = t.depends_on.map((id) => state.taskById[id]).filter(Boolean);
  const proc = t.process_id ? state.processById[t.process_id] : null;
  const collapsed = collapsedTasks.has(t.id);
  const card = el("article", {
    class: `task task-${t.look}` + (t.context ? " task-context" : "") + (t.blocked ? " task-blocked" : "")
      + (t.overdue ? " task-overdue" : "") + (collapsed ? " task-collapsed" : ""),
    "data-id": t.id,
    onmouseenter: () => highlight(timelineEl, t.id, true),
    onmouseleave: () => highlight(timelineEl, t.id, false),
  },
    el("div", { class: "task-head" },
      avatarOf(t),
      el("span", { class: "task-num", text: `#${t.id}` }),
      el("span", { class: `badge badge-${t.status}`, text: statusLabel(t.status) }),
      overdueBadge(t),
      changedTag(t),
      t.blocked ? el("span", { class: "badge badge-blocked", title: "Espera a que se completen las tareas previas", text: "🔒 Bloqueada" }) : null,
      t.context ? el("span", { class: "tag", text: "Contexto" }) : null,
      el("button", { class: "collapse-btn", "aria-expanded": String(!collapsed),
        title: collapsed ? "Desplegar tarea" : "Comprimir tarea", onclick: () => toggleCollapsed(t.id) }, collapsed ? "▸" : "▾")),
    proc ? el("button", { class: "proc-chip", title: "Ver el proceso completo", onclick: () => focusProcess(`p${proc.id}`) }, "Proceso: " + proc.name) : null,
    el("h3", { class: "task-title", text: t.title }),
    tagRow(t), dueLine(t),
    t.description ? el("p", { class: "task-desc clamp-3", text: t.description }) : null,
    notePreview(t),
    reviewPreview(t),
    waiting.length ? el("div", { class: "task-deps" }, el("span", { class: "muted", text: "Espera a:" }),
      ...waiting.map((d) => el("span", { class: `dep-chip dep-${d.status}`, title: `${d.title} — ${statusLabel(d.status)}`, text: `#${d.id} ${d.title}` }))) : null,
    t.mentions.length ? el("div", { class: "task-mentions" },
      ...t.mentions.map((m) => el("span", { class: "mention" + (m.id === meId() ? " mention-me" : ""), title: m.name, text: "@" + m.alias }))) : null,
    el("div", { class: "task-meta", text: `Asignó ${t.created_by_name} · ${fmtDateTime(t.created_at)}` }),
    (t.description || t.notes.length || t.can_note) ? el("div", { class: "task-links" },
      (t.description || t.notes.length) ? el("button", { class: "link-btn", title: "Abrir la descripción y todas las notas", onclick: () => openDetail(t) }, t.notes.length > 2 ? `Ver las ${t.notes.length} notas` : "Ver completa") : null,
      t.can_note ? el("button", { class: "link-btn", title: "Dejar una nota en esta tarea", onclick: () => openDetail(t, { focusNote: true }) }, "+ Agregar nota") : null) : null,
  );
  if (t.context) return card;

  const actions = el("div", { class: "task-actions" }, ...reviewButtons(t, "btn-small"));
  if (mine) actions.append(...statusButtons(t, "btn-small"));
  if (state.assignable.length)
    actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Crear una tarea que dependa de esta",
      onclick: () => openTaskDialog({ dependsOn: t.id }) }, "→ Siguiente paso"));
  if (canEdit(t)) {
    actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Cambiar nombre, detalles, responsable o dependencias", onclick: () => openEditDialog(t) }, "Editar"));
    actions.append(el("button", { class: "btn btn-small btn-link", title: "Borrar esta tarea", onclick: () => removeTask(t) }, "Eliminar"));
  }
  if (actions.childNodes.length) card.append(actions);
  return card;
}

// Vista previa de las dos notas más recientes, sean de quien asignó o de quien la realiza.
function notePreview(t, extraClass = "clamp-2") {
  if (!t.notes.length) return null;
  return el("div", { class: "note-stack" }, ...t.notes.slice(-2).map((n) => el("p", { class: `task-note note-${n.role} ${extraClass}`, title: n.text },
    el("strong", { text: `${n.by}: ` }), n.text)));
}

const overdueBadge = (t) => t.overdue ? el("span", { class: "badge badge-overdue", "data-tip": `Su fecha de término era el ${fmtDay(t.due_on)}`, text: "🚩 Vencida" }) : null;
const tagRow = (t) => t.tags.length ? el("div", { class: "tag-row" }, ...t.tags.map(tagChip)) : null;
function dueText(t) {
  if (!t.due_on) return "";
  if (t.late && !t.overdue) return `Terminada tarde (era para el ${fmtDay(t.due_on)})`;
  if (t.status === "completada") return `A tiempo (fecha de término: ${fmtDay(t.due_on)})`;
  return `${t.overdue ? "Venció" : "Vence"} el ${fmtDay(t.due_on)}${t.due_on === state.company.today ? " (hoy)" : ""}`;
}
const dueLine = (t, cls = "") => t.due_on ? el("div", { class: `due-line ${t.late ? "due-late" : t.due_on === state.company.today ? "due-today" : ""} ${cls}`, text: "📅 " + dueText(t) }) : null;

// Inicial(es) de la persona asignada, visible en cada tarea.
const avatarOf = (t) => avatar(state.people[t.assigned_to_id], "avatar-xs", `Asignada a ${personName(t.assigned_to_id)}`);
const changedTag = (t) => t.note_changed ? el("span", { class: "tag tag-changed", "data-tip": "Cambió sus notas después de entregarla; falta que lo revise quien asignó la tarea", text: "Nota nueva" }) : null;

// Qué falta corregir, mientras la tarea no vuelva a enviarse.
function reviewPreview(t, extraClass = "") {
  const last = t.reviews[t.reviews.length - 1];
  if (t.status !== "correccion" || !last?.comment) return null;
  return el("p", { class: `task-note review-note clamp-3 ${extraClass}`, title: last.comment }, el("strong", { text: `Corregir (${last.by}): ` }), last.comment);
}

// Botones de quien revisa: aprobar o devolver.
function reviewButtons(t, size, compact = false) {
  if (!awaitsReview(t)) return [];
  return [
    el("button", { class: `btn ${size} btn-st-completada`, title: `Aprobar la revisión y marcar como “${statusLabel("completada")}”`,
      "aria-label": "Aprobar revisión", onclick: () => openFinish(t, "aprobar") }, compact ? "✓" : "Aprobar"),
    el("button", { class: `btn ${size} btn-st-correccion`, title: "Devolver la tarea para que se corrija, con un comentario",
      "aria-label": "No pasó la revisión", onclick: () => openReject(t) }, compact ? "✕" : "No pasó")];
}

async function sendReview(t, approved, comment = "") {
  try {
    await api(`/api/tareas/${t.id}/revision`, { method: "POST", body: { approved, comment } });
    toast(approved ? "Revisión aprobada" : "Tarea devuelta para corregir");
    await load();
    return true;
  } catch (e) { toast(e.message, true); return false; }
}

// ------------------------------------------------------------------ comprimir / desplegar
const COLLAPSE_KEY = "maxitareas.comprimidas";
const collapsedTasks = new Set((() => {
  try { return JSON.parse(localStorage.getItem(COLLAPSE_KEY) || "[]"); } catch (_) { return []; }
})());

function saveCollapsed() {
  try { localStorage.setItem(COLLAPSE_KEY, JSON.stringify([...collapsedTasks])); } catch (_) { /* opcional */ }
}

function toggleCollapsed(id) {
  if (collapsedTasks.has(id)) collapsedTasks.delete(id); else collapsedTasks.add(id);
  saveCollapsed();
  render();
}

function visibleTimelineIds() {
  return [...timelineEl.querySelectorAll(".task")].map((c) => Number(c.dataset.id));
}

function updateCollapseAllBtn() {
  const ids = visibleTimelineIds();
  const all = ids.length > 0 && ids.every((id) => collapsedTasks.has(id));
  const btn = document.getElementById("collapseAllBtn");
  btn.textContent = all ? "Desplegar todas" : "Comprimir todas";
  btn.title = all ? "Mostrar completas todas las tarjetas" : "Dejar solo el nombre y el estado en todas las tarjetas";
  btn.hidden = view !== "tiempo";
}

document.getElementById("collapseAllBtn").addEventListener("click", () => {
  const ids = visibleTimelineIds();
  const all = ids.every((id) => collapsedTasks.has(id));
  ids.forEach((id) => (all ? collapsedTasks.delete(id) : collapsedTasks.add(id)));
  saveCollapsed();
  render();
});

// Botones de estado para la persona asignada (usa los nombres definidos por la empresa).
function statusButtons(t, size, compact = false) {
  if (t.status === "completada" && t.needs_review) return []; // aprobada: la reabre quien la asignó
  const out = [];
  const make = (key, icon, text, tip, locked) => el("button", {
    class: `btn ${size} ${key === "pendiente" ? "btn-ghost" : "btn-st-" + key}`, "aria-label": text,
    disabled: locked && t.blocked, title: locked && t.blocked ? "Bloqueada hasta que se completen las tareas previas" : tip,
    onclick: () => ["revision", "completada"].includes(key) ? openFinish(t, key) : setStatus(t, key) }, compact ? icon : text);
  if (t.status !== "en_proceso") out.push(make("en_proceso", "▶", statusLabel("en_proceso"),
    t.status === "revision" ? "Retirar de revisión y seguir trabajando en ella" : `Marcar como “${statusLabel("en_proceso")}”: ya la estás trabajando`, true));
  // Estados que agregó la empresa: van en una lista para no llenar la tarjeta de botones.
  const own = STATUS_KEYS.filter((k) => state.statuses[k].custom && k !== t.status);
  if (own.length) out.push(el("select", { class: `status-select ${compact ? "status-select-xs" : ""}`, "aria-label": "Cambiar a otro estado", disabled: t.blocked,
    "data-tip": t.blocked ? "Bloqueada hasta que se completen las tareas previas" : "Cambiar a otro estado de tu empresa",
    onchange: (e) => setStatus(t, e.target.value) }, el("option", { value: "", text: compact ? "…" : "Otro estado…" }), ...own.map((k) => el("option", { value: k, text: statusLabel(k) }))));
  if (!t.needs_review) {
    if (t.status !== "completada") out.push(make("completada", "✓", statusLabel("completada"), `Marcar como “${statusLabel("completada")}”`, true));
  } else if (t.status !== "revision" || t.note_changed) {
    const again = t.reviews.length > 0;
    out.push(make("revision", "✓", again ? "Enviar de nuevo a revisión" : "Terminar y enviar a revisión",
      `Terminaste: ${t.created_by_name} la revisará`, true));
  }
  if (!["pendiente", "revision"].includes(t.status)) out.push(make("pendiente", "↺", "Reabrir", `Volver a “${statusLabel("pendiente")}”`));
  return out;
}

// Flechas de dependencia: de la tarea previa (izquierda) a la que depende de ella (derecha).
function drawLinks(container, svg, tasks, cardSelector) {
  svg.setAttribute("width", container.scrollWidth);
  svg.setAttribute("height", container.scrollHeight);
  const defs = document.createElementNS(SVG_NS, "defs");
  for (const kind of ["done", "pending"]) {
    const marker = document.createElementNS(SVG_NS, "marker");
    const uid = `${kind}-${Math.random().toString(36).slice(2, 8)}`;
    marker.setAttribute("id", `arrow-${uid}`);
    marker.setAttribute("viewBox", "0 0 10 10");
    marker.setAttribute("refX", "9"); marker.setAttribute("refY", "5");
    marker.setAttribute("markerWidth", "7"); marker.setAttribute("markerHeight", "7");
    marker.setAttribute("orient", "auto-start-reverse");
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", "M0,0 L10,5 L0,10 z");
    p.setAttribute("class", `arrow-${kind}`);
    marker.append(p);
    defs.append(marker);
    svg.dataset[kind] = uid;
  }
  svg.append(defs);

  const cards = {};
  container.querySelectorAll(cardSelector).forEach((c) => (cards[c.dataset.id] = c));
  const base = container.getBoundingClientRect();
  const box = (c) => {
    const r = c.getBoundingClientRect();
    return { left: r.left - base.left + container.scrollLeft, top: r.top - base.top + container.scrollTop, w: r.width, h: r.height };
  };
  for (const t of tasks) {
    for (const depId of t.depends_on) {
      const from = cards[depId], to = cards[t.id];
      if (!from || !to) continue;
      const a = box(from), b = box(to);
      const x1 = a.left + a.w, y1 = a.top + Math.min(40, a.h / 2);
      const x2 = b.left, y2 = b.top + Math.min(40, b.h / 2);
      const dx = Math.max(24, (x2 - x1) / 2);
      const dep = state.taskById[depId];
      const kind = dep && dep.status === "completada" ? "done" : "pending";
      const path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2 - 2},${y2}`);
      path.setAttribute("class", `link link-${kind}`);
      path.setAttribute("marker-end", `url(#arrow-${svg.dataset[kind]})`);
      path.dataset.from = depId;
      path.dataset.to = t.id;
      svg.append(path);
    }
  }
}

// Al pasar el mouse por una tarea se resalta su proceso (antes y después).
function highlight(scope, id, on) {
  const grid = scope.querySelector(".tl-grid");
  if (!grid) return;
  grid.classList.toggle("tl-focus", on);
  const related = new Set([String(id)]);
  grid.querySelectorAll(".link").forEach((p) => {
    const hit = p.dataset.from === String(id) || p.dataset.to === String(id);
    p.classList.toggle("link-hot", on && hit);
    if (hit) { related.add(p.dataset.from); related.add(p.dataset.to); }
  });
  grid.querySelectorAll(".task").forEach((c) => c.classList.toggle("task-hot", on && related.has(c.dataset.id)));
}

function fmtDateTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("es-MX", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

// Ir a una tarea en la línea de tiempo y resaltarla.
function focusTask(id) {
  if (state.taskById[id] && !inTimeline(state.taskById[id])) { openDetail(state.taskById[id]); return; }
  if (view !== "tiempo") setView("tiempo");
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const card = timelineEl.querySelector(`.task[data-id="${id}"]`);
    if (!card) { toast("Esa tarea está oculta por los filtros actuales."); return; }
    card.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
    card.classList.remove("task-flash"); void card.offsetWidth; card.classList.add("task-flash");
  }));
}

// ------------------------------------------------------------------ acciones
async function setStatus(t, status, comment = "") {
  try {
    await api(`/api/tareas/${t.id}`, { method: "PATCH", body: { status, comment } });
    await load();
    return true;
  } catch (e) { toast(e.message, true); render(); return false; }
}

async function removeTask(t) {
  const extra = t.dependents.length ? "\nLas tareas que dependen de ella quedarán sin esa dependencia." : "";
  if (!confirm(`¿Eliminar la tarea #${t.id} "${t.title}"?${extra}`)) return;
  try {
    await api(`/api/tareas/${t.id}`, { method: "DELETE" });
    await load();
    toast("Tarea eliminada");
  } catch (e) { toast(e.message, true); }
}

// ------------------------------------------------------------------ eventos
document.querySelectorAll(".seg-btn").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
window.addEventListener("hashchange", () => {
  const next = Object.keys(VIEWS).find((v) => VIEWS[v] === location.hash);
  if (state && next && next !== view) setView(next);
});
showDone.addEventListener("change", render);
// Se suelta el foco para que el refresco automático no se detenga con la lista cerrada.
[teamFilter, statusFilter].forEach((s) => s.addEventListener("change", () => { s.blur(); render(); }));
let resizeTimer;
window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(render, 150); });
// Refresco periódico para ver lo que asignan otros (sin interrumpir un diálogo abierto).
setInterval(() => { if (state && !anyDialogOpen() && !document.hidden && !document.querySelector(".popover") && document.activeElement?.tagName !== "SELECT") load(); }, 20000);
