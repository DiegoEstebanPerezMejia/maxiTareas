// Panel de pedidos de la empresa: pedidos, productos, clientes y configuración.
let orderCfg = null; // { config, templates, members, warning }
let orderPage = 1, productPage = 1;
const $ = (id) => document.getElementById(id);
const run = async (fn) => { try { await fn(); } catch (e) { toast(e.message, true); } };

const templateOptions = (selected, empty) => [el("option", { value: "", text: empty }),
  ...orderCfg.templates.map((t) => el("option", { value: t.id, text: `${t.name} (${t.steps.length} paso${t.steps.length === 1 ? "" : "s"})`, selected: t.id === selected }))];
const memberOptions = (selected, empty) => [el("option", { value: "", text: empty }),
  ...orderCfg.members.map((m) => el("option", { value: m.id, text: `${m.display} (${m.name})`, selected: m.id === selected }))];
const fillName = (pattern, folio, customer, process) => pattern.replaceAll("{folio}", folio).replaceAll("{proceso}", process)
  .replaceAll("{fecha}", new Date().toLocaleDateString("es-MX", { day: "2-digit", month: "2-digit", year: "numeric" })).replaceAll("{cliente}", customer);

// ------------------------------------------------------------------ pedidos
$("orderStatus").replaceChildren(el("option", { value: "", text: "Todos los estados" }),
  ...Object.entries(ORDER_STATUS).map(([k, v]) => el("option", { value: k, text: v })));

async function loadOrders(page = orderPage) {
  await run(async () => {
    const data = await api(`/api/empresa/pedidos?${new URLSearchParams({ q: $("orderSearch").value, estado: $("orderStatus").value, page })}`);
    orderPage = data.page;
    $("orderRows").replaceChildren(...data.items.map(orderRow));
    if (!data.items.length) $("orderRows").append(el("tr", {}, el("td", { colspan: 7, class: "muted",
      text: $("orderSearch").value || $("orderStatus").value ? "Ningún pedido coincide." : "Aún no hay pedidos. Da de alta productos y clientes para empezar." })));
    renderPager($("orderPager"), data, loadOrders);
  });
}

function orderRow(o) {
  const cancelled = o.status === "cancelado";
  // Con proceso, el estado sale de sus tareas; sin proceso, lo cambia la empresa.
  const status = cancelled || o.progress ? orderPill(o.status)
    : el("select", { class: "compact", "aria-label": `Estado del pedido ${o.folio}`, onchange: (e) => patchOrder(o, { status: e.target.value }) },
        ...["recibido", "en_proceso", "completado"].map((k) => el("option", { value: k, text: ORDER_STATUS[k], selected: k === o.status })));
  const process = o.process
    ? el("div", {}, el("a", { href: "/tablero#procesos", text: o.process.name }),
        o.progress ? el("div", { class: "muted small", text: `${o.progress.done} de ${o.progress.total} pasos` }) : null)
    : cancelled ? "—" : el("div", {},
        o.process_error ? el("div", { class: "warn", text: o.process_error }) : null,
        el("button", { class: "btn btn-small btn-ghost", title: "Elegir el proceso que seguirá este pedido", onclick: () => openProcess(o) }, "Asignar proceso"));
  return el("tr", { class: cancelled ? "row-inactive" : "" },
    el("td", {}, el("strong", { text: `#${o.folio}` }), el("div", { class: "muted small", text: orderDate(o.created_at) })),
    el("td", { text: o.customer }), el("td", {}, status), el("td", {}, process),
    el("td", { class: "center" }, o.process ? el("input", { type: "checkbox", checked: o.process.show_in_timeline, disabled: cancelled,
      "aria-label": `Mostrar el pedido ${o.folio} en la línea de tiempo`, onchange: (e) => patchOrder(o, { show_in_timeline: e.target.checked }) }) : "—"),
    el("td", { class: "num", text: money(o.total) }),
    el("td", { class: "actions" },
      el("button", { class: "btn btn-small btn-ghost", title: "Ver productos, cantidades e importes", onclick: () => openOrder(o.id) }, "Ver"),
      o.process && !cancelled ? el("button", { class: "btn btn-small btn-ghost", title: "Borrar el proceso del pedido y sus tareas", onclick: () => removeProcess(o) }, "Quitar proceso") : null,
      cancelled ? null : el("button", { class: "btn btn-small btn-link", title: "Cancelar el pedido de forma definitiva", onclick: () => cancelOrder(o) }, "Cancelar pedido")));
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

function renderProcessSteps() {
  const tpl = orderCfg.templates.find((t) => String(t.id) === $("opTemplate").value);
  $("opName").value = fillName(orderCfg.config.process_name, processOrder.folio, processOrder.customer, tpl ? tpl.name : "");
  const active = (id) => orderCfg.members.some((m) => m.id === id);
  $("opSteps").replaceChildren(...(tpl ? tpl.steps : []).map((s) => {
    const suggested = [s.default_assignee_id, orderCfg.config.fallback_assignee_id].find(active) || null;
    return el("div", { class: "step-row" }, el("span", { class: "stage-badge", text: `Etapa ${s.stage}` }), el("strong", { text: s.title }),
      el("select", { "data-step": s.id, required: true, "aria-label": `Responsable de ${s.title}` }, ...memberOptions(suggested, "— Responsable —")));
  }));
}
$("opTemplate").addEventListener("change", renderProcessSteps);
$("processForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  run(async () => {
    const assignees = {};
    $("opSteps").querySelectorAll("select").forEach((s) => (assignees[s.dataset.step] = Number(s.value)));
    await api(`/api/empresa/pedidos/${processOrder.id}/proceso`, { method: "POST", body: {
      template_id: Number($("opTemplate").value), name: $("opName").value, assignees, show_in_timeline: $("opTimeline").checked } });
    $("processDialog").close();
    toast("Proceso creado");
    loadOrders();
  });
});

