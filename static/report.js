// Reporte de rendimiento: calificación de la empresa y de cada persona. La cuenta maestra compara empresas.
const $ = (id) => document.getElementById(id);
let companyId = null;

function range() {
  const now = new Date(), y = now.getFullYear(), m = now.getMonth();
  const day = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const spans = { month: [new Date(y, m, 1), new Date(y, m + 1, 0)], last: [new Date(y, m - 1, 1), new Date(y, m, 0)],
    quarter: [new Date(y, m - 2, 1), new Date(y, m + 1, 0)], year: [new Date(y, 0, 1), new Date(y, 11, 31)] };
  const value = $("period").value;
  if (value === "all") return {};
  if (value === "custom") return Object.fromEntries([["desde", $("from").value], ["hasta", $("to").value]].filter(([, v]) => v));
  return { desde: day(spans[value][0]), hasta: day(spans[value][1]) };
}

const grade = (score) => score === null ? "none" : score >= 90 ? "good" : score >= 70 ? "fair" : "poor";
function scoreCell(r) {
  return el("div", { class: `score score-${grade(r.score)}` }, el("strong", { text: r.score === null ? "Sin calificación" : `${r.score} / 100` }),
    el("span", { class: "score-bar" }, el("i", { style: `width:${r.score || 0}%` })));
}

async function refresh() {
  try {
    if (MASTER) {
      const rows = await api(`/api/maestra/reportes?${new URLSearchParams(range())}`);
      if (!rows.some((r) => r.id === companyId)) companyId = rows[0]?.id ?? null;
      $("companies").replaceChildren(...rows.map((r) => el("tr", { class: r.id === companyId ? "row-selected" : "" },
        el("td", {}, el("strong", { text: r.name }), r.active ? null : el("span", { class: "muted small", text: " (sin acceso)" })), el("td", {}, scoreCell(r)),
        el("td", { class: "num", text: r.on_time }), el("td", { class: "num", text: r.late }), el("td", { class: "num", text: r.waiting }), el("td", { class: "num", text: r.undated }),
        el("td", { class: "right" }, el("button", { class: "btn btn-small btn-ghost", title: `Ver el detalle de ${r.name}`, onclick: () => { companyId = r.id; refresh(); } }, "Ver detalle")))));
      if (!rows.length) { $("companies").append(el("tr", {}, el("td", { colspan: 7, class: "muted", text: "Aún no hay empresas." }))); $("report").replaceChildren(); return; }
    }
    const params = new URLSearchParams({ ...range(), ...(MASTER ? { empresa: companyId } : {}) });
    render(await api(`/api/reporte?${params}`), `/reporte.pdf?${params}`);
  } catch (e) { toast(e.message, true); }
}

function render(r, pdf) {
  const tile = (n, label, cls = "") => el("div", { class: `tile ${cls}` }, el("strong", { text: n }), el("span", { text: label }));
  const finished = (iso) => new Date(iso).toLocaleDateString("es-MX", { day: "numeric", month: "short", year: "numeric" });
  $("report").replaceChildren(
    el("section", { class: "panel" },
      el("div", { class: "panel-head" }, el("h2", { text: r.company.name }), el("a", { class: "btn btn-ghost", title: "Descargar este reporte en PDF", href: pdf }, "Descargar PDF")),
      el("div", { class: "report-top" },
        el("div", { class: `big-score score-${grade(r.score)}` }, el("strong", { text: r.score === null ? "—" : r.score }), el("span", { text: r.score === null ? "Sin calificación" : "de 100" })),
        el("div", { class: "tiles" }, tile(r.on_time, "A tiempo"), tile(r.late, `Fuera de tiempo${r.overdue ? ` (${r.overdue} sin completar)` : ""}`), tile(r.waiting, "En plazo o en revisión"), tile(r.undated, "Sin fecha de término"))),
      el("p", { class: "muted small", text: "Calificación = 100 × a tiempo ÷ (a tiempo + fuera de tiempo). Si la tarea pasa por revisión cuenta el día en que se envió, no lo que tardó la revisión. No cuentan las tareas sin fecha de término ni las que siguen en plazo o en revisión." })),
    el("section", { class: "panel" }, el("h2", { text: "Por persona" }), el("div", { class: "table-wrap" }, el("table", { class: "table" },
      el("thead", {}, el("tr", {}, ...["Persona", "Equipo", "Calificación"].map((h) => el("th", { text: h })), ...["A tiempo", "Fuera de tiempo", "En plazo o en revisión", "Sin fecha"].map((h) => el("th", { class: "num", text: h })))),
      el("tbody", {}, ...(r.members.length ? r.members.map((m) => el("tr", { class: m.active ? "" : "row-inactive" },
        el("td", {}, el("div", { class: "member-cell" }, avatar(m, "avatar-sm"), el("div", {}, el("strong", { text: m.display }), el("div", { class: "muted small", text: m.name })))),
        el("td", { text: m.team || "—" }), el("td", {}, scoreCell(m)), el("td", { class: "num", text: m.on_time }), el("td", { class: "num", text: m.late }), el("td", { class: "num", text: m.waiting }), el("td", { class: "num", text: m.undated })))
        : [el("tr", {}, el("td", { colspan: 7, class: "muted", text: "No hay tareas en este periodo." }))]))))),
    el("section", { class: "panel" }, el("h2", { text: "Tareas fuera de tiempo" }), el("div", { class: "table-wrap" }, el("table", { class: "table table-tight" },
      el("thead", {}, el("tr", {}, ...["#", "Tarea", "Responsable", "Asignó", "Fecha de término", "Se terminó"].map((h) => el("th", { text: h })), el("th", { class: "num", text: "Días tarde" }))),
      el("tbody", {}, ...(r.late_tasks.length ? r.late_tasks.map((t) => el("tr", {}, el("td", { text: t.id }), el("td", { text: t.title }), el("td", { text: t.who }), el("td", { text: t.by }), el("td", { text: fmtDay(t.due_on) }),
        el("td", {}, t.finished_at ? finished(t.finished_at) : el("span", { class: "due-late", text: "Sin terminar" })), el("td", { class: "num", text: t.days })))
        : [el("tr", {}, el("td", { colspan: 7, class: "muted", text: "Ninguna." }))])))),
      r.late > r.late_tasks.length ? el("p", { class: "muted small", text: `Se muestran ${r.late_tasks.length} de ${r.late}.` }) : ""));
}

$("period").addEventListener("change", () => {
  const custom = $("period").value === "custom";
  $("customDates").hidden = !custom;
  if (!custom || $("from").value || $("to").value) refresh();
});
["from", "to"].forEach((id) => $(id).addEventListener("change", refresh));
refresh();
