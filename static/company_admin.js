// Administración de la empresa: reglas, equipos, miembros con jerarquía, organigrama y preestablecidas.
let members = [];
let teams = [];

async function loadAll() {
  [members, teams] = await Promise.all([api("/api/empresa/miembros"), api("/api/empresa/equipos")]);
  renderTeams();
  renderMembers();
  renderOrg();
  fillAddFormSelects();
}

// ---------------------------------------------------------------- reglas
const allowPeers = document.getElementById("allowPeers");
api("/api/empresa/config").then((c) => {
  allowPeers.checked = c.allow_peer_assign;
  renderStatusEditor(c.statuses);
}).catch((e) => toast(e.message, true));
allowPeers.addEventListener("change", async () => {
  try {
    await api("/api/empresa/config", { method: "PATCH", body: { allow_peer_assign: allowPeers.checked } });
    toast("Regla actualizada");
    await loadAll();
  } catch (e) { toast(e.message, true); allowPeers.checked = !allowPeers.checked; }
});

// ---------------------------------------------------------------- equipos
function renderTeams() {
  const list = document.getElementById("teamList");
  list.replaceChildren(...teams.map((t) => {
    const count = members.filter((m) => m.team_id === t.id).length;
    return el("li", {},
      el("div", {}, el("strong", { text: t.name }), el("span", { class: "muted", text: ` — ${count} miembro${count === 1 ? "" : "s"}` })),
      el("button", { class: "btn btn-small btn-link", title: "Borrar el equipo; sus miembros se conservan", onclick: () => delTeam(t) }, "Eliminar"));
  }));
  if (!teams.length) list.append(el("li", { class: "muted", text: "Aún no hay equipos." }));
}

async function delTeam(t) {
  if (!confirm(`¿Eliminar el equipo "${t.name}"? Sus miembros quedarán sin equipo (no se borran).`)) return;
  try { await api(`/api/empresa/equipos/${t.id}`, { method: "DELETE" }); await loadAll(); }
  catch (e) { toast(e.message, true); }
}

document.getElementById("teamForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api("/api/empresa/equipos", { method: "POST", body: formData(ev.target) });
    ev.target.reset(); await loadAll();
  } catch (e) { toast(e.message, true); }
});

// ---------------------------------------------------------------- miembros
function teamOptions(selected) {
  return [el("option", { value: "", text: "Sin equipo" }),
    ...teams.map((t) => el("option", { value: t.id, text: t.name, selected: t.id === selected }))];
}

function descendantsOf(id) {
  const out = new Set(), stack = [id];
  while (stack.length) {
    const cur = stack.pop();
    for (const m of members) if (m.manager_id === cur && !out.has(m.id)) { out.add(m.id); stack.push(m.id); }
  }
  return out;
}

function managerOptions(member) {
  // No se puede elegir como jefe a uno mismo ni a alguien que depende de uno (evita ciclos).
  const blocked = member ? new Set([member.id, ...descendantsOf(member.id)]) : new Set();
  return [el("option", { value: "", text: "Sin jefe (nivel superior)" }),
    ...members.filter((m) => !blocked.has(m.id)).map((m) =>
      el("option", { value: m.id, text: `${m.display} (${m.name})` + (m.active ? "" : " (inactivo)"), selected: member && m.id === member.manager_id }))];
}

function fillAddFormSelects() {
  const f = document.getElementById("memberForm");
  f.querySelector(".team-select").replaceChildren(...teamOptions(null));
  f.querySelector(".manager-select").replaceChildren(...managerOptions(null));
}

