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

function toast(msg, isError = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.toggle("toast-error", isError);
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), 3000);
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

// Aplica los nombres/colores de estado de la empresa como variables CSS.
function applyStatusTheme(statuses) {
  const root = document.documentElement.style;
  for (const [key, st] of Object.entries(statuses)) {
    root.setProperty(`--st-${key}`, st.color);
    root.setProperty(`--st-${key}-fg`, readableText(st.color));
  }
}

function initials(name) {
  return String(name || "?").split(/\s+/).filter(Boolean).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
}
