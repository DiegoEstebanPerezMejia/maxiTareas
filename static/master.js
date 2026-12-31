// Cuenta maestra: alta de empresas, dar/quitar acceso y tareas globales.
async function loadCompanies() {
  const rows = document.getElementById("companyRows");
  const companies = await api("/api/maestra/empresas");
  rows.replaceChildren(...companies.map((c) => el("tr", {},
    el("td", { text: c.name }),
    el("td", { text: c.username }),
    el("td", { text: `${c.active_members} activos / ${c.members}` }),
    el("td", {}, el("span", { class: `pill ${c.active ? "pill-on" : "pill-off"}`, text: c.active ? "Con acceso" : "Sin acceso" })),
    el("td", {}, el("label", { class: "toggle" }, el("input", { type: "checkbox", checked: c.require_due, onchange: (e) => setRequireDue(c, e.target) }), "Siempre")),
    el("td", {}, el("button", { class: "btn btn-small btn-ghost", title: "Elegir quién ve el reporte de rendimiento de esta empresa", onclick: () => openViewers(c) }, viewersText(c))),
    el("td", { class: "actions" },
      el("button", { class: "btn btn-small " + (c.active ? "btn-red" : "btn-green"), title: c.active ? "Bloquear a la empresa, sus miembros y clientes" : "Permitir que la empresa vuelva a entrar", onclick: () => toggle(c) },
        c.active ? "Quitar acceso" : "Dar acceso"),
      el("button", { class: "btn btn-small btn-ghost", title: "Poner una contraseña nueva a la empresa", onclick: () => resetPwd(c) }, "Cambiar contraseña")),
  )));
  if (!companies.length) rows.append(el("tr", {}, el("td", { colspan: 7, class: "muted", text: "Aún no hay empresas." })));
}

function viewersText(c) {
  const parts = [c.report_admin ? "Empresa" : "", c.report_members ? `${c.report_members} miembro${c.report_members === 1 ? "" : "s"}` : ""].filter(Boolean);
  return parts.length ? parts.join(" y ") : "Solo tú";
}

async function setRequireDue(c, box) {
  try {
    await api(`/api/maestra/empresas/${c.id}`, { method: "PATCH", body: { require_due: box.checked } });
    toast(box.checked ? `${c.name}: todas las tareas nuevas pedirán fecha de término` : `${c.name}: la fecha de término vuelve a ser opcional`);
  } catch (e) { toast(e.message, true); box.checked = !box.checked; }
}

