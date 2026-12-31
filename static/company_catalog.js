// Catálogo, clientes, permisos y configuración: solo la cuenta de la empresa.
let productPage = 1;
let productTotal = 0;
const pickedProducts = new Set(); // marcados para eliminar, también entre páginas
const PRODUCT_COLUMNS = [["family", "Familia"], ["subfamily", "Subfamilia"], ["category1", "Categoría 1"], ["category2", "Categoría 2"], ["kind", "Tipo"]];
const priceName = (n) => orderCfg.config.price_names[n] ? `${n} · ${orderCfg.config.price_names[n]}` : `Precio ${n}`;
const priceNumbers = () => Array.from({ length: orderCfg.config.price_count }, (_, i) => i + 1);
const priceOptions = (selected) => priceNumbers().map((n) => el("option", { value: n, text: priceName(n), selected: n === selected }));

// ------------------------------------------------------------------ productos
async function loadProducts(page = productPage) {
  await run(async () => {
    const data = await api(`/api/empresa/productos?${new URLSearchParams({ q: $("productSearch").value, page })}`);
    productPage = data.page;
    productTotal = data.total;
    const pageBox = el("input", { type: "checkbox", "aria-label": "Marcar los productos de esta página", "data-tip": "Marcar o desmarcar los productos de esta página",
      checked: data.items.length > 0 && data.items.every((p) => pickedProducts.has(p.id)),
      onchange: (e) => { data.items.forEach((p) => (e.target.checked ? pickedProducts.add(p.id) : pickedProducts.delete(p.id))); loadProducts(); } });
    $("productHead").replaceChildren(el("th", {}, pageBox), el("th", { text: "Clave" }), el("th", { text: "Artículo" }),
      ...PRODUCT_COLUMNS.map(([, label]) => el("th", { text: label })), el("th", { class: "num", text: "Costo" }),
      ...priceNumbers().map((n) => el("th", { class: "num", text: priceName(n) })), el("th", {}));
    $("productRows").replaceChildren(...data.items.map((p) => el("tr", { class: p.active ? "" : "row-inactive" },
      el("td", {}, el("input", { type: "checkbox", checked: pickedProducts.has(p.id), "aria-label": `Marcar ${p.name}`,
        onchange: (e) => { if (e.target.checked) pickedProducts.add(p.id); else pickedProducts.delete(p.id); updateDeleteButtons(); } })),
      el("td", { text: p.sku }), el("td", { class: "cell-name", text: p.name }),
      ...PRODUCT_COLUMNS.map(([key]) => el("td", { text: p[key] || "—" })),
      el("td", { class: "num", text: p.cost === null ? "—" : money(p.cost) }),
      ...p.prices.map((v) => el("td", { class: "num", text: v ? money(v) : "—" })),
      el("td", { class: "actions" },
        el("button", { class: "btn btn-small btn-ghost", title: "Cambiar datos, costo o precios", onclick: () => openProduct(p) }, "Editar"),
        el("button", { class: "btn btn-small btn-ghost", title: p.active ? "Los clientes dejarán de verlo" : "Los clientes volverán a verlo",
          onclick: () => toggleProduct(p) }, p.active ? "Ocultar" : "Mostrar")))));
    if (!data.items.length) $("productRows").append(el("tr", {}, el("td", { colspan: 30, class: "muted",
      text: $("productSearch").value ? "Ningún producto coincide." : "Aún no hay productos. Carga un archivo o agrégalos a mano." })));
    renderPager($("productPager"), data, loadProducts);
    updateDeleteButtons();
  });
}

function updateDeleteButtons() {
  const n = pickedProducts.size;
  $("deleteSelected").disabled = !n;
  $("deleteSelected").textContent = n ? `Eliminar seleccionados (${n})` : "Eliminar seleccionados";
  $("deleteAll").disabled = !productTotal;
  $("deleteAll").textContent = $("productSearch").value ? `Eliminar los ${productTotal} encontrados` : "Eliminar todos";
}

