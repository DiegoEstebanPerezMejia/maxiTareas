const $ = (id) => document.getElementById(id);
const run = async (fn) => { try { await fn(); } catch (e) { toast(e.message, true); } };
// Utilidades compartidas por el portal del cliente, el panel de pedidos y el tablero.
const ORDER_STATUS = { recibido: "Recibido", en_proceso: "En proceso", completado: "Completado", cancelado: "Cancelado" };
const money = (n) => Number(n).toLocaleString("es-MX", { style: "currency", currency: "MXN", maximumFractionDigits: 4 });
const quantityText = (n) => Number(n).toLocaleString("es-MX", { maximumFractionDigits: 3 });
const orderDate = (iso) => new Date(iso).toLocaleString("es-MX", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
const stageText = (s) => `${s.emoji} ${s.name}`.trim();
// Si el pedido tiene un estado elegido (en tránsito, entregado...) se muestra ese con su emoji.
const orderPill = (o) => el("span", { class: `pill order-${o.status}`, text: o.stage && o.status !== "cancelado" ? stageText(o.stage) : ORDER_STATUS[o.status] });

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

// Detalle de un pedido. Quien puede editar marca qué productos se tuvieron y cuántos.
// El servidor solo envía precios y existencias a quien puede verlos.
async function openOrder(id, onChange = () => {}) {
  let order;
  try { order = await api(`/api/pedidos/${id}`); } catch (e) { toast(e.message, true); return; }
  const dialog = el("dialog", { class: "dialog dialog-order" });
  let dirty = false;
  const close = () => { if (!dirty || confirm("Hay cambios sin guardar en el surtido. ¿Cerrar y descartarlos?")) { dirty = false; dialog.close(); } };
  dialog.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  dialog.addEventListener("close", () => dialog.remove());
  const render = () => { dirty = false; dialog.replaceChildren(content()); };

  // Recorrido del pedido: Recibido -> en preparación -> en tránsito... Quien edita pulsa un estado para cambiarlo.
  function stageTrack() {
    if (order.status === "cancelado" || !order.stages?.length) return null;
    const steps = [{ id: null, name: "Recibido", emoji: "📝" }, ...order.stages];
    const now = order.stage ? steps.findIndex((s) => s.id === order.stage.id) : 0;
    const change = (s) => run(async () => {
      if (dirty) { toast("Primero guarda el surtido.", true); return; }
      await api(`/api/empresa/pedidos/${order.id}`, { method: "PATCH", body: { stage_id: s.id } });
      order = await api(`/api/pedidos/${order.id}`);
      render();
      onChange();
      toast(`Pedido #${order.folio}: ${s.name}`);
    });
    return el("section", { class: "detail-section" }, el("h3", { text: "Estado del pedido" }),
      el("ol", { class: "stage-track" }, ...steps.map((s, i) => {
        const log = i === 0 ? null : order.stage_log.filter((e) => e.stage_id === s.id).pop();
        const when = i === 0 ? order.created_at : i <= now ? log?.at : null;
        const inside = [el("span", { class: "stage-emoji", text: s.emoji || "•" }), el("strong", { text: s.name }),
          el("small", { text: when ? orderDate(when) + (log?.by ? ` · ${log.by}` : "") : "" })];
        return el("li", { class: i === now ? "stage-now" : i < now ? "stage-done" : "", "aria-current": i === now ? "step" : null },
          order.can_edit && i !== now ? el("button", { type: "button", title: `Cambiar el pedido a “${s.name}”`, onclick: () => change(s) }, ...inside) : el("div", {}, ...inside));
      })));
  }

  function content() {
    const prices = order.total !== undefined, edit = order.can_edit, staff = order.can_edit !== undefined;
    const reviewed = order.items.some((i) => i.supplied !== null);
    const draft = new Map(order.items.map((i) => [i.id, i.supplied]));
    const total = el("strong");
    const save = el("button", { class: "btn btn-primary", title: "Guardar qué se tuvo y actualizar el inventario", disabled: true, onclick: () => run(async () => {
      save.disabled = true;
      try {
        order = await api(`/api/empresa/pedidos/${order.id}/surtido`, { method: "PUT", body: { items: [...draft].map(([item, supplied]) => ({ id: item, supplied: supplied === null ? null : String(supplied) })) } });
        toast("Surtido guardado");
        render();
        onChange();
      } catch (e) { save.disabled = false; throw e; }
    }) }, "Guardar surtido");
    const ticket = el("a", { class: "btn btn-ghost", target: "_blank", href: `/empresa/pedidos/${order.id}/ticket.pdf`, title: order.ticket_prices ? "Abrir el ticket en PDF con lo que se tuvo" : "Abrir el ticket en PDF con lo que se tuvo, sin precios porque este cliente no los ve" }, "Ticket PDF");
    const touch = () => { dirty = true; save.disabled = false; ticket.classList.add("btn-off"); refreshTotal(); };
    const refreshTotal = () => { total.textContent = money(order.items.reduce((s, i) => s + Math.round((draft.get(i.id) || 0) * i.price * 100) / 100, 0)); };

    const rows = order.items.map((i) => {
      const tr = el("tr");
      const paint = () => {
        const v = draft.get(i.id);
        tr.className = v === null ? "" : v >= i.quantity ? "supply-full" : v > 0 ? "supply-part" : "supply-none";
        yes.setAttribute("aria-pressed", String(v !== null && v > 0));
        no.setAttribute("aria-pressed", String(v === 0));
      };
      const set = (v) => { draft.set(i.id, v); qty.value = v ?? ""; paint(); touch(); };
      const yes = el("button", { class: "check-btn check-yes", title: "Sí se tuvo completo", "aria-label": `Sí se tuvo ${i.name}`, onclick: () => set(draft.get(i.id) === i.quantity ? null : i.quantity) }, "✓");
      const no = el("button", { class: "check-btn check-no", title: "No se tuvo", "aria-label": `No se tuvo ${i.name}`, onclick: () => set(draft.get(i.id) === 0 ? null : 0) }, "✕");
      const qty = el("input", { type: "number", min: "0", max: i.quantity, step: "any", class: "qty", value: i.supplied ?? "", "aria-label": `Cantidad que se tuvo de ${i.name}`,
        onchange: (e) => set(e.target.value === "" ? null : Math.min(i.quantity, Math.max(0, Number(e.target.value) || 0))) });
      tr.append(...[edit ? el("td", { class: "check-cell" }, yes, no) : null, el("td", { text: i.sku }), el("td", { text: i.name }),
        el("td", { class: "num", text: quantityText(i.quantity) }),
        edit ? el("td", {}, qty) : reviewed ? el("td", { class: "num", text: i.supplied === null ? "—" : quantityText(i.supplied) }) : null,
        staff ? el("td", { class: `num ${i.stock < 0 ? "stock-negative" : "muted"}`, text: i.stock === null ? "—" : quantityText(i.stock) }) : null,
        prices ? el("td", { class: "num", text: money(i.price) }) : null, prices ? el("td", { class: "num", text: money(i.subtotal) }) : null].filter(Boolean));
      paint();
      return { tr, set };
    });
    if (prices) refreshTotal();

    const missing = order.items.some((i) => i.supplied !== null && i.supplied < i.quantity);
    let purchase = null;
    if (order.purchase_task) purchase = el("p", { class: "small muted", text: `Compra de faltantes: tarea #${order.purchase_task.id}, asignada a ${order.purchase_task.who}.` });
    else if (edit && missing) {
      const buyer = el("select", { class: "compact", "aria-label": "Comprador" }, ...order.buyers.map((b) => el("option", { value: b.id, text: b.name })));
      const due = el("input", { type: "date", class: "compact", min: order.today, required: order.require_due, "aria-label": "Fecha de término", "data-tip": order.require_due ? "Fecha de término (obligatoria)" : "Fecha de término (opcional)" });
      purchase = order.buyers.length
        ? el("div", { class: "toolbar-group" }, el("span", { class: "small", text: "Hay faltantes. Asignar su compra a" }), buyer, el("span", { class: "small", text: "para el" }), due,
            el("button", { class: "btn btn-small btn-ghost", title: "Crear una tarea con la lista de faltantes para esa persona", onclick: () => run(async () => {
              if (dirty) { toast("Primero guarda el surtido.", true); return; }
              const r = await api(`/api/empresa/pedidos/${order.id}/faltantes`, { method: "POST", body: { assigned_to: Number(buyer.value), due_on: due.value } });
              toast(`Tarea #${r.task_id} asignada a ${r.who}`);
              order = await api(`/api/pedidos/${order.id}`);
              render();
            }) }, "Asignar compra"))
        : el("p", { class: "small muted", text: "Hay faltantes. Para asignar su compra, la empresa debe dar permiso de compras a un usuario." });
    }

    return el("div", { class: "form" },
      el("div", { class: "detail-head" }, el("h2", { class: "detail-title", text: `Pedido #${order.folio}` }),
        el("button", { class: "btn btn-small btn-ghost", title: "Cerrar el pedido", onclick: close }, "Cerrar")),
      el("dl", { class: "detail-meta" }, el("dt", { text: "Cliente" }), el("dd", { text: order.customer }), el("dt", { text: "Fecha" }), el("dd", { text: orderDate(order.created_at) }),
        el("dt", { text: "Estado" }), el("dd", {}, orderPill(order), order.progress ? el("span", { class: "muted", text: ` ${order.progress.done} de ${order.progress.total} pasos` }) : null)),
      stageTrack(),
      order.notes ? el("section", { class: "detail-section" }, el("h3", { text: "Notas" }), el("p", { class: "detail-text", text: order.notes })) : null,
      edit ? el("div", { class: "toolbar-group" },
        el("button", { class: "btn btn-small btn-ghost", title: "Marcar todos los productos como completos", onclick: () => rows.forEach((r, n) => r.set(order.items[n].quantity)) }, "✓ Palomear todos"),
        el("button", { class: "btn btn-small btn-ghost", title: "Quitar todas las marcas", onclick: () => rows.forEach((r) => r.set(null)) }, "Quitar marcas"),
        el("span", { class: "muted small", text: "Marca lo que se tuvo, o escribe cuánto." })) : null,
      el("div", { class: "table-wrap" }, el("table", { class: "table table-tight" },
        el("thead", {}, el("tr", {}, edit ? el("th", { text: "¿Se tuvo?" }) : null, el("th", { text: "Clave" }), el("th", { text: "Artículo" }), el("th", { class: "num", text: "Pedido" }),
          edit || reviewed ? el("th", { class: edit ? "" : "num", text: "Se tuvo" }) : null, staff ? el("th", { class: "num", text: "Existencia" }) : null,
          prices ? [el("th", { class: "num", text: "Precio" }), el("th", { class: "num", text: "Importe" })] : null)),
        el("tbody", {}, ...rows.map((r) => r.tr)))),
      prices ? el("div", { class: "cart-total" }, el("span", { text: "Total del pedido" }), el("strong", { text: money(order.total) })) : null,
      prices && (edit || reviewed) ? el("div", { class: "cart-total supplied-total" }, el("span", { text: "Total de lo que se tuvo" }), total) : null,
      purchase,
      staff ? el("div", { class: "dialog-actions" }, order.items.some((i) => i.supplied) ? ticket : null, edit ? save : null) : null);
  }
  render();
  document.body.append(dialog);
  dialog.showModal();
}
