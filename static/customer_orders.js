// Portal del cliente: catálogo, pedido en curso (a mano o por CSV) y pedidos anteriores.
const CART_KEY = `maxitareas.pedido.${CUSTOMER_ID}`;
const productRows = document.getElementById("productRows");
const productSearch = document.getElementById("productSearch");
const cartLines = document.getElementById("cartLines");
const sendBtn = document.getElementById("sendOrder");
const goCart = document.getElementById("goCart");
goCart.addEventListener("click", () => { showTab("nuevo"); document.getElementById("cart").scrollIntoView({ behavior: "smooth" }); });
const csvResult = document.getElementById("csvResult");
const notes = document.getElementById("orderNotes");

const cart = new Map(); // id de producto -> cantidad
let quoted = { lines: [], total: "0.00", missing: [] };
let quoteRun = 0;

try {
  const saved = JSON.parse(localStorage.getItem(CART_KEY) || "null");
  if (saved) { saved.items.forEach(([id, qty]) => cart.set(id, qty)); notes.value = saved.notes || ""; }
} catch (_) { /* sin borrador */ }

function saveDraft() {
  try { localStorage.setItem(CART_KEY, JSON.stringify({ items: [...cart], notes: notes.value })); } catch (_) { /* opcional */ }
}
const cartItems = () => [...cart].map(([product_id, quantity]) => ({ product_id, quantity: String(quantity) }));

// Los importes siempre los calcula el servidor.
async function refreshCart() {
  saveDraft();
  const run = ++quoteRun;
  sendBtn.disabled = true;
  if (!cart.size) { quoted = { lines: [], total: "0.00", missing: [] }; renderCart(); return; }
  try {
    const result = await api("/api/cliente/cotizar", { method: "POST", body: { items: cartItems() } });
    if (run !== quoteRun) return; // ya hay un cambio más reciente
    quoted = result;
    if (quoted.missing.length) {
      quoted.missing.forEach((id) => cart.delete(id));
      saveDraft();
      toast("Se quitaron productos que ya no están disponibles.", true);
    }
    renderCart();
  } catch (e) { toast(e.message, true); }
}

function renderCart() {
  cartLines.replaceChildren(...quoted.lines.map((ln) => el("div", { class: "cart-line" },
    el("div", { class: "cart-name" }, el("strong", { text: ln.name }), el("div", { class: "muted small", text: ln.price === undefined ? ln.sku : `${ln.sku} · ${money(ln.price)}` })),
    el("input", { type: "number", min: "0", step: "any", value: ln.quantity, "aria-label": `Cantidad de ${ln.name}`,
      onchange: (e) => setQuantity(ln.id, e.target.value) }),
    el("span", { class: "num", text: SHOW_PRICES ? money(ln.subtotal) : "" }),
    el("button", { type: "button", class: "btn btn-xs btn-link", title: "Quitar", "aria-label": `Quitar ${ln.name}`,
      onclick: () => setQuantity(ln.id, 0) }, "✕"))));
  if (!quoted.lines.length) cartLines.append(el("p", { class: "muted small", text: "Agrega productos del catálogo o sube un archivo." }));
  if (SHOW_PRICES) document.getElementById("cartTotal").textContent = money(quoted.total);
  document.getElementById("clearCart").hidden = !quoted.lines.length;
  sendBtn.disabled = !quoted.lines.length;
  goCart.hidden = !quoted.lines.length;
  goCart.textContent = `Ver pedido (${quoted.lines.length}) ↓`;
}

function setQuantity(id, raw) {
  const qty = Number(raw);
  if (!(qty > 0)) cart.delete(id); else cart.set(id, qty);
  refreshCart();
}

