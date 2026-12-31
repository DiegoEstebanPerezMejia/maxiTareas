// Diálogos del tablero: asignar tareas (una o varias), agregar un proceso preestablecido y editar.

// "Seleccionar todas / Quitar todas" para cualquier lista de casillas.
function selectAll(button, container, labels) {
  const boxes = () => [...container.querySelectorAll('input[type="checkbox"]')].filter((b) => !b.disabled && !b.closest("[hidden]"));
  const refresh = () => {
    const list = boxes();
    const all = list.length > 0 && list.every((b) => b.checked);
    button.textContent = all ? labels[1] : labels[0];
    button.disabled = list.length === 0;
  };
  button.title = "Marcar o desmarcar todos los elementos de la lista";
  button.addEventListener("click", () => {
    const list = boxes();
    const all = list.every((b) => b.checked);
    list.forEach((b) => (b.checked = !all));
    container.dispatchEvent(new Event("change", { bubbles: true }));
  });
  container.addEventListener("change", refresh);
  return refresh;
}

const checkedValues = (container) => [...container.querySelectorAll("input:checked")].map((i) => Number(i.value));

function memberChip(m, name, checked) {
  return el("label", { class: "chip", title: m.name },
    el("input", { type: "checkbox", name, value: m.id, checked }),
    m.display + (m.id === meId() ? " (tú)" : ""), m.team_name ? el("small", { text: m.team_name }) : null);
}

// Lista de tareas para "Depende de" con buscador; conserva las marcadas aunque no coincidan.
function renderTaskPicker(list, search, keep, allow = () => true) {
  const q = search.value.trim().toLowerCase();
  const items = state.tasks.slice().reverse()
    .filter(allow)
    .filter((t) => keep.includes(t.id) || !q || `#${t.id} ${t.title}`.toLowerCase().includes(q))
    .map((t) => el("label", { class: "dep-option" },
      el("input", { type: "checkbox", name: "depends_on", value: t.id, checked: keep.includes(t.id) }),
      el("i", { class: `dot dot-${t.status}`, title: statusLabel(t.status) }),
      el("span", { text: `#${t.id} ${t.title}` }),
      el("span", { class: "muted", text: personName(t.assigned_to_id) })));
  list.replaceChildren(...(items.length ? items : [el("p", { class: "muted small pad", text: "No hay tareas previas." })]));
  list.dispatchEvent(new Event("change", { bubbles: true }));
}

function mentionChips(list) {
  list.replaceChildren(...state.members.filter((m) => m.id !== meId()).map((m) =>
    el("label", { class: "chip", title: m.name }, el("input", { type: "checkbox", name: "mentions", value: m.id }), "@" + m.alias)));
  list.dispatchEvent(new Event("change", { bubbles: true }));
}

// "¿Tiene fecha de término?": casilla y calendario. Si la cuenta maestra la exige, no se puede quitar.
function dueField(box, value, required) {
  const min = value && value < state.company.today ? value : state.company.today;
  const date = el("input", { type: "date", class: "compact", min, value: value || null, "aria-label": "Fecha de término" });
  const has = el("input", { type: "checkbox", checked: required || !!value, disabled: required });
  const sync = () => { date.hidden = !has.checked; date.required = has.checked; };
  has.addEventListener("change", () => { sync(); if (has.checked) date.focus(); });
  sync();
  box.replaceChildren(el("label", { class: "toggle" }, has, required ? "Fecha de término (obligatoria)" : "Tiene fecha de término"), date);
  return () => has.checked && date.value ? date.value : null;
}

// Etiquetas para elegir; si no hay, se explica dónde se crean.
function tagPicker(box, chosen) {
  const ids = chosen.map((t) => t.id);
  box.replaceChildren(...(state.tags.length ? state.tags.map((t) => el("label", { class: "chip" }, el("input", { type: "checkbox", value: t.id, checked: ids.includes(t.id) }), tagChip(t)))
    : [el("p", { class: "muted small", text: isAdmin() ? "Crea etiquetas (p. ej. Prioridad alta) en Administrar → Etiquetas." : "La cuenta de la empresa aún no crea etiquetas." })]));
}

