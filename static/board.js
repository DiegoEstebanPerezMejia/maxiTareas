// Tablero: miembros en vertical y, junto a cada uno, sus tareas.
const STATUS_LABEL = { pendiente: "Pendiente", en_proceso: "En proceso", completada: "Completada" };
let state = { me: null, members: [], presets: [] };

const boardEl = document.getElementById("board");
const showDone = document.getElementById("showDone");
const dialog = document.getElementById("taskDialog");
const form = document.getElementById("taskForm");
const assigneeSel = document.getElementById("assignee");
const presetSel = document.getElementById("presetSelect");

async function load() {
  try {
    state = await api("/api/tablero");
    render();
  } catch (e) { toast(e.message, true); }
}

function render() {
  boardEl.replaceChildren();
  if (!state.members.length) {
    boardEl.append(el("p", { class: "muted", text: "No hay miembros activos." }));
    return;
  }
  for (const m of state.members) boardEl.append(memberRow(m));
}

function memberRow(m) {
  const isMe = m.id === state.me.id;
  const tasks = m.tasks.filter((t) => showDone.checked || t.status !== "completada");
  const pending = m.tasks.filter((t) => t.status !== "completada").length;
  const done = m.tasks.length - pending;

  const initials = m.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  const side = el("div", { class: "member" },
    el("div", { class: "avatar", text: initials }),
    el("div", { class: "member-info" },
      el("div", { class: "member-name", text: m.name + (isMe ? " (tú)" : "") }),
      el("div", { class: "member-stats" },
        el("span", { class: "stat stat-red", text: `${pending} pendientes` }),
        el("span", { class: "stat stat-green", text: `${done} completadas` })),
    ),
    el("button", { class: "btn btn-small", title: `Asignar tarea a ${m.name}`, onclick: () => openDialog(m.id) }, "+"),
  );

  const list = el("div", { class: "tasks" });
  if (!tasks.length) list.append(el("div", { class: "empty", text: "Sin tareas" }));
  for (const t of tasks) list.append(taskCard(t, isMe));

  return el("div", { class: "row" + (isMe ? " row-me" : "") }, side, list);
}

function taskCard(t, isMine) {
  const card = el("article", { class: `task task-${t.status}` },
    el("div", { class: "task-head" },
      el("span", { class: `badge badge-${t.status}`, text: STATUS_LABEL[t.status] }),
      t.from_preset ? el("span", { class: "tag", text: "Preestablecida" }) : null,
    ),
    el("h3", { class: "task-title", text: t.title }),
    t.description ? el("p", { class: "task-desc", text: t.description }) : null,
    el("div", { class: "task-meta", text: `Asignada por ${t.created_by_name} · ${fmtDate(t.created_at)}` }),
  );

  const actions = el("div", { class: "task-actions" });
  if (isMine) {
    // Solo la persona asignada cambia el estado de su tarea.
    if (t.status !== "en_proceso")
      actions.append(el("button", { class: "btn btn-small btn-amber", onclick: () => setStatus(t, "en_proceso") }, "En proceso"));
    if (t.status !== "completada")
      actions.append(el("button", { class: "btn btn-small btn-green", onclick: () => setStatus(t, "completada") }, "Completada"));
    if (t.status !== "pendiente")
      actions.append(el("button", { class: "btn btn-small btn-ghost", onclick: () => setStatus(t, "pendiente") }, "Reabrir"));
  }
  if (isMine || t.created_by_id === state.me.id)
    actions.append(el("button", { class: "btn btn-small btn-link", onclick: () => removeTask(t) }, "Eliminar"));
  if (actions.childNodes.length) card.append(actions);
  return card;
}

function fmtDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("es-MX", { day: "numeric", month: "short" });
}

async function setStatus(t, status) {
  try {
    await api(`/api/tareas/${t.id}`, { method: "PATCH", body: { status } });
    await load();
  } catch (e) { toast(e.message, true); }
}

async function removeTask(t) {
  if (!confirm(`¿Eliminar la tarea "${t.title}"?`)) return;
  try {
    await api(`/api/tareas/${t.id}`, { method: "DELETE" });
    await load();
    toast("Tarea eliminada");
  } catch (e) { toast(e.message, true); }
}

// ---- Diálogo de asignación
function openDialog(memberId) {
  form.reset();
  assigneeSel.replaceChildren(...state.members.map((m) =>
    el("option", { value: m.id, text: m.name + (m.id === state.me.id ? " (tú)" : "") })));
  assigneeSel.value = memberId || state.members[0]?.id;

  presetSel.replaceChildren(el("option", { value: "", text: "— Elige una tarea —" }),
    ...state.presets.map((p) => el("option", { value: p.id, text: p.title })));
  const hasPresets = state.presets.length > 0;
  form.querySelector('input[value="preset"]').disabled = !hasPresets;
  form.elements.mode.value = hasPresets ? "preset" : "free";
  syncMode();
  dialog.showModal();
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

form.addEventListener("change", syncMode);
document.getElementById("cancelTask").addEventListener("click", () => dialog.close());
document.getElementById("newTaskBtn").addEventListener("click", () => openDialog());
showDone.addEventListener("change", render);

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = formData(form);
  const body = { assigned_to: d.assigned_to, description: d.description };
  if (d.mode === "free") body.title = d.title; else body.preset_id = d.preset_id;
  try {
    await api("/api/tareas", { method: "POST", body });
    dialog.close();
    toast("Tarea asignada");
    await load();
  } catch (e) { toast(e.message, true); }
});

load();
// Refresco periódico para ver tareas que asignan otros miembros.
setInterval(() => { if (!dialog.open && !document.hidden) load(); }, 20000);
