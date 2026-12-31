// Utilidades compartidas: llamadas a la API, creación segura de nodos y avisos.
async function api(url, { method = "GET", body } = {}) {
  const isForm = body instanceof FormData; // archivos: el navegador pone el Content-Type
  const res = await fetch(url, {
    method,
    credentials: "same-origin",
    headers: { "X-Requested-With": "fetch", ...(isForm ? {} : { "Content-Type": "application/json" }) },
    body: isForm || body === undefined ? body : JSON.stringify(body),
  });
  let data = null;
  try { data = await res.json(); } catch (_) { /* sin cuerpo JSON */ }
  if (res.status === 401) { window.location.href = "/"; throw new Error("Sesión expirada"); }
  if (!res.ok) throw new Error((data && data.error) || `Error ${res.status}`);
  return data;
}

// Crea elementos sin innerHTML para evitar inyección de HTML.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

// ------------------------------------------------------------------ ayuda al pasar el mouse
// Usa el "title" de cada botón (o data-tip) y lo muestra enseguida, también con el teclado.
(() => {
  const SELECTOR = "button, a.btn, a.small-link, summary, [data-tip]";
  const tip = el("div", { class: "tooltip", role: "tooltip" });
  let anchor = null, timer;
  const hide = () => { clearTimeout(timer); anchor = null; tip.remove(); };
  const show = () => {
    if (!anchor || !anchor.isConnected) return hide();
    (anchor.closest("dialog") || document.body).append(tip); // dentro del diálogo, para quedar encima
    const a = anchor.getBoundingClientRect(), t = tip.getBoundingClientRect();
    const below = a.bottom + 8 + t.height < innerHeight;
    tip.style.left = `${Math.max(6, Math.min(innerWidth - t.width - 6, a.left + a.width / 2 - t.width / 2))}px`;
    tip.style.top = `${below ? a.bottom + 8 : a.top - t.height - 8}px`;
  };
  const enter = (e) => {
    if (e.pointerType === "touch") return;
    const node = e.target.closest?.(SELECTOR);
    if (node === anchor) return;
    hide();
    if (!node || node.disabled) return; // los desactivados usan la ayuda del navegador
    if (node.title) { // se quita "title" para que no salgan dos ayudas
      node.dataset.tip = node.title;
      if (!node.hasAttribute("aria-description")) node.setAttribute("aria-description", node.title);
      node.removeAttribute("title");
    }
    if (!node.dataset.tip) return;
    anchor = node;
    tip.textContent = node.dataset.tip;
    timer = setTimeout(show, 200);
  };
  document.addEventListener("pointerover", enter);
  document.addEventListener("focusin", (e) => { if (e.target.matches?.(":focus-visible")) enter(e); });
  document.addEventListener("focusout", hide);
  document.addEventListener("pointerdown", hide);
  document.addEventListener("scroll", hide, true);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
  document.documentElement.addEventListener("pointerleave", hide);
})();
document.querySelectorAll("dialog [data-close]").forEach((b) => (b.title ||= "Cerrar sin guardar cambios"));

// Botón para ver la contraseña que se está escribiendo.
function peekPassword(input) {
  const button = el("button", { type: "button", class: "peek-btn" });
  const show = (visible) => {
    input.type = visible ? "text" : "password";
    button.textContent = visible ? "Ocultar" : "Mostrar";
    button.setAttribute("aria-label", `${button.textContent} contraseña`);
    button.removeAttribute("title");
    button.removeAttribute("aria-description");
    button.dataset.tip = visible ? "Volver a ocultar la contraseña" : "Ver la contraseña que estás escribiendo";
  };
  const box = el("span", { class: "peek" });
  input.replaceWith(box);
  box.append(input, button);
  input.setAttribute("aria-label", "Contraseña");
  input.setAttribute("autocapitalize", "none"); // al verse como texto, el celular no debe corregirla
  input.setAttribute("autocorrect", "off");
  input.setAttribute("spellcheck", "false");
  button.addEventListener("click", () => {
    const at = input.selectionStart;
    show(input.type === "password");
    input.focus();
    input.setSelectionRange(at, at);
  });
  input.form.addEventListener("submit", () => show(false)); // se envía oculta
  window.addEventListener("pageshow", () => show(false));
  show(false);
  return show;
}
document.querySelectorAll(".auth-card input[type=password]").forEach(peekPassword);