// ======================================================================= asignar tareas
let taskDue = () => null;
const taskTags = document.getElementById("taskTags");
const taskDialog = document.getElementById("taskDialog");
const taskForm = document.getElementById("taskForm");
const assigneeList = document.getElementById("assigneeList");
const presetList = document.getElementById("presetList");
const presetSearch = document.getElementById("presetSearch");
const mentionList = document.getElementById("mentionList");
const depList = document.getElementById("depList");
const depSearch = document.getElementById("depSearch");

const refreshAssigneeAll = selectAll(document.getElementById("assigneeAll"), assigneeList, ["Seleccionar todos", "Quitar todos"]);
const refreshPresetAll = selectAll(document.getElementById("presetAll"), presetList, ["Seleccionar todas", "Quitar todas"]);
selectAll(document.getElementById("mentionAll"), mentionList, ["Seleccionar todos", "Quitar todos"]);
selectAll(document.getElementById("depAll"), depList, ["Seleccionar todas", "Quitar todas"]);

function openTaskDialog({ assignee, dependsOn } = {}) {
  if (!state.assignable.length) { toast("No tienes permiso para asignar tareas.", true); return; }
  taskForm.reset();
  const options = state.assignable.map((id) => state.people[id]).filter(Boolean)
    .sort((a, b) => (b.id === meId()) - (a.id === meId()) || a.display.localeCompare(b.display));
  const preselect = state.assignable.includes(assignee) ? assignee
    : (meId() && state.assignable.includes(meId()) ? meId() : null);
  assigneeList.replaceChildren(...options.map((m) => memberChip(m, "assignees", m.id === preselect)));
  refreshAssigneeAll();

  // Atajos por equipo: marcan a todas las personas de ese equipo que puedes asignar.
  const teamQuick = document.getElementById("teamQuick");
  const teams = state.teams.filter((tm) => options.some((m) => m.team_id === tm.id));
  teamQuick.replaceChildren(...teams.map((tm) => el("button", { type: "button", class: "team-btn", title: `Marcar a todo el equipo ${tm.name}`, onclick: () => {
    assigneeList.querySelectorAll("input").forEach((i) => { if (state.people[i.value]?.team_id === tm.id) i.checked = true; });
    assigneeList.dispatchEvent(new Event("change", { bubbles: true }));
  } }, "+ " + tm.name)));

  document.getElementById("assignHint").textContent = isAdmin() ? "" :
    `Según la jerarquía de tu empresa puedes asignar a ${options.length === 1 ? "ti mismo" : options.length + " personas"}.`;

  presetSearch.value = "";
  renderPresetList([]);
  const hasPresets = state.presets.length > 0;
  taskForm.querySelector('input[value="preset"]').disabled = !hasPresets;
  taskForm.elements.mode.value = hasPresets ? "preset" : "free";
  taskDue = dueField(document.getElementById("taskDue"), null, state.company.require_due);
  tagPicker(taskTags, []);
  mentionChips(mentionList);
  depSearch.value = "";
  renderTaskPicker(depList, depSearch, dependsOn ? [dependsOn] : []);
  syncTaskMode();
  taskDialog.showModal();
}

function renderPresetList(keep) {
  const q = presetSearch.value.trim().toLowerCase();
  const items = state.presets
    .filter((p) => keep.includes(p.id) || !q || p.title.toLowerCase().includes(q))
    .map((p) => el("label", { class: "dep-option", title: p.description || p.title },
      el("input", { type: "checkbox", name: "preset_ids", value: p.id, checked: keep.includes(p.id) }),
      el("span", {}),
      el("span", { text: p.title }),
      el("span", { class: "muted", text: p.scope === "global" ? "global" : "" })));
  presetList.replaceChildren(...(items.length ? items : [el("p", { class: "muted small pad", text: "Sin resultados." })]));
  refreshPresetAll();
  updateTaskSummary();
}