function renderMembers() {
  const rows = document.getElementById("memberRows");
  const names = Object.fromEntries(members.map((m) => [m.id, m.display]));
  rows.replaceChildren(...members.map((m) => {
    const targets = m.can_assign_to.map((id) => names[id]);
    const icon = el("button", { class: "icon-btn", title: "Cambiar el color de su icono", "aria-label": `Color del icono de ${m.name}`,
      onclick: () => openPalette(icon, m.color, (color) => update(m, { color }), { none: "Color original" }) }, avatar(m, "avatar-sm"));
    return el("tr", { class: m.active ? "" : "row-inactive" },
      el("td", {}, el("div", { class: "member-cell" }, icon, el("strong", { text: m.name })),
        el("div", { class: "alias-edit" }, el("span", { class: "muted", text: "@" }),
          el("input", { class: "inline-input", value: m.alias, maxlength: 30, "aria-label": `Alias de ${m.name}`,
            onchange: (e) => update(m, { alias: e.target.value }) }))),
      el("td", {}, el("input", { class: "inline-input", value: m.username, maxlength: 80, autocapitalize: "none",
        "aria-label": `Usuario de ${m.name}`, onchange: (e) => update(m, { username: e.target.value }) })),
      el("td", { class: "center" }, m.pending
        ? el("span", { class: "pending-count", title: "Tareas sin completar", text: String(m.pending) })
        : el("span", { class: "muted", text: "0" })),
      el("td", {}, el("select", { class: "compact", onchange: (e) => update(m, { team_id: e.target.value || null }) }, ...teamOptions(m.team_id))),
      el("td", {}, el("select", { class: "compact", onchange: (e) => update(m, { manager_id: e.target.value || null }) }, ...managerOptions(m))),
      el("td", { class: "center" }, el("input", { type: "checkbox", checked: m.can_assign_all,
        onchange: (e) => update(m, { can_assign_all: e.target.checked }) })),
      el("td", { class: "small" }, m.can_assign_all ? el("span", { class: "tag", text: "Toda la empresa" })
        : targets.length ? el("span", { title: targets.join(", "), text: `Sí mismo + ${targets.length}: ${targets.slice(0, 3).join(", ")}${targets.length > 3 ? "…" : ""}` })
        : el("span", { class: "muted", text: "Solo a sí mismo" })),
      el("td", {}, el("span", { class: `pill ${m.active ? "pill-on" : "pill-off"}`, text: m.active ? "Activo" : "Sin acceso" })),
      el("td", { class: "actions" },
        el("button", { class: "btn btn-small " + (m.active ? "btn-red" : "btn-green"), title: m.active ? "Impedir que entre al sistema" : "Permitir que vuelva a entrar", onclick: () => update(m, { active: !m.active }) },
          m.active ? "Quitar acceso" : "Dar acceso"),
        el("button", { class: "btn btn-small btn-ghost", title: "Poner una contraseña nueva", onclick: () => resetPwd(m) }, "Contraseña"),
        el("button", { class: "btn btn-small btn-ghost", disabled: !m.pending,
          title: m.pending ? "Pasar sus tareas pendientes a otra persona" : "No tiene tareas pendientes",
          onclick: () => openTransfer(m) }, "Transferir pendientes")));
  }));
  if (!members.length) rows.append(el("tr", {}, el("td", { colspan: 9, class: "muted", text: "Aún no hay miembros." })));
}

async function update(m, body) {
  try {
    await api(`/api/empresa/miembros/${m.id}`, { method: "PATCH", body });
    await loadAll();
  } catch (e) { toast(e.message, true); await loadAll(); }
}

async function resetPwd(m) {
  const pwd = prompt(`Nueva contraseña para ${m.display} (mín. 6 caracteres):`);
  if (!pwd) return;
  try {
    await api(`/api/empresa/miembros/${m.id}`, { method: "PATCH", body: { password: pwd } });
    toast("Contraseña actualizada");
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- transferir pendientes
let transferFrom = null;
const transferDialog = document.getElementById("transferDialog");

function openTransfer(m) {
  transferFrom = m;
  const n = m.pending;
  const options = members.filter((x) => x.active && x.id !== m.id);
  if (!options.length) { toast("No hay otro miembro activo que pueda recibir las tareas.", true); return; }
  document.getElementById("transferInfo").replaceChildren(
    el("strong", { text: `${m.display} (${m.name})` }),
    ` tiene ${n} tarea${n === 1 ? "" : "s"} sin completar. Elige quién las recibirá.`);
  document.getElementById("transferTo").replaceChildren(el("option", { value: "", text: "— Elige a una persona —" }),
    ...options.map((x) => el("option", { value: x.id, text: `${x.display} (${x.name})${x.team_name ? " · " + x.team_name : ""}` })));
  const deactivate = document.getElementById("transferDeactivate");
  deactivate.checked = m.active;
  deactivate.disabled = !m.active;
  document.getElementById("transferDeactivateLabel").textContent = m.active
    ? `Quitarle el acceso a ${m.display} después` : `${m.display} ya no tiene acceso`;
  transferDialog.showModal();
}

document.getElementById("transferForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const to = Number(document.getElementById("transferTo").value);
  if (!to) { toast("Elige quién recibirá las tareas.", true); return; }
  try {
    const r = await api(`/api/empresa/miembros/${transferFrom.id}/transferir`, { method: "POST",
      body: { to, deactivate: document.getElementById("transferDeactivate").checked } });
    transferDialog.close();
    toast(`${r.moved} tarea${r.moved === 1 ? "" : "s"} de ${r.source} ahora son de ${r.target}` + (r.deactivated ? `. ${r.source} ya no tiene acceso.` : "."));
    await loadAll();
    await loadTemplates();
  } catch (e) { toast(e.message, true); }
});

document.getElementById("memberForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = formData(ev.target);
  body.team_id = body.team_id || null;
  body.manager_id = body.manager_id || null;
  if (!body.alias) delete body.alias;
  try {
    const created = await api("/api/empresa/miembros", { method: "POST", body });
    ev.target.reset(); await loadAll();
    toast(`${created.name} agregado. Entra con el usuario ${created.username}.`);
  } catch (e) { toast(e.message, true); }
});

