// Vista "Procesos (lineal)": cada proceso se muestra de izquierda a derecha, etapa por etapa.
// Agrupa por proceso agregado desde una plantilla; las tareas ligadas por dependencias que no
// pertenecen a un proceso forman una "cadena"; el resto aparece como "Tareas sin proceso".

function groupTasks(tasks) {
  const groups = new Map();
  const loose = [];
  for (const t of tasks) {
    if (t.process_id && state.processById[t.process_id]) {
      const key = `p${t.process_id}`;
      if (!groups.has(key)) groups.set(key, { key, kind: "process", process: state.processById[t.process_id], items: [] });
      groups.get(key).items.push(t);
    } else {
      loose.push(t);
    }
  }
  // Cadenas: componentes conectados por dependencias entre tareas sin proceso.
  const parent = Object.fromEntries(loose.map((t) => [t.id, t.id]));
  const find = (x) => { while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; } return x; };
  for (const t of loose) for (const d of t.depends_on) if (d in parent) parent[find(t.id)] = find(d);
  const comps = new Map();
  for (const t of loose) {
    const root = find(t.id);
    if (!comps.has(root)) comps.set(root, []);
    comps.get(root).push(t);
  }
  const singles = [];
  for (const items of comps.values()) {
    if (items.length > 1) groups.set(`c${items[0].id}`, { key: `c${items[0].id}`, kind: "chain", process: null, items });
    else singles.push(items[0]);
  }
  const list = [...groups.values()];
  for (const g of list) {
    g.first = Math.min(...g.items.map((t) => Date.parse(t.created_at)));
    g.done = g.items.every((t) => t.status === "completada");
    g.name = g.process ? g.process.name : g.items[0].title;
  }
  // Arriba las tareas ligadas y abajo los procesos. Primero los que siguen en curso; dentro de cada bloque, en el orden en que empezaron.
  list.sort((a, b) => ((a.kind === "process") - (b.kind === "process")) || (a.done - b.done) || (a.first - b.first));
  return { groups: list, singles };
}

// Etapa de cada tarea dentro del grupo: 0 si no espera a nadie del grupo; si no, 1 + la mayor previa.
function levelsOf(items) {
  const ids = new Set(items.map((t) => t.id));
  const byTask = Object.fromEntries(items.map((t) => [t.id, t]));
  const memo = {};
  const level = (id, trail = new Set()) => {
    if (id in memo) return memo[id];
    if (trail.has(id)) return 0;
    trail.add(id);
    const deps = byTask[id].depends_on.filter((d) => ids.has(d));
    memo[id] = deps.length ? 1 + Math.max(...deps.map((d) => level(d, trail))) : 0;
    return memo[id];
  };
  return Object.fromEntries(items.map((t) => [t.id, level(t.id)]));
}

function renderProcesses() {
  const rowIds = new Set(rowsInScope().map((m) => m.id));
  const teamActive = !!teamFilter.value;
  const { groups, singles } = groupTasks(state.tasks.filter(passesFilter));
  const visibleGroups = groups.filter((g) =>
    g.items.some((t) => !t.context) && g.items.some(matchesState) &&
    (!teamActive || g.items.some((t) => rowIds.has(t.assigned_to_id))) &&
    (statusFilter.value || showDone.checked || !g.done));
  const looseTasks = singles.filter((t) => !t.context &&
    (!teamActive || rowIds.has(t.assigned_to_id)) && passesState(t));

  const list = el("div", { class: "proc-list" });
  processEl.replaceChildren(list);
  if (!visibleGroups.length && !looseTasks.length) {
    list.append(el("div", { class: "proc pad" },
      el("p", { class: "muted", text: statusFilter.value ? "Ninguna tarea está en ese estado." : "No hay procesos para mostrar. Agrega un proceso preestablecido o liga tareas con “→ Siguiente paso”." })));
    return;
  }
  if (looseTasks.length) {
    list.append(el("section", { class: "proc", "data-key": "loose" },
      el("header", { class: "proc-head" },
        el("div", { class: "proc-title" }, el("span", { class: "tag", text: "Sin proceso" }),
          el("h3", { text: "Tareas sueltas" }),
          el("div", { class: "muted small", text: `${looseTasks.length} tarea${looseTasks.length === 1 ? "" : "s"} en el orden en que se asignaron` })),
        progressBlock(looseTasks)),
      el("div", { class: "proc-flow loose" }, ...looseTasks.map((t) => stepCard(t, new Set())))));
  }
  for (const g of visibleGroups) list.append(processSection(g));
  requestAnimationFrame(() => processEl.querySelectorAll(".proc-flow[data-links]").forEach((flow) => {
    const g = visibleGroups.find((x) => x.key === flow.dataset.links);
    const svg = flow.querySelector(".proc-links");
    if (g && svg) drawLinks(flow, svg, g.items, ".step");
  }));
}

