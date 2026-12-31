// Vista "Lista (vertical)", como hoja de cálculo: una tarea por renglón.
// Columnas: botones (fija) -> nombre -> descripción -> comentarios y notas.
// Las tareas de un proceso van juntas, delimitadas por un corchete con el nombre del proceso.
// Cada celda muestra solo el texto que cabe; la línea de arriba muestra completa la celda elegida.
const sheetEl = document.getElementById("sheetView");
const sheetScroll = document.getElementById("sheetScroll");
const sheetRef = document.getElementById("sheetRef");
const sheetText = document.getElementById("sheetText");
const SHEET_COLS = ["Nombre de la tarea", "Descripción", "Comentarios y notas"];
let sheetTasks = [];
let selected = { id: null, col: 0 };

function commentLines(t) {
  const lines = t.notes.slice().reverse().map((n) => `${n.by} (nota, ${fmtDateTime(n.at)}): ${n.text}`);
  for (const r of t.reviews.slice().reverse()) {
    if (r.kind === "devuelta") lines.push(`${r.by} (no pasó la revisión, ${fmtDateTime(r.at)}): ${r.comment || "sin comentario"}`);
    else if (r.comment) lines.push(`${r.by} (${r.kind}, ${fmtDateTime(r.at)}): ${r.comment}`);
  }
  return lines;
}
const cellTexts = (t) => [t.title, t.description, commentLines(t).join("\n")];

function renderSheet() {
  const rowIds = new Set(rowsInScope().map((m) => m.id));
  const shown = state.tasks.filter((t) => inTimeline(t) && passesFilter(t) && rowIds.has(t.assigned_to_id) && passesState(t));
  // Cada proceso ocupa el lugar de su primera tarea; dentro, sus tareas siguen el orden de asignación.
  const blocks = new Map();
  for (const t of shown) {
    const key = state.processById[t.process_id] ? `p${t.process_id}` : `t${t.id}`;
    if (!blocks.has(key)) blocks.set(key, []);
    blocks.get(key).push(t);
  }
  sheetTasks = [...blocks.values()].flat();
  const rows = [...blocks].flatMap(([key, tasks]) => key[0] === "t" ? tasks.map((t) => sheetRow(t))
    : [processRow(state.processById[tasks[0].process_id], tasks), ...tasks.map((t, i) => sheetRow(t, i === tasks.length - 1 ? "end" : "mid"))]);
  const body = el("tbody", {}, ...rows);
  if (!sheetTasks.length) body.append(el("tr", {}, el("td", { colspan: 5, class: "muted", text: "No hay tareas para mostrar todavía." })));
  sheetScroll.replaceChildren(el("table", { class: "sheet", tabindex: "0", "aria-label": "Lista de tareas", onkeydown: sheetKeys },
    el("colgroup", {}, el("col", { class: "col-bracket" }), el("col", { class: "col-actions" }), el("col", { class: "col-title" }), el("col", { class: "col-text" }), el("col", { class: "col-text" })),
    el("thead", {}, el("tr", {}, el("th", { class: "sheet-bracket" }), el("th", { class: "sheet-actions", text: "Botones" }), ...SHEET_COLS.map((c) => el("th", { text: c })))),
    body));
  if (!sheetTasks.some((t) => t.id === selected.id)) selected = { id: sheetTasks[0]?.id ?? null, col: 0 };
  showSelected(false);
}

// Encabezado del proceso: abre el corchete.
function processRow(p, tasks) {
  const all = state.tasks.filter((t) => t.process_id === p.id);
  const done = all.filter((t) => t.status === "completada").length;
  return el("tr", { class: "row-process" }, el("td", { class: "sheet-bracket bracket-start" }),
    el("td", { class: "sheet-process", colspan: 4 }, el("div", { class: "sheet-process-name" },
      el("span", { class: "tag tag-process", text: "Proceso" }),
      el("button", { class: "link-btn", title: "Ver el proceso completo, etapa por etapa", onclick: () => focusProcess(`p${p.id}`) }, p.name),
      el("span", { class: "muted small", text: `${done} de ${all.length} en “${statusLabel("completada")}”` + (tasks.length < all.length ? ` · se muestran ${tasks.length}` : "") }))));
}

