// Administración de la empresa: miembros y tareas preestablecidas.
async function loadMembers() {
  const rows = document.getElementById("memberRows");
  const members = await api("/api/empresa/miembros");
  rows.replaceChildren(...members.map((m) => el("tr", {},
    el("td", { text: m.name }),
    el("td", { text: m.username }),
    el("td", {}, el("span", { class: `pill ${m.active ? "pill-on" : "pill-off"}`, text: m.active ? "Activo" : "Sin acceso" })),
    el("td", { class: "actions" },
      el("button", { class: "btn btn-small " + (m.active ? "btn-red" : "btn-green"), onclick: () => toggle(m) },
        m.active ? "Quitar acceso" : "Dar acceso"),
      el("button", { class: "btn btn-small btn-ghost", onclick: () => resetPwd(m) }, "Cambiar contraseña")),
  )));
  if (!members.length) rows.append(el("tr", {}, el("td", { colspan: 4, class: "muted", text: "Aún no hay miembros." })));
}

async function toggle(m) {
  try {
    await api(`/api/empresa/miembros/${m.id}`, { method: "PATCH", body: { active: !m.active } });
    await loadMembers();
  } catch (e) { toast(e.message, true); }
}

async function resetPwd(m) {
  const pwd = prompt(`Nueva contraseña para ${m.name} (mín. 6 caracteres):`);
  if (!pwd) return;
  try {
    await api(`/api/empresa/miembros/${m.id}`, { method: "PATCH", body: { password: pwd } });
    toast("Contraseña actualizada");
  } catch (e) { toast(e.message, true); }
}

async function loadPresets() {
  const list = document.getElementById("presetList");
  const presets = await api("/api/empresa/preestablecidas");
  list.replaceChildren(...presets.map((p) => el("li", {},
    el("div", {}, el("strong", { text: p.title }), p.description ? el("span", { class: "muted", text: " — " + p.description }) : null),
    p.scope === "global"
      ? el("span", { class: "tag", text: "global" })
      : el("button", { class: "btn btn-small btn-link", onclick: () => delPreset(p) }, "Eliminar"),
  )));
  if (!presets.length) list.append(el("li", { class: "muted", text: "Sin tareas preestablecidas." }));
}

async function delPreset(p) {
  if (!confirm(`¿Eliminar "${p.title}" de la lista?`)) return;
  try { await api(`/api/empresa/preestablecidas/${p.id}`, { method: "DELETE" }); await loadPresets(); }
  catch (e) { toast(e.message, true); }
}

document.getElementById("memberForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api("/api/empresa/miembros", { method: "POST", body: formData(ev.target) });
    ev.target.reset(); toast("Miembro agregado"); await loadMembers();
  } catch (e) { toast(e.message, true); }
});

document.getElementById("presetForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    await api("/api/empresa/preestablecidas", { method: "POST", body: formData(ev.target) });
    ev.target.reset(); await loadPresets();
  } catch (e) { toast(e.message, true); }
});

loadMembers().catch((e) => toast(e.message, true));
loadPresets().catch((e) => toast(e.message, true));