// ---------------------------------------------------------------- organigrama
function renderOrg() {
  const chart = document.getElementById("orgChart");
  const teamName = Object.fromEntries(teams.map((t) => [t.id, t.name]));
  const node = (m) => {
    const kids = members.filter((k) => k.manager_id === m.id);
    return el("li", {},
      el("div", { class: "org-node" + (m.active ? "" : " org-inactive") },
        avatar(m, "avatar-sm"),
        el("div", {},
          el("div", { class: "org-name", text: `${m.display} · ${m.name}` }),
          el("div", { class: "muted small", text: (m.team_id ? teamName[m.team_id] : "Sin equipo") + (m.can_assign_all ? " · asigna a todos" : "") }))),
      kids.length ? el("ul", {}, ...kids.map(node)) : null);
  };
  const roots = members.filter((m) => !m.manager_id);
  chart.replaceChildren(roots.length ? el("ul", { class: "org-root" }, ...roots.map(node))
    : el("p", { class: "muted", text: "Agrega miembros para ver el organigrama." }));
}

// ---------------------------------------------------------------- preestablecidas
let presetCache = [];
async function loadPresets() {
  const list = document.getElementById("presetList");
  const presets = await api("/api/empresa/preestablecidas");
  presetCache = presets;
  list.replaceChildren(...presets.map((p) => el("li", {},
    el("div", {}, el("strong", { text: p.title }), p.description ? el("span", { class: "muted", text: " — " + p.description }) : null),
    p.scope === "global"
      ? el("span", { class: "tag", text: "global" })
      : el("button", { class: "btn btn-small btn-link", title: "Quitar esta tarea de la lista", onclick: () => delPreset(p) }, "Eliminar"))));
  if (!presets.length) list.append(el("li", { class: "muted", text: "Sin tareas preestablecidas." }));
}

async function delPreset(p) {
  if (!confirm(`¿Eliminar "${p.title}" de la lista?`)) return;
  try { await api(`/api/empresa/preestablecidas/${p.id}`, { method: "DELETE" }); await loadPresets(); }
  catch (e) { toast(e.message, true); }
}

document.getElementById("presetForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api("/api/empresa/preestablecidas", { method: "POST", body: formData(ev.target) });
    ev.target.reset(); await loadPresets();
  } catch (e) { toast(e.message, true); }
});

// ---------------------------------------------------------------- estados (nombres y colores)
const STATUS_HINT = { pendiente: "Recién asignada", en_proceso: "Ya se está trabajando", revision: "Terminada, falta revisarla",
  correccion: "Hay que corregirla o cambió su nota", completada: "Aprobada" };
const customHint = "Etapa de trabajo propia";
let statusDraft = null;