// ------------------------------------------------------------------ productos
async function loadProducts(page = productPage) {
  await run(async () => {
    const data = await api(`/api/empresa/productos?${new URLSearchParams({ q: $("productSearch").value, page })}`);
    productPage = data.page;
    $("productRows").replaceChildren(...data.items.map((p) => el("tr", { class: p.active ? "" : "row-inactive" },
      el("td", { text: p.sku }), el("td", { text: p.name }),
      ...p.prices.map((v) => el("td", { class: "num", text: v ? money(v) : "—" })),
      el("td", { class: "actions" },
        el("button", { class: "btn btn-small btn-ghost", title: "Cambiar clave, artículo o precios", onclick: () => openProduct(p) }, "Editar"),
        el("button", { class: "btn btn-small btn-ghost", title: p.active ? "Los clientes dejarán de verlo" : "Los clientes volverán a verlo",
          onclick: () => toggleProduct(p) }, p.active ? "Ocultar" : "Mostrar")))));
    if (!data.items.length) $("productRows").append(el("tr", {}, el("td", { colspan: 11, class: "muted",
      text: $("productSearch").value ? "Ningún producto coincide." : "Aún no hay productos. Carga un CSV o agrégalos a mano." })));
    renderPager($("productPager"), data, loadProducts);
  });
}

async function toggleProduct(p) {
  await run(() => api(`/api/empresa/productos/${p.id}`, { method: "PATCH", body: { active: !p.active } }));
  loadProducts();
}

let editingProduct = null;
function openProduct(p = null) {
  editingProduct = p;
  const f = $("productForm");
  f.reset();
  $("productTitle").textContent = p ? "Editar producto" : "Nuevo producto";
  if (p) {
    f.elements.sku.value = p.sku;
    f.elements.name.value = p.name;
    p.prices.forEach((v, i) => (f.elements[`price${i + 1}`].value = v ?? ""));
  }
  $("productDialog").showModal();
}
$("newProduct").addEventListener("click", () => openProduct());
$("productForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  run(async () => {
    const d = formData(ev.target);
    const body = { sku: d.sku, name: d.name, prices: Array.from({ length: 8 }, (_, i) => d[`price${i + 1}`]) };
    await api(editingProduct ? `/api/empresa/productos/${editingProduct.id}` : "/api/empresa/productos",
      { method: editingProduct ? "PATCH" : "POST", body });
    $("productDialog").close();
    toast("Producto guardado");
    loadProducts();
  });
});