function toast(msg, isError = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.toggle("toast-error", isError);
  t.hidden = false;
  if (t.showPopover) { // capa superior: así se ve aunque haya una ventana abierta
    t.popover = "manual";
    if (t.matches(":popover-open")) t.hidePopover();
    t.showPopover();
  }
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { if (t.hidePopover && t.matches(":popover-open")) t.hidePopover(); t.hidden = true; }, 3500);
}

function formData(form) {
  return Object.fromEntries(new FormData(form).entries());
}

// Color de texto legible (negro o blanco) sobre un color de fondo #RRGGBB.
function readableText(hex) {
  const n = parseInt(String(hex).slice(1), 16);
  if (Number.isNaN(n)) return "#ffffff";
  const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
  return (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.62 ? "#1d2433" : "#ffffff";
}

// Aplica los nombres/colores de estado de la empresa como variables CSS. Los estados que agrega
// la empresa (c1, c2...) se pintan con las mismas reglas que "en proceso".
function applyStatusTheme(statuses) {
  const root = document.documentElement.style;
  const rules = [];
  for (const [key, st] of Object.entries(statuses)) {
    root.setProperty(`--st-${key}`, st.color);
    root.setProperty(`--st-${key}-fg`, readableText(st.color));
    if (!/^c\d+$/.test(key)) continue;
    const c = `var(--st-${key})`, mix = (n) => `color-mix(in srgb, ${c} ${n}%, #fff)`;
    rules.push(`.btn-st-${key}, .badge-${key} { background: ${c}; color: var(--st-${key}-fg); }`,
      `.dot-${key}, .bar .seg-${key} { background: ${c}; }`,
      `.task-${key}, .step-${key} { background: ${mix(10)}; border-color: ${mix(40)}; border-left-color: ${c}; }`,
      `.dep-${key} { border-color: ${mix(45)}; color: color-mix(in srgb, ${c} 80%, #000); }`,
      `.row-${key} { --edge: ${c}; --row: ${mix(8)}; }`);
  }
  let sheet = document.getElementById("customStatusCss");
  if (!sheet) { sheet = el("style", { id: "customStatusCss" }); document.head.prepend(sheet); }
  sheet.textContent = rules.join("\n");
}

function initials(name) {
  return String(name || "?").split(/\s+/).filter(Boolean).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
}

// Icono redondo con las iniciales de una persona, en el color que tenga elegido.
function avatar(person, cls = "", tip = "") {
  const color = person?.color;
  return el("span", { class: `avatar ${cls}`, "data-tip": tip || null, text: initials(person?.display || person?.name),
    style: color ? `background:${color};color:${readableText(color)}` : null });
}

const tagChip = (tag) => el("span", { class: "tag-chip", style: `background:${tag.color};color:${readableText(tag.color)}`, text: tag.name });

// Fecha sin hora ("2026-12-30") en texto corto.
function fmtDay(day) {
  const d = new Date(`${day}T12:00:00`);
  return d.toLocaleDateString("es-MX", { day: "numeric", month: "short", ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) });
}

// ------------------------------------------------------------------ paletas
let closePopover = () => {};
function openPopover(anchor, cls, items) {
  closePopover();
  const box = el("div", { class: `popover ${cls}`, role: "listbox" }, ...items);
  (anchor.closest("dialog") || document.body).append(box);
  const a = anchor.getBoundingClientRect(), b = box.getBoundingClientRect();
  box.style.left = `${Math.max(6, Math.min(innerWidth - b.width - 6, a.left))}px`;
  box.style.top = `${a.bottom + 6 + b.height < innerHeight ? a.bottom + 6 : Math.max(6, a.top - b.height - 6)}px`;
  const outside = (e) => { if (!box.contains(e.target) && !anchor.contains(e.target)) closePopover(); };
  const key = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePopover(); anchor.focus(); } };
  const moved = (e) => { if (!box.contains(e.target)) closePopover(); };
  closePopover = () => {
    box.remove();
    document.removeEventListener("pointerdown", outside, true);
    document.removeEventListener("keydown", key, true);
    document.removeEventListener("scroll", moved, true);
    closePopover = () => {};
  };
  document.addEventListener("pointerdown", outside, true);
  document.addEventListener("keydown", key, true);
  document.addEventListener("scroll", moved, true);
  box.querySelector('[aria-selected="true"], button')?.focus({ preventScroll: true });
}