async function deleteProducts(body, count) {
  if (!confirm(`¿Eliminar ${count} producto${count === 1 ? "" : "s"} del catálogo, con sus existencias?\nNo se puede deshacer. Los pedidos y movimientos ya hechos se conservan.`)) return;
  await run(async () => {
    const r = await api("/api/empresa/productos/eliminar", { method: "POST", body });
    pickedProducts.clear();
    toast(`${r.deleted} producto${r.deleted === 1 ? " eliminado" : "s eliminados"}`);
  });
  loadProducts(1);
}
$("deleteSelected").addEventListener("click", () => deleteProducts({ ids: [...pickedProducts] }, pickedProducts.size));
$("deleteAll").addEventListener("click", () => deleteProducts({ all: true, q: $("productSearch").value, expected: productTotal }, productTotal));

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
  $("productPrices").replaceChildren(...priceNumbers().map((n) => el("label", {}, priceName(n),
    el("input", { name: `price${n}`, inputmode: "decimal", value: p?.prices[n - 1] ?? "" }))));
  if (p) for (const key of ["sku", "name", "unit", "cost", ...PRODUCT_COLUMNS.map(([k]) => k)]) f.elements[key].value = p[key] ?? "";
  $("productDialog").showModal();
}
$("newProduct").addEventListener("click", () => openProduct());
$("productForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  run(async () => {
    const d = formData(ev.target);
    const body = { ...d, prices: priceNumbers().map((n) => d[`price${n}`]) };
    await api(editingProduct ? `/api/empresa/productos/${editingProduct.id}` : "/api/empresa/productos",
      { method: editingProduct ? "PATCH" : "POST", body });
    $("productDialog").close();
    toast("Producto guardado");
    loadProducts();
  });
});
$("productSearch").addEventListener("input", debounce(() => loadProducts(1)));

// ---- Excel o CSV: se reconocen las columnas, se pueden corregir y después se confirma
let importing = null;
$("importBtn").addEventListener("click", () => $("importFile").click());
$("importFile").addEventListener("change", () => {
  importing = $("importFile").files[0];
  $("importFile").value = "";
  if (importing) run(async () => { renderImport(await sendImport(null, false)); if (!$("importDialog").open) $("importDialog").showModal(); });
});

function sendImport(mapping, confirmed) {
  const body = new FormData();
  body.append("archivo", importing);
  if (mapping) body.append("columnas", JSON.stringify(mapping));
  if (confirmed) body.append("confirmar", "1");
  return api("/api/empresa/productos/archivo", { method: "POST", body });
}
const chosenColumns = () => Object.fromEntries([...$("importBody").querySelectorAll("select[data-col]")].map((s) => [s.dataset.col, s.value]));

function renderImport(r) {
  const fields = [["", "No usar"], ["sku", "Clave"], ["name", "Artículo"], ...PRODUCT_COLUMNS, ["unit", "Unidad"], ["cost", "Costo"],
    ...Array.from({ length: MAX_PRICES }, (_, i) => [`price${i + 1}`, `Precio ${i + 1}`])];
  const total = r.created + r.updated;
  const prices = r.columns.filter((c) => c.field.startsWith("price")).length;
  const hasKey = r.columns.some((c) => c.field === "sku");
  $("importBody").replaceChildren(...[
    el("p", {}, el("strong", { text: importing.name }), hasKey
      ? `: ${r.created} producto${r.created === 1 ? "" : "s"} nuevo${r.created === 1 ? "" : "s"}, ${r.updated} por actualizar y ${prices} precio${prices === 1 ? "" : "s"} por producto.`
      : ": indica cuál columna es la clave."),
    el("div", { class: "table-wrap import-columns" }, el("table", { class: "table table-tight" },
      el("thead", {}, el("tr", {}, el("th", { text: "Columna del archivo" }), el("th", { text: "Ejemplo" }), el("th", { text: "Se guarda como" }))),
      el("tbody", {}, ...r.columns.map((c) => el("tr", { class: c.field ? "" : "row-inactive" },
        el("td", {}, el("strong", { text: c.header || `Columna ${c.index + 1}` })), el("td", { text: c.sample || "—" }),
        el("td", {}, el("select", { "data-col": c.index, "aria-label": `Dato de la columna ${c.header || c.index + 1}`, onchange: (e) => {
          // Un dato viene de una sola columna: la que lo tenía queda sin usar.
          $("importBody").querySelectorAll("select[data-col]").forEach((s) => { if (s !== e.target && s.value === e.target.value) s.value = ""; });
          run(async () => renderImport(await sendImport(chosenColumns(), false)));
        } }, ...fields.map(([v, t]) => el("option", { value: v, text: t, selected: v === c.field }))))))))),
    r.updated ? el("p", { class: "muted small", text: "En los productos que ya existen solo cambian los datos que trae el archivo." }) : null,
    csvErrors(r.errors, r.error_count)].filter(Boolean));
  $("importConfirm").disabled = !total;
  $("importConfirm").textContent = total ? `Cargar ${total} producto${total === 1 ? "" : "s"}` : "Nada que cargar";
}

