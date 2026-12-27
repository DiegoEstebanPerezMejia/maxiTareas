// Vista "Lista (vertical)", como hoja de cálculo: una tarea por renglón.
// Columnas: botones (fija) -> nombre -> descripción -> comentarios y notas.
// Cada celda muestra solo el texto que cabe; la línea de arriba muestra completa la celda elegida.
const sheetEl = document.getElementById("sheetView");
const sheetScroll = document.getElementById("sheetScroll");
const sheetRef = document.getElementById("sheetRef");
const sheetText = document.getElementById("sheetText");
const SHEET_COLS = ["Nombre de la tarea", "Descripción", "Comentarios y notas"];
let sheetTasks = [];
let selected = { id: null, col: 0 };

function commentLines(t) {
  const lines = [];
  if (t.note) lines.push(`Nota de ${t.note_by_name || personName(t.assigned_to_id)}: ${t.note}`);
  for (const r of t.reviews.slice().reverse()) {
    if (r.kind === "devuelta") lines.push(`${r.by} (no pasó la revisión, ${fmtDateTime(r.at)}): ${r.comment || "sin comentario"}`);
    else if (r.comment) lines.push(`${r.by} (${r.kind}, ${fmtDateTime(r.at)}): ${r.comment}`);
  }
  return lines;
}
const cellTexts = (t) => [t.title, t.description, commentLines(t).join("\n")];

function renderSheet() {
  const rowIds = new Set(rowsInScope().map((m) => m.id));
  sheetTasks = state.tasks.filter((t) => inTimeline(t) && rowIds.has(t.assigned_to_id)
    && (showDone.checked || t.status !== "completada"));
  const body = el("tbody", {}, ...sheetTasks.map(sheetRow));
  if (!sheetTasks.length) body.append(el("tr", {}, el("td", { colspan: 4, class: "muted", text: "No hay tareas para mostrar todavía." })));
  sheetScroll.replaceChildren(el("table", { class: "sheet", tabindex: "0", "aria-label": "Lista de tareas", onkeydown: sheetKeys },
    el("colgroup", {}, el("col", { class: "col-actions" }), el("col", { class: "col-title" }), el("col", { class: "col-text" }), el("col", { class: "col-text" })),
    el("thead", {}, el("tr", {}, el("th", { class: "sheet-actions", text: "Botones" }), ...SHEET_COLS.map((c) => el("th", { text: c })))),
    body));
  if (!sheetTasks.some((t) => t.id === selected.id)) selected = { id: sheetTasks[0]?.id ?? null, col: 0 };
  showSelected(false);
}

function sheetRow(t) {
  const texts = cellTexts(t);
  const who = personName(t.assigned_to_id);
  const cell = (col, ...content) => el("td", { "data-col": col,
    onclick: () => { selected = { id: t.id, col }; showSelected(); }, ondblclick: () => openDetail(t) }, ...content);
  return el("tr", { class: `row-${t.look}` + (t.context ? " row-context" : ""), "data-id": t.id },
    el("td", { class: "sheet-actions" }, el("div", { class: "sheet-buttons" }, ...taskButtons(t))),
    cell(0, avatarOf(t), el("span", { class: "task-num", text: `#${t.id}` }),
      el("span", { class: `badge badge-${t.status}`, text: statusLabel(t.status) }), changedTag(t),
      t.blocked ? el("span", { text: "🔒", "data-tip": "Bloqueada: espera a que se completen tareas previas" }) : null,
      el("span", { class: "sheet-title", text: texts[0], "aria-label": `${texts[0]}, asignada a ${who}` })),
    cell(1, texts[1]), cell(2, texts[2]));
}

// Botones compactos de una tarea: solo los que la persona puede usar.
function taskButtons(t) {
  const icon = (text, tip, onclick, cls = "btn-ghost") => el("button", { class: `btn btn-xs ${cls}`, title: tip, "aria-label": tip, onclick }, text);
  const out = [icon("👁", "Ver el detalle completo de la tarea", () => openDetail(t))];
  if (t.context) return out;
  out.push(...reviewButtons(t, "btn-xs", true));
  if (t.assigned_to_id === meId()) out.push(...statusButtons(t, "btn-xs", true));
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
  if (e.target.closest("button")) return; // Enter y flechas dentro de un botón son del botón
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