// ---- quién ve el reporte de rendimiento
const viewersDialog = document.getElementById("viewersDialog");
let viewersOf = null;
async function openViewers(c) {
  try {
    const v = await api(`/api/maestra/empresas/${c.id}/reporte-acceso`);
    viewersOf = c;
    document.getElementById("viewersTitle").textContent = `Quién ve el reporte de ${c.name}`;
    document.getElementById("viewersCompany").checked = v.company;
    document.getElementById("viewersMembers").replaceChildren(...v.members.map((m) => el("label", { class: "dep-option" },
      el("input", { type: "checkbox", value: m.id, checked: m.can_report }), el("span"), el("span", { text: m.name }), el("span", { class: "muted", text: m.active ? "@" + m.display : "sin acceso" }))));
    if (!v.members.length) document.getElementById("viewersMembers").append(el("p", { class: "muted small pad", text: "Esta empresa aún no tiene miembros." }));
    viewersDialog.showModal();
  } catch (e) { toast(e.message, true); }
}
document.getElementById("viewersForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api(`/api/maestra/empresas/${viewersOf.id}/reporte-acceso`, { method: "PUT", body: {
      company: document.getElementById("viewersCompany").checked,
      members: [...document.querySelectorAll("#viewersMembers input:checked")].map((i) => Number(i.value)) } });
    viewersDialog.close();
    toast("Permisos del reporte guardados");
    await loadCompanies();
  } catch (e) { toast(e.message, true); }
});
document.querySelectorAll("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

// ---- estados de los pedidos
const EMOJIS = ["📦📦", "📦", "🚚", "📦✅", "✍️", "🏭", "🛒", "💳", "🧾", "⏳", "🔍", "📞", "🏬", "🏠", "🛵", "✈️", "📍", "🔁", "✅", "❌", "⚠️", "⭐"];
const stageRows = document.getElementById("stageRows");
let stages = [];
const stagesChanged = (dirty = true) => { document.getElementById("stagesDirty").hidden = !dirty; };
function renderStages() {
  stageRows.replaceChildren(...stages.map((s, i) => {
    const emoji = el("input", { value: s.emoji, maxlength: 32, class: "emoji-input", "aria-label": `Emojis de ${s.name || "el estado nuevo"}`, oninput: (e) => { s.emoji = e.target.value; stagesChanged(); } });
    const pick = el("button", { type: "button", class: "btn btn-small btn-ghost", title: "Elegir un emoji", "aria-label": "Elegir un emoji", onclick: () =>
      openPopover(pick, "palette emoji-grid", EMOJIS.map((x) => el("button", { type: "button", class: "emoji-btn", title: `Usar ${x}`, onclick: () => { s.emoji = emoji.value = x; stagesChanged(); closePopover(); } }, x))) }, "☺");
    const move = (to) => { moveItem(stages, i, to); stagesChanged(); renderStages(); };
    return el("div", { class: "stage-row" }, dragHandle(), emoji, pick,
      el("input", { value: s.name, maxlength: 40, placeholder: "Nombre del estado", "aria-label": "Nombre del estado", oninput: (e) => { s.name = e.target.value; stagesChanged(); } }),
      el("label", { class: "toggle" }, el("input", { type: "checkbox", checked: s.closes, onchange: (e) => { s.closes = e.target.checked; stagesChanged(); } }), "Terminado"),
      el("div", { class: "tools" },
        el("button", { type: "button", class: "btn btn-xs btn-ghost", title: "Subir", "aria-label": "Subir", disabled: i === 0, onclick: () => move(i - 1) }, "↑"),
        el("button", { type: "button", class: "btn btn-xs btn-ghost", title: "Bajar", "aria-label": "Bajar", disabled: i === stages.length - 1, onclick: () => move(i + 1) }, "↓"),
        el("button", { type: "button", class: "btn btn-xs btn-link", title: "Quitar este estado; los pedidos que ya lo tienen lo conservan", "aria-label": "Quitar estado", onclick: () => { stages.splice(i, 1); stagesChanged(); renderStages(); } }, "✕")));
  }));
  if (!stages.length) stageRows.append(el("p", { class: "muted small", text: "Sin estados: los pedidos solo mostrarán Recibido, En proceso o Completado." }));
}
sortable(stageRows, (from, to) => { moveItem(stages, from, to); if (from !== to) stagesChanged(); renderStages(); });
document.getElementById("addStage").addEventListener("click", () => {
  stages.push({ name: "", emoji: "", closes: false });
  stagesChanged();
  renderStages();
  stageRows.lastElementChild.querySelector('input[placeholder]').focus();
});
document.getElementById("saveStages").addEventListener("click", async () => {
  try {
    stages = await api("/api/maestra/estados-pedido", { method: "PUT", body: { stages } });
    stagesChanged(false);
    renderStages();
    toast("Estados de los pedidos guardados");
  } catch (e) { toast(e.message, true); }
});
api("/api/maestra/estados-pedido").then((s) => { stages = s; renderStages(); }).catch((e) => toast(e.message, true));

async function toggle(c) {
  const msg = c.active
    ? `¿Quitar el acceso a "${c.name}"? Todos sus miembros quedarán fuera de inmediato.`
    : `¿Dar acceso a "${c.name}"?`;
  if (!confirm(msg)) return;
  try {
    await api(`/api/maestra/empresas/${c.id}`, { method: "PATCH", body: { active: !c.active } });
    await loadCompanies();
  } catch (e) { toast(e.message, true); }
}

async function resetPwd(c) {
  const pwd = prompt(`Nueva contraseña para la empresa ${c.name} (mín. 8 caracteres):`);
  if (!pwd) return;
  try {
    await api(`/api/maestra/empresas/${c.id}`, { method: "PATCH", body: { password: pwd } });
    toast("Contraseña actualizada");
  } catch (e) { toast(e.message, true); }
}

async function loadPresets() {
  const list = document.getElementById("presetList");
  const presets = await api("/api/maestra/preestablecidas");
  list.replaceChildren(...presets.map((p) => el("li", {},
    el("div", {}, el("strong", { text: p.title }), p.description ? el("span", { class: "muted", text: " — " + p.description }) : null),
    el("button", { class: "btn btn-small btn-link", title: "Quitar esta tarea de la lista global", onclick: () => delPreset(p) }, "Eliminar"),
  )));
  if (!presets.length) list.append(el("li", { class: "muted", text: "Sin tareas globales." }));
}

async function delPreset(p) {
  if (!confirm(`¿Eliminar "${p.title}" para todas las empresas?`)) return;
  try { await api(`/api/maestra/preestablecidas/${p.id}`, { method: "DELETE" }); await loadPresets(); }
  catch (e) { toast(e.message, true); }
}

document.getElementById("companyForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api("/api/maestra/empresas", { method: "POST", body: formData(ev.target) });
    ev.target.reset(); toast("Empresa creada"); await loadCompanies();
  } catch (e) { toast(e.message, true); }
});

document.getElementById("presetForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api("/api/maestra/preestablecidas", { method: "POST", body: formData(ev.target) });
    ev.target.reset(); await loadPresets();
  } catch (e) { toast(e.message, true); }
});

loadCompanies().catch((e) => toast(e.message, true));
loadPresets().catch((e) => toast(e.message, true));