$("importConfirm").addEventListener("click", () => run(async () => {
  $("importConfirm").disabled = true;
  try {
    const r = await sendImport(chosenColumns(), true);
    $("importDialog").close();
    toast(`${r.created} productos nuevos y ${r.updated} actualizados`);
    orderCfg = await api("/api/empresa/pedidos/config"); // pudo cambiar cuántos precios hay y su nombre
    renderConfig();
    loadProducts(1);
  } finally { $("importConfirm").disabled = false; }
}));

// ------------------------------------------------------------------ clientes
async function loadCustomers() {
  await run(async () => {
    $("customerPrice").replaceChildren(...priceOptions(Number($("customerPrice").value) || 1));
    const customers = await api("/api/empresa/clientes");
    $("customerRows").replaceChildren(...customers.map((c) => el("tr", { class: c.active ? "" : "row-inactive" },
      el("td", {}, el("input", { class: "inline-input wide", value: c.name, maxlength: 150, "aria-label": "Nombre del cliente", onchange: (e) => patchCustomer(c, { name: e.target.value }) })),
      el("td", {}, el("input", { class: "inline-input", value: c.username, maxlength: 80, autocapitalize: "none", "aria-label": `Usuario de ${c.name}`,
        onchange: (e) => patchCustomer(c, { username: e.target.value }) })),
      el("td", {}, el("select", { class: "compact", "aria-label": `Lista de precios de ${c.name}`, onchange: (e) => patchCustomer(c, { price_list: Number(e.target.value) }) },
        ...priceOptions(c.price_list))),
      el("td", { class: "center" }, el("input", { type: "checkbox", checked: !c.hide_prices, "aria-label": `${c.name} ve precios`,
        onchange: (e) => patchCustomer(c, { hide_prices: !e.target.checked }) })),
      el("td", { class: "num", text: c.orders }),
      el("td", {}, el("span", { class: `pill ${c.active ? "pill-on" : "pill-off"}`, text: c.active ? "Activo" : "Sin acceso" })),
      el("td", { class: "actions" },
        el("button", { class: "btn btn-small " + (c.active ? "btn-red" : "btn-green"), title: c.active ? "Impedir que haga pedidos" : "Permitir que vuelva a entrar", onclick: () => patchCustomer(c, { active: !c.active }) }, c.active ? "Quitar acceso" : "Dar acceso"),
        el("button", { class: "btn btn-small btn-ghost", title: "Poner una contraseña nueva", onclick: () => {
          const password = prompt(`Nueva contraseña para ${c.name} (mín. 6 caracteres):`);
          if (password) patchCustomer(c, { password });
        } }, "Contraseña")))));
    if (!customers.length) $("customerRows").append(el("tr", {}, el("td", { colspan: 7, class: "muted", text: "Aún no hay clientes." })));
  });
}

async function patchCustomer(c, body) {
  await run(async () => { await api(`/api/empresa/clientes/${c.id}`, { method: "PATCH", body }); toast("Cliente actualizado"); });
  loadCustomers();
}

