// Pedidos: los ve la empresa y los usuarios que ella elige; solo algunos pueden editarlos.
let orderCfg = null; // { config, templates, members, warning }
let orderPage = 1;
const CAN_EDIT = ACCESS.orders === "editar";

const templateOptions = (selected, empty) => [el("option", { value: "", text: empty }),
  ...orderCfg.templates.map((t) => el("option", { value: t.id, text: `${t.name} (${t.steps.length} paso${t.steps.length === 1 ? "" : "s"})`, selected: t.id === selected }))];
const memberOptions = (selected, empty) => [el("option", { value: "", text: empty }),
  ...orderCfg.members.map((m) => el("option", { value: m.id, text: `${m.display} (${m.name})`, selected: m.id === selected }))];
const fillName = (pattern, folio, customer, process) => pattern.replaceAll("{folio}", folio).replaceAll("{proceso}", process)
  .replaceAll("{fecha}", new Date().toLocaleDateString("es-MX", { day: "2-digit", month: "2-digit", year: "numeric" })).replaceAll("{cliente}", customer);

// ------------------------------------------------------------------ pedidos
function fillStatusFilter() {
  $("orderStatus").replaceChildren(el("option", { value: "", text: "Todos los estados" }),
    ...Object.entries(ORDER_STATUS).map(([k, v]) => el("option", { value: k, text: v })),
    ...orderCfg.stages.map((s) => el("option", { value: `etapa:${s.id}`, text: stageText(s) })));
}

async function loadOrders(page = orderPage) {
  await run(async () => {
    const data = await api(`/api/empresa/pedidos?${new URLSearchParams({ q: $("orderSearch").value, estado: $("orderStatus").value, page })}`);
    orderPage = data.page;
    $("orderRows").replaceChildren(...data.items.map(orderRow));
    if (!data.items.length) $("orderRows").append(el("tr", {}, el("td", { colspan: 8, class: "muted",
      text: $("orderSearch").value || $("orderStatus").value ? "Ningún pedido coincide." : "Aún no hay pedidos. Da de alta productos y clientes para empezar." })));
    renderPager($("orderPager"), data, loadOrders);
  });
}

function orderRow(o) {
  const cancelled = o.status === "cancelado";
  let status = orderPill(o);
  if (CAN_EDIT && !cancelled && orderCfg.stages.length) {
    // Sin estado elegido se muestra el avance (el de su proceso, si tiene).
    const known = !o.stage || orderCfg.stages.some((s) => s.id === o.stage.id);
    status = el("select", { class: `compact order-select order-${o.status}`, "aria-label": `Estado del pedido ${o.folio}`, onchange: (e) => patchOrder(o, { stage_id: Number(e.target.value) || null }) },
      el("option", { value: "", text: !o.stage ? ORDER_STATUS[o.status] : o.process ? "Según su proceso" : "Recibido", selected: !o.stage }),
      ...(known ? orderCfg.stages : [o.stage, ...orderCfg.stages]).map((s) => el("option", { value: s.id, text: stageText(s), selected: s.id === o.stage?.id })));
  } else if (CAN_EDIT && !cancelled && !o.progress) {
    status = el("select", { class: "compact", "aria-label": `Estado del pedido ${o.folio}`, onchange: (e) => patchOrder(o, { status: e.target.value }) },
      ...["recibido", "en_proceso", "completado"].map((k) => el("option", { value: k, text: ORDER_STATUS[k], selected: k === o.status })));
  }
  const process = o.process
    ? el("div", {}, el("a", { href: "/tablero#procesos", text: o.process.name }),
        o.progress ? el("div", { class: "muted small", text: `${o.progress.done} de ${o.progress.total} pasos` }) : null)
    : cancelled || !CAN_EDIT ? "—" : el("div", {},
        o.process_error ? el("div", { class: "warn", text: o.process_error }) : null,
        el("button", { class: "btn btn-small btn-ghost", title: "Elegir el proceso que seguirá este pedido", onclick: () => openProcess(o) }, "Asignar proceso"));
  const { reviewed, lines, complete } = o.supply;
  const supply = !reviewed ? el("span", { class: "muted", text: "Sin surtir" })
    : el("span", { class: `pill ${complete === lines ? "pill-on" : "pill-part"}`, "data-tip": `${complete} de ${lines} productos completos, ${reviewed} revisados`, text: `${complete} de ${lines}` });
  return el("tr", { class: `order-row-${o.status}` + (cancelled ? " row-inactive" : "") },
    el("td", {}, el("strong", { text: `#${o.folio}` }), el("div", { class: "muted small", text: orderDate(o.created_at) })),
    el("td", { text: o.customer }), el("td", {}, status), el("td", {}, supply), el("td", {}, process),
    el("td", { class: "center" }, o.process ? el("input", { type: "checkbox", checked: o.process.show_in_timeline, disabled: cancelled || !CAN_EDIT,
      "aria-label": `Mostrar el pedido ${o.folio} en la línea de tiempo`, onchange: (e) => patchOrder(o, { show_in_timeline: e.target.checked }) }) : "—"),
    el("td", { class: "num", text: money(o.total) }),
    el("td", { class: "actions" },
      el("button", { class: "btn btn-small btn-ghost", title: CAN_EDIT && !cancelled ? "Ver el pedido y marcar qué productos se tuvieron" : "Ver productos, cantidades e importes", onclick: () => openOrder(o.id, () => loadOrders()) }, CAN_EDIT && !cancelled ? "Ver y surtir" : "Ver"),
      CAN_EDIT && o.process && !cancelled ? el("button", { class: "btn btn-small btn-ghost", title: "Borrar el proceso del pedido y sus tareas", onclick: () => removeProcess(o) }, "Quitar proceso") : null,
      cancelled || !CAN_EDIT ? null : el("button", { class: "btn btn-small btn-link", title: "Cancelar el pedido de forma definitiva", onclick: () => cancelOrder(o) }, "Cancelar pedido")));
}

