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
api("/api/empresa/config").then((c) => (allowPeers.checked = c.allow_peer_assign)).catch((e) => toast(e.message, true));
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
      el("button", { class: "btn btn-small btn-link", onclick: () => delTeam(t) }, "Eliminar"));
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
      el("option", { value: m.id, text: m.name + (m.active ? "" : " (inactivo)"), selected: member && m.id === member.manager_id }))];
}

function fillAddFormSelects() {
  const f = document.getElementById("memberForm");
  f.querySelector(".team-select").replaceChildren(...teamOptions(null));
  f.querySelector(".manager-select").replaceChildren(...managerOptions(null));
}

function renderMembers() {
  const rows = document.getElementById("memberRows");
  const names = Object.fromEntries(members.map((m) => [m.id, m.name]));
  rows.replaceChildren(...members.map((m) => {
    const targets = m.can_assign_to.map((id) => names[id]);
    return el("tr", { class: m.active ? "" : "row-inactive" },
      el("td", {}, el("strong", { text: m.name }), el("div", { class: "muted small", text: "@" + m.username })),
      el("td", {}, el("select", { class: "compact", onchange: (e) => update(m, { team_id: e.target.value || null }) }, ...teamOptions(m.team_id))),
      el("td", {}, el("select", { class: "compact", onchange: (e) => update(m, { manager_id: e.target.value || null }) }, ...managerOptions(m))),
      el("td", { class: "center" }, el("input", { type: "checkbox", checked: m.can_assign_all,
        onchange: (e) => update(m, { can_assign_all: e.target.checked }) })),
      el("td", { class: "small" }, m.can_assign_all ? el("span", { class: "tag", text: "Toda la empresa" })
        : targets.length ? el("span", { title: targets.join(", "), text: `Sí mismo + ${targets.length}: ${targets.slice(0, 3).join(", ")}${targets.length > 3 ? "…" : ""}` })
        : el("span", { class: "muted", text: "Solo a sí mismo" })),
      el("td", {}, el("span", { class: `pill ${m.active ? "pill-on" : "pill-off"}`, text: m.active ? "Activo" : "Sin acceso" })),
      el("td", { class: "actions" },
        el("button", { class: "btn btn-small " + (m.active ? "btn-red" : "btn-green"), onclick: () => update(m, { active: !m.active }) },
          m.active ? "Quitar acceso" : "Dar acceso"),
        el("button", { class: "btn btn-small btn-ghost", onclick: () => resetPwd(m) }, "Contraseña")));
  }));
  if (!members.length) rows.append(el("tr", {}, el("td", { colspan: 7, class: "muted", text: "Aún no hay miembros." })));
}

async function update(m, body) {
  try {
    await api(`/api/empresa/miembros/${m.id}`, { method: "PATCH", body });
    await loadAll();
  } catch (e) { toast(e.message, true); await loadAll(); }
}

async function resetPwd(m) {
  const pwd = prompt(`Nueva contraseña para ${m.name} (mín. 6 caracteres):`);
  if (!pwd) return;
  try {
    await api(`/api/empresa/miembros/${m.id}`, { method: "PATCH", body: { password: pwd } });
    toast("Contraseña actualizada");
  } catch (e) { toast(e.message, true); }
}

document.getElementById("memberForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const body = formData(ev.target);
  body.team_id = body.team_id || null;
  body.manager_id = body.manager_id || null;
  try {
    await api("/api/empresa/miembros", { method: "POST", body });
    ev.target.reset(); toast("Miembro agregado"); await loadAll();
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
        el("div", { class: "avatar avatar-sm", text: m.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase() }),
        el("div", {},
          el("div", { class: "org-name", text: m.name }),
          el("div", { class: "muted small", text: (m.team_id ? teamName[m.team_id] : "Sin equipo") + (m.can_assign_all ? " · asigna a todos" : "") }))),
      kids.length ? el("ul", {}, ...kids.map(node)) : null);
  };
  const roots = members.filter((m) => !m.manager_id);
  chart.replaceChildren(roots.length ? el("ul", { class: "org-root" }, ...roots.map(node))
    : el("p", { class: "muted", text: "Agrega miembros para ver el organigrama." }));
}

// ---------------------------------------------------------------- preestablecidas
async function loadPresets() {
  const list = document.getElementById("presetList");
  const presets = await api("/api/empresa/preestablecidas");
  list.replaceChildren(...presets.map((p) => el("li", {},
    el("div", {}, el("strong", { text: p.title }), p.description ? el("span", { class: "muted", text: " — " + p.description }) : null),
    p.scope === "global"
      ? el("span", { class: "tag", text: "global" })
      : el("button", { class: "btn btn-small btn-link", onclick: () => delPreset(p) }, "Eliminar"))));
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

loadAll().catch((e) => toast(e.message, true));
loadPresets().catch((e) => toast(e.message, true));