function syncTaskMode() {
  const free = taskForm.elements.mode.value === "free";
  document.getElementById("freeFields").hidden = !free;
  document.getElementById("presetFields").hidden = free;
  updateTaskSummary();
}

function taskCount() {
  const people = checkedValues(assigneeList).length;
  const items = taskForm.elements.mode.value === "free"
    ? (taskForm.elements.title.value.trim() ? 1 : 0)
    : checkedValues(presetList).length;
  return { people, items, total: people * items };
}

function updateTaskSummary() {
  const { people, items, total } = taskCount();
  document.getElementById("taskSummary").textContent = !total ? ""
    : total === 1 ? "Se creará 1 tarea."
    : `Se crearán ${total} tareas (${items} × ${people} persona${people === 1 ? "" : "s"}).`;
}

taskForm.addEventListener("change", (e) => { if (e.target.name === "mode") syncTaskMode(); else updateTaskSummary(); });
taskForm.addEventListener("input", (e) => { if (e.target.name === "title") updateTaskSummary(); });
presetSearch.addEventListener("input", () => renderPresetList(checkedValues(presetList)));
depSearch.addEventListener("input", () => renderTaskPicker(depList, depSearch, checkedValues(depList)));

taskForm.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const { people, items } = taskCount();
  if (!people) { toast("Elige al menos a una persona.", true); return; }
  const free = taskForm.elements.mode.value === "free";
  if (!items) { toast(free ? "Escribe el título de la tarea." : "Elige al menos una tarea preestablecida.", true); return; }
  const body = {
    assignees: checkedValues(assigneeList),
    description: taskForm.elements.description.value,
    mentions: checkedValues(mentionList),
    depends_on: checkedValues(depList),
    due_on: taskDue(),
    tags: checkedValues(taskTags),
  };
  if (free) body.title = taskForm.elements.title.value; else body.preset_ids = checkedValues(presetList);
  try {
    const res = await api("/api/tareas", { method: "POST", body });
    taskDialog.close();
    toast(res.count === 1 ? "Tarea asignada" : `${res.count} tareas asignadas`);
    await load();
    if (view === "tiempo") timelineEl.scrollLeft = timelineEl.scrollWidth; // lo más reciente queda a la derecha
  } catch (e) { toast(e.message, true); }
});

// ======================================================================= agregar proceso
const processDialog = document.getElementById("processDialog");
const processForm = document.getElementById("processForm");
const tplSelect = document.getElementById("tplSelect");
const stepRows = document.getElementById("stepRows");
const bulkAssignee = document.getElementById("bulkAssignee");
const procMentionList = document.getElementById("procMentionList");
const procDepList = document.getElementById("procDepList");
const procDepSearch = document.getElementById("procDepSearch");
selectAll(document.getElementById("procMentionAll"), procMentionList, ["Seleccionar todos", "Quitar todos"]);
selectAll(document.getElementById("procDepAll"), procDepList, ["Seleccionar todas", "Quitar todas"]);

function assignableOptions() {
  return state.assignable.map((id) => state.people[id]).filter(Boolean)
    .sort((a, b) => (b.id === meId()) - (a.id === meId()) || a.display.localeCompare(b.display));
}

function openProcessDialog(templateId) {
  if (!state.templates.length) { toast("Tu empresa aún no tiene procesos preestablecidos.", true); return; }
  processForm.reset();
  tplSelect.replaceChildren(...state.templates.map((t) =>
    el("option", { value: t.id, text: `${t.name} (${t.steps.length} pasos, ${t.stages} etapa${t.stages === 1 ? "" : "s"})` })));
  if (state.templates.some((t) => t.id === templateId)) tplSelect.value = templateId;
  bulkAssignee.replaceChildren(el("option", { value: "", text: "— elegir —" }),
    ...assignableOptions().map((m) => el("option", { value: m.id, text: m.display + (m.id === meId() ? " (tú)" : "") })));
  mentionChips(procMentionList);
  const bulk = document.getElementById("bulkDue");
  bulk.min = state.company.today;
  bulk.value = "";
  procDepSearch.value = "";
  renderTaskPicker(procDepList, procDepSearch, []);
  renderSteps();
  processDialog.showModal();
}