async function loadProducts(page = 1) {
  try {
    const data = await api(`/api/cliente/productos?${new URLSearchParams({ q: productSearch.value, page })}`);
    productRows.replaceChildren(...data.items.map((p) => {
      const qty = el("input", { type: "number", min: "0", step: "any", value: "1", class: "qty", "aria-label": `Cantidad de ${p.name}` });
      const add = () => {
        const n = Number(qty.value);
        if (!(n > 0)) { toast("Escribe una cantidad mayor a cero.", true); return; }
        cart.set(p.id, Math.round(((cart.get(p.id) || 0) + n) * 1000) / 1000);
        qty.value = "1";
        toast(`${p.name} agregado`);
        refreshCart();
      };
      qty.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
      return el("tr", {}, el("td", { text: p.sku }), el("td", {}, p.name, el("div", { class: "muted small only-mobile", text: p.sku })), SHOW_PRICES ? el("td", { class: "num", text: money(p.price) }) : null,
        el("td", {}, qty), el("td", { class: "right" }, el("button", { type: "button", class: "btn btn-small btn-primary", title: "Agregar esta cantidad a tu pedido", onclick: add }, "Agregar")));
    }));
    if (!data.items.length) productRows.append(el("tr", {}, el("td", { colspan: 5, class: "muted",
      text: productSearch.value ? "Ningún producto coincide con la búsqueda." : "La empresa aún no publica productos." })));
    renderPager(document.getElementById("productPager"), data, loadProducts);
  } catch (e) { toast(e.message, true); }
}

const csvFile = document.getElementById("csvFile");
document.getElementById("csvBtn").addEventListener("click", () => csvFile.click());
csvFile.addEventListener("change", async () => {
  if (!csvFile.files.length) return;
  const body = new FormData();
  body.append("archivo", csvFile.files[0]);
  csvFile.value = "";
  try {
    const data = await api("/api/cliente/pedidos/csv", { method: "POST", body });
    // La cantidad del archivo sustituye a la que hubiera: subirlo dos veces no la duplica.
    data.lines.forEach((ln) => cart.set(ln.id, ln.quantity));
    const n = data.lines.length;
    csvResult.replaceChildren(...[
      el("p", { class: "small", text: n ? `${n} producto${n === 1 ? "" : "s"} del archivo en tu pedido. Revísalo antes de enviarlo.` : "No se encontró ningún producto con cantidad." }),
      csvErrors(data.errors, data.error_count)].filter(Boolean));
    await refreshCart();
  } catch (e) { csvResult.replaceChildren(el("p", { class: "flash flash-error", text: e.message })); }
});

sendBtn.addEventListener("click", async () => {
  sendBtn.disabled = true;
  try {
    const order = await api("/api/cliente/pedidos", { method: "POST",
      body: { items: cartItems(), notes: notes.value, expected_total: quoted.total } });
    cart.clear();
    notes.value = "";
    csvResult.replaceChildren();
    await refreshCart();
    toast(`Pedido #${order.folio} enviado`);
    showTab("mios");
  } catch (e) {
    toast(e.message, true);
    refreshCart();
  }
});

document.getElementById("clearCart").addEventListener("click", () => {
  if (!confirm("¿Quitar todos los productos del pedido?")) return;
  cart.clear();
  csvResult.replaceChildren();
  refreshCart();
});
notes.addEventListener("input", saveDraft);
productSearch.addEventListener("input", debounce(() => loadProducts()));

async function loadOrders(page = 1) {
  try {
    const data = await api(`/api/cliente/pedidos?page=${page}`);
    const rows = document.getElementById("orderRows");
    rows.replaceChildren(...data.items.map((o) => el("tr", { class: `order-row-${o.status}` },
      el("td", {}, el("strong", { text: `#${o.folio}` })), el("td", { text: orderDate(o.created_at) }), el("td", {}, orderPill(o)),
      el("td", { class: "muted", text: o.progress && o.status !== "cancelado" ? `${o.progress.done} de ${o.progress.total} pasos` : "—" }),
      SHOW_PRICES ? el("td", { class: "num", text: o.total === undefined ? "—" : money(o.total) }) : null,
      el("td", { class: "right" }, el("button", { class: "btn btn-small btn-ghost", title: "Ver los productos de este pedido", onclick: () => openOrder(o.id) }, "Ver")))));
    if (!data.items.length) rows.append(el("tr", {}, el("td", { colspan: 6, class: "muted", text: "Aún no tienes pedidos." })));
    renderPager(document.getElementById("orderPager"), data, loadOrders);
  } catch (e) { toast(e.message, true); }
}

const showTab = setupTabs((tab) => { if (tab === "mios") loadOrders(); });
loadProducts();
refreshCart();