// ---- CSV de productos: primero se revisa, después se confirma
let importing = null;
$("importBtn").addEventListener("click", () => $("importFile").click());
$("importFile").addEventListener("change", () => {
  importing = $("importFile").files[0];
  $("importFile").value = "";
  if (importing) run(async () => {
    const r = await sendImport(false);
    const total = r.created + r.updated;
    $("importBody").replaceChildren(...[
      el("p", {}, el("strong", { text: importing.name }), `: ${r.created} producto${r.created === 1 ? "" : "s"} nuevo${r.created === 1 ? "" : "s"} y ${r.updated} por actualizar.`),
      r.sample.length ? el("div", { class: "table-wrap" }, el("table", { class: "table table-tight" },
        el("thead", {}, el("tr", {}, el("th", { text: "Clave" }), el("th", { text: "Artículo" }), ...r.sample[0].prices.map((_, i) => el("th", { class: "num", text: `P${i + 1}` })))),
        el("tbody", {}, ...r.sample.map((s) => el("tr", {}, el("td", { text: s.sku }), el("td", { text: s.name }),
          ...s.prices.map((v) => el("td", { class: "num", text: v ? money(v) : "—" }))))))) : null,
      total > r.sample.length ? el("p", { class: "muted small", text: `Se muestran los primeros ${r.sample.length}.` }) : null,
      csvErrors(r.errors, r.error_count)].filter(Boolean));
    $("importConfirm").disabled = !total;
    $("importConfirm").textContent = total ? `Cargar ${total} producto${total === 1 ? "" : "s"}` : "Nada que cargar";
    $("importDialog").showModal();
  });
});

function sendImport(confirmed) {
  const body = new FormData();
  body.append("archivo", importing);
  if (confirmed) body.append("confirmar", "1");
  return api("/api/empresa/productos/csv", { method: "POST", body });
}

$("importConfirm").addEventListener("click", () => run(async () => {
  $("importConfirm").disabled = true;
  try {
    const r = await sendImport(true);
    $("importDialog").close();
    toast(`${r.created} productos nuevos y ${r.updated} actualizados`);
    loadProducts(1);
  } finally { $("importConfirm").disabled = false; }
}));

// ------------------------------------------------------------------ clientes
async function loadCustomers() {
  await run(async () => {
    const customers = await api("/api/empresa/clientes");
    $("customerRows").replaceChildren(...customers.map((c) => el("tr", { class: c.active ? "" : "row-inactive" },
      el("td", {}, el("input", { class: "inline-input wide", value: c.name, maxlength: 150, "aria-label": "Nombre del cliente", onchange: (e) => patchCustomer(c, { name: e.target.value }) })),
      el("td", {}, el("input", { class: "inline-input", value: c.username, maxlength: 80, autocapitalize: "none", "aria-label": `Usuario de ${c.name}`,
        onchange: (e) => patchCustomer(c, { username: e.target.value }) })),
      el("td", {}, el("select", { class: "compact", "aria-label": `Lista de precios de ${c.name}`, onchange: (e) => patchCustomer(c, { price_list: Number(e.target.value) }) },
        ...Array.from({ length: 8 }, (_, i) => el("option", { value: i + 1, text: `Precio ${i + 1}`, selected: c.price_list === i + 1 })))),
      el("td", { class: "num", text: c.orders }),
      el("td", {}, el("span", { class: `pill ${c.active ? "pill-on" : "pill-off"}`, text: c.active ? "Activo" : "Sin acceso" })),
      el("td", { class: "actions" },
        el("button", { class: "btn btn-small " + (c.active ? "btn-red" : "btn-green"), title: c.active ? "Impedir que haga pedidos" : "Permitir que vuelva a entrar", onclick: () => patchCustomer(c, { active: !c.active }) }, c.active ? "Quitar acceso" : "Dar acceso"),
        el("button", { class: "btn btn-small btn-ghost", title: "Poner una contraseña nueva", onclick: () => {
          const password = prompt(`Nueva contraseña para ${c.name} (mín. 6 caracteres):`);
          if (password) patchCustomer(c, { password });
        } }, "Contraseña")))));
    if (!customers.length) $("customerRows").append(el("tr", {}, el("td", { colspan: 6, class: "muted", text: "Aún no hay clientes." })));
  });
}

