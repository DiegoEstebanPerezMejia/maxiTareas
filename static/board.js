// Núcleo del tablero: estado compartido, cambio de vista y la vista "Línea de tiempo".
// Miembros en vertical; las tareas avanzan a la derecha en el orden en que se asignaron
// (lo que se asignó en un mismo momento comparte columna) y las flechas ligan dependencias.
const STATUS_KEYS = ["pendiente", "en_proceso", "completada"];
const SVG_NS = "http://www.w3.org/2000/svg";

let state = null;
let view = location.hash === "#procesos" ? "procesos" : "tiempo";

const timelineEl = document.getElementById("timeline");
const processEl = document.getElementById("processView");
const showDone = document.getElementById("showDone");
const teamFilter = document.getElementById("teamFilter");
const pdfBtn = document.getElementById("pdfBtn");

const byId = (list) => Object.fromEntries(list.map((x) => [x.id, x]));
const isAdmin = () => state.viewer.type === "admin";
const meId = () => state.viewer.id;
const statusLabel = (key) => state.statuses[key].label;
const personName = (id) => state.people[id]?.display || "—";
const canEdit = (t) => !t.context && (isAdmin() || t.created_by_id === meId());
const anyDialogOpen = () => !!document.querySelector("dialog[open]");

async function load() {
  try {
    const first = !state;
    state = await api("/api/tablero");
    state.people = byId([...state.rows, ...state.members]);
    state.taskById = byId(state.tasks);
    state.processById = byId(state.processes);
    applyStatusTheme(state.statuses);
    if (first) fillTeamFilter();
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

function renderLegend() {
  const legend = document.getElementById("legend");
  legend.replaceChildren(
    ...STATUS_KEYS.map((k) => el("span", {}, el("i", { class: `dot dot-${k}` }), statusLabel(k))),
    el("span", { text: "🔒 Bloqueada por una tarea previa" }),
    el("span", {}, el("i", { class: "line-key" }), el("i", { class: "line-key line-done" }), "Dependencia"),
    el("span", { class: "muted", text: legend.dataset.scope === "admin"
      ? "Ves todas las tareas de la empresa."
      : "Solo ves las tareas y procesos donde participas o te mencionan." }));
  document.getElementById("showDoneLabel").textContent = `Mostrar “${statusLabel("completada")}”`;
}

// ------------------------------------------------------------------ vistas
function setView(next) {
  view = next;
  history.replaceState(null, "", location.pathname + location.search + (next === "procesos" ? "#procesos" : ""));
  render();
}

function render() {
  document.querySelectorAll(".seg-btn").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === view)));
  timelineEl.hidden = view !== "tiempo";
  processEl.hidden = view !== "procesos";
  updatePdfLink();
  if (view === "procesos") renderProcesses(); else renderTimeline();
  updateCollapseAllBtn();
}

function updatePdfLink() {
  const params = new URLSearchParams({ completadas: showDone.checked ? "1" : "0" });
  if (teamFilter.value) params.set("equipo", teamFilter.value);
  try { params.set("tz", Intl.DateTimeFormat().resolvedOptions().timeZone); } catch (_) { /* opcional */ }
  pdfBtn.href = `/exportar.pdf?${params}`;
}

// Filtros comunes a ambas vistas.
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
  const tasks = state.tasks.filter((t) =>
    rowIds.has(t.assigned_to_id) && (showDone.checked || t.status !== "completada"));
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
      el("div", { class: "avatar", text: initials(m.display) }),
      el("div", { class: "member-info" },
        el("div", { class: "member-name", title: `${m.display} — ${m.name}`, text: m.display + (m.id === meId() ? " (tú)" : "") }),
        el("div", { class: "member-full", text: m.name }),
        m.team_name ? el("div", { class: "member-team", text: m.team_name }) : null,
        // En la vista de un miembro los conteos de otros serían parciales: solo se muestran los propios.
        (isAdmin() || m.id === meId()) ? statusCounts(state.tasks.filter((t) => t.assigned_to_id === m.id && !t.context)) : null),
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

function statusCounts(tasks) {
  return el("div", { class: "counts" }, ...STATUS_KEYS.map((k) =>
    el("span", { title: statusLabel(k) }, el("i", { class: `dot dot-${k}` }), String(tasks.filter((t) => t.status === k).length))));
}