// Fecha de hoy + N días, según el plazo del paso.
function dayPlus(days) {
  if (days === null || days === undefined) return null;
  const d = new Date(`${state.company.today}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

function renderSteps() {
  const tpl = state.templates.find((t) => String(t.id) === tplSelect.value);
  if (!tpl) return;
  document.getElementById("tplDesc").textContent = tpl.description || "";
  document.getElementById("procName").value = tpl.name;
  const options = assignableOptions();
  let stage = 0;
  stepRows.replaceChildren(...tpl.steps.map((s) => {
    if (!s.parallel) stage += 1;
    const preferred = options.some((m) => m.id === s.default_assignee_id) ? s.default_assignee_id
      : (options.some((m) => m.id === meId()) ? meId() : options[0]?.id);
    const unavailable = s.default_assignee_id && s.default_assignee_id !== preferred;
    const select = el("select", { "data-step": s.id, "aria-label": `Responsable de ${s.title}` },
      ...options.map((m) => el("option", { value: m.id, text: m.display + (m.id === meId() ? " (tú)" : ""), selected: m.id === preferred })));
    const first = s.position === tpl.steps[0].position;
    return el("div", { class: "step-row" },
      el("span", { class: "stage-badge", text: `Etapa ${stage}${s.parallel ? " ∥" : ""}`, title: s.parallel ? "En paralelo con el paso anterior" : "" }),
      el("div", {}, el("strong", { text: s.title }),
        s.description ? el("div", { class: "muted small", text: s.description }) : null,
        unavailable ? el("div", { class: "warn", text: `Responsable sugerido: ${personName(s.default_assignee_id)} (no puedes asignarle)` }) : null,
        first ? null : el("label", { class: "par", title: "Si lo desmarcas, este paso no depende de la etapa anterior y puede empezar de inmediato" },
          el("input", { type: "checkbox", "data-wait": s.id, checked: s.requires_previous }), "Espera al paso anterior")),
      select, el("input", { type: "date", "data-due": s.id, min: state.company.today, required: state.company.require_due, value: dayPlus(s.due_days),
        "aria-label": `Fecha de término de ${s.title}`, "data-tip": state.company.require_due ? "Fecha de término (obligatoria)" : "Fecha de término (opcional)" }));
  }));
  updateProcSummary();
}

function updateProcSummary() {
  const tpl = state.templates.find((t) => String(t.id) === tplSelect.value);
  document.getElementById("procSummary").textContent = tpl
    ? `Se crearán ${tpl.steps.length} tareas ligadas en ${tpl.stages} etapa${tpl.stages === 1 ? "" : "s"}.` : "";
}

tplSelect.addEventListener("change", renderSteps);
bulkAssignee.addEventListener("change", () => {
  if (!bulkAssignee.value) return;
  stepRows.querySelectorAll("select").forEach((s) => (s.value = bulkAssignee.value));
});
document.getElementById("bulkDue").addEventListener("change", (e) => stepRows.querySelectorAll("input[data-due]").forEach((i) => (i.value = e.target.value)));
procDepSearch.addEventListener("input", () => renderTaskPicker(procDepList, procDepSearch, checkedValues(procDepList)));

processForm.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const assignees = {};
  stepRows.querySelectorAll("select").forEach((s) => (assignees[s.dataset.step] = Number(s.value)));
  const waits = {};
  stepRows.querySelectorAll("input[data-wait]").forEach((c) => (waits[c.dataset.wait] = c.checked));
  try {
    const res = await api("/api/procesos", { method: "POST", body: {
      template_id: Number(tplSelect.value),
      name: document.getElementById("procName").value,
      assignees,
      waits,
      due_dates: Object.fromEntries([...stepRows.querySelectorAll("input[data-due]")].map((i) => [i.dataset.due, i.value])),
      mentions: checkedValues(procMentionList),
      depends_on: checkedValues(procDepList),
    } });
    processDialog.close();
    toast(`Proceso agregado: ${res.created.length} tareas`);
    await load();
    focusProcess(`p${res.process.id}`);
  } catch (e) { toast(e.message, true); }
});

// ======================================================================= editar tarea
const editDialog = document.getElementById("editDialog");
const editForm = document.getElementById("editForm");
let editing = null;
let editDue = () => null;
const editTags = document.getElementById("editTags");
const editDepList = document.getElementById("editDepList");
const editDepSearch = document.getElementById("editDepSearch");
selectAll(document.getElementById("editDepAll"), editDepList, ["Seleccionar todas", "Quitar todas"]);
// Solo tareas asignadas antes que la que se edita (así no se forman ciclos).
const editDepAllowed = (t) => editing && t.id < editing.id;
editDepSearch.addEventListener("input", () => renderTaskPicker(editDepList, editDepSearch, checkedValues(editDepList), editDepAllowed));

function openEditDialog(t) {
  editing = t;
  editForm.reset();
  document.getElementById("editNum").textContent = `#${t.id}`;
  editForm.elements.title.value = t.title;
  editForm.elements.description.value = t.description;
  const options = assignableOptions();
  if (!options.some((m) => m.id === t.assigned_to_id)) {
    options.unshift({ id: t.assigned_to_id, display: personName(t.assigned_to_id) + " (actual)" });
  }
  document.getElementById("editAssignee").replaceChildren(...options.map((m) =>
    el("option", { value: m.id, text: m.display + (m.id === meId() ? " (tú)" : ""), selected: m.id === t.assigned_to_id })));
  editDue = dueField(document.getElementById("editDue"), t.due_on, state.company.require_due && !!t.due_on);
  tagPicker(editTags, t.tags);
  editDepSearch.value = "";
  renderTaskPicker(editDepList, editDepSearch, t.depends_on.slice(), editDepAllowed);
  document.getElementById("editHint").textContent =
    `Si cambias a la persona y la tarea estaba en “${statusLabel("en_proceso")}”, regresa a “${statusLabel("pendiente")}”.`;
  editDialog.showModal();
}

editForm.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = { title: editForm.elements.title.value, description: editForm.elements.description.value };
  const assignee = Number(editForm.elements.assigned_to.value);
  if (assignee !== editing.assigned_to_id) body.assigned_to = assignee;
  if (editDue() !== editing.due_on) body.due_on = editDue();
  const tags = checkedValues(editTags);
  if (tags.slice().sort().join() !== editing.tags.map((x) => x.id).sort().join()) body.tags = tags;
  const deps = checkedValues(editDepList).sort((a, b) => a - b);
  if (deps.join() !== editing.depends_on.slice().sort((a, b) => a - b).join()) body.depends_on = deps;
  try {
    await api(`/api/tareas/${editing.id}`, { method: "PATCH", body });
    editDialog.close();
    toast("Tarea actualizada");
    await load();
  } catch (e) { toast(e.message, true); }
});