async function patchCustomer(c, body) {
  await run(async () => { await api(`/api/empresa/clientes/${c.id}`, { method: "PATCH", body }); toast("Cliente actualizado"); });
  loadCustomers();
}

$("customerForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  run(async () => {
    const c = await api("/api/empresa/clientes", { method: "POST", body: formData(ev.target) });
    ev.target.reset();
    toast(`${c.name} agregado. Entra con el usuario ${c.username}.`);
    loadCustomers();
  });
});

// ------------------------------------------------------------------ configuración
const cfgForm = $("configForm");
function renderConfig() {
  const c = orderCfg.config;
  $("cfgTemplate").replaceChildren(...templateOptions(c.template_id, "— Ninguno —"));
  $("cfgNoTemplates").hidden = orderCfg.templates.length > 0;
  $("cfgFallback").replaceChildren(...memberOptions(c.fallback_assignee_id, "— Ninguno —"));
  cfgForm.elements.auto_process.checked = c.auto_process;
  cfgForm.elements.show_in_timeline.checked = c.show_in_timeline;
  $("cfgName").value = c.process_name;
  $("cfgWarning").hidden = !orderCfg.warning;
  $("cfgWarning").textContent = orderCfg.warning || "";
  previewName();
}
function previewName() {
  const tpl = orderCfg.templates.find((t) => String(t.id) === $("cfgTemplate").value);
  $("cfgPreview").textContent = fillName($("cfgName").value, "125", "Ferretería López", tpl ? tpl.name : "Proceso");
}
$("cfgTokens").append(...["{folio}", "{cliente}", "{proceso}", "{fecha}"].map((t) => el("button", { type: "button", class: "team-btn", title: `Insertar ${t} en el nombre`, onclick: () => {
  const f = $("cfgName");
  f.setRangeText(t, f.selectionStart, f.selectionEnd, "end");
  f.focus();
  previewName();
} }, t)));
cfgForm.addEventListener("input", previewName);
cfgForm.addEventListener("submit", (ev) => {
  ev.preventDefault();
  run(async () => {
    const f = cfgForm.elements;
    orderCfg = await api("/api/empresa/pedidos/config", { method: "PATCH", body: {
      template_id: Number(f.template_id.value) || null, fallback_assignee_id: Number(f.fallback_assignee_id.value) || null,
      process_name: f.process_name.value, auto_process: f.auto_process.checked, show_in_timeline: f.show_in_timeline.checked } });
    renderConfig();
    toast("Configuración guardada");
  });
});

// ------------------------------------------------------------------ inicio
document.querySelectorAll("dialog [data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));
$("orderSearch").addEventListener("input", debounce(() => loadOrders(1)));
$("orderStatus").addEventListener("change", () => loadOrders(1));
$("productSearch").addEventListener("input", debounce(() => loadProducts(1)));
run(async () => {
  orderCfg = await api("/api/empresa/pedidos/config");
  renderConfig();
  setupTabs((tab) => ({ pedidos: loadOrders, productos: loadProducts, clientes: loadCustomers, config: () => {} })[tab]());
});
// Pedidos nuevos sin recargar la página (sin interrumpir un diálogo ni una edición).
setInterval(() => {
  const busy = document.hidden || document.querySelector("dialog[open]") || document.activeElement?.closest("#orderRows");
  if (orderCfg && !busy && !document.querySelector('[data-panel="pedidos"]').hidden) loadOrders();
}, 30000);
