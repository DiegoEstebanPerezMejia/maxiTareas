// Pestaña de documentos: consulta de todos los movimientos de almacén registrados.
const docFilters = { q: "docSearch", tipo: "docKind", almacen: "docWarehouse", usuario: "docUser", desde: "docFrom", hasta: "docTo" };

async function loadDocuments() {
  await run(async () => {
    const o = await api("/api/inventario/documentos/filtros");
    const fill = (id, empty, options) => {
      const current = $(id).value;
      $(id).replaceChildren(el("option", { value: "", text: empty }), ...options.map(([value, text]) => el("option", { value, text, selected: String(value) === current })));
    };
    fill("docKind", "Todos los tipos", Object.entries(o.kinds));
    fill("docWarehouse", "Todos los almacenes", o.warehouses.map((w) => [w.id, w.name]));
    fill("docUser", "Todos los usuarios", o.users.map((u) => [u.id, u.name]));
    await listDocuments(1);
  });
}

async function listDocuments(page = 1) {
  await run(async () => {
    const params = Object.fromEntries(Object.entries(docFilters).map(([key, id]) => [key, $(id).value]));
    const data = await api(`/api/inventario/movimientos?${new URLSearchParams({ ...params, page })}`);
    $("docRows").replaceChildren(...data.items.map((m) => el("tr", {}, el("td", {}, el("strong", { class: "doc-number", text: m.number })), el("td", { text: fmtDay(m.date) }),
      el("td", { text: m.label }), el("td", { text: m.warehouse }), el("td", { text: m.supplier_name || (m.order_folio ? `Pedido #${m.order_folio}` : "—") }),
      el("td", { text: m.reference || m.document || "—" }), el("td", { text: m.by }), el("td", { class: "num", text: m.total ? money(m.total) : "—" }),
      el("td", { class: "actions" }, el("button", { class: "btn btn-small btn-ghost", title: "Ver los artículos de este documento", onclick: () => openDocument(m.id) }, "Ver"), pdfLink(m)))));
    if (!data.items.length) $("docRows").append(el("tr", {}, el("td", { colspan: 9, class: "muted",
      text: Object.values(params).some(Boolean) ? "Ningún documento coincide con estos filtros." : "Aún no hay documentos. Se generan con cada movimiento de almacén." })));
    renderPager($("docPager"), data, listDocuments);
  });
}

const pdfLink = (m) => el("a", { class: "btn btn-small btn-ghost", target: "_blank", href: `/empresa/documentos/${m.id}.pdf`, title: "Abrir el documento en PDF, para imprimir o guardar" }, "PDF");

async function openDocument(id) {
  await run(async () => {
    const m = await api(`/api/inventario/movimientos/${id}`);
    const dialog = el("dialog", { class: "dialog dialog-order" });
    const row = (label, value) => value ? [el("dt", { text: label }), el("dd", { text: value })] : [];
    dialog.append(el("div", { class: "form" },
      el("div", { class: "detail-head" }, el("h2", { class: "detail-title", text: `${m.label} ${m.number}` }),
        el("div", { class: "toolbar-group" }, pdfLink(m), el("button", { class: "btn btn-small btn-ghost", title: "Cerrar el documento", onclick: () => dialog.close() }, "Cerrar"))),
      el("dl", { class: "detail-meta" }, ...row("Fecha", fmtDay(m.date)), ...row("Almacén", m.warehouse), ...row("Registró", `${m.by} · ${orderDate(m.created_at)}`),
        ...row("Proveedor", [m.supplier_code, m.supplier_name].filter(Boolean).join(" · ")), ...row("Pedido", m.order_folio && `#${m.order_folio}`), ...row("Referencia", m.reference),
        ...row("Doc. proveedor", m.document), ...row("Caja", m.register), ...row("Observaciones", m.notes)),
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

$("docSearch").addEventListener("input", debounce(() => listDocuments(1)));
["docKind", "docWarehouse", "docUser", "docFrom", "docTo"].forEach((id) => $(id).addEventListener("change", () => listDocuments(1)));
$("docClear").addEventListener("click", () => { Object.values(docFilters).forEach((id) => ($(id).value = "")); listDocuments(1); });
if (typeof Movements !== "undefined") Movements.onSaved.push(() => { if (!document.querySelector('[data-panel="documentos"]').hidden) loadDocuments(); });
