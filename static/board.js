// Tablero en línea de tiempo: miembros en vertical, tareas en cascada en el orden en que se
// asignaron (cada columna es un momento) y flechas que ligan una tarea con las que dependen de ella.
const STATUS_LABEL = { pendiente: "Pendiente", en_proceso: "En proceso", completada: "Completada" };
const SVG_NS = "http://www.w3.org/2000/svg";

let state = null;
const timelineEl = document.getElementById("timeline");
const showDone = document.getElementById("showDone");
const teamFilter = document.getElementById("teamFilter");
const dialog = document.getElementById("taskDialog");
const form = document.getElementById("taskForm");
const assigneeSel = document.getElementById("assignee");
const presetSel = document.getElementById("presetSelect");

const byId = (list) => Object.fromEntries(list.map((x) => [x.id, x]));
const isAdmin = () => state.viewer.type === "admin";
const meId = () => state.viewer.id;

async function load() {
  try {
    const firstLoad = !state;
    state = await api("/api/tablero");
    if (firstLoad) fillTeamFilter();
    render();
  } catch (e) { toast(e.message, true); }
}

function fillTeamFilter() {
  teamFilter.replaceChildren(el("option", { value: "", text: "Todos los equipos" }),
    ...state.teams.map((t) => el("option", { value: t.id, text: t.name })));
}

// ------------------------------------------------------------------ render
function render() {
  const tasksById = byId(state.tasks);
  const team = teamFilter.value;
  let rows = state.rows.filter((m) => !team || String(m.team_id) === team);
  const rowIds = new Set(rows.map((m) => m.id));
  const tasks = state.tasks.filter((t) =>
    rowIds.has(t.assigned_to_id) && (showDone.checked || t.status !== "completada"));

  // Orden de filas: yo primero; luego según la primera tarea asignada (efecto cascada).
  const first = {};
  tasks.forEach((t, i) => { if (!(t.assigned_to_id in first)) first[t.assigned_to_id] = i; });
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
  grid.style.gridTemplateColumns = `var(--rowhead) repeat(${Math.max(tasks.length, 1)}, var(--col))`;

  // Encabezado de tiempo
  grid.append(el("div", { class: "tl-corner" }, el("span", { text: "Miembro" }), el("span", { class: "muted", text: "Asignación →" })));
  let lastDay = null;
  tasks.forEach((t, i) => {
    const d = new Date(t.created_at);
    const raw = d.toLocaleDateString("es-MX", { weekday: "short", day: "numeric", month: "short" });
    const day = raw.charAt(0).toUpperCase() + raw.slice(1);
    const newDay = day !== lastDay;
    lastDay = day;
    const cell = el("div", { class: "tl-time" + (newDay ? " tl-newday" : "") },
      newDay ? el("strong", { text: day }) : el("span", { class: "muted", text: " " }),
      el("span", { text: d.toLocaleTimeString("es-MX", { hour: "2-digit", minute: "2-digit" }) }));
    cell.style.gridColumn = i + 2;
    grid.append(cell);
  });
  if (!tasks.length) grid.append(el("div", { class: "tl-time muted", text: "Sin tareas" }));

  // Filas de miembros
  rows.forEach((m, r) => {
    const bg = el("div", { class: "tl-rowbg" + (m.id === meId() ? " tl-me" : "") });
    bg.style.gridRow = r + 2;
    grid.append(bg);
    const all = state.tasks.filter((t) => t.assigned_to_id === m.id && !t.context);
    const pending = all.filter((t) => t.status !== "completada").length;
    const head = el("div", { class: "tl-member" },
      el("div", { class: "avatar", text: initials(m.name) }),
      el("div", { class: "member-info" },
        el("div", { class: "member-name", text: m.name + (m.id === meId() ? " (tú)" : "") }),
        m.team_name ? el("div", { class: "member-team", text: m.team_name }) : null,
        // En la vista de un miembro, los conteos de otros serían parciales: solo se muestran los propios.
        (isAdmin() || m.id === meId()) && el("div", { class: "member-stats" },
          el("span", { class: "stat stat-red", text: `${pending} pendientes` }),
          el("span", { class: "stat stat-green", text: `${all.length - pending} completadas` }))),
      state.assignable.includes(m.id)
        ? el("button", { class: "btn btn-small", title: `Asignar tarea a ${m.name}`, onclick: () => openDialog({ assignee: m.id }) }, "+")
        : null);
    head.style.gridRow = r + 2;
    grid.append(head);
  });

  // Tarjetas
  tasks.forEach((t, i) => {
    const card = taskCard(t, tasksById);
    card.style.gridColumn = i + 2;
    card.style.gridRow = rowIndex[t.assigned_to_id] + 2;
    grid.append(card);
  });

  const svg = document.createElementNS(SVG_NS, "svg");
  svg.classList.add("tl-links");
  grid.append(svg);
  timelineEl.append(grid);
  requestAnimationFrame(() => drawLinks(grid, svg, tasks));
}