async function patchOrder(o, body) {
  await run(() => api(`/api/empresa/pedidos/${o.id}`, { method: "PATCH", body }));
  loadOrders();
}

async function removeProcess(o) {
  if (!confirm(`¿Quitar el proceso "${o.process.name}" del pedido #${o.folio}? Se eliminarán sus tareas, también las completadas.`)) return;
  await run(() => api(`/api/empresa/pedidos/${o.id}/proceso`, { method: "DELETE" }));
  loadOrders();
}

async function cancelOrder(o) {
  const open = o.progress ? o.progress.total - o.progress.done : 0;
  if (!confirm(`¿Cancelar el pedido #${o.folio} de ${o.customer}? No se puede deshacer.`
    + (o.supply.reviewed ? "\nLo que ya se surtió regresa al inventario." : "")
    + (open ? `\nSe eliminarán ${open} tarea${open === 1 ? "" : "s"} sin completar de su proceso.` : ""))) return;
  await run(() => api(`/api/empresa/pedidos/${o.id}/cancelar`, { method: "POST", body: {} }));
  loadOrders();
}

// ---- elegir el proceso de un pedido
let processOrder = null;
function openProcess(o) {
  if (!orderCfg.templates.length) { toast("Primero crea un proceso preestablecido en Administrar.", true); return; }
  processOrder = o;
  $("processTitle").textContent = `Proceso del pedido #${o.folio}`;
  $("opTemplate").replaceChildren(...templateOptions(orderCfg.config.template_id, "— Elige un proceso —"));
  $("opTimeline").checked = orderCfg.config.show_in_timeline;
  renderProcessSteps();
  $("processDialog").showModal();
}

// Fecha de hoy + N días, según el plazo del paso.
function dayPlus(days) {
  if (days === null || days === undefined) return null;
  const d = new Date(`${orderCfg.today}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

function renderProcessSteps() {
  const tpl = orderCfg.templates.find((t) => String(t.id) === $("opTemplate").value);
  $("opName").value = fillName(orderCfg.config.process_name, processOrder.folio, processOrder.customer, tpl ? tpl.name : "");
  const active = (id) => orderCfg.members.some((m) => m.id === id);
  $("opSteps").replaceChildren(...(tpl ? tpl.steps : []).map((s) => {
    const suggested = [s.default_assignee_id, orderCfg.config.fallback_assignee_id].find(active) || null;
    return el("div", { class: "step-row" }, el("span", { class: "stage-badge", text: `Etapa ${s.stage}` }), el("strong", { text: s.title }),
      el("select", { "data-step": s.id, required: true, "aria-label": `Responsable de ${s.title}` }, ...memberOptions(suggested, "— Responsable —")),
      el("input", { type: "date", "data-due": s.id, min: orderCfg.today, required: orderCfg.require_due, value: dayPlus(s.due_days), "aria-label": `Fecha de término de ${s.title}`,
        "data-tip": orderCfg.require_due ? "Fecha de término (obligatoria)" : "Fecha de término (opcional)" }));
  }));
}
if (CAN_EDIT) $("opTemplate").addEventListener("change", renderProcessSteps);
if (CAN_EDIT) $("processForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  run(async () => {
    const assignees = {};
    $("opSteps").querySelectorAll("select").forEach((s) => (assignees[s.dataset.step] = Number(s.value)));
    await api(`/api/empresa/pedidos/${processOrder.id}/proceso`, { method: "POST", body: {
      template_id: Number($("opTemplate").value), name: $("opName").value, assignees, show_in_timeline: $("opTimeline").checked,
      due_dates: Object.fromEntries([...$("opSteps").querySelectorAll("input[data-due]")].map((i) => [i.dataset.due, i.value])) } });
    $("processDialog").close();
    toast("Proceso creado");
    loadOrders();
  });
});

// ------------------------------------------------------------------ inicio
document.querySelectorAll("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));
if (ACCESS.orders) {
  $("orderSearch").addEventListener("input", debounce(() => loadOrders(1)));
  $("orderStatus").addEventListener("change", () => loadOrders(1));
}
run(async () => {
  if (ACCESS.orders) { orderCfg = await api("/api/empresa/pedidos/config"); fillStatusFilter(); }
  if (ACCESS.admin) renderConfig();
  setupTabs((tab) => ({ pedidos: () => loadOrders(), productos: () => loadProducts(), inventario: () => loadInventory(), documentos: () => loadDocuments(),
    clientes: () => loadCustomers(), usuarios: () => loadAccess(), config: () => {} })[tab]());
});
// Pedidos nuevos sin recargar la página (sin interrumpir un diálogo ni una edición).
setInterval(() => {
  const busy = document.hidden || document.querySelector("dialog[open]") || document.activeElement?.closest("#orderRows");
  if (ACCESS.orders && orderCfg && !busy && !document.querySelector('[data-panel="pedidos"]').hidden) loadOrders();
}, 30000);