function taskCard(t) {
  const mine = t.assigned_to_id === meId();
  const waiting = t.depends_on.map((id) => state.taskById[id]).filter(Boolean);
  const proc = t.process_id ? state.processById[t.process_id] : null;
  const collapsed = collapsedTasks.has(t.id);
  const card = el("article", {
    class: `task task-${t.status}` + (t.context ? " task-context" : "") + (t.blocked ? " task-blocked" : "")
      + (collapsed ? " task-collapsed" : ""),
    "data-id": t.id,
    onmouseenter: () => highlight(timelineEl, t.id, true),
    onmouseleave: () => highlight(timelineEl, t.id, false),
  },
    el("div", { class: "task-head" },
      el("span", { class: "task-num", text: `#${t.id}` }),
      el("span", { class: `badge badge-${t.status}`, text: statusLabel(t.status) }),
      t.blocked ? el("span", { class: "badge badge-blocked", title: "Espera a que se completen las tareas previas", text: "🔒 Bloqueada" }) : null,
      t.context ? el("span", { class: "tag", text: "Contexto" }) : null,
      el("button", { class: "collapse-btn", "aria-expanded": String(!collapsed),
        title: collapsed ? "Desplegar tarea" : "Comprimir tarea", onclick: () => toggleCollapsed(t.id) }, collapsed ? "▸" : "▾")),
    proc ? el("button", { class: "proc-chip", title: "Ver el proceso completo", onclick: () => focusProcess(`p${proc.id}`) }, "Proceso: " + proc.name) : null,
    el("h3", { class: "task-title", text: t.title }),
    t.description ? el("p", { class: "task-desc clamp-3", text: t.description }) : null,
    notePreview(t),
    waiting.length ? el("div", { class: "task-deps" }, el("span", { class: "muted", text: "Espera a:" }),
      ...waiting.map((d) => el("span", { class: `dep-chip dep-${d.status}`, title: `${d.title} — ${statusLabel(d.status)}`, text: `#${d.id} ${d.title}` }))) : null,
    t.mentions.length ? el("div", { class: "task-mentions" },
      ...t.mentions.map((m) => el("span", { class: "mention" + (m.id === meId() ? " mention-me" : ""), title: m.name, text: "@" + m.alias }))) : null,
    el("div", { class: "task-meta", text: `Asignó ${t.created_by_name} · ${fmtDateTime(t.created_at)}` }),
    (t.description || t.note || (mine && !t.context)) ? el("div", { class: "task-links" },
      (t.description || t.note) ? el("button", { class: "link-btn", onclick: () => openDetail(t) }, "Ver nota completa") : null,
      mine && !t.context && !t.note ? el("button", { class: "link-btn", onclick: () => openDetail(t, { focusNote: true }) }, "+ Agregar nota") : null) : null,
  );
  if (t.context) return card;

  const actions = el("div", { class: "task-actions" });
  if (mine) actions.append(...statusButtons(t, "btn-small"));
  if (state.assignable.length)
    actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Crear una tarea que dependa de esta",
      onclick: () => openTaskDialog({ dependsOn: t.id }) }, "→ Siguiente paso"));
  if (canEdit(t)) {
    actions.append(el("button", { class: "btn btn-small btn-ghost", onclick: () => openEditDialog(t) }, "Editar"));
    actions.append(el("button", { class: "btn btn-small btn-link", onclick: () => removeTask(t) }, "Eliminar"));
  }
  if (actions.childNodes.length) card.append(actions);
  return card;
}

// Vista previa de la nota que deja la persona asignada.
function notePreview(t, extraClass = "clamp-2") {
  if (!t.note) return null;
  return el("p", { class: `task-note ${extraClass}`, title: t.note },
    el("strong", { text: `Nota de ${t.note_by_name || personName(t.assigned_to_id)}: ` }), t.note);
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
  const lock = t.blocked ? { disabled: true, title: "Bloqueada hasta que se completen las tareas previas" } : {};
  const out = [];
  const make = (key, text, extra = {}) => el("button", {
    class: `btn ${size} ${key === "pendiente" ? "btn-ghost" : "btn-st-" + key}`,
    title: compact ? `Marcar como “${statusLabel(key)}”` : null, ...extra,
    onclick: () => setStatus(t, key) }, text);
  if (t.status !== "en_proceso") out.push(make("en_proceso", compact ? "▶" : statusLabel("en_proceso"), lock));
  if (t.status !== "completada") out.push(make("completada", compact ? "✓" : statusLabel("completada"), lock));
  if (t.status !== "pendiente") out.push(make("pendiente", compact ? "↺" : "Reabrir", { title: `Volver a “${statusLabel("pendiente")}”` }));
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
  if (view !== "tiempo") setView("tiempo");
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const card = timelineEl.querySelector(`.task[data-id="${id}"]`);
    if (!card) { toast("Esa tarea está oculta por los filtros actuales."); return; }
    card.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
    card.classList.remove("task-flash"); void card.offsetWidth; card.classList.add("task-flash");
  }));
}

// ------------------------------------------------------------------ acciones
async function setStatus(t, status) {
  try {
    await api(`/api/tareas/${t.id}`, { method: "PATCH", body: { status } });
    await load();
  } catch (e) { toast(e.message, true); }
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
showDone.addEventListener("change", render);
teamFilter.addEventListener("change", render);
let resizeTimer;
window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(render, 150); });
// Refresco periódico para ver lo que asignan otros (sin interrumpir un diálogo abierto).
setInterval(() => { if (state && !anyDialogOpen() && !document.hidden) load(); }, 20000);