function initials(name) {
  return name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
}

function taskCard(t, tasksById) {
  const mine = t.assigned_to_id === meId();
  const waiting = t.depends_on.map((id) => tasksById[id]).filter(Boolean);
  const card = el("article", {
    class: `task task-${t.status}` + (t.context ? " task-context" : "") + (t.blocked ? " task-blocked" : ""),
    "data-id": t.id,
    onmouseenter: () => highlight(t.id, true),
    onmouseleave: () => highlight(t.id, false),
  },
    el("div", { class: "task-head" },
      el("span", { class: "task-num", text: `#${t.id}` }),
      el("span", { class: `badge badge-${t.status}`, text: STATUS_LABEL[t.status] }),
      t.blocked ? el("span", { class: "badge badge-blocked", title: "Espera a que se completen las tareas previas", text: "🔒 Bloqueada" }) : null,
      t.context ? el("span", { class: "tag", text: "Contexto" }) : null,
      t.from_preset && !t.context ? el("span", { class: "tag", text: "Preestablecida" }) : null),
    el("h3", { class: "task-title", text: t.title }),
    t.description ? el("p", { class: "task-desc", text: t.description }) : null,
    waiting.length ? el("div", { class: "task-deps" }, el("span", { class: "muted", text: "Espera a:" }),
      ...waiting.map((d) => el("span", { class: `dep-chip dep-${d.status}`, title: d.title, text: `#${d.id} ${d.title}` }))) : null,
    t.mentions.length ? el("div", { class: "task-mentions" },
      ...t.mentions.map((m) => el("span", { class: "mention" + (m.id === meId() ? " mention-me" : ""), title: m.name, text: "@" + m.username }))) : null,
    el("div", { class: "task-meta", text: `Asignó ${t.created_by_name} · ${fmtDateTime(t.created_at)}` }),
  );
  if (t.context) return card;

  const actions = el("div", { class: "task-actions" });
  if (mine) {
    const lock = t.blocked ? { disabled: true, title: "Bloqueada hasta que se completen las tareas previas" } : {};
    if (t.status !== "en_proceso")
      actions.append(el("button", { class: "btn btn-small btn-amber", onclick: () => setStatus(t, "en_proceso"), ...lock }, "En proceso"));
    if (t.status !== "completada")
      actions.append(el("button", { class: "btn btn-small btn-green", onclick: () => setStatus(t, "completada"), ...lock }, "Completada"));
    if (t.status !== "pendiente")
      actions.append(el("button", { class: "btn btn-small btn-ghost", onclick: () => setStatus(t, "pendiente") }, "Reabrir"));
  }
  if (state.assignable.length)
    actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Crear una tarea que dependa de esta",
      onclick: () => openDialog({ dependsOn: t.id }) }, "→ Siguiente paso"));
  if (isAdmin() || t.created_by_id === meId())
    actions.append(el("button", { class: "btn btn-small btn-link", onclick: () => removeTask(t) }, "Eliminar"));
  if (actions.childNodes.length) card.append(actions);
  return card;
}

// Flechas de dependencia: de la tarea previa (izquierda) a la que depende de ella (derecha).
function drawLinks(grid, svg, tasks) {
  svg.setAttribute("width", grid.scrollWidth);
  svg.setAttribute("height", grid.scrollHeight);
  const defs = document.createElementNS(SVG_NS, "defs");
  for (const kind of ["done", "pending"]) {
    const marker = document.createElementNS(SVG_NS, "marker");
    marker.setAttribute("id", `arrow-${kind}`);
    marker.setAttribute("viewBox", "0 0 10 10");
    marker.setAttribute("refX", "9"); marker.setAttribute("refY", "5");
    marker.setAttribute("markerWidth", "7"); marker.setAttribute("markerHeight", "7");
    marker.setAttribute("orient", "auto-start-reverse");
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", "M0,0 L10,5 L0,10 z");
    p.setAttribute("class", `arrow-${kind}`);
    marker.append(p);
    defs.append(marker);
  }
  svg.append(defs);

  const cards = {};
  grid.querySelectorAll(".task").forEach((c) => (cards[c.dataset.id] = c));
  const statusOf = byId(tasks);
  for (const t of tasks) {
    for (const depId of t.depends_on) {
      const from = cards[depId], to = cards[t.id];
      if (!from || !to) continue;
      const x1 = from.offsetLeft + from.offsetWidth, y1 = from.offsetTop + Math.min(40, from.offsetHeight / 2);
      const x2 = to.offsetLeft, y2 = to.offsetTop + Math.min(40, to.offsetHeight / 2);
      const dx = Math.max(30, (x2 - x1) / 2);
      const kind = statusOf[depId].status === "completada" ? "done" : "pending";
      const path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2 - 2},${y2}`);
      path.setAttribute("class", `link link-${kind}`);
      path.setAttribute("marker-end", `url(#arrow-${kind})`);
      path.dataset.from = depId;
      path.dataset.to = t.id;
      svg.append(path);
    }
  }
}

