// Pestaña de inventario: existencias por almacén.
let inventoryCfg = null;

async function loadInventory() {
  await run(async () => {
    inventoryCfg = await api("/api/inventario/config");
    const chosen = $("stockWarehouse").value;
    $("stockWarehouse").replaceChildren(el("option", { value: "", text: "Todos los almacenes" }),
      ...inventoryCfg.warehouses.map((w) => el("option", { value: w.id, text: w.name, selected: String(w.id) === chosen })));
    await loadStock(1);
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

$("stockSearch").addEventListener("input", debounce(() => loadStock(1)));
$("stockLevel").addEventListener("change", () => loadStock(1));
$("stockWarehouse").addEventListener("change", () => loadStock(1));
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