function processSection(g) {
  const levels = levelsOf(g.items);
  const ids = new Set(g.items.map((t) => t.id));
  const stages = [];
  for (const t of g.items) (stages[levels[t.id]] ||= []).push(t);

  const meta = [];
  if (g.process) {
    if (g.process.template_name && g.process.template_name !== g.process.name) meta.push(`Plantilla: ${g.process.template_name}`);
    meta.push(`Agregado por ${g.process.created_by_name}`);
  } else {
    meta.push("Tareas ligadas con dependencias");
  }
  meta.push(new Date(g.first).toLocaleDateString("es-MX", { day: "numeric", month: "short", year: "numeric" }));

  const actions = el("div", { class: "proc-actions" });
  const order = g.process && g.process.order;
  // El pedido lo abre la empresa o quien participa con una tarea propia.
  if (order && g.items.some((t) => !t.context))
    actions.append(el("button", { class: "btn btn-small btn-ghost", title: "Ver los productos y cantidades del pedido", onclick: () => openOrder(order.id) }, `Ver pedido #${order.folio}`));
  if (g.process && g.process.can_manage) {
    actions.append(
      el("button", { class: "btn btn-small btn-ghost", title: "Cambiar el nombre de este proceso", onclick: () => renameProcess(g.process) }, "Renombrar"),
      el("button", { class: "btn btn-small btn-link", title: "Borrar el proceso y todas sus tareas", onclick: () => deleteProcess(g.process, g.items.length) }, "Eliminar"));
  }

  const flow = el("div", { class: "proc-flow", "data-links": g.key },
    // Con un estado elegido se muestran solo sus tareas; el avance sigue contando el proceso completo.
    ...stages.map((col, i) => col && col.some(matchesState) ? el("div", { class: "proc-stage" },
      el("div", { class: "stage-label", text: `Etapa ${i + 1}` }),
      ...col.filter(matchesState).map((t) => stepCard(t, ids))) : null));
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.classList.add("proc-links");
  flow.append(svg);

  return el("section", { class: "proc", "data-key": g.key },
    el("header", { class: "proc-head" },
      el("div", { class: "proc-title" },
        el("span", { class: "tag", text: g.kind === "process" ? "Proceso" : "Cadena" }),
        g.process && !g.process.show_in_timeline ? el("span", { class: "tag", text: "Fuera de la línea de tiempo" }) : null,
        el("h3", { text: g.name }),
        el("div", { class: "muted small", text: meta.join(" · ") })),
      progressBlock(g.items),
      actions),
    flow);
}

function progressBlock(items) {
  const n = items.length;
  const count = (k) => items.filter((t) => t.status === k).length;
  const done = count("completada"), overdue = items.filter((t) => t.overdue).length;
  return el("div", { class: "proc-progress" },
    el("div", { class: "bar", title: `${done} de ${n} en “${statusLabel("completada")}”` },
      el("span", { class: "seg-completada", style: `width:${(100 * done) / n}%` }),
      el("span", { class: "seg-revision", style: `width:${(100 * count("revision")) / n}%` }),
      ...STATUS_KEYS.filter((k) => k === "en_proceso" || state.statuses[k].custom).map((k) => el("span", { class: `seg-${k}`, style: `width:${(100 * count(k)) / n}%` }))),
    el("div", { class: "counts" },
      ...STATUS_KEYS.filter((k) => BASE_STATUSES.includes(k) || count(k)).map((k) => el("span", { title: statusLabel(k) }, el("i", { class: `dot dot-${k}` }), `${count(k)} ${statusLabel(k)}`)),
      overdue ? el("span", { class: "count-overdue", text: `🚩 ${overdue} vencida${overdue === 1 ? "" : "s"}` }) : null,
      el("span", { class: "muted", text: `${Math.round((100 * done) / n)} %` })));
}