// Al pasar el mouse por una tarea se resalta su proceso (antes y después).
function highlight(id, on) {
  const grid = timelineEl.querySelector(".tl-grid");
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

// ------------------------------------------------------------------ diálogo
function openDialog({ assignee, dependsOn } = {}) {
  if (!state.assignable.length) { toast("No tienes permiso para asignar tareas.", true); return; }
  form.reset();
  const members = byId(state.members);
  const options = state.assignable.map((id) => members[id]).filter(Boolean);
  assigneeSel.replaceChildren(...options.map((m) => el("option", {
    value: m.id, text: m.name + (m.id === meId() ? " (tú)" : "") + (m.team_name ? ` · ${m.team_name}` : "") })));
  assigneeSel.value = state.assignable.includes(assignee) ? assignee : (meId() && state.assignable.includes(meId()) ? meId() : options[0].id);
  document.getElementById("assignHint").textContent = isAdmin() ? "" :
    `Según la jerarquía de tu empresa puedes asignar a ${options.length === 1 ? "ti mismo" : options.length + " personas"}.`;

  presetSel.replaceChildren(el("option", { value: "", text: "— Elige una tarea —" }),
    ...state.presets.map((p) => el("option", { value: p.id, text: p.title })));
  const hasPresets = state.presets.length > 0;
  form.querySelector('input[value="preset"]').disabled = !hasPresets;
  form.elements.mode.value = hasPresets ? "preset" : "free";

  document.getElementById("mentionList").replaceChildren(...state.members
    .filter((m) => m.id !== meId())
    .map((m) => el("label", { class: "chip" }, el("input", { type: "checkbox", name: "mentions", value: m.id }), "@" + m.username)));

  renderDepList(dependsOn ? [dependsOn] : []);
  document.getElementById("depSearch").value = "";
  syncMode();
  dialog.showModal();
}

function renderDepList(checked = null) {
  const list = document.getElementById("depList");
  const keep = checked ?? [...list.querySelectorAll("input:checked")].map((i) => Number(i.value));
  const q = document.getElementById("depSearch").value.trim().toLowerCase();
  const members = byId(state.members);
  const items = state.tasks.slice().reverse()
    .filter((t) => keep.includes(t.id) || !q || `#${t.id} ${t.title}`.toLowerCase().includes(q))
    .map((t) => el("label", { class: "dep-option" },
      el("input", { type: "checkbox", name: "depends_on", value: t.id, checked: keep.includes(t.id) }),
      el("i", { class: `dot dot-${t.status}` }),
      el("span", { text: `#${t.id} ${t.title}` }),
      el("span", { class: "muted", text: members[t.assigned_to_id]?.name || "" })));
  list.replaceChildren(...(items.length ? items : [el("p", { class: "muted small", text: "No hay tareas previas." })]));
}

function syncMode() {
  const free = form.elements.mode.value === "free";
  document.getElementById("freeFields").hidden = !free;
  document.getElementById("presetFields").hidden = free;
  form.elements.title.required = free;
  presetSel.required = !free;
  const p = state.presets.find((x) => String(x.id) === presetSel.value);
  document.getElementById("presetHint").textContent = p && p.description ? p.description : "";
}

form.addEventListener("change", (e) => { if (e.target.name === "mode" || e.target === presetSel) syncMode(); });
document.getElementById("depSearch").addEventListener("input", () => renderDepList());
document.getElementById("cancelTask").addEventListener("click", () => dialog.close());
document.getElementById("newTaskBtn").addEventListener("click", () => openDialog());
showDone.addEventListener("change", render);
teamFilter.addEventListener("change", render);
let resizeT;
window.addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(render, 150); });

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const fd = new FormData(form);
  const body = {
    assigned_to: fd.get("assigned_to"),
    description: fd.get("description"),
    mentions: fd.getAll("mentions"),
    depends_on: fd.getAll("depends_on"),
  };
  if (fd.get("mode") === "free") body.title = fd.get("title"); else body.preset_id = fd.get("preset_id");
  try {
    await api("/api/tareas", { method: "POST", body });
    dialog.close();
    toast("Tarea asignada");
    await load();
    timelineEl.scrollLeft = timelineEl.scrollWidth; // la más reciente queda a la derecha
  } catch (e) { toast(e.message, true); }
});

load().then(() => { timelineEl.scrollLeft = timelineEl.scrollWidth; });
// Refresco periódico para ver tareas nuevas de otros miembros.
setInterval(() => { if (!dialog.open && !document.hidden) load(); }, 20000);