const setPrices = (hide) => run(async () => {
  if (!confirm(hide ? "¿Ocultar los precios a todos los clientes?" : "¿Mostrar los precios a todos los clientes?")) return;
  await api("/api/empresa/clientes/precios", { method: "POST", body: { hide } });
  toast(hide ? "Precios ocultos para todos" : "Todos los clientes ven sus precios");
  loadCustomers();
});
$("hidePrices").addEventListener("click", () => setPrices(true));
$("showPrices").addEventListener("click", () => setPrices(false));

$("customerForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  run(async () => {
    const c = await api("/api/empresa/clientes", { method: "POST", body: formData(ev.target) });
    ev.target.reset();
    toast(`${c.name} agregado. Entra con el usuario ${c.username}.`);
    loadCustomers();
  });
});

// ------------------------------------------------------------------ usuarios con acceso
async function loadAccess() {
  await run(async () => {
    const members = (await api("/api/empresa/miembros")).filter((m) => m.active);
    const save = (m, body) => run(async () => { await api(`/api/empresa/permisos/${m.id}`, { method: "PATCH", body }); toast("Permisos guardados"); });
    const check = (m, key, label) => el("td", {}, el("input", { type: "checkbox", checked: m[key], "aria-label": `${label}: ${m.name}`,
      onchange: (e) => save(m, { [key]: e.target.checked }) }));
    $("accessRows").replaceChildren(...members.map((m) => el("tr", {},
      el("td", {}, el("strong", { text: m.display }), el("div", { class: "muted small", text: m.name })),
      el("td", {}, el("select", { class: "compact", "aria-label": `Pedidos: ${m.name}`, onchange: (e) => save(m, { order_access: e.target.value }) },
        ...[["no", "Sin acceso"], ["ver", "Ver"], ["editar", "Ver y editar"]].map(([v, t]) => el("option", { value: v, text: t, selected: v === m.order_access })))),
      check(m, "can_purchase", "Compras"), check(m, "can_adjust", "Ajustes"), check(m, "can_documents", "Consultar documentos"))));
    if (!members.length) $("accessRows").append(el("tr", {}, el("td", { colspan: 5, class: "muted", text: "Primero agrega miembros en Administrar." })));
  });
}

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
  cfgForm.elements.deduct_stock.checked = c.deduct_stock;
  $("cfgWarehouse").replaceChildren(...orderCfg.warehouses.map((w) => el("option", { value: w.id, text: w.name, selected: w.id === c.warehouse_id })));
  if (!orderCfg.warehouses.length) $("cfgWarehouse").append(el("option", { value: "", text: "Principal" }));
  $("cfgPriceCount").value = c.price_count;
  renderPriceNames(c.price_names);
  $("cfgWarning").hidden = !orderCfg.warning;
  $("cfgWarning").textContent = orderCfg.warning || "";
  previewName();
}
function renderPriceNames(names) {
  const n = Math.min(MAX_PRICES, Math.max(1, Number($("cfgPriceCount").value) || 1));
  $("cfgPriceNames").replaceChildren(...Array.from({ length: n }, (_, i) => el("label", {}, `Precio ${i + 1}`,
    el("input", { "data-price": i + 1, value: names[i + 1] || "", maxlength: 40, placeholder: "Nombre (opcional)" }))));
}
const typedPriceNames = () => Object.fromEntries([...$("cfgPriceNames").querySelectorAll("input")].map((i) => [i.dataset.price, i.value]));
$("cfgPriceCount").addEventListener("change", () => renderPriceNames({ ...orderCfg.config.price_names, ...typedPriceNames() }));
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
      process_name: f.process_name.value, auto_process: f.auto_process.checked, show_in_timeline: f.show_in_timeline.checked,
      deduct_stock: f.deduct_stock.checked, warehouse_id: Number(f.warehouse_id.value) || null,
      price_count: Number(f.price_count.value), price_names: typedPriceNames() } });
    renderConfig();
    toast("Configuración guardada");
  });
});