function stepCard(t, groupIds) {
  const mine = t.assigned_to_id === meId();
  const external = t.depends_on.filter((d) => !groupIds.has(d));
  const card = el("article", {
    class: `step step-${t.look}` + (t.context ? " step-context" : "") + (t.blocked ? " step-blocked" : "") + (t.overdue ? " task-overdue" : ""),
    "data-id": t.id,
  },
    el("div", { class: "step-top" },
      el("span", { class: "task-num", text: `#${t.id}` }),
      el("span", { class: `badge badge-${t.status}`, text: statusLabel(t.status) }),
      overdueBadge(t), changedTag(t),
      t.blocked ? el("span", { title: "Bloqueada: espera a tareas previas", text: "🔒" }) : null,
      t.context ? el("span", { class: "tag", text: "Contexto" }) : null),
    el("button", { class: "step-detail-btn", title: "Ver detalle de la tarea", onclick: () => openDetail(t) }, "Ver detalle"),
    el("button", { class: "step-title", title: "Ver en la línea de tiempo", onclick: () => focusTask(t.id) }, t.title),
    tagRow(t),
    t.description ? el("p", { class: "step-desc clamp-3", text: t.description }) : null,
    notePreview(t, "step-note clamp-2"),
    reviewPreview(t, "step-note"),
    el("div", { class: "step-who" }, avatarOf(t),
      personName(t.assigned_to_id) + (mine ? " (tú)" : "")),
    el("div", { class: "step-meta", text: `Asignó ${t.created_by_name}` }),
    dueLine(t),
    external.length ? el("div", { class: "step-ext", text: `Espera a ${external.map((d) => "#" + d).join(", ")} (fuera de este grupo)` }) : null,
  );
  if (!t.context) {
    const actions = el("div", { class: "step-actions" }, ...reviewButtons(t, "btn-xs"));
    if (t.can_note) actions.append(el("button", { class: "btn btn-xs btn-ghost", title: "Dejar una nota en esta tarea", onclick: () => openDetail(t, { focusNote: true }) }, "+ Nota"));
    if (mine) actions.append(...statusButtons(t, "btn-xs", true));
    if (canEdit(t)) actions.append(el("button", { class: "btn btn-xs btn-ghost", title: "Cambiar nombre, detalles, responsable o dependencias", onclick: () => openEditDialog(t) }, "✎ Editar"));
    if (actions.childNodes.length) card.append(actions);
  }
  return card;
}

// Ir a un proceso en la vista lineal y resaltarlo.
function focusProcess(key) {
  if (view !== "procesos") setView("procesos");
  requestAnimationFrame(() => {
    const section = processEl.querySelector(`.proc[data-key="${key}"]`);
    if (!section) { toast("Ese proceso está oculto por los filtros actuales."); return; }
    section.scrollIntoView({ behavior: "smooth", block: "start" });
    section.classList.remove("task-flash"); void section.offsetWidth; section.classList.add("task-flash");
  });
}

async function renameProcess(p) {
  const name = prompt("Nuevo nombre del proceso:", p.name);
  if (!name || name.trim() === p.name) return;
  try {
    await api(`/api/procesos/${p.id}`, { method: "PATCH", body: { name } });
    await load();
  } catch (e) { toast(e.message, true); }
}

async function deleteProcess(p, count) {
  if (!confirm(`¿Eliminar el proceso "${p.name}" y sus ${count} tareas? Esta acción no se puede deshacer.`)) return;
  try {
    await api(`/api/procesos/${p.id}`, { method: "DELETE" });
    await load();
    toast("Proceso eliminado");
  } catch (e) { toast(e.message, true); }
}