// ======================================================================= detalle y nota
const detailDialog = document.getElementById("detailDialog");
const detailBody = document.getElementById("detailBody");

let detailId = null;
const noteDrafts = new Map(); // lo escrito sin guardar no se pierde si la tarea se actualiza
// Si el detalle sigue abierto tras recargar (p. ej. al cambiar el estado), se muestra actualizado.
function refreshDetail() {
  if (detailDialog.open && detailId && state.taskById[detailId]) openDetail(state.taskById[detailId]);
  else if (detailDialog.open) detailDialog.close();
}

function openDetail(t, { focusNote = false } = {}) {
  detailId = t.id;
  const mine = t.assigned_to_id === meId() && !t.context;
  const proc = t.process_id ? state.processById[t.process_id] : null;
  const person = state.people[t.assigned_to_id];
  const chips = (ids) => ids.map((id) => state.taskById[id]).filter(Boolean).map((d) =>
    el("button", { class: `dep-chip dep-${d.status}`, title: `Ver la tarea ${d.title} (${statusLabel(d.status)})`,
      onclick: () => openDetail(d) }, `#${d.id} ${d.title}`));
  const waiting = chips(t.depends_on), after = chips(t.dependents);
  const fmt = (iso) => iso ? new Date(iso).toLocaleString("es-MX", { dateStyle: "medium", timeStyle: "short" }) : "—";

  // Notas de quien asignó y de quien la realiza, juntas y en orden.
  const ROLE = { asigna: "Asignó la tarea", realiza: "La realiza", empresa: "Empresa", otro: "" };
  const notes = t.notes.map((n) => el("li", { class: `note-item note-${n.role}` },
    el("div", { class: "note-head" }, avatar(state.people[n.by_id] || { display: n.by }, "avatar-xs"), el("strong", { text: n.by }),
      ROLE[n.role] && n.by !== ROLE[n.role] ? el("span", { class: "tag", text: ROLE[n.role] }) : null, el("span", { class: "muted small", text: fmt(n.at) }),
      isAdmin() || n.by_id === meId() ? el("button", { class: "btn btn-xs btn-link", title: "Eliminar esta nota", "aria-label": "Eliminar esta nota", onclick: () => removeNote(t, n) }, "✕") : null),
    el("p", { class: "detail-text", text: n.text })));
  const area = el("textarea", { rows: 3, maxlength: 4000, "aria-label": "Nueva nota", placeholder: mine ? "Escribe una nota sobre tu avance…" : "Escribe una nota para quien realiza la tarea…",
    oninput: (e) => noteDrafts.set(t.id, e.target.value) });
  area.value = noteDrafts.get(t.id) || "";
  const noteBlock = el("div", { class: "field" },
    notes.length ? el("ul", { class: "note-list" }, ...notes) : el("p", { class: "muted small", text: t.context ? "No disponible (tarea de contexto)." : "Aún no hay notas." }),
    t.can_note ? [area, el("div", { class: "toolbar-group" },
      el("button", { class: "btn btn-primary btn-small", title: "Agregar la nota; la verán quien asignó la tarea y quien la realiza", onclick: () => addNote(t, area.value) }, "Agregar nota"),
      mine && t.needs_review && ["revision", "completada"].includes(t.status) ? el("span", { class: "muted small", text: "Se avisará a quien revisa." }) : null)] : null);
  if (focusNote && t.can_note) setTimeout(() => { area.focus(); area.scrollIntoView({ block: "center" }); }, 50);

  const actions = el("div", { class: "task-actions" }, ...reviewButtons(t, "btn-small"));
  if (t.can_review && t.status === "completada" && !t.note_changed)
    actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Reabrir esta tarea aprobada para que se corrija", onclick: () => openReject(t) }, "Devolver para corregir"));
  if (mine) actions.append(...statusButtons(t, "btn-small"));
  if (canEdit(t)) actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Cambiar nombre, detalles, responsable o dependencias", onclick: () => { detailDialog.close(); openEditDialog(t); } }, "Editar"));
  if (proc && proc.order && !t.context)
    actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Ver los productos y cantidades del pedido", onclick: () => openOrder(proc.order.id) }, `Ver pedido #${proc.order.folio}`));
  if (inTimeline(t)) actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Ir a esta tarea en la línea de tiempo", onclick: () => { detailDialog.close(); focusTask(t.id); } }, "Ver en la línea de tiempo"));

  detailBody.replaceChildren(...[
    el("div", { class: "detail-head" },
      el("div", { class: "task-head" },
        el("span", { class: "task-num", text: `#${t.id}` }),
        el("span", { class: `badge badge-${t.status}`, text: statusLabel(t.status) }),
        overdueBadge(t), changedTag(t),
        t.blocked ? el("span", { class: "badge badge-blocked", text: "🔒 Bloqueada" }) : null,
        t.context ? el("span", { class: "tag", text: "Contexto" }) : null),
      el("button", { class: "btn btn-small btn-ghost", title: "Cerrar el detalle", onclick: () => detailDialog.close() }, "Cerrar")),
    el("h2", { class: "detail-title", text: t.title }),
    tagRow(t),
    el("dl", { class: "detail-meta" },
      el("dt", { text: "Responsable" }), el("dd", { text: person ? `${person.display} (${person.name})` : personName(t.assigned_to_id) }),
      el("dt", { text: "Asignó" }), el("dd", { text: `${t.created_by_name} · ${fmt(t.created_at)}` }),
      t.context ? null : el("dt", { text: "Fecha de término" }), t.context ? null : el("dd", { class: t.late ? "due-late" : "", text: t.due_on ? dueText(t) : "Sin fecha" }),
      proc ? el("dt", { text: "Proceso" }) : null, proc ? el("dd", { text: proc.name }) : null,
      t.completed_at ? el("dt", { text: statusLabel("completada") }) : null, t.completed_at ? el("dd", { text: fmt(t.completed_at) }) : null),
    el("section", { class: "detail-section" }, el("h3", { text: "Descripción" }),
      t.description ? el("p", { class: "detail-text", text: t.description }) : el("p", { class: "muted small", text: "Sin descripción." })),
    el("section", { class: "detail-section detail-note" }, el("h3", { text: `Notas${t.notes.length ? ` (${t.notes.length})` : ""}` }), noteBlock),
    t.reviews.length ? el("section", { class: "detail-section" }, el("h3", { text: "Revisiones" }),
      el("ul", { class: "review-log" }, ...t.reviews.slice().reverse().map((r) => el("li", { class: `log-${r.kind}` },
        el("strong", { text: { enviada: "Enviada a revisión", aprobada: "Aprobada", devuelta: "No pasó la revisión", terminada: "Completada" }[r.kind] }),
        el("span", { class: "muted", text: ` · ${r.by} · ${fmt(r.at)}` }),
        r.comment ? el("p", { class: "detail-text", text: r.comment }) : null)))) : null,
    waiting.length ? el("section", { class: "detail-section" }, el("h3", { text: "Espera a" }), el("div", { class: "task-deps" }, ...waiting)) : null,
    after.length ? el("section", { class: "detail-section" }, el("h3", { text: "La esperan" }), el("div", { class: "task-deps" }, ...after)) : null,
    t.mentions.length ? el("section", { class: "detail-section" }, el("h3", { text: "Mencionados" }),
      el("div", { class: "task-mentions" }, ...t.mentions.map((m) => el("span", { class: "mention", title: m.name, text: "@" + m.alias })))) : null,
    actions].filter(Boolean));  // replaceChildren convertiría null en texto
  if (!detailDialog.open) detailDialog.showModal();
}

