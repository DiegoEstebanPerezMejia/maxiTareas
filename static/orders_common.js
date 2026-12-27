// Utilidades compartidas por el portal del cliente, el panel de pedidos y el tablero.
const ORDER_STATUS = { recibido: "Recibido", en_proceso: "En proceso", completado: "Completado", cancelado: "Cancelado" };
const money = (n) => Number(n).toLocaleString("es-MX", { style: "currency", currency: "MXN", maximumFractionDigits: 4 });
const quantityText = (n) => Number(n).toLocaleString("es-MX", { maximumFractionDigits: 3 });
const orderDate = (iso) => new Date(iso).toLocaleString("es-MX", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
const orderPill = (status) => el("span", { class: `pill order-${status}`, text: ORDER_STATUS[status] });

function debounce(fn, ms = 250) {
  let timer;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), ms); };
}

function renderPager(container, data, go) {
  container.replaceChildren();
  if (data.total) container.append(el("span", { class: "muted small", text: `${data.total.toLocaleString("es-MX")} en total` }));
  if (data.pages > 1) container.append(
    el("button", { class: "btn btn-small btn-ghost", disabled: data.page <= 1, title: "Página anterior", onclick: () => go(data.page - 1) }, "← Anterior"),
    el("span", { class: "small", text: `Página ${data.page} de ${data.pages}` }),
    el("button", { class: "btn btn-small btn-ghost", disabled: data.page >= data.pages, title: "Página siguiente", onclick: () => go(data.page + 1) }, "Siguiente →"));
}

function setupTabs(onShow) {
  const tabs = [...document.querySelectorAll("[data-tab]")];
  const show = (name) => {
    tabs.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tab === name)));
    document.querySelectorAll("[data-panel]").forEach((p) => (p.hidden = p.dataset.panel !== name));
    history.replaceState(null, "", `${location.pathname}#${name}`);
    onShow(name);
  };
  tabs.forEach((b) => b.addEventListener("click", () => show(b.dataset.tab)));
  const wanted = location.hash.slice(1);
  show(tabs.some((b) => b.dataset.tab === wanted) ? wanted : tabs[0].dataset.tab);
  return show;
}

// Errores por renglón de un CSV.
function csvErrors(errors, count) {
  if (!count) return null;
  return el("details", { class: "csv-errors", open: count <= 5 },
    el("summary", { text: `${count} renglón${count === 1 ? "" : "es"} con error (no se incluye${count === 1 ? "" : "n"})` }),
    el("ul", {}, ...errors.map((e) => el("li", { text: `Línea ${e.line}: ${e.error}` })),
      count > errors.length ? el("li", { text: `… y ${count - errors.length} más` }) : null));
}

// Detalle de un pedido en un diálogo. El equipo lo ve sin precios (el servidor no los envía).
async function openOrder(id) {
  let order;
  try { order = await api(`/api/pedidos/${id}`); } catch (e) { toast(e.message, true); return; }
  const prices = order.total !== undefined;
  const dialog = el("dialog", { class: "dialog dialog-wide" });
  dialog.append(el("div", { class: "form" },
    el("div", { class: "detail-head" },
      el("h2", { class: "detail-title", text: `Pedido #${order.folio}` }),
      el("button", { class: "btn btn-small btn-ghost", title: "Cerrar el pedido", onclick: () => dialog.close() }, "Cerrar")),
    el("dl", { class: "detail-meta" },
      el("dt", { text: "Cliente" }), el("dd", { text: order.customer }),
      el("dt", { text: "Fecha" }), el("dd", { text: orderDate(order.created_at) }),
      el("dt", { text: "Estado" }), el("dd", {}, orderPill(order.status),
        order.progress ? el("span", { class: "muted", text: ` ${order.progress.done} de ${order.progress.total} pasos` }) : null)),
    order.notes ? el("section", { class: "detail-section" }, el("h3", { text: "Notas" }), el("p", { class: "detail-text", text: order.notes })) : null,
    el("div", { class: "table-wrap" }, el("table", { class: "table table-tight" },
      el("thead", {}, el("tr", {}, el("th", { text: "Clave" }), el("th", { text: "Artículo" }), el("th", { class: "num", text: "Cantidad" }),
        prices ? [el("th", { class: "num", text: "Precio" }), el("th", { class: "num", text: "Importe" })] : null)),
      el("tbody", {}, ...order.items.map((i) => el("tr", {}, el("td", { text: i.sku }), el("td", { text: i.name }),
        el("td", { class: "num", text: quantityText(i.quantity) }),
        prices ? [el("td", { class: "num", text: money(i.price) }), el("td", { class: "num", text: money(i.subtotal) })] : null))))),
    prices ? el("div", { class: "cart-total" }, el("span", { text: "Total" }), el("strong", { text: money(order.total) })) : null));
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
}