function renderStatusEditor(statuses) {
  statusDraft = JSON.parse(JSON.stringify(statuses));
  applyStatusTheme(statusDraft);
  document.getElementById("statusEditor").replaceChildren(...Object.keys(statusDraft).map((k) => {
    const preview = el("span", { class: `badge badge-${k} status-preview`, text: statusDraft[k].label });
    return el("div", { class: "status-row" },
      el("div", {}, el("strong", { class: "small", text: STATUS_HINT[k] || customHint })),
      el("input", { value: statusDraft[k].label, maxlength: 30, "aria-label": `Nombre del estado ${k}`,
        oninput: (e) => { statusDraft[k].label = e.target.value; preview.textContent = e.target.value || "—"; } }),
      colorButton(statusDraft[k].color, "Elegir color de la paleta", (color) => { statusDraft[k].color = color; applyStatusTheme(statusDraft); }),
      preview,
      statusDraft[k].custom ? el("button", { type: "button", class: "btn btn-small btn-link", title: "Eliminar este estado", onclick: () => deleteStatus(k) }, "Eliminar") : el("span"));
  }));
}

document.getElementById("saveStatuses").addEventListener("click", async () => {
  try {
    const c = await api("/api/empresa/config", { method: "PATCH", body: { statuses: statusDraft } });
    renderStatusEditor(c.statuses);
    toast("Estados guardados");
  } catch (e) { toast(e.message, true); }
});

// ---- estados propios: se agregan entre "en proceso" y la revisión
let newStatusColor = "#7c3aed";
document.getElementById("newStatusColor").replaceChildren(colorButton(newStatusColor, "Elegir color de la paleta", (color) => { newStatusColor = color; }));
document.getElementById("statusForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const c = await api("/api/empresa/estados", { method: "POST", body: { label: ev.target.elements.label.value, color: newStatusColor } });
    ev.target.reset();
    renderStatusEditor(c.statuses);
    toast("Estado agregado");
  } catch (e) { toast(e.message, true); }
});
async function deleteStatus(k) {
  if (!confirm(`¿Eliminar el estado “${statusDraft[k].label}”? Las tareas que lo tengan pasan a “${statusDraft.en_proceso.label}”.`)) return;
  try {
    const c = await api(`/api/empresa/estados/${k}`, { method: "DELETE" });
    renderStatusEditor(c.statuses);
    toast(c.moved ? `Estado eliminado; ${c.moved} tarea${c.moved === 1 ? " cambió" : "s cambiaron"} de estado` : "Estado eliminado");
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- etiquetas de las tareas
let tags = [];
let newTagColor = "#d64545";
document.getElementById("newTagColor").replaceChildren(colorButton(newTagColor, "Elegir color de la paleta", (color) => { newTagColor = color; }));
async function loadTags() {
  tags = await api("/api/empresa/etiquetas");
  const patch = (t, body) => async () => {
    try { await api(`/api/empresa/etiquetas/${t.id}`, { method: "PATCH", body }); } catch (e) { toast(e.message, true); }
    loadTags();
  };
  document.getElementById("tagList").replaceChildren(...tags.map((t) => el("li", {},
    el("div", { class: "toolbar-group" }, colorButton(t.color, "Elegir color de la paleta", (color) => patch(t, { color })()),
      el("input", { class: "inline-input wide", value: t.name, maxlength: 40, "aria-label": `Nombre de la etiqueta ${t.name}`, onchange: (e) => patch(t, { name: e.target.value })() }), tagChip(t)),
    el("button", { class: "btn btn-small btn-link", title: "Eliminar la etiqueta y quitarla de las tareas", onclick: async () => {
      if (!confirm(`¿Eliminar la etiqueta “${t.name}”? Se quitará de todas las tareas que la tengan.`)) return;
      try { await api(`/api/empresa/etiquetas/${t.id}`, { method: "DELETE" }); } catch (e) { toast(e.message, true); }
      loadTags();
    } }, "Eliminar"))));
  if (!tags.length) document.getElementById("tagList").append(el("li", {}, el("span", { class: "muted", text: "Aún no hay etiquetas." }),
    el("button", { class: "btn btn-small btn-ghost", title: "Crear Prioridad alta, media y baja", onclick: async () => {
      try {
        for (const [name, color] of [["Prioridad alta", "#d64545"], ["Prioridad media", "#f2c200"], ["Prioridad baja", "#1597b8"]])
          await api("/api/empresa/etiquetas", { method: "POST", body: { name, color } });
      } catch (e) { toast(e.message, true); }
      loadTags();
    } }, "Agregar etiquetas de prioridad")));
}
document.getElementById("tagForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api("/api/empresa/etiquetas", { method: "POST", body: { name: ev.target.elements.name.value, color: newTagColor } });
    ev.target.reset();
    await loadTags();
  } catch (e) { toast(e.message, true); }
});