const PALETTE = [["#d64545", "Rojo"], ["#9f1d35", "Vino"], ["#e0457b", "Rosa"], ["#f07f13", "Naranja"], ["#c98a06", "Ocre"], ["#f2c200", "Amarillo"],
  ["#84a414", "Lima"], ["#1f9d55", "Verde"], ["#0f766e", "Verde azulado"], ["#1597b8", "Turquesa"], ["#38a3f5", "Celeste"], ["#2f6fed", "Azul"],
  ["#1e3a8a", "Azul marino"], ["#5b52d6", "Índigo"], ["#7c3aed", "Morado"], ["#b046c9", "Violeta"], ["#8b5a2b", "Café"], ["#64748b", "Gris"],
  ["#374151", "Grafito"], ["#c4cad6", "Gris claro"]];

function openPalette(anchor, current, onPick, { none = "" } = {}) {
  const pick = (color) => { closePopover(); onPick(color); };
  openPopover(anchor, "palette", [
    ...PALETTE.map(([color, name]) => el("button", { type: "button", role: "option", class: "swatch", style: `background:${color}`, title: name, "aria-label": name,
      "aria-selected": String(color === current), onclick: () => pick(color) })),
    none ? el("button", { type: "button", class: "btn btn-small btn-ghost palette-none", title: none, onclick: () => pick(null) }, none) : null]);
}

// Botón que muestra el color actual y abre la paleta del sistema.
function colorButton(value, label, onPick) {
  let color = value;
  const button = el("button", { type: "button", class: "color-btn", title: label, "aria-label": label, style: `background:${color}`,
    onclick: () => openPalette(button, color, (next) => { color = next; button.style.background = next; onPick(next); }) });
  return button;
}

// ------------------------------------------------------------------ ordenar arrastrando
// Se arrastra desde el asa (.drag-handle), con mouse o con el dedo. onMove(desde, hasta).
const dragHandle = () => el("button", { type: "button", class: "drag-handle", tabindex: "-1", title: "Arrastra para cambiar el orden", "aria-hidden": "true" }, "⠿");
function sortable(container, onMove) {
  container.addEventListener("pointerdown", (down) => {
    const item = [...container.children].find((c) => down.target.closest(".drag-handle") && c.contains(down.target));
    if (!item || down.button) return;
    down.preventDefault();
    const from = [...container.children].indexOf(item);
    item.classList.add("dragging");
    let y = down.clientY;
    const place = () => {
      const next = [...container.children].find((c) => c !== item && (() => { const r = c.getBoundingClientRect(); return y < r.top + r.height / 2; })());
      if (next ? item.nextElementSibling !== next : container.lastElementChild !== item) container.insertBefore(item, next || null);
    };
    // Cerca de la orilla la lista se desliza sola, para llegar a pasos que no se ven.
    const timer = setInterval(() => {
      const box = container.getBoundingClientRect();
      const step = y < box.top + 36 ? -10 : y > box.bottom - 36 ? 10 : 0;
      if (step && container.scrollHeight > container.clientHeight) { container.scrollTop += step; place(); }
    }, 20);
    const move = (e) => { y = e.clientY; place(); };
    const end = (e) => {
      clearInterval(timer);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      item.classList.remove("dragging");
      const to = [...container.children].indexOf(item);
      onMove(from, e.type === "pointercancel" ? from : to);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  });
}
const moveItem = (list, from, to) => list.splice(to, 0, ...list.splice(from, 1));
