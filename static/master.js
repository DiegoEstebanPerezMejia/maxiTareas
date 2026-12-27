// Cuenta maestra: alta de empresas, dar/quitar acceso y tareas globales.
async function loadCompanies() {
  const rows = document.getElementById("companyRows");
  const companies = await api("/api/maestra/empresas");
  rows.replaceChildren(...companies.map((c) => el("tr", {},
    el("td", { text: c.name }),
    el("td", { text: c.username }),
    el("td", { text: `${c.active_members} activos / ${c.members}` }),
    el("td", {}, el("span", { class: `pill ${c.active ? "pill-on" : "pill-off"}`, text: c.active ? "Con acceso" : "Sin acceso" })),
    el("td", { class: "actions" },
      el("button", { class: "btn btn-small " + (c.active ? "btn-red" : "btn-green"), title: c.active ? "Bloquear a la empresa, sus miembros y clientes" : "Permitir que la empresa vuelva a entrar", onclick: () => toggle(c) },
        c.active ? "Quitar acceso" : "Dar acceso"),
      el("button", { class: "btn btn-small btn-ghost", title: "Poner una contraseña nueva a la empresa", onclick: () => resetPwd(c) }, "Cambiar contraseña")),
  )));
  if (!companies.length) rows.append(el("tr", {}, el("td", { colspan: 5, class: "muted", text: "Aún no hay empresas." })));
}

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
