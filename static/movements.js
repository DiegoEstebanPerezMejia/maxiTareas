// Ventana de movimientos de almacén (Ctrl + M): compras, ajustes de entrada y ajustes de salida.
// Se puede capturar todo con el teclado: Enter avanza al siguiente campo y agrega el renglón.
const Movements = (() => {
  let cfg = null, lines = [], current = null, editingLine = -1;
  let pending = null; // búsqueda en curso: los Enter que lleguen mientras tanto la esperan
  const onSaved = []; // otras vistas que deben actualizarse
  const dialog = el("dialog", { class: "dialog movement", "aria-label": "Movimientos de almacén" });
  const f = {}; // campos por nombre
  const field = (name, label, attrs = {}, cls = "") => el("label", { class: cls }, label, (f[name] = el("input", { autocomplete: "off", ...attrs })));
  const num = (input) => { const v = Number(String(input.value).replaceAll(",", "")); return Number.isFinite(v) ? v : 0; };
  const cents = (n) => Math.round((n + Number.EPSILON) * 100) / 100;
  const isPurchase = () => f.kind.value === "compra";

  function build() {
    f.kind = el("select", { onchange: syncKind });
    f.warehouse = el("select", { onchange: refreshStock });
    f.notes = el("textarea", { rows: 2, maxlength: 2000 });
    f.file = el("input", { type: "file", accept: ".xlsx,.csv,.txt", hidden: true, onchange: loadFile });
    const button = (text, title, onclick, cls = "btn-ghost") => el("button", { type: "button", class: `btn ${cls}`, title, onclick }, text);
    f.save = button("Guardar", "Registrar el movimiento; pide tu contraseña (Ctrl + G)", save, "btn-primary");
    const readonly = { readonly: true, tabindex: "-1" };
    dialog.append(
      el("div", { class: "mv-head" }, el("h2", { text: "Movimientos de almacén" }),
        el("div", { class: "toolbar-group" },
          (f.docs = el("a", { class: "btn btn-ghost", target: "_blank", href: "/empresa/pedidos#documentos", title: "Consultar los documentos generados, en otra pestaña", hidden: true }, "Documentos")), f.save,
          button("Cancelar", "Vaciar la ventana y empezar de nuevo", () => { if (!lines.length || confirm("¿Descartar lo capturado?")) reset(); }),
          button("Salir", "Cerrar la ventana sin guardar (Esc)", close))),
      el("div", { class: "mv-form" },
        el("label", {}, "Tipo de movimiento", f.kind), field("document", "Documento", { ...readonly, class: "mv-number", "data-tip": "Se asigna solo. Si alguien guarda antes que tú, tomará el siguiente" }), field("reference", "Referencia", { maxlength: 60, placeholder: "Factura o remisión" }),
        field("date", "Fecha", { type: "date" }), field("user", "Capturó", readonly), field("register", "Caja", { maxlength: 20 }),
        field("supplier_code", "Proveedor", { maxlength: 40, onchange: fillSupplier }, "only-purchase"),
        field("supplier_name", "Nombre del proveedor", { maxlength: 150, list: "mvSuppliers" }, "only-purchase span-2"),
        el("datalist", { id: "mvSuppliers" }),
        el("label", {}, "Almacén", f.warehouse), el("label", { class: "span-2" }, "Observaciones", f.notes)),
      el("div", { class: "mv-entry" },
        el("div", { class: "mv-search" }, field("sku", "Artículo", { maxlength: 60, placeholder: "Clave o nombre", oninput: typing }), (f.results = el("div", { class: "mv-results", hidden: true }))),
        field("name", "Nombre", readonly, "grow"), field("quantity", "Cantidad", { inputmode: "decimal", oninput: showAmount }),
        field("unit", "Unidad", { maxlength: 20, list: "mvUnits" }), field("cost", "Costo", { inputmode: "decimal", oninput: showAmount }),
        field("ieps", "IEPS %", { inputmode: "decimal" }, "only-purchase"), field("iva", "IVA %", { inputmode: "decimal" }, "only-purchase"),
        field("amount", "Importe", readonly),
        el("div", { class: "mv-entry-buttons" }, button("✓", "Agregar o actualizar el renglón (Enter)", addLine, "btn-green"), button("✕", "Limpiar los campos del artículo", clearEntry)),
        el("datalist", { id: "mvUnits" }, ...["PZA", "CAJA", "PAQ", "KG", "LT", "MT"].map((u) => el("option", { value: u })))),
      el("div", { class: "mv-grid" }, (f.grid = el("table", { class: "table table-tight" }))),
      el("div", { class: "mv-foot" },
        el("div", { class: "mv-info" },
          field("factor", "Relación compra-venta", { inputmode: "decimal", "data-tip": "Cuántas unidades de venta trae la unidad que capturas: una caja con 12 piezas es 12" }),
          field("stock", "Existencia actual", readonly), field("price", "Precio de venta", readonly),
          el("div", { class: "toolbar-group" }, button("Cargar archivo", "Llenar los renglones desde Excel o CSV con clave, cantidad y costo", () => f.file.click(), "btn-ghost btn-small"),
            button("Quitar todos", "Quitar todos los renglones", () => { if (lines.length && confirm("¿Quitar todos los renglones?")) { lines = []; renderLines(); } }, "btn-ghost btn-small"), f.file),
          (f.message = el("div", {}))),
        el("div", { class: "mv-totals only-purchase" },
          field("t_ieps", "IEPS", readonly), field("t_iva", "IVA", readonly), field("fpgc", "FPGC", { inputmode: "decimal", oninput: renderTotals })),
        el("div", { class: "mv-totals" }, field("t_subtotal", "Subtotal", readonly),
          field("discount", "Descuento", { inputmode: "decimal", oninput: renderTotals }, "only-purchase"), field("t_total", "Total neto", { ...readonly, class: "strong" }))));
    buildPassword();
    dialog.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
    dialog.addEventListener("keydown", keys);
    document.body.append(dialog);
  }

  // ---- contraseña: se pide en cada movimiento, justo antes de guardar
  let hidePassword = () => {};
  function buildPassword() {
    f.password = el("input", { type: "password", autocomplete: "new-password", required: true });
    f.passError = el("p", { class: "flash flash-error", role: "alert", hidden: true });
    f.passInfo = el("p", { class: "muted" });
    f.passOk = el("button", { type: "submit", class: "btn btn-primary", title: "Registrar el movimiento con tu contraseña" }, "Registrar");
    f.passForm = el("form", { class: "form", method: "dialog", autocomplete: "off", onsubmit: (e) => { e.preventDefault(); send(); } },
      el("h2", { text: "Confirma con tu contraseña" }), f.passInfo, el("label", {}, "Contraseña", f.password), f.passError,
      el("div", { class: "dialog-actions" }, el("button", { type: "button", class: "btn btn-ghost", title: "Volver al movimiento sin guardarlo", onclick: () => f.passDialog.close() }, "Cancelar"), f.passOk));
    f.passDialog = el("dialog", { class: "dialog dialog-small", "aria-label": "Confirma con tu contraseña", onclose: () => { f.password.value = ""; } }, f.passForm);
    hidePassword = peekPassword(f.password);
    document.body.append(f.passDialog);
  }

  async function open() {
    if (dialog.open) return;
    try {
      cfg = await api("/api/inventario/config");
    } catch (e) { toast(e.message, true); return; }
    if (!f.kind) build();
    const letters = { compra: "C", entrada: "E", salida: "S" };
    f.kind.replaceChildren(...cfg.kinds.map((k) => el("option", { value: k.key, text: `${k.label} (${letters[k.key]})` })));
    f.warehouse.replaceChildren(...cfg.warehouses.filter((w) => w.active).map((w) => el("option", { value: w.id, text: w.name })));
    dialog.querySelector("#mvSuppliers").replaceChildren(...cfg.suppliers.map((s) => el("option", { value: s.name, text: s.code })));
    f.docs.hidden = !cfg.can_documents;
    f.document.value = cfg.next_document;
    if (!lines.length) reset();
    dialog.showModal();
    f.kind.focus();
  }

  function close() {
    if (lines.length && !confirm("Hay renglones sin guardar. ¿Salir y descartarlos?")) return;
    lines = [];
    dialog.close();
  }

  function reset() {
    lines = [];
    f.document.value = cfg.next_document;
    for (const name of ["reference", "register", "supplier_code", "supplier_name", "notes", "discount", "fpgc"]) f[name].value = "";
    f.date.value = cfg.today;
    f.user.value = cfg.user;
    f.message.replaceChildren();
    clearEntry(false);
    syncKind();
    f.kind.focus();
  }

  function syncKind() {
    dialog.classList.toggle("is-purchase", isPurchase());
    renderLines();
  }

  function fillSupplier() {
    const known = cfg.suppliers.find((s) => s.code && s.code.toLowerCase() === f.supplier_code.value.trim().toLowerCase());
    if (known) f.supplier_name.value = known.name;
  }

  // ---------------------------------------------------------------- artículo
  const lookup = (params) => api(`/api/inventario/articulos?${new URLSearchParams({ almacen: f.warehouse.value, ...params })}`);

  // Al escribir se suelta el artículo anterior en el acto; la búsqueda espera un poco y no toca
  // lo que ya se haya elegido (un lector de código de barras manda la clave y Enter de golpe).
  const searchSoon = debounce(() => { if (!current) search(); }, 200);
  function typing() { current = null; f.name.value = f.quantity.value = ""; searchSoon(); }

  // Sugerencias mientras se escribe: claves que empiezan igual, que lo contienen o que se parecen.
  async function search(missing = false) {
    const q = f.sku.value.trim();
    if (!q) { f.results.hidden = true; return; }
    try {
      const found = await lookup({ parecida: q });
      if (q !== f.sku.value.trim() || current) return; // ya se escribió otra cosa o se eligió
      showResults(found, q, missing);
    } catch (e) { toast(e.message, true); }
  }

  // Resalta en el texto la parte que coincide con lo escrito.
  function marked(text, q) {
    const at = text.toLowerCase().indexOf(q.toLowerCase());
    return at < 0 ? [text] : [text.slice(0, at), el("mark", { text: text.slice(at, at + q.length) }), text.slice(at + q.length)];
  }

  function showResults(found, q, missing) {
    const option = (a) => el("button", { type: "button", title: `Elegir ${a.name}`, onclick: () => choose(a) },
      el("strong", {}, ...marked(a.sku, q)), el("span", { class: "mv-result-name" }, ...marked(a.name, q)), el("span", { class: "muted", text: `Existencia: ${quantityText(a.stock)}` }));
    const near = found.filter((a) => a.match === "parecida"), direct = found.filter((a) => a.match !== "parecida");
    const head = (text) => el("div", { class: "mv-results-head", text });
    f.results.replaceChildren(...[
      missing || !direct.length ? head(near.length || direct.length ? `La clave “${q}” no existe. ¿Es alguna de estas?` : `No hay claves ni nombres parecidos a “${q}”.`) : null,
      ...direct.map(option), direct.length && near.length ? head("Parecidas") : null, ...near.map(option)].filter(Boolean));
    f.results.hidden = false;
  }

  // Enter en Artículo: solo la clave exacta entra directo; si no existe, se muestran las parecidas.
  async function findExact() {
    const q = f.sku.value.trim();
    if (!q) return;
    f.quantity.focus(); // la cantidad se puede ir tecleando mientras responde el servidor
    try {
      const found = await lookup({ parecida: q });
      if (found[0]?.match === "exacta") { choose(found[0]); return; }
      f.sku.focus();
      f.quantity.value = "";
      showResults(found, q, true);
    } catch (e) { f.sku.focus(); toast(e.message, true); }
  }

  function choose(a, line = null) {
    current = a;
    f.results.hidden = true;
    f.sku.value = a.sku;
    f.name.value = a.name;
    if (line) f.quantity.value = line.quantity;
    f.unit.value = line ? line.unit : isPurchase() ? a.purchase_unit : a.unit;
    f.factor.value = line ? line.factor : isPurchase() ? a.factor : 1;
    f.cost.value = line ? line.cost : isPurchase() || !a.factor ? a.cost || "" : Math.round((a.cost / a.factor) * 1e4) / 1e4 || "";
    f.iva.value = line ? line.iva_rate : a.iva_rate;
    f.ieps.value = line ? line.ieps_rate : a.ieps_rate;
    f.stock.value = `${quantityText(a.stock)} ${a.unit}`;
    f.price.value = a.price ? money(a.price) : "—";
    showAmount();
    if (document.activeElement !== f.quantity) { f.quantity.focus(); f.quantity.select(); }
  }

  const showAmount = () => { f.amount.value = f.quantity.value ? money(cents(num(f.quantity) * num(f.cost))) : ""; };

  function clearEntry(focus = true) {
    current = null;
    editingLine = -1;
    for (const name of ["sku", "name", "quantity", "unit", "cost", "iva", "ieps", "amount", "factor", "stock", "price"]) f[name].value = "";
    f.results.hidden = true;
    f.grid.querySelectorAll(".mv-editing").forEach((r) => r.classList.remove("mv-editing"));
    if (focus) f.sku.focus();
  }

  function addLine() {
    if (!current) { if (!pending) advance(f.sku); return; }
    if (num(f.quantity) <= 0) { toast("Escribe una cantidad mayor a cero.", true); f.quantity.focus(); return; }
    if (num(f.factor) <= 0) { toast("La relación compra-venta debe ser mayor a cero.", true); f.factor.focus(); return; }
    const line = { article: current, quantity: num(f.quantity), unit: f.unit.value.trim().toUpperCase() || current.unit, factor: num(f.factor),
      cost: num(f.cost), iva_rate: num(f.iva), ieps_rate: num(f.ieps) };
    if (editingLine >= 0) lines[editingLine] = line; else lines.push(line);
    clearEntry();
    renderLines();
  }

  async function refreshStock() {
    if (current) { const [a] = await lookup({ clave: current.sku }); if (a) { current.stock = a.stock; f.stock.value = `${quantityText(a.stock)} ${a.unit}`; } }
  }

  // ---------------------------------------------------------------- renglones y totales
  // Mismas reglas que el servidor: descuento repartido, IEPS sobre el importe e IVA sobre importe + IEPS.
  function totals() {
    const subtotal = cents(lines.reduce((s, l) => s + cents(l.quantity * l.cost), 0));
    const purchase = isPurchase();
    const discount = purchase ? num(f.discount) : 0, fpgc = purchase ? num(f.fpgc) : 0;
    const ratio = subtotal ? (subtotal - discount) / subtotal : 0;
    let ieps = 0, iva = 0;
    if (purchase) for (const l of lines) {
      const base = cents(l.quantity * l.cost) * ratio, e = (base * l.ieps_rate) / 100;
      ieps += e;
      iva += ((base + e) * l.iva_rate) / 100;
    }
    ieps = cents(ieps); iva = cents(iva);
    return { subtotal, ieps, iva, total: cents(subtotal - discount + ieps + iva + fpgc) };
  }

  function renderTotals() {
    const t = totals();
    for (const key of ["subtotal", "ieps", "iva", "total"]) f[`t_${key}`].value = money(t[key]);
    f.save.disabled = !lines.length;
  }

  function renderLines() {
    const purchase = isPurchase();
    const heads = ["Código", "Descripción", "Cant.", "Unid.", "Costo", "Importe", ...(purchase ? ["IEPS", "IVA", "Total"] : []), ""];
    f.grid.replaceChildren(el("thead", {}, el("tr", {}, ...heads.map((h, i) => el("th", { class: [2, 4, 5, 6, 7, 8].includes(i) && h ? "num" : "", text: h })))),
      el("tbody", {}, ...lines.map((l, i) => {
        const amount = cents(l.quantity * l.cost), ieps = (amount * l.ieps_rate) / 100, iva = ((amount + ieps) * l.iva_rate) / 100;
        return el("tr", { class: i === editingLine ? "mv-editing" : "" },
          el("td", { text: l.article.sku }), el("td", { text: l.article.name }), el("td", { class: "num", text: quantityText(l.quantity) }),
          el("td", { text: l.factor === 1 ? l.unit : `${l.unit} × ${quantityText(l.factor)}` }), el("td", { class: "num", text: money(l.cost) }), el("td", { class: "num", text: money(amount) }),
          purchase ? [el("td", { class: "num", text: `${l.ieps_rate} %` }), el("td", { class: "num", text: `${l.iva_rate} %` }), el("td", { class: "num", text: money(cents(amount + ieps + iva)) })] : null,
          el("td", { class: "actions" },
            el("button", { type: "button", class: "btn btn-xs btn-ghost", title: "Corregir este renglón", "aria-label": "Editar renglón", onclick: () => { editingLine = i; choose(l.article, l); renderLines(); } }, "✎"),
            el("button", { type: "button", class: "btn btn-xs btn-link", title: "Quitar este renglón", "aria-label": "Quitar renglón", onclick: () => { lines.splice(i, 1); clearEntry(false); renderLines(); } }, "✕")));
      }), !lines.length ? el("tr", {}, el("td", { colspan: heads.length, class: "muted", text: "Escribe la clave del artículo y pulsa Enter." })) : null));
    renderTotals();
  }

  async function loadFile() {
    const file = f.file.files[0];
    if (!file) return;
    const body = new FormData();
    body.append("archivo", file);
    body.append("almacen", f.warehouse.value);
    f.file.value = "";
    try {
      const r = await api("/api/inventario/archivo", { method: "POST", body });
      lines.push(...r.lines.map((a) => ({ article: a, quantity: a.quantity, unit: isPurchase() ? a.purchase_unit : a.unit, factor: isPurchase() ? a.factor : 1,
        cost: a.cost, iva_rate: a.iva_rate, ieps_rate: a.ieps_rate })));
      f.message.replaceChildren(...[csvErrors(r.errors, r.error_count)].filter(Boolean));
      toast(`${r.lines.length} renglones agregados`);
      renderLines();
    } catch (e) { toast(e.message, true); }
  }

  function save() {
    if (!lines.length || f.save.disabled) return;
    if (current || f.sku.value.trim()) { toast("Termina el renglón que estás capturando (✓) o límpialo (✕).", true); return; }
    f.passInfo.textContent = `${cfg.user}, vas a registrar: ${f.kind.selectedOptions[0].textContent}, ${lines.length} ${lines.length === 1 ? "renglón" : "renglones"}, ${f.t_total.value}, en ${f.warehouse.selectedOptions[0].textContent}.`;
    f.passError.hidden = true;
    f.password.value = "";
    hidePassword(false);
    f.passDialog.showModal();
    f.password.focus();
  }

  async function send() {
    if (f.passOk.disabled) return;
    f.passOk.disabled = true;
    f.passError.hidden = true;
    try {
      const m = await api("/api/inventario/movimientos", { method: "POST", body: {
        password: f.password.value, kind: f.kind.value, warehouse_id: f.warehouse.value, date: f.date.value,
        ...Object.fromEntries(["reference", "register", "supplier_code", "supplier_name", "notes", "discount", "fpgc"].map((k) => [k, f[k].value])),
        items: lines.map((l) => ({ product_id: l.article.id, quantity: String(l.quantity), unit: l.unit, factor: String(l.factor), cost: String(l.cost),
          iva_rate: String(l.iva_rate), ieps_rate: String(l.ieps_rate) })) } });
      lines = []; // ya quedó guardado, aunque falle lo que sigue
      f.passDialog.close();
      cfg = await api("/api/inventario/config");
      reset();
      f.message.replaceChildren(el("p", { class: "flash", role: "status" }, "Documento ", el("strong", { text: m.number }), ` registrado: ${m.label}${m.total ? ` por ${money(m.total)}` : ""}.`));
      onSaved.forEach((fn) => fn());
    } catch (e) {
      if (!f.passDialog.open) { toast(e.message, true); return; }
      f.passError.textContent = e.message;
      f.passError.hidden = false;
      f.password.value = "";
      f.password.focus();
    } finally { f.passOk.disabled = false; }
  }

  // Siguiente o anterior sugerencia, saltando los encabezados de la lista.
  function nearButton(node, side) {
    do node = node[side]; while (node && node.tagName !== "BUTTON");
    return node;
  }

  function keys(e) {
    if (e.key === "Escape" && !f.results.hidden) { e.preventDefault(); f.results.hidden = true; f.sku.focus(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "g") { e.preventDefault(); save(); return; }
    if (e.key === "ArrowDown" && e.target === f.sku && !f.results.hidden) { e.preventDefault(); f.results.querySelector("button")?.focus(); return; }
    if (f.results.contains(e.target) && ["ArrowDown", "ArrowUp"].includes(e.key)) {
      e.preventDefault();
      (e.key === "ArrowDown" ? nearButton(e.target, "nextElementSibling") : nearButton(e.target, "previousElementSibling") || f.sku)?.focus();
      return;
    }
    if (e.key !== "Enter" || !e.target.matches("input, select")) return;
    e.preventDefault();
    if (pending) pending.then(() => { if (current) advance(document.activeElement); });
    else advance(e.target);
  }

  function advance(from) {
    if (from === f.sku) {
      if (current) f.quantity.focus();
      else pending = findExact().finally(() => { pending = null; });
      return;
    }
    // Los impuestos ya vienen del producto: con el costo basta para agregar el renglón.
    if (current && [f.cost, f.ieps, f.iva, f.factor].includes(from)) { addLine(); return; }
    const order = [...dialog.querySelectorAll("input:not([readonly]):not([type=file]), select, textarea")].filter((n) => n.offsetParent);
    const next = order[order.indexOf(from) + 1];
    next?.focus();
    next?.select?.();
  }

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "m") { e.preventDefault(); open(); }
  });
  document.querySelectorAll("[data-movement]").forEach((b) => b.addEventListener("click", open));
  return { open, onSaved };
})();