function sheetRow(t, bracket = "") {
  const texts = cellTexts(t);
  const who = personName(t.assigned_to_id);
  const cell = (col, ...content) => el("td", { "data-col": col,
    onclick: () => { selected = { id: t.id, col }; showSelected(); }, ondblclick: () => openDetail(t) }, ...content);
  return el("tr", { class: `row-${t.look}` + (t.context ? " row-context" : "") + (t.overdue ? " row-overdue" : ""), "data-id": t.id },
    el("td", { class: "sheet-bracket" + (bracket ? ` bracket-${bracket}` : "") }),
    el("td", { class: "sheet-actions" }, el("div", { class: "sheet-buttons" }, ...taskButtons(t))),
    cell(0, avatarOf(t), el("span", { class: "task-num", text: `#${t.id}` }),
      el("span", { class: `badge badge-${t.status}`, text: statusLabel(t.status) }), overdueBadge(t), changedTag(t),
      t.blocked ? el("span", { text: "🔒", "data-tip": "Bloqueada: espera a que se completen tareas previas" }) : null,
      el("span", { class: "sheet-title", text: texts[0], "aria-label": `${texts[0]}, asignada a ${who}` }),
      ...t.tags.map(tagChip), t.due_on && !t.overdue ? el("span", { class: `due-inline ${t.late ? "due-late" : ""}`, "data-tip": dueText(t), text: `📅 ${fmtDay(t.due_on)}` }) : null),
    cell(1, texts[1]), cell(2, texts[2]));
}

// Botones compactos de una tarea: solo los que la persona puede usar.
function taskButtons(t) {
  const icon = (text, tip, onclick, cls = "btn-ghost") => el("button", { class: `btn btn-xs ${cls}`, title: tip, "aria-label": tip, onclick }, text);
  const out = [icon("👁", "Ver el detalle completo de la tarea", () => openDetail(t))];
  if (t.context) return out;
  out.push(...reviewButtons(t, "btn-xs", true));
  if (t.assigned_to_id === meId()) out.push(...statusButtons(t, "btn-xs", true));
  if (t.can_note) out.push(icon("💬", "Dejar una nota en esta tarea", () => openDetail(t, { focusNote: true })));
  if (state.assignable.length) out.push(icon("→", "Crear una tarea que dependa de esta", () => openTaskDialog({ dependsOn: t.id })));
  if (canEdit(t)) out.push(icon("✎", "Editar nombre, detalles, responsable y dependencias", () => openEditDialog(t)),
    icon("🗑", "Eliminar esta tarea", () => removeTask(t)));
  return out;
}

function showSelected(scroll = true) {
  sheetScroll.querySelectorAll(".cell-selected").forEach((c) => c.classList.remove("cell-selected"));
  const t = sheetTasks.find((x) => x.id === selected.id);
  if (!t) { sheetRef.textContent = ""; sheetText.textContent = ""; return; }
  const cell = sheetScroll.querySelector(`tr[data-id="${t.id}"] td[data-col="${selected.col}"]`);
  cell.classList.add("cell-selected");
  if (scroll) cell.scrollIntoView({ block: "nearest", inline: "nearest" });
  sheetRef.textContent = `#${t.id} · ${SHEET_COLS[selected.col]}`;
  const text = cellTexts(t)[selected.col];
  sheetText.textContent = text || "(vacía)";
  sheetText.classList.toggle("muted", !text);
  sheetText.scrollTop = 0;
}

function sheetKeys(e) {
  if (e.target.closest("button, select")) return; // Enter y flechas dentro de un botón son del botón
  const row = sheetTasks.findIndex((t) => t.id === selected.id);
  if (row < 0) return;
  const move = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
  if (move) {
    selected = { id: sheetTasks[Math.min(sheetTasks.length - 1, Math.max(0, row + move[0]))].id,
      col: Math.min(2, Math.max(0, selected.col + move[1])) };
    showSelected();
  } else if (e.key === "Enter") openDetail(sheetTasks[row]);
  else return;
  e.preventDefault();
}