// ---- elegir qué procesos se ven
const filterDialog = document.getElementById("filterDialog");
const filterList = document.getElementById("filterList");
const filterSearch = document.getElementById("filterSearch");
const refreshFilterAll = selectAll(document.getElementById("filterAll"), filterList, ["Seleccionar todos", "Quitar todos"]);

function renderFilterList(checked) {
  const q = filterSearch.value.trim().toLowerCase();
  const options = [{ id: 0, name: "Tareas sin proceso" }, ...state.processes.slice().sort((a, b) => b.created_at.localeCompare(a.created_at))];
  filterList.replaceChildren(...options.map((p) => el("label", { class: "dep-option", hidden: !!q && !p.name.toLowerCase().includes(q) },
    el("input", { type: "checkbox", value: p.id, checked: checked.has(p.id) }), el("span", {}), el("span", { text: p.name }),
    el("span", { class: "muted", text: p.id ? fmtDateTime(p.created_at) : "" }))));
  refreshFilterAll();
}
document.getElementById("filterProcesses").addEventListener("click", () => {
  filterSearch.value = "";
  renderFilterList(processFilter || new Set([0, ...state.processes.map((p) => p.id)]));
  filterDialog.showModal();
});
filterSearch.addEventListener("input", () => renderFilterList(new Set(checkedValues(filterList))));
document.getElementById("filterForm").addEventListener("submit", () => {
  const chosen = checkedValues(filterList);
  processFilter = chosen.length === state.processes.length + 1 ? null : new Set(chosen);
  render();
});
document.getElementById("filterClear").addEventListener("click", () => { processFilter = null; filterDialog.close(); render(); });