document.getElementById("resetStatuses").addEventListener("click", async () => {
  if (!confirm("¿Volver a los nombres y colores originales? Los estados que agregaste se conservan.")) return;
  try {
    const c = await api("/api/empresa/config", { method: "PATCH", body: { reset_statuses: true } });
    renderStatusEditor(c.statuses);
    toast("Estados restablecidos");
  } catch (e) { toast(e.message, true); }
});

// ---------------------------------------------------------------- procesos preestablecidos
let templates = [];
let editorSteps = [];
let editingTemplate = null;
const tplDialog = document.getElementById("tplDialog");
const tplForm = document.getElementById("tplForm");

async function loadTemplates() {
  templates = await api("/api/empresa/procesos");
  renderTemplates();
}

// Agrupa pasos en etapas: un paso "en paralelo" comparte etapa con el anterior.
function stageGroups(steps) {
  const out = [];
  steps.forEach((s, i) => { if (i === 0 || !s.parallel) out.push([]); out[out.length - 1].push(s); });
  return out;
}

function flowPreview(steps) {
  const nodes = [];
  stageGroups(steps).forEach((group, i) => {
    if (i) nodes.push(el("span", { class: "tpl-arrow", text: "→" }));
    nodes.push(el("div", { class: "tpl-stage" }, el("small", { class: "muted", text: `Etapa ${i + 1}` }),
      ...group.map((s, j) => el("span", { title: (i > 0 && s.requires_previous === false) ? "No espera al paso anterior" : "",
        text: (s.title || "(sin nombre)") + ((i > 0 && s.requires_previous === false) ? " ⇢ sin esperar" : "") }))));
  });
  return nodes;
}

function renderTemplates() {
  const list = document.getElementById("templateList");
  list.replaceChildren(...templates.map((t) => el("div", { class: "tpl" },
    el("div", { class: "tpl-head" },
      el("div", {},
        el("strong", { text: t.name }),
        t.description ? el("div", { class: "muted small", text: t.description }) : null,
        el("div", { class: "muted small", text: `${t.steps.length} pasos · ${t.stages} etapa${t.stages === 1 ? "" : "s"}` })),
      el("div", { class: "toolbar-group" },
        el("a", { class: "btn btn-small btn-primary", title: "Crear las tareas de este proceso en el tablero", href: `/tablero?proceso=${t.id}` }, "Agregar a la línea de tiempo"),
        el("button", { class: "btn btn-small btn-ghost", title: "Cambiar el nombre y los pasos", onclick: () => openTemplateEditor(t) }, "Editar"),
        el("button", { class: "btn btn-small btn-link", title: "Borrar este proceso preestablecido", onclick: () => deleteTemplate(t) }, "Eliminar"))),
    el("div", { class: "tpl-flow" }, ...flowPreview(t.steps)))));
  if (!templates.length) list.append(el("p", { class: "muted", text: "Aún no hay procesos. Crea el primero con “+ Nuevo proceso”." }));
}

function openTemplateEditor(t) {
  editingTemplate = t || null;
  tplForm.reset();
  document.getElementById("tplTitle").textContent = t ? `Editar proceso: ${t.name}` : "Nuevo proceso preestablecido";
  tplForm.elements.name.value = t ? t.name : "";
  tplForm.elements.description.value = t ? t.description : "";
  editorSteps = t
    ? t.steps.map((s) => ({ title: s.title, description: s.description, default_assignee_id: s.default_assignee_id,
        parallel: s.parallel, requires_previous: s.requires_previous, due_days: s.due_days }))
    : [{ title: "", description: "", default_assignee_id: null, parallel: false, requires_previous: true }];
  document.getElementById("presetTitles").replaceChildren(...presetCache.map((p) => el("option", { value: p.title })));
  renderEditorSteps();
  tplDialog.showModal();
}

