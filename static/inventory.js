// Pestaña de inventario: existencias por almacén y movimientos registrados.
let inventoryCfg = null;

async function loadInventory() {
  await run(async () => {
    inventoryCfg = await api("/api/inventario/config");
    const chosen = $("stockWarehouse").value;
    $("stockWarehouse").replaceChildren(el("option", { value: "", text: "Todos los almacenes" }),
      ...inventoryCfg.warehouses.map((w) => el("option", { value: w.id, text: w.name, selected: String(w.id) === chosen })));
    if (!$("movementKind").options.length) $("movementKind").replaceChildren(el("option", { value: "", text: "Todos los movimientos" }),
      ...Object.entries(inventoryCfg.all_kinds).map(([k, t]) => el("option", { value: k, text: t })));
    await Promise.all([loadStock(1), loadMovements(1)]);
  });
}

async function loadStock(page = 1) {
  await run(async () => {
    const data = await api(`/api/inventario/existencias?${new URLSearchParams({ q: $("stockSearch").value, almacen: $("stockWarehouse").value, nivel: $("stockLevel").value, page })}`);
    $("stockRows").replaceChildren(...data.items.map((p) => el("tr", {}, el("td", { text: p.sku }), el("td", { text: p.name }), el("td", { text: p.family || "—" }),
      el("td", { class: `num ${p.stock < 0 ? "stock-negative" : p.stock === 0 ? "muted" : ""}` }, el("strong", { text: quantityText(p.stock) })),
      el("td", { text: p.unit }), el("td", { class: "num", text: p.cost ? money(p.cost) : "—" }), el("td", { class: "num", text: money(p.value) }))));
    if (!data.items.length) $("stockRows").append(el("tr", {}, el("td", { colspan: 7, class: "muted", text: "No hay productos con estos filtros." })));
    renderPager($("stockPager"), data, loadStock);
  });
}

async function loadMovements(page = 1) {
  await run(async () => {
    const data = await api(`/api/inventario/movimientos?${new URLSearchParams({ tipo: $("movementKind").value, almacen: $("stockWarehouse").value, page })}`);
    $("movementRows").replaceChildren(...data.items.map((m) => el("tr", {}, el("td", {}, el("strong", { text: `#${m.folio}` })), el("td", { text: movementDate(m.date) }),
      el("td", { text: m.label }), el("td", { text: m.warehouse }), el("td", { text: m.supplier_name || (m.order_folio ? `Pedido #${m.order_folio}` : "—") }),
      el("td", { text: m.document || "—" }), el("td", { text: m.by }), el("td", { class: "num", text: m.total ? money(m.total) : "—" }),
      el("td", { class: "right" }, el("button", { class: "btn btn-small btn-ghost", title: "Ver los artículos de este movimiento", onclick: () => openMovement(m.id) }, "Ver")))));
    if (!data.items.length) $("movementRows").append(el("tr", {}, el("td", { colspan: 9, class: "muted", text: "Aún no hay movimientos. Pulsa Ctrl + M para registrar el primero." })));
    renderPager($("movementPager"), data, loadMovements);
  });
}

const movementDate = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("es-MX", { day: "numeric", month: "short", year: "numeric" });

async function openMovement(id) {
  await run(async () => {
    const m = await api(`/api/inventario/movimientos/${id}`);
    const dialog = el("dialog", { class: "dialog dialog-wide" });
    const row = (label, value) => value ? [el("dt", { text: label }), el("dd", { text: value })] : [];
    dialog.append(el("div", { class: "form" },
      el("div", { class: "detail-head" }, el("h2", { class: "detail-title", text: `${m.label} #${m.folio}` }),
        el("button", { class: "btn btn-small btn-ghost", title: "Cerrar el movimiento", onclick: () => dialog.close() }, "Cerrar")),
      el("dl", { class: "detail-meta" }, ...row("Fecha", movementDate(m.date)), ...row("Almacén", m.warehouse), ...row("Proveedor", [m.supplier_code, m.supplier_name].filter(Boolean).join(" · ")),
        ...row("Pedido", m.order_folio && `#${m.order_folio}`), ...row("Documento", m.document), ...row("Referencia", m.reference), ...row("Caja", m.register), ...row("Capturó", m.by), ...row("Observaciones", m.notes)),
      el("div", { class: "table-wrap" }, el("table", { class: "table table-tight" },
        el("thead", {}, el("tr", {}, ...["Clave", "Artículo", "Cantidad", "Unidad", "Costo", "Importe", "Existencia final"].map((h, i) => el("th", { class: [2, 4, 5, 6].includes(i) ? "num" : "", text: h })))),
        el("tbody", {}, ...m.items.map((i) => el("tr", {}, el("td", { text: i.sku }), el("td", { text: i.name }), el("td", { class: "num", text: quantityText(i.quantity) }),
          el("td", { text: i.factor === 1 ? i.unit : `${i.unit} × ${quantityText(i.factor)}` }), el("td", { class: "num", text: money(i.cost) }), el("td", { class: "num", text: money(i.amount) }), el("td", { class: "num", text: quantityText(i.stock_after) })))))),
      m.kind === "compra" ? el("div", { class: "muted small right", text: `Subtotal ${money(m.subtotal)} · Descuento ${money(m.discount)} · IEPS ${money(m.ieps)} · IVA ${money(m.iva)} · FPGC ${money(m.fpgc)}` }) : null,
      m.total ? el("div", { class: "cart-total" }, el("span", { text: "Total" }), el("strong", { text: money(m.total) })) : null));
    dialog.addEventListener("close", () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
  });
}

$("stockSearch").addEventListener("input", debounce(() => loadStock(1)));
$("stockLevel").addEventListener("change", () => loadStock(1));
$("stockWarehouse").addEventListener("change", () => { loadStock(1); loadMovements(1); });
$("movementKind").addEventListener("change", () => loadMovements(1));
Movements.onSaved.push(() => { if (!document.querySelector('[data-panel="inventario"]').hidden) loadInventory(); });
$("newWarehouse")?.addEventListener("click", () => run(async () => {
  const name = prompt("Nombre del nuevo almacén o tienda:");
  if (!name) return;
  await api("/api/inventario/almacenes", { method: "POST", body: { name } });
  toast("Almacén agregado");
  if (ACCESS.admin) { orderCfg = await api("/api/empresa/pedidos/config"); renderConfig(); }
  loadInventory();
}));
$("renameWarehouse")?.addEventListener("click", () => run(async () => {
  const w = inventoryCfg.warehouses.find((x) => String(x.id) === $("stockWarehouse").value) || (inventoryCfg.warehouses.length === 1 ? inventoryCfg.warehouses[0] : null);
  if (!w) { toast("Primero elige un almacén en la lista.", true); return; }
  const name = prompt("Nuevo nombre del almacén:", w.name);
  if (!name || name === w.name) return;
  await api(`/api/inventario/almacenes/${w.id}`, { method: "PATCH", body: { name } });
  orderCfg = await api("/api/empresa/pedidos/config");
  renderConfig();
  loadInventory();
}));