// ---- devolver una tarea con comentario
const rejectDialog = document.getElementById("rejectDialog");
const rejectComment = document.getElementById("rejectComment");
let rejecting = null;
function openReject(t) {
  rejecting = t;
  rejectComment.value = "";
  document.getElementById("rejectTask").textContent = `#${t.id} ${t.title} · ${personName(t.assigned_to_id)}`;
  rejectDialog.showModal();
}
document.getElementById("rejectForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (await sendReview(rejecting, false, rejectComment.value)) rejectDialog.close();
});

async function addNote(t, text) {
  if (!text.trim()) { toast("Escribe la nota.", true); return; }
  try {
    await api(`/api/tareas/${t.id}/notas`, { method: "POST", body: { text } });
    noteDrafts.delete(t.id);
    toast("Nota agregada");
    await load();
  } catch (e) { toast(e.message, true); }
}

async function removeNote(t, n) {
  if (!confirm("¿Eliminar esta nota? No se puede deshacer.")) return;
  try {
    await api(`/api/tareas/${t.id}/notas/${n.id}`, { method: "DELETE" });
    await load();
  } catch (e) { toast(e.message, true); }
}

// ---- terminar o aprobar, con comentario opcional
const finishDialog = document.getElementById("finishDialog");
const finishComment = document.getElementById("finishComment");
let finishing = null;
function openFinish(t, action) {
  finishing = { t, action };
  const text = { aprobar: ["Aprobar la tarea", "Aprobar"], revision: ["Enviar a revisión", "Enviar a revisión"], completada: ["Completar la tarea", "Completar"] }[action];
  document.getElementById("finishTitle").textContent = text[0];
  document.getElementById("finishTask").textContent = `#${t.id} ${t.title}`;
  document.getElementById("finishOk").textContent = text[1];
  document.getElementById("finishOk").className = `btn btn-st-${action === "revision" ? "revision" : "completada"}`;
  finishComment.value = "";
  finishDialog.showModal();
}
document.getElementById("finishForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const { t, action } = finishing;
  const done = action === "aprobar" ? await sendReview(t, true, finishComment.value) : await setStatus(t, action, finishComment.value);
  if (done) finishDialog.close();
});

// ======================================================================= inicio
document.querySelectorAll("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));
document.getElementById("newTaskBtn").addEventListener("click", () => openTaskDialog());
document.getElementById("newProcessBtn").addEventListener("click", () => openProcessDialog());

load().then(() => {
  if (!state) return;
  // /tablero?proceso=ID abre directamente el diálogo con esa plantilla (enlace desde Administración).
  const tpl = Number(new URLSearchParams(location.search).get("proceso"));
  if (tpl) {
    history.replaceState(null, "", location.pathname + location.hash);
    openProcessDialog(tpl);
  }
  if (view === "tiempo") timelineEl.scrollLeft = timelineEl.scrollWidth;
});