function renderEditorSteps() {
  if (editorSteps[0]) editorSteps[0].parallel = false;
  let stage = 0;
  document.getElementById("editorSteps").replaceChildren(...editorSteps.map((s, i) => {
    if (i === 0 || !s.parallel) stage += 1;
    return el("div", { class: "editor-step" },
      el("div", { class: "step-lead" }, dragHandle(), el("span", { class: "stage-badge", text: `Etapa ${stage}` })),
      el("div", { class: "inputs" },
        el("input", { value: s.title, placeholder: `Paso ${i + 1}: nombre`, list: "presetTitles", maxlength: 200, required: true,
          oninput: (e) => { s.title = e.target.value; renderPreview(); } }),
        el("input", { value: s.description || "", placeholder: "Detalles (opcional)", maxlength: 2000,
          oninput: (e) => { s.description = e.target.value; } }),
        el("div", { class: "step-opts" },
          el("label", { class: "par", title: "Días que tiene la persona desde que se agrega el proceso; de ahí sale su fecha de término" }, "Plazo",
            el("input", { type: "number", min: 0, max: 3650, class: "due-days", value: s.due_days ?? "", placeholder: "—", oninput: (e) => { s.due_days = e.target.value; } }), "días"),
          ...(i > 0 ? [el("label", { class: "par" },
            el("input", { type: "checkbox", checked: s.requires_previous !== false,
              onchange: (e) => { s.requires_previous = e.target.checked; renderPreview(); } }),
            "Espera al paso anterior"),
          el("label", { class: "par" },
            el("input", { type: "checkbox", checked: s.parallel, onchange: (e) => { s.parallel = e.target.checked; renderEditorSteps(); } }),
            "En paralelo con el paso anterior")] : []))),
      el("select", { "aria-label": "Responsable sugerido", onchange: (e) => { s.default_assignee_id = Number(e.target.value) || null; } },
        el("option", { value: "", text: "Responsable: quien lo agregue" }),
        ...members.filter((m) => m.active).map((m) => el("option", { value: m.id, text: `${m.display} (${m.name})`, selected: m.id === s.default_assignee_id }))),
      el("div", { class: "tools" },
        el("button", { type: "button", class: "btn btn-xs btn-ghost", title: "Subir", disabled: i === 0, onclick: () => moveStep(i, -1) }, "↑"),
        el("button", { type: "button", class: "btn btn-xs btn-ghost", title: "Bajar", disabled: i === editorSteps.length - 1, onclick: () => moveStep(i, 1) }, "↓"),
        el("button", { type: "button", class: "btn btn-xs btn-link", title: "Quitar paso", disabled: editorSteps.length === 1,
          onclick: () => { editorSteps.splice(i, 1); renderEditorSteps(); } }, "✕")));
  }));
  renderPreview();
}

function renderPreview() {
  document.getElementById("tplPreview").replaceChildren(...flowPreview(editorSteps));
}

function moveStep(i, delta) {
  moveItem(editorSteps, i, i + delta);
  renderEditorSteps();
}
sortable(document.getElementById("editorSteps"), (from, to) => {
  moveItem(editorSteps, from, to);
  renderEditorSteps();
});

document.getElementById("addStep").addEventListener("click", () => {
  editorSteps.push({ title: "", description: "", default_assignee_id: null, parallel: false, requires_previous: true });
  renderEditorSteps();
  const inputs = document.querySelectorAll("#editorSteps .inputs input[list]");
  inputs[inputs.length - 1]?.focus();
});
document.getElementById("newTemplate").addEventListener("click", () => openTemplateEditor(null));
document.querySelectorAll("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

tplForm.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = { name: tplForm.elements.name.value, description: tplForm.elements.description.value, steps: editorSteps };
  try {
    if (editingTemplate) await api(`/api/empresa/procesos/${editingTemplate.id}`, { method: "PUT", body });
    else await api("/api/empresa/procesos", { method: "POST", body });
    tplDialog.close();
    toast("Proceso guardado");
    await loadTemplates();
  } catch (e) { toast(e.message, true); }
});

async function deleteTemplate(t) {
  if (!confirm(`¿Eliminar el proceso preestablecido "${t.name}"? Los procesos que ya están en la línea de tiempo no se borran.`)) return;
  try { await api(`/api/empresa/procesos/${t.id}`, { method: "DELETE" }); await loadTemplates(); }
  catch (e) { toast(e.message, true); }
}

loadAll().catch((e) => toast(e.message, true));
loadPresets().catch((e) => toast(e.message, true));
loadTags().catch((e) => toast(e.message, true));
loadTemplates().catch((e) => toast(e.message, true));
