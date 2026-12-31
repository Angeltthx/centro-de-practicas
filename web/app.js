// Centro de prácticas, panel. Todo el contenido externo (correos, vacantes) se escapa con esc().
const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// Una pestaña abierta desde antes de un cambio tiene botones viejos: se recarga sola, sin interrumpir lo que esté escribiendo
let _version = null, _vieja = false;
function revisarVersion(v) {
  if (v) { _version ??= v; _vieja = v !== _version; }
  const ocupado = document.querySelector("dialog[open], #pil-save:not([disabled])") || document.activeElement?.matches("input, textarea, select")
    || [...document.querySelectorAll("textarea")].some((t) => t.value !== t.defaultValue);
  if (_vieja && !ocupado) location.reload();
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && !window.DEMO_API) fetch("/api/health").then((r) => revisarVersion(r.headers.get("X-Panel"))).catch(() => {}); });
const api = async (path, opts = {}) => {
  if (window.DEMO_API) return window.DEMO_API(path, opts);
  const r = await fetch("/api" + path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (!opts.method) revisarVersion(r.headers.get("X-Panel"));
  if (r.status === 401 && !path.startsWith("/auth/")) { mostrarEntrada(); throw new Error("Inicia sesión"); }
  if (r.status === 403 && !opts._reintento) {
    const txt = await r.text();
    if (txt.includes("confirmar_clave")) {          // acción delicada: pide la contraseña y la repite
      if (!(await pedirClave())) throw new Error("Cancelado");
      return api(path, { ...opts, _reintento: true });
    }
    throw new Error(`403 ${txt}`);
  }
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
};
const _errTxt = (e) => { const m = e.message.replace(/^\d+\s*/, "");
  try { const j = JSON.parse(m); return typeof j.detail === "string" ? j.detail : m; } catch { return m; } };
const toast = (msg) => { const t = $("#toast"); t.textContent = msg; t.hidden = false; clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), 3000); };
const modal = (html) => { $("#modal-body").innerHTML = html; if (!$("#modal").open) $("#modal").showModal(); };
// Abre la ventana con su silueta mientras llegan los datos. Si algo falla lo dice ahí mismo; si la cierran antes, no la reabre.
async function modalCargando(forma, promesa) {
  if (forma === "lista" && $("#modal").open) return promesa;      // solo se actualiza lo que ya está a la vista
  modal(skModal(forma));
  const silueta = $("#modal-body").firstElementChild;
  try {
    const r = await promesa;
    if (!silueta.isConnected || !$("#modal").open) throw new Error("Cancelado");
    return r;
  } catch (e) {
    if (silueta.isConnected && $("#modal").open) {
      if (e.message === "Cancelado") $("#modal").close();
      else $("#modal-body").innerHTML = empty("alert", "No pude cargar esto", "Revisa que el programa siga abierto e intenta de nuevo.");
    }
    throw new Error("Cancelado");
  }
}
addEventListener("unhandledrejection", (e) => { if (e.reason?.message === "Cancelado") e.preventDefault(); });
const ic = (name, cls = "") => `<svg class="i ${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;

const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
const DIAS_C = ["dom", "lun", "mar", "mié", "jue", "vie", "sáb"];
const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const MESES_L = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const d = (s) => (s ? new Date(s) : null);
const hora = (s) => d(s).toLocaleTimeString("es-CO", { hour: "numeric", minute: "2-digit" });
const fmt = (s) => { const x = d(s); if (!x) return ""; return `${x.getDate()} ${MESES[x.getMonth()]} ${hora(s)}`; };
const fmtDate = (s) => { const x = d(s); return x ? `${x.getDate()} ${MESES[x.getMonth()]}` : ""; };
const fmtDay = (s) => { const x = d(s); return `${DIAS[x.getDay()]} ${x.getDate()} de ${MESES[x.getMonth()]}`; };
const sameDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
const countdown = (s) => {
  const ms = d(s) - new Date(); if (ms <= 0) return "vencido";
  const h = Math.floor(ms / 36e5), m = Math.floor((ms % 36e5) / 6e4);
  return h >= 48 ? `${Math.floor(h / 24)} días` : `${h} h ${m} min`;
};
const hace = (s) => {
  const min = Math.round((new Date() - d(s)) / 6e4);
  if (min < 1) return "ahora"; if (min < 60) return `hace ${min} min`;
  const h = Math.round(min / 60); if (h < 24) return `hace ${h} h`;
  const dd = Math.round(h / 24); return dd === 1 ? "ayer" : `hace ${dd} días`;
};

const CAT = {
  confirmacion_postulacion: "Confirmación", completar_postulacion: "Completar postulación", rechazo: "Rechazo",
  entrevista: "Entrevista", disponibilidad: "Piden disponibilidad", prueba_tecnica: "Prueba técnica",
  documentos: "Documentos", oferta: "Oferta", avance_proceso: "Avance", mensaje_reclutador: "Reclutador",
  verificacion_cuenta: "Verificación", reset_password: "Contraseña", alerta_empleo: "Alerta de empleo",
  universidad: "Universidad", otro: "Otro",
};
const CAT_TONE = { rechazo: "bad", oferta: "ok", entrevista: "ok", prueba_tecnica: "warn", documentos: "warn",
  completar_postulacion: "warn", mensaje_reclutador: "blue", disponibilidad: "blue" };
const STATUS = ["enviada", "vista", "prueba", "entrevista", "oferta", "rechazada", "sin_respuesta", "retirada"];
const STATUS_TXT = { encontrada: "Encontrada", en_cola: "En cola", enviada: "Enviada", vista: "Vista", prueba: "Prueba",
  entrevista: "Entrevista", oferta: "Oferta", rechazada: "Rechazada", sin_respuesta: "Sin respuesta", retirada: "Retirada" };
const STATUS_COLOR = { enviada: "#5b8cff", vista: "#b98cff", prueba: "#ffb547", entrevista: "#3ddc97", oferta: "#2ee6c4",
  rechazada: "#ff6b6b", sin_respuesta: "#8692b0", retirada: "#5d6886" };
const STATUS_TONE = { vista: "blue", prueba: "warn", entrevista: "ok", oferta: "ok", rechazada: "bad" };
const TAREA_TXT = { correo: "Leyendo correo", clasificar: "Clasificando", buscar: "Buscando vacantes", rues: "Verificando empresas",
  postular: "Enviando postulaciones", estados: "Revisando estados", piloto: "Aprobando vacantes", jornada: "Jornada de postulaciones", conexiones: "Revisando conexiones", linkedin: "Buscando temas y escribiendo", personas: "Buscando personas para conectar" };
const FILTRO_TXT = { apta: "Apta", por_verificar: "Por verificar", confidencial: "Confidencial", descartada: "Descartada" };
const COLA_TXT = { nuevo: "Nueva", aprobada: "Aprobada", enviada: "Enviada", manual: "Necesita tu clic", error: "Error", descartada: "Descartada" };

// Avatar de iniciales con color estable por empresa
const AV = ["#2f6bff,#6aa8ff", "#ff5f6d,#ff8a4c", "#0fb37a,#36d69a", "#8b4dff,#d35cff", "#f59f0b,#ffc94d", "#0ea5c6,#46d4f0", "#e0447c,#ff7aa8"];
const avatar = (name, cls = "") => {
  const n = String(name || "?").replace(/\b(S\.?A\.?S?|LTDA|BIC|S\.?A\.?)\b\.?/gi, "").trim();
  const w = n.split(/\s+/).filter(Boolean);
  const ini = (w.length > 1 ? w[0][0] + w[1][0] : n.slice(0, 2)).toUpperCase();
  let h = 0; for (const c of n) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return `<span class="av ${cls}" aria-hidden="true" style="background:linear-gradient(135deg,${AV[h % AV.length]})">${esc(ini)}</span>`;
};
const empty = (icon, title, text = "", tone = "") =>
  `<div class="empty"><span class="ei ${tone}">${ic(icon)}</span><b>${esc(title)}</b>${text ? `<p>${text}</p>` : ""}</div>`;

// ---------- Área de cada vacante o correo (etiqueta con ícono) ----------
const AREA = {
  ciberseguridad: ["shield", "Ciberseguridad", "a-cyber"],
  desarrollo: ["code", "Desarrollo de software", "a-dev"],
  datos_ia: ["chart", "Datos e IA", "a-data"],
  cloud: ["cloud", "Cloud e infraestructura", "a-cloud"],
  soporte: ["wrench", "Soporte TI y redes", "a-sup"],
  general: ["layers", "Área general", "a-gen"],
};
const NO_AREA = ["otro", "universidad", "verificacion_cuenta", "reset_password", "alerta_empleo"];
function areaChip(area, categoria) {
  if (!area && NO_AREA.includes(categoria)) return "";
  const [icono, nombre, cls] = AREA[area] || AREA.general;
  return `<span class="chip area ${cls}" title="${area ? `De qué trata: ${nombre}` : "El correo o la vacante no deja claro el área"}">${ic(icono)}${nombre}</span>`;
}

// ---------- Línea de tiempo de una postulación ----------
const ETAPAS = [["enviada", "Postulado"], ["vista", "Vieron tu hoja de vida"], ["prueba", "Prueba"], ["entrevista", "Entrevista"], ["oferta", "Oferta"]];
const FINALES = { rechazada: ["x", "No siguió el proceso", "bad"], retirada: ["x", "Te retiraste", "off"], sin_respuesta: ["clock", "Sin respuesta (más de 10 días)", "off"] };
function lineaTiempo(a) {
  const ev = [...(a.eventos || [])].sort((x, y) => d(x.at) - d(y.at));
  const primera = (st) => ev.find((e) => e.status === st);
  const idx = (st) => ETAPAS.findIndex(([k]) => k === st);
  // la etapa más avanzada a la que llegó (por eventos o por su estado actual)
  let tope = Math.max(0, idx(a.status), ...ev.map((e) => idx(e.status)));
  const fin = FINALES[a.status];
  const pasos = ETAPAS.map(([k, lab], i) => {
    const e = primera(k) || (k === "enviada" && a.applied_at ? { at: a.applied_at } : null);
    const estado = i < tope ? (e ? "hecho" : "saltado") : i === tope ? (fin ? "hecho" : "hecho actual") : fin ? "cerrado" : "pendiente";
    return { lab, e, estado };
  });
  if (fin) pasos.splice(tope + 1, 0, { lab: fin[1], e: { at: a.last_update_at }, estado: "fin " + fin[2], icono: fin[0] });
  const visibles = fin ? pasos.slice(0, tope + 2) : pasos;
  return `<ol class="tl" aria-label="Avance de la postulación">${visibles.map((p) => `<li class="${p.estado}">
      <span class="tl-dot">${p.estado.startsWith("fin") ? ic(p.icono) : p.estado.startsWith("hecho") ? ic("check") : ""}</span>
      <span class="tl-t">${esc(p.lab)}</span>
      <span class="tl-d">${p.estado === "saltado" ? "—" : p.e ? fmtDate(p.e.at) : ""}</span></li>`).join("")}</ol>
    <p class="muted tl-n">${fin ? "Proceso cerrado." : tope === 0 ? "Esperando respuesta de la empresa." : `Vas en «${ETAPAS[tope][1]}».`} Se actualiza solo cuando llega un correo de la empresa (por ejemplo, una citación a entrevista).</p>`;
}

// ---------- Secciones ----------
// Mientras una sección carga por primera vez se ve su silueta (web/siluetas.js). Después, al volver, se ve lo último
// que tenía y se actualiza sin parpadear.
function cargar(name) {
  const caja = document.getElementById(name);
  if (!caja.dataset.lista && !caja.querySelector(":scope > .sk-caja")) { caja.innerHTML = silueta(name); caja.setAttribute("aria-busy", "true"); }
  const fin = () => { caja.dataset.lista = "1"; caja.removeAttribute("aria-busy"); };
  return loaders[name]().then(fin, (e) => { caja.removeAttribute("aria-busy"); delete caja.dataset.lista; showError(name)(e); });
}
function vaciarSecciones() { document.querySelectorAll(".tab").forEach((s) => { s.innerHTML = ""; delete s.dataset.lista; }); }
// 5 secciones en el menú. Lo demás son páginas de detalle: `PADRE` dice bajo cuál sección quedan marcadas y a dónde vuelven.
const loaders = {};
const PADRE = { agenda: "urgente", preguntas: "urgente", piloto: "cola" };
const SECCION = { urgente: "Inicio", cola: "Vacantes" };
let _tab = "urgente";
const volver = (name) => `<button class="volver" onclick="openTab('${PADRE[name]}')">${ic("chev-l", "sm")}${SECCION[PADRE[name]]}</button>`;
document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => openTab(b.dataset.tab)));
function openTab(name) {
  if (!loaders[name] || (name === "sistema" && _usuario?.rol !== "admin")) name = "urgente";
  if (name !== _tab) window.scrollTo(0, 0);
  _tab = name;
  const marcada = PADRE[name] || name;
  document.querySelectorAll("#tabs button").forEach((b) => {
    const on = b.dataset.tab === marcada; b.classList.toggle("active", on); on ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  });
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === name));
  try { localStorage.setItem("tab", name); } catch {}
  cargar(name);
}
const showError = (name) => (e) => {
  $("#" + name).innerHTML = `<div class="panel">${empty("alert", "No pude cargar esta sección", `El programa no respondió (${esc(e.message).slice(0, 120)}). Revisa que siga abierto y recarga.`)}</div>`;
};

async function runTask(name, btn) {
  if (btn) btn.disabled = true;
  try {
    const r = await api(`/tareas/${name}`, { method: "POST" });
    toast(r.iniciada ? "Tarea iniciada, el panel se actualiza solo" : "Esa tarea ya está corriendo");
  } catch (e) { toast("No pude iniciar la tarea"); }
  setTimeout(() => { if (btn) btn.disabled = false; refresh(); }, 8000);
}

// ---------- Conexiones (estado real: el programa entra a cada portal cada 3 horas) ----------
const EST = {
  ok: ["ok", "Conectado"], caida: ["bad", "Desconectado"], sin_configurar: ["bad", "Sin conectar"],
  sin_respuesta: ["warn", "No respondió"], manual: ["off", "Desde tu Chrome"], sin_revisar: ["off", "Sin revisar"],
};
function estadoConexiones(c, cx) {
  const rows = (cx.conexiones || []).map((x) => ({ ...x, ok: x.estado === "ok", dot: (EST[x.estado] || EST.sin_revisar)[0],
    st: (EST[x.estado] || EST.sin_revisar)[1], falta: x.detalle }));
  rows.push({ k: "cv", n: "Hoja de vida (PDF)", para: "Se adjunta en las postulaciones", ok: c.cv, estado: c.cv ? "ok" : "sin_configurar",
    dot: c.cv ? "ok" : "bad", st: c.cv ? "Lista" : "Falta", detalle: c.cv ? "En data/cv" : "No está en data/cv",
    falta: "No está en data/cv", como: "Copia tu hoja de vida en PDF dentro de <code>data\\cv</code>." });
  return rows;
}
async function revisarConexiones(btn) {
  if (btn) { btn.disabled = true; btn.textContent = "Revisando…"; }
  await api("/conexiones/revisar", { method: "POST", body: {} });
  window._connRevisando = true;
  if ($("#modal").open && $("#modal-body .con-list")) setTimeout(verConexiones, 1500);
  setTimeout(refresh, 90000);
}
// Ícono de cada conexión (letra o símbolo con su color; no son los logos oficiales)
const CON_ICO = {
  gmail: ["mail", "#ea4335"], outlook: ["mail", "#0f6cbd"], linkedin: ["in", "#0a66c2"], computrabajo: ["ct", "#f05a28"],
  elempleo: ["e", "#00a0df"], magneto: ["M", "#7b3ff2"], redes: ["ig", "#d62976"], deepseek: ["sparkle", "#4d6bfe"], cv: ["file", "#14a873"],
};
const conIco = (k, cls = "") => { const [g, c] = CON_ICO[k] || ["link", "#5d6886"];
  return `<span class="cico ${cls}" style="background:${c}" aria-hidden="true">${g.length <= 2 ? `<b>${g}</b>` : ic(g)}</span>`; };
const CON_VENTANA = ["outlook", "linkedin", "computrabajo", "elempleo", "magneto", "redes"];
let conForm = null;   // conexión con el formulario abierto (gmail o deepseek)

function filaConexion(x, conectando) {
  const esperando = conectando.includes(x.k);
  let accion = "";
  if (esperando) accion = `<div class="con-wait"><span class="spin" aria-hidden="true"></span>Esperando a que inicies sesión en la ventana que se abrió…</div>`;
  else if (x.k === "cv") accion = x.ok ? "" : `<button class="btn sm primary" onclick="$('#modal').close();abrirPerfil('pf-documentos')">${ic("plus")}Subir hoja de vida</button>`;
  else if (CON_VENTANA.includes(x.k) || x.k === "gmail" || x.k === "deepseek") {
    const label = x.ok ? "Volver a conectar" : "Conectar";
    accion = `<button class="btn sm ${x.ok ? "ghost" : "primary"}" onclick="conectar('${x.k}')">${ic("link")}${label}</button>`;
  }
  return `<div class="con-row ${x.ok ? "" : x.estado === "manual" ? "" : "mal"}">
    ${conIco(x.k)}
    <div class="body"><div class="t">${esc(x.n)} <span class="chip ${x.dot === "ok" ? "ok" : x.dot === "bad" ? "bad" : x.dot === "warn" ? "warn" : ""}">${x.st}</span></div>
      <div class="s">${esc(x.para || "")}</div>
      ${x.ok ? `<div class="s muted">${esc(x.detalle || "")}${x.revisado ? ` · revisado ${hace(x.revisado)}` : ""}</div>`
        : `<div class="s">${esc(x.detalle || "")}${x.estado === "caida" && x.ultimo_ok ? ` · funcionó por última vez ${hace(x.ultimo_ok)}` : ""}</div>`}
      ${!x.ok && !esperando && x.como && x.estado !== "sin_respuesta" ? `<div class="p">${x.como}</div>` : ""}
      ${conForm === x.k ? formConexion(x.k) : ""}
    </div>
    <div class="con-act">${conForm === x.k ? "" : accion}</div></div>`;
}
function formConexion(k) {
  if (k === "gmail") return `<form class="con-form" onsubmit="event.preventDefault();enviarConexion('gmail', this)">
    <ol class="pasos"><li>Activa la <b>verificación en dos pasos</b> en tu cuenta de Google.</li>
      <li>Abre <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">myaccount.google.com/apppasswords</a>, crea una con el nombre «Centro de prácticas».</li>
      <li>Copia las 16 letras que te muestra y pégalas aquí.</li></ol>
    <div class="row2"><div class="field"><label for="cg-c">Tu correo de Gmail</label><input id="cg-c" name="correo" type="email" required placeholder="tucorreo@gmail.com" autocomplete="email"></div>
      <div class="field"><label for="cg-k">Contraseña de aplicación</label><input id="cg-k" name="clave" type="password" required placeholder="xxxx xxxx xxxx xxxx" autocomplete="off"></div></div>
    <div class="acts"><button class="btn primary">${ic("check")}Conectar Gmail</button><button type="button" class="btn ghost" onclick="conForm=null;verConexiones()">Cancelar</button></div>
    <p class="muted" style="font-size:12px;margin:8px 0 0">Se guarda en el baúl de contraseñas de Windows de este computador, no en un archivo.</p></form>`;
  return `<form class="con-form" onsubmit="event.preventDefault();enviarConexion('deepseek', this)">
    <ol class="pasos"><li>Entra a <a href="https://platform.deepseek.com/api_keys" target="_blank" rel="noopener">platform.deepseek.com/api_keys</a> y crea una clave.</li>
      <li>Cópiala (empieza por <code>sk-</code>) y pégala aquí.</li></ol>
    <div class="field"><label for="cd-k">Clave de API</label><input id="cd-k" name="clave" type="password" required placeholder="sk-…" autocomplete="off"></div>
    <div class="acts"><button class="btn primary">${ic("check")}Conectar DeepSeek</button><button type="button" class="btn ghost" onclick="conForm=null;verConexiones()">Cancelar</button></div>
    <p class="muted" style="font-size:12px;margin:8px 0 0">Se guarda en el baúl de contraseñas de Windows de este computador, no en un archivo.</p></form>`;
}
async function conectar(k) {
  if (k === "gmail" || k === "deepseek") { conForm = k; return verConexiones(); }
  try {
    const r = await api(`/conexiones/${k}/conectar`, { method: "POST", body: {} });
    toast(r.msg || "Se abrió una ventana");
  } catch (e) { toast("No pude abrir la ventana"); }
  verConexiones();
}
async function enviarConexion(k, form) {
  const btn = form.querySelector("button"); btn.disabled = true; btn.textContent = "Probando…";
  const body = Object.fromEntries(new FormData(form));
  try { const r = await api(`/conexiones/${k}/conectar`, { method: "POST", body }); toast(r.msg); conForm = null; refresh(); verConexiones(); }
  catch (e) { btn.disabled = false; btn.innerHTML = `${ic("check")}Intentar de nuevo`; toast(e.message.replace(/^\d+ \{"detail":"?|"?\}$/g, "").slice(0, 120)); }
}

async function verConexiones() {
  let cx;
  const abierta = $("#modal").open && $("#modal-body .con-list:not(.sk-caja *)");
  try { cx = await (abierta ? api("/conexiones") : modalCargando("conexiones", api("/conexiones"))); }
  catch (e) { if (abierta) toast("No pude leer las conexiones"); return; }
  const rows = estadoConexiones(window._cfg || { cv: true }, cx);
  window._conn = rows; window._connRevisando = cx.revisando;
  const html = `<h3>Conexiones</h3><div class="s">Las cuentas que usa el programa. Revisa cada 3 horas que la sesión siga viva; si alguna se cae, toca <b>Conectar</b>.</div>
    <div class="con-list">${rows.map((x) => filaConexion(x, cx.conectando || [])).join("")}</div>
    <div class="acts" style="margin-top:14px"><button class="btn" ${cx.revisando ? "disabled" : ""} onclick="revisarConexiones(this)">${ic("refresh")}${cx.revisando ? "Revisando…" : "Revisar todas ahora"}</button></div>`;
  if ($("#modal").open && $("#modal-body .con-list")) $("#modal-body").innerHTML = html; else modal(html);
  clearTimeout(window._conT);
  if ((cx.conectando || []).length || cx.revisando) window._conT = setTimeout(() => {
    if ($("#modal").open && $("#modal-body .con-list") && !conForm) verConexiones(); }, 4000);
  else if (window._conEsperaba) refresh();
  window._conEsperaba = (cx.conectando || []).length > 0;
}

// ---------- Alerta de desconexión: franja roja arriba, en todas las secciones, hasta que se vuelva a conectar ----------
function pintarAlerta(caidas, conectando) {
  const caja = $("#alerta-conn");
  const firma = JSON.stringify([caidas.map((x) => [x.k, x.caida_desde]), conectando]);
  if (caja.dataset.firma === firma && !caja.hidden) return;      // sin cambios: no se repite el aviso al lector de pantalla
  caja.dataset.firma = firma;
  caja.hidden = !caidas.length;
  if (!caidas.length) { caja.innerHTML = ""; return; }
  const una = caidas.length === 1;
  const efecto = (x) => (x.correo ? "No estoy viendo las respuestas de las empresas que lleguen ahí."
    : x.k === "deepseek" ? "Sin ella no puedo clasificar correos ni responder preguntas nuevas." : x.k === "redes" ? "No puedo leer las convocatorias que publican ahí." : "No puedo buscar ni postularme por ahí.");
  const boton = (x) => (conectando.includes(x.k) ? `<span class="al-esp"><span class="spin" aria-hidden="true"></span>Esperando que inicies sesión…</span>`
    : `<button class="al-btn" onclick="conectar('${x.k}')">${ic("link")}Conectar${una ? " ahora" : `<span class="sr"> ${esc(x.n)}</span>`}</button>`);
  const desde = (x) => (x.caida_desde ? ` Se cayó ${hace(x.caida_desde)}.` : "");
  caja.innerHTML = `<div class="al-cab"><span class="al-ic">${ic("alert")}</span>
      <div><h2>${una ? `${esc(caidas[0].n)} se desconectó` : `${caidas.length} cuentas se desconectaron`}</h2>
        <p>${una ? efecto(caidas[0]) + desde(caidas[0]) : "Mientras tanto no puedo trabajar con ellas. Vuelve a iniciar sesión en cada una."}</p></div>
      ${una ? boton(caidas[0]) : ""}</div>
    ${una ? "" : `<ul>${caidas.map((x) => `<li>${conIco(x.k)}<div><b>${esc(x.n)}</b><span>${efecto(x)}${desde(x)}</span></div>${boton(x)}</li>`).join("")}</ul>`}`;
}

// ---------- Resumen (contadores y tareas en curso) ----------
async function loadResumen() {
  const [r, t, cx, at, prs] = await Promise.all([api("/resumen"), api("/tareas"), api("/conexiones"), api("/atencion"), api("/pruebas").catch(() => [])]);
  r._atencion = at; r._pruebas = prs || [];
  // el correo que trae una prueba ya sale como prueba: se cuenta una sola vez
  const deCorreo = new Set(r._pruebas.flatMap(correosPrueba).filter(Boolean));
  r.atencion = at.correos.filter((e) => !deCorreo.has(e.id)).length;
  const conn = estadoConexiones(r.config, cx);
  window._conn = conn; window._connRevisando = cx.revisando;
  r._conn = conn; r._tareas = t; window._cfg = r.config;
  const caida = (x) => x.estado === "caida" || x.estado === "sin_configurar";
  r._correoCaido = conn.filter((x) => x.correo && caida(x));
  r._portalCaido = conn.filter((x) => !x.correo && x.k !== "cv" && x.estado === "caida");
  r._pend = r.atencion + r._pruebas.length + at.cuentas.length + r.manuales + r.preguntas + r._correoCaido.length + r._portalCaido.length + (r.config.pendientes_perfil.length ? 1 : 0);
  pintarAlerta(conn.filter((x) => x.estado === "caida"), cx.conectando || []);
  const revisables = conn.filter((x) => x.estado !== "manual");
  const okN = revisables.filter((x) => x.ok).length;
  const pill = $("#connpill");
  pill.hidden = false;
  const nivel = r._correoCaido.length === 2 || conn.some((x) => x.estado === "caida") ? "bad" : okN === revisables.length ? "ok" : "warn";
  pill.className = "connpill " + nivel;
  pill.innerHTML = `<i class="dot ${nivel}"></i><span class="lbl">${okN} de ${revisables.length} conectadas</span><span class="num" aria-hidden="true" style="display:none"></span>`;
  pill.setAttribute("aria-label", `${okN} de ${revisables.length} conexiones activas. Ver detalles`);
  $("#n-urgente").textContent = r._pend || "";
  const faltaPerfil = r.config.pendientes_perfil.length + (r.config.cv ? 0 : 1);
  ["#me-alert", "#me-alert2"].forEach((s) => { $(s).hidden = !faltaPerfil; });
  $("#me-btn").setAttribute("aria-label", faltaPerfil ? `Tu cuenta: faltan ${faltaPerfil} datos en tu perfil` : "Tu cuenta");
  $("#n-cola").textContent = r.cola || "";
  $("#n-linkedin").textContent = r.linkedin || "";
  const run = r.tareas_en_curso;
  $("#running").hidden = !run.length;
  $("#running-txt").textContent = run.map((t) => TAREA_TXT[t] || t).join(", ");
  return r;
}

// ---------- Inicio ----------
loaders.urgente = async () => {
  const [r, evs, apps, m, pp] = await Promise.all([loadResumen(), api("/agenda"),
    api("/postulaciones"), api("/metricas"), api("/primeros-pasos").catch(() => null)]);
  const a = r._atencion, prs = r._pruebas;
  const t = r._tareas;
  const p = r.postulaciones;
  const activas = (p.enviada || 0) + (p.vista || 0) + (p.prueba || 0) + (p.entrevista || 0);
  const now = new Date();
  const hoy0 = new Date(now); hoy0.setHours(0, 0, 0, 0);
  const ents = evs.filter((e) => e.tipo !== "prueba" && d(e.start) >= now && d(e.start) - now <= 7 * 864e5);
  const proxima = ents[0];
  const semanas = Object.entries(m.por_semana).slice(-7);
  const maxS = Math.max(1, ...semanas.map(([, n]) => n));
  const c = r.config;
  const caido = r._correoCaido;
  const sinCorreo = caido.length === 2;
  const pend = r._pend;
  const limites = a.correos.filter((e) => e.deadline && d(e.deadline) >= now).sort((x, y) => d(x.deadline) - d(y.deadline));
  const diaCon = (lista, campo) => Array.from({ length: 7 }, (_, i) => { const dd = new Date(hoy0); dd.setDate(hoy0.getDate() + i);
    return lista.some((x) => sameDay(d(x[campo]), dd)); });
  const dotsInt = diaCon(ents, "start");
  const buckets = [0, 1, 2].map((i) => limites.some((e) => { const h = (d(e.deadline) - now) / 36e5; return h >= i * 24 && h < (i + 1) * 24; }));
  const espera = [
    prs.length && `${prs.length} ${prs.length === 1 ? "prueba" : "pruebas"}`,
    r.atencion && `${r.atencion} ${r.atencion === 1 ? "correo" : "correos"}`, r.manuales && `${r.manuales} ${r.manuales === 1 ? "postulación" : "postulaciones"}`,
    r.preguntas && `${r.preguntas} ${r.preguntas === 1 ? "pregunta" : "preguntas"}`,
    caido.length && `${caido.length} ${caido.length === 1 ? "cuenta" : "cuentas"} de correo`,
    r._portalCaido.length && `${r._portalCaido.length} ${r._portalCaido.length === 1 ? "portal desconectado" : "portales desconectados"}`,
    c.pendientes_perfil.length && "datos de perfil",
  ].filter(Boolean);
  const subtitulo = [sinCorreo ? "No se pudo revisar el correo" : caido.length ? `${caido[0].n} sin conectar` : "",
    pend ? `${pend} ${pend === 1 ? "cosa espera" : "cosas esperan"} por ti` : "Nada urgente por ahora"].filter(Boolean).join(" · ");

  let h = `<div class="page-head"><div>
      <h1>Hola, ${esc((_usuario?.nombre || "").split(" ")[0])}</h1>
      <div class="sub">${DIAS[now.getDay()][0].toUpperCase() + DIAS[now.getDay()].slice(1)} ${now.getDate()} de ${MESES_L[now.getMonth()]} · ${subtitulo}</div>
    </div>
    <div class="actions">
      <button class="btn" data-task="correo">${ic("mail")}Revisar correo</button>
      <button class="btn" data-task="buscar">${ic("search")}Buscar vacantes</button>
      <button class="btn" data-task="estados">${ic("refresh")}Revisar estados</button>
    </div></div>`;
  h += pasosPanel(pp) + avisosFranja();

  h += `<div class="kpis">
    <div class="kpi coral click" role="button" tabindex="0" onclick="kpiAtencion()" title="Ver qué espera por ti"><div class="k-top"><span class="k-l">Requieren tu atención</span><span class="k-ic">${ic("bell")}</span></div>
      <div class="k-v">${pend}</div>
      <div class="k-f">${espera.length ? `<span class="kchips">${espera.map((x) => `<span>${esc(x)}</span>`).join("")}</span>` : "Todo al día"}</div></div>
    <div class="kpi violet click" role="button" tabindex="0" onclick="kpiVencen()" title="Ver las fechas límite"><div class="k-top"><span class="k-l">Vencen en 72 horas</span><span class="k-ic">${ic("clock")}</span></div>
      <div class="k-v">${r.vencen_72h}</div>
      <div class="k-f"><span>${limites.length ? `Próxima ${fmt(limites[0].deadline)}` : sinCorreo ? "Sin datos, el correo no se está leyendo" : "Ninguna fecha límite en el correo"}</span>
        <span class="kdots" title="Próximas 24, 48 y 72 horas">${buckets.map((on) => `<span class="${on ? "on" : ""}"></span>`).join("")}</span></div></div>
    <div class="kpi green click" role="button" tabindex="0" onclick="kpiEntrevistas()" title="Ver las entrevistas"><div class="k-top"><span class="k-l">Entrevistas en 7 días</span><span class="k-ic">${ic("video")}</span></div>
      <div class="k-v">${ents.length}</div>
      <div class="k-f"><span>${proxima ? `Próxima ${DIAS[d(proxima.start).getDay()]} ${hora(proxima.start)}${modalidad(proxima) === "presencial" ? " · presencial" : modalidad(proxima) === "virtual" ? " · virtual" : ""}` : "Sin entrevistas esta semana"}</span>
        <span class="kdots" title="Días con entrevista, de hoy a 7 días">${dotsInt.map((on, i) => `<span class="${on ? "on" : ""} ${i === 0 ? "today" : ""}"></span>`).join("")}</span></div></div>
    <div class="kpi blue click" role="button" tabindex="0" onclick="kpiActivas()" title="Ver las postulaciones en proceso"><div class="k-top"><span class="k-l">Postulaciones activas</span><span class="k-ic">${ic("send")}</span></div>
      <div class="k-v">${activas}</div>
      <div class="k-f"><span>${m.total} en total · ${m.tasa_respuesta}% con respuesta</span>
        ${semanas.length ? `<span class="kbars" title="Postulaciones por semana">${semanas.map(([w, n]) => `<span style="height:${Math.max(12, (n / maxS) * 100)}%" title="${esc(w)}: ${n}"></span>`).join("")}</span>` : ""}</div></div>
  </div>`;

  // Una sola lista con todo lo que depende de ti: lo que falta conectar, lo que vence primero y luego lo demás
  const conPrueba = new Set(prs.flatMap(correosPrueba).filter(Boolean));
  const cola = [];
  const poner = (orden, vence, html) => cola.push({ orden, vence: vence ? +d(vence) : 0, html });
  const conFecha = (f, sinFecha) => (!f ? sinFecha : d(f) >= now ? 2 : 8);   // lo ya vencido va al final
  // lo que estaba conectado y se cayó sale arriba en la alerta roja; aquí solo lo que nunca se ha conectado
  caido.filter((x) => x.estado !== "caida").forEach((x) => poner(0, null, `<div class="item urgent">${conIco(x.k)}<div class="body">
      <div class="t">${x.n} no está conectado</div>
      <div class="s">${x.falta}. Mientras tanto, las respuestas de las empresas que lleguen ahí no aparecen en este panel.</div>
      <div class="acts"><button class="btn sm primary" onclick="conectar('${x.k}')">${ic("link")}Conectar ahora</button></div></div></div>`));
  window._prs = Object.fromEntries(prs.map((x) => [x.id, x]));
  if (r.preguntas) poner(4, null, `<div class="item"><span class="av" style="background:var(--amber-bg);color:var(--amber)">${ic("help")}</span><div class="body">
      <div class="t">${r.preguntas} ${r.preguntas === 1 ? "pregunta" : "preguntas"} de formularios sin responder</div>
      <div class="s">Respóndelas una vez y quedan guardadas para siempre.</div>
      <div class="acts"><button class="btn sm primary" onclick="openTab('preguntas')">${ic("help")}Responder</button></div></div></div>`);
  if (c.pendientes_perfil.length) {
    const soloDocs = c.pendientes_perfil.every((x) => PEND_TXT[x]);
    poner(5, null, `<div class="item"><div class="notice" style="flex:1">${ic("alert")}<div><b>${c.pendientes_perfil.length === 1 ? "Falta 1 dato" : `Faltan ${c.pendientes_perfil.length} datos`} en tu perfil.</b>
      Mientras falten, las postulaciones que los pidan se quedan esperando por ti.
      <div class="chips">${c.pendientes_perfil.map((x) => `<span class="chip warn">${esc(pendTxt(x))}</span>`).join("")}</div>
      <div class="acts"><button class="btn sm primary" onclick="abrirPerfil('${soloDocs ? "pf-documentos" : ""}')">${ic(soloDocs ? "plus" : "user")}${soloDocs ? "Subir en tu perfil" : "Completar en tu perfil"}</button></div></div></div></div>`);
  }
  a.correos.filter((e) => !conPrueba.has(e.id)).forEach((e) => poner(e.pinned ? 1 : conFecha(e.deadline, 6), e.deadline, emailItem(e)));
  a.postulaciones_manuales.forEach((j) => poner(7, null, jobItem(j)));
  a.cuentas.forEach((x) => poner(7, null, `<div class="item">${avatar(x.portal_key)}<div class="body"><div class="t">Inicia sesión en ${esc(x.portal_key)}</div>
      <div class="s">${esc(x.last_error || "El portal pide que entres tú")}</div>
      ${x.login_url ? `<div class="acts"><a class="btn sm primary" href="${esc(x.login_url)}" target="_blank" rel="noopener">${ic("external")}Abrir portal</a></div>` : ""}</div></div>`));
  const att = cola.sort((x, y) => x.orden - y.orden || x.vence - y.vence).map((x) => x.html).join("")
    || empty("check", "Nada espera por ti", "Cuando una empresa te escriba o un formulario te necesite, aparece aquí.", "ok");

  h += `<div class="grid g-main home"><div class="stack">
      ${citasPanel(prs, evs, apps)}
      <div class="panel o1"><div class="panel-h"><h2>${ic("bell")}Te toca a ti</h2>
        <button class="btn ghost sm" onclick="openTab('bandeja')">Ver correos</button></div>
        <div class="panel-b flush list" id="att-list">${att}</div></div>
      ${recientes(apps)}
    </div>
    <div class="stack">
      ${semana(evs, a.correos)}
      ${conexiones(r._conn, t)}
    </div></div>`;

  $("#urgente").innerHTML = h;
  paginar($("#citas-list"), "citas", 4);
  paginar($("#att-list"), "atencion", 5);
  window._home = { limites: limites.filter((e) => (d(e.deadline) - now) / 36e5 <= 72),
    entrevistas: ents.length, pruebas: prs.length };
  $("#urgente").querySelectorAll(".kpi.click").forEach((k) => k.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); k.click(); } }));
  window._apps = Object.fromEntries(apps.map((x) => [x.id, x]));
  bindTasks($("#urgente"));
};

// ---------- Pruebas y entrevistas: lo que tiene fecha, en orden y con el botón para hacerlo ----------
const esVence = (e) => /^vence la prueba/i.test(e.title || "");       // recordatorio de una prueba, no una cita aparte
const correosPrueba = (p) => p.email_ids || [p.email_id];
function diaTxt(f) {
  const x = d(f), hoy = new Date(), man = new Date(); man.setDate(hoy.getDate() + 1);
  return sameDay(x, hoy) ? "hoy" : sameDay(x, man) ? "mañana" : `el ${DIAS[x.getDay()]} ${x.getDate()} de ${MESES_L[x.getMonth()]}`;
}
const urlOk = (u) => (/^https?:\/\//i.test(u || "") ? esc(u) : "");
const mayus = (t) => t[0].toUpperCase() + t.slice(1);
function faltaTxt(f) {
  const min = Math.round((d(f) - new Date()) / 6e4), h = Math.floor(min / 60);
  return min < 1 ? "" : min < 60 ? `Faltan ${min} min` : h < 48 ? `${h === 1 ? "Falta 1 hora" : `Faltan ${h} horas`}` : `Faltan ${Math.floor(h / 24)} días`;
}
function lugarTxt(e) {
  const m = modalidad(e), t = `${e.link || ""} ${e.location || ""}`;
  if (m === "presencial") return `En persona, ${(e.location || "").replace(/^presencial[,:]?\s*/i, "") || "mira la dirección en el correo"}`;
  if (m === "virtual") { const p = [[/teams/i, "Teams"], [/meet\.google|google meet/i, "Google Meet"], [/zoom/i, "Zoom"], [/webex/i, "Webex"]].find(([r]) => r.test(t));
    return p ? `Videollamada por ${p[1]}` : e.link ? "Videollamada" : "Virtual, el enlace debe estar en el correo"; }
  return m ? "El correo no dice si es virtual o en persona" : e.location || "";
}
function citaItem(c) {
  const { p, e, cargo } = c, f = c.f ? d(c.f) : null, h = f ? (f - new Date()) / 36e5 : null;
  const pasada = p && !e && f && h <= 0, pronto = f && h <= 24 && !pasada;
  let titulo, cuando, info, accion = "";
  if (e) {                                             // tiene hora: hay que conectarse o ir
    const con = e.company && (/^entrevista/i.test(e.title) || e.tipo === "entrevista" ? "Entrevista con" : e.tipo === "reunion_trabajo" ? "Reunión con" : p ? "Prueba de" : "");
    titulo = con ? `${con} ${e.company}` : e.title;
    cuando = h <= 0 ? "Ya empezó" : `${mayus(diaTxt(e.start))} a las ${hora(e.start)}`;
    info = [lugarTxt(e), cargo || (con ? "" : e.company)];
    const btn = `btn sm ${pronto ? "primary" : ""}`;
    if (modalidad(e) === "presencial") accion = btnComoLlegar(e).replace('class="btn sm"', `class="${btn}"`);
    else if (urlOk(e.link)) accion = `<a class="${btn}" href="${urlOk(e.link)}" target="_blank" rel="noopener">${ic("video")}Entrar a la videollamada</a>`;
  } else {
    titulo = `Prueba de ${p.empresa}`;
    cuando = !f ? "Sin fecha límite, hazla cuanto antes" : pasada ? `Venció ${diaTxt(c.f)} a las ${hora(c.f)}` : `Tienes hasta ${diaTxt(c.f)} a las ${hora(c.f)}`;
    info = [p.vacante, p.plataforma && `Se hace en ${p.plataforma}`];
  }
  if (urlOk(p?.enlace)) accion += `<a class="btn sm primary" href="${urlOk(p.enlace)}" target="_blank" rel="noopener">${ic("external")}Abrir la prueba</a>`;
  const correo = e?.email_id || p?.email_id, antes = p && [p.duracion && `Dura ${p.duracion.replace(/\.$/, "")}`, p.requisitos].filter(Boolean).join(". ");
  const dia = !f ? `<b>${ic(p ? "file" : "calendar")}</b><span>sin fecha</span>`
    : `<span>${sameDay(f, new Date()) ? "hoy" : DIAS_C[f.getDay()]}</span><b>${f.getDate()}</b><span>${MESES[f.getMonth()]}</span>`;
  return `<div class="cita ${pasada ? "pasada" : pronto ? "pronto" : ""}"><div class="ci-dia ${p ? "pru" : "ent"}" aria-hidden="true">${dia}</div>
    <div class="ci-tx"><div class="ci-t">${esc(titulo)}</div>
      <div class="ci-c">${esc(cuando)}${f && !pasada && h > 0 ? `<span>${faltaTxt(c.f)}</span>` : ""}</div>
      ${info.filter(Boolean).length ? `<div class="ci-i">${esc(info.filter(Boolean).join(" · "))}</div>` : ""}
      ${antes ? `<div class="ci-i"><b>Antes de empezar:</b> ${esc(antes)}</div>` : ""}
      ${e && !e.confirmed && correo ? `<div class="ci-i ci-ojo">${ic("alert", "sm")}No veo que hayas confirmado. Respóndeles si te lo piden en el correo.</div>` : ""}
      <div class="acts">${accion}
        ${p?.usuario ? `<button class="btn sm" onclick="copiarPrueba(${p.id},'usuario')">${ic("user")}Copiar usuario</button>` : ""}
        ${p?.tiene_clave ? `<button class="btn sm" onclick="copiarPrueba(${p.id},'clave')">${ic("shield")}Copiar clave</button>` : ""}
        ${correo ? `<button class="btn sm" onclick="verCorreo(${correo})">${ic("mail")}${accion ? "Ver correo" : "Ver cómo es en el correo"}</button>` : ""}
        ${p ? `<button class="btn sm ghost" onclick="pruebaPresentada(${p.id})">${ic("check")}Ya la presenté</button>` : ""}</div></div></div>`;
}
function citasPanel(prs, evs, apps) {
  const cargo = Object.fromEntries(apps.map((x) => [x.id, x.title])), usados = new Set(), ahora = +new Date();
  const l = prs.map((p) => {                           // una prueba con hora de inicio y lugar es una sola tarjeta
    const e = evs.find((x) => !esVence(x) && x.tipo === "prueba" && x.email_id && correosPrueba(p).includes(x.email_id));
    if (e) usados.add(e.id);
    return { p, e, cargo: p.vacante, f: e ? e.start : p.fecha_limite };
  });
  evs.filter((e) => !esVence(e) && !usados.has(e.id)).forEach((e) => l.push({ e, cargo: cargo[e.application_id], f: e.start }));
  if (!l.length) return "";
  // por fecha; las que no tienen van después de lo de estos tres días, y lo vencido al final
  const peso = (c) => (!c.f ? ahora + 72 * 36e5 : !c.e && +d(c.f) <= ahora ? Infinity : +d(c.f));
  l.sort((a, b) => (peso(a) === peso(b) ? 0 : peso(a) - peso(b)));
  return `<div class="panel" id="citas"><div class="panel-h"><h2>${ic("calendar")}Tus pruebas y entrevistas <span class="count">${l.length}</span></h2>
      <button class="btn ghost sm" onclick="openTab('agenda')">Ver agenda</button></div>
    <div class="panel-b flush" id="citas-list">${l.map(citaItem).join("")}</div></div>`;
}
async function copiarPrueba(id, que) {
  try {
    const v = que === "clave" ? (await api(`/pruebas/${window._prs[id].clave_id || id}/clave`)).clave : window._prs[id].usuario;
    await navigator.clipboard.writeText(v);
    toast(que === "clave" ? "Clave copiada: pégala en la prueba" : "Usuario copiado");
  } catch (e) { toast("No pude copiarlo: " + e.message.slice(0, 60)); }
}
async function pruebaPresentada(id) {
  await api(`/pruebas/${id}/presentada`, { method: "POST" });
  toast("¡Bien! La quité de pendientes. Ahora queda esperar la respuesta de la empresa"); refresh();
}

// ---------- Paginación: muestra N elementos de una lista y flechas para pasar ----------
window._pag = window._pag || {};
function paginar(lista, clave, tam = 5) {
  if (!lista) return;
  lista.nextElementSibling?.classList.contains("att-pager") && lista.nextElementSibling.remove();
  const hijos = [...lista.children];
  const total = hijos.length, paginas = Math.ceil(total / tam);
  if (paginas <= 1) return;
  let pg = Math.min(window._pag[clave] || 0, paginas - 1);
  const pager = document.createElement("div");
  pager.className = "att-pager";
  const pintar = () => {
    window._pag[clave] = pg;
    hijos.forEach((h, i) => (h.hidden = i < pg * tam || i >= (pg + 1) * tam));
    pager.innerHTML = `<button class="pg-btn" aria-label="Anteriores" ${pg === 0 ? "disabled" : ""} data-d="-1">${ic("chev-l")}</button>
      <span class="pg-txt"><b>${pg * tam + 1}–${Math.min(total, (pg + 1) * tam)}</b> de ${total}</span>
      <span class="pg-dots" aria-hidden="true">${Array.from({ length: paginas }, (_, i) => `<span class="${i === pg ? "on" : ""}" data-p="${i}"></span>`).join("")}</span>
      <button class="pg-btn" aria-label="Siguientes" ${pg === paginas - 1 ? "disabled" : ""} data-d="1">${ic("chev-r")}</button>`;
  };
  pager.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-d],[data-p]"); if (!b || b.disabled) return;
    pg = b.dataset.p !== undefined ? +b.dataset.p : Math.max(0, Math.min(paginas - 1, pg + +b.dataset.d));
    pintar();
  });
  pintar();
  lista.after(pager);
}

// ---------- Tarjetas de Inicio: al tocarlas muestran su detalle ----------
function irAPanel(sel) {
  const p = $(sel); if (!p) return;
  p.scrollIntoView({ behavior: "smooth", block: "start" });
  p.classList.remove("flash"); void p.offsetWidth; p.classList.add("flash");
}
const kpiAtencion = () => irAPanel(window._home?.pruebas ? "#citas" : "#urgente .panel.o1");
function kpiVencen() {
  const l = window._home?.limites || [];
  modal(`<h3>Vencen en las próximas 72 horas</h3><div class="s">Correos de empresas con una fecha límite (enviar documentos, responder, hacer una prueba…).</div>
    <div class="list" style="margin-top:12px">${l.length ? l.map((e) => `<div class="item">${avatar(e.company || e.sender_name || e.sender)}<div class="body">
      <div class="t">${esc(e.company || e.sender_name || e.sender)}</div><div class="s">${esc(e.subject)}</div>
      <div class="p"><b>Vence ${fmt(e.deadline)}</b> · quedan ${countdown(e.deadline)}</div>
      <div class="acts"><button class="btn sm primary" onclick="verCorreo(${e.id})">${ic("mail")}Ver correo</button></div></div></div>`).join("")
      : empty("check", "Nada vence en las próximas 72 horas", "Cuando un correo traiga una fecha límite aparece aquí.", "ok")}</div>`);
}

// ---------- Modalidad de una entrevista (virtual / presencial) ----------
const VIRTUAL_RE = /teams|zoom|meet|webex|skype|virtual|en l[ií]nea|online|webinar|videollamada|llamada|https?:\/\//i;
const PRESENCIAL_RE = /\b(cra|carrera|calle|cl|kr|av|avenida|transversal|diagonal|edificio|sala|piso|oficina|sede|s[oó]tano|torre|local|bloque|campus)\b|#\s*\d/i;
function modalidad(e) {
  const lugar = `${e.location || ""}`, todo = `${lugar} ${e.link || ""} ${e.title || ""}`;
  if (PRESENCIAL_RE.test(lugar) && !VIRTUAL_RE.test(lugar)) return "presencial";
  if (VIRTUAL_RE.test(todo) || e.link) return "virtual";
  if (/presencial/i.test(todo)) return "presencial";
  return /^entrevista/i.test(e.title || "") ? "sin_dato" : null;
}
function chipModo(e) {
  const m = modalidad(e);
  if (m === "presencial") return `<span class="chip modo pres" title="Hay que ir en persona">${ic("pin")}Presencial</span>`;
  if (m === "virtual") return `<span class="chip modo virt" title="Por videollamada">${ic("video")}Virtual</span>`;
  if (m === "sin_dato") return `<span class="chip modo" title="El correo no dice si es virtual o presencial">¿Virtual o presencial?</span>`;
  return "";
}
function btnComoLlegar(e) {
  return modalidad(e) === "presencial" && e.location
    ? `<a class="btn sm" href="https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(e.location + (_usuario?.ciudad ? ", " + _usuario.ciudad : ""))}" target="_blank" rel="noopener">${ic("pin")}Cómo llegar</a>` : "";
}

function kpiEntrevistas() {
  if (window._home?.entrevistas) return irAPanel("#citas");
  modal(`<h3>Entrevistas en los próximos 7 días</h3>${empty("calendar", "No tienes entrevistas esta semana", "Cuando una empresa te cite, sale en Inicio con la hora y el botón para entrar.")}
    <div class="acts" style="margin-top:12px"><button class="btn" onclick="$('#modal').close();openTab('agenda')">${ic("calendar")}Abrir la agenda completa</button></div>`);
}
function kpiActivas() {
  const v = vista("post", {}); v.f = { fase: "activa" }; v.q = ""; v.page = 1;
  postModo = "tabla"; openTab("postulaciones");
}

function bindTasks(root) { root.querySelectorAll("[data-task]").forEach((b) => b.addEventListener("click", () => runTask(b.dataset.task, b))); }

function semana(evs, correos) {
  const hoy = new Date(); hoy.setHours(0, 0, 0, 0);
  const items = [
    ...evs.map((e) => ({ at: d(e.start), kind: esVence(e) ? "due" : "int", label: e.company || e.title, title: e.title, onclick: e.email_id ? `verCorreo(${e.email_id})` : "openTab('agenda')" })),
    ...correos.filter((e) => e.deadline && !evs.some((x) => esVence(x) && x.email_id === e.id)).map((e) => ({ at: d(e.deadline), kind: "due", label: e.company || e.subject, title: `Vence: ${e.subject}`, onclick: `verCorreo(${e.id})` })),
  ];
  // Riel de 7:00 a 21:00; lo que cae fuera se pega al borde
  const H0 = 7, H1 = 21;
  const pos = (dt) => Math.min(100, Math.max(0, ((dt.getHours() + dt.getMinutes() / 60 - H0) / (H1 - H0)) * 100));
  const TICKS = [8, 12, 16, 20];
  let cols = `<div class="axis" aria-hidden="true">${TICKS.map((hh) => `<span style="top:${((hh - H0) / (H1 - H0)) * 100}%">${hh}</span>`).join("")}</div>`;
  let total = 0;
  const ahora = new Date();
  for (let i = 0; i < 7; i++) {
    const day = new Date(hoy); day.setDate(hoy.getDate() + i);
    const its = items.filter((x) => sameDay(x.at, day)).sort((x, y) => x.at - y.at);
    total += its.length;
    cols += `<div class="day ${i === 0 ? "today" : ""}"><div class="dh"><div class="dw">${i === 0 ? "hoy" : DIAS_C[day.getDay()]}</div><div class="dn">${day.getDate()}</div></div>
      <div class="rail">${TICKS.map((hh) => `<i class="tk" style="top:${((hh - H0) / (H1 - H0)) * 100}%"></i>`).join("")}
      ${i === 0 ? `<i class="now" style="top:${pos(ahora)}%" title="Ahora"></i>` : ""}
      ${its.map((x) => `<button class="ev ${x.kind}" style="top:${pos(x.at)}%" onclick="${x.onclick}" title="${esc(x.label)}: ${esc(x.title)} · ${hora(x.at)}" aria-label="${esc(x.label)}, ${hora(x.at)}"><span class="h">${x.at.getHours()}:${String(x.at.getMinutes()).padStart(2, "0")}</span></button>`).join("")}</div>
    </div>`;
  }
  return `<div class="panel o2"><div class="panel-h"><h2>${ic("calendar")}Próximos 7 días</h2>
      <button class="btn ghost sm" onclick="openTab('agenda')">Ver todo el calendario</button></div>
    <div class="panel-b"><div class="week">${cols}</div>
    ${total ? `<div class="legend" style="margin-top:12px"><span><i class="dot ok"></i>Entrevista o prueba con hora</span><span><i class="dot bad"></i>Vence</span></div>`
      : `<p class="muted" style="margin:12px 0 0;font-size:12.5px">Sin entrevistas ni fechas límite esta semana.</p>`}</div></div>`;
}

function embudo(p, m) {
  const orden = ["enviada", "vista", "prueba", "entrevista", "oferta", "rechazada"];
  const max = Math.max(1, ...orden.map((s) => p[s] || 0));
  const pct = Math.round(m.tasa_respuesta);
  const C = 2 * Math.PI * 34;
  return `<div class="panel o3"><div class="panel-h"><h2>${ic("briefcase")}En qué van</h2><span class="meta muted num">${m.total} en total</span></div>
    <div class="panel-b"><div class="funnel">${orden.map((s) => `<div class="fr"><span class="l">${STATUS_TXT[s]}</span>
      <span class="track"><span style="width:${((p[s] || 0) / max) * 100}%;background:${STATUS_COLOR[s]}"></span></span><span class="v">${p[s] || 0}</span></div>`).join("")}</div>
    <div class="ring-wrap"><svg class="ring" viewBox="0 0 84 84" role="img" aria-label="${pct}% con respuesta">
        <circle cx="42" cy="42" r="34" fill="none" stroke="#1c2745" stroke-width="9"/>
        <circle cx="42" cy="42" r="34" fill="none" stroke="#3ddc97" stroke-width="9" stroke-linecap="round"
          stroke-dasharray="${(C * Math.min(pct, 100)) / 100} ${C}" transform="rotate(-90 42 42)"/>
        <text class="rv" x="42" y="48" text-anchor="middle">${pct}%</text></svg>
      <div><div class="t">Tasa de respuesta</div><div class="s">${m.con_respuesta} de ${m.total} empresas ya contestaron algo. Las demás siguen en espera.</div></div></div>
    </div></div>`;
}

// Una tarea "bien" cuyo detalle trae errores no es un éxito real
const conError = (x) => x.ok && /error/i.test(x.message || "");
// Resultado por cuenta según la última lectura de correo (más honesto que solo ver si hay sesión guardada)
function ultimoCorreo(t) {
  const x = t.historial.find((r) => r.name === "correo" && r.message);
  if (!x) return {};
  try { const i = x.message.lastIndexOf("}"); return JSON.parse(x.message.slice(0, i + 1)); } catch { return {}; }
}
function conexiones(rows, t) {
  // Agrupa las ejecuciones seguidas con el mismo resultado para no repetir el mismo error
  const grupos = [];
  for (const x of t.historial) {
    const st = x.ok === null ? "run" : conError(x) ? "warn" : x.ok ? "ok" : "bad";
    const msg = x.message ? resumenTarea(x.message) : x.ok === null ? "en curso" : "";
    const g = grupos[grupos.length - 1];
    if (g && g.name === x.name && g.st === st && g.msg === msg) { g.n++; continue; }
    grupos.push({ name: x.name, st, msg, at: x.started_at, n: 1 });
    if (grupos.length > 4) break;
  }
  const feed = grupos.slice(0, 4).map((g) => `<div class="fe"><span class="ic ${g.st}">${ic({ run: "refresh", ok: "check", warn: "alert", bad: "x" }[g.st], "sm")}</span>
      <div><div class="t">${esc(t.disponibles[g.name] || g.name)}${g.n > 1 ? ` <span class="muted num">×${g.n}</span>` : ""}</div><div class="s">${hace(g.at)}${g.msg ? " · " + esc(g.msg) : ""}</div></div></div>`).join("");
  const rev = rows.filter((x) => x.estado !== "manual");
  const ult = rows.map((x) => x.revisado).filter(Boolean).sort().pop();
  return `<div class="panel o5" id="p-conn"><div class="panel-h"><h2>${ic("link")}Conexiones</h2><button class="btn ghost sm" onclick="verConexiones()">${rev.filter((x) => x.ok).length} de ${rev.length} · Detalles</button></div>
    <div class="panel-b"><div class="conn">${rows.map((x) => `<button class="c" title="${esc(x.detalle || "")}" onclick="verConexiones()">${conIco(x.k, "sm")}<span class="n">${x.n}</span><i class="dot ${x.dot}"></i><span class="st">${x.st}</span></button>`).join("")}</div>
    <p class="muted" style="margin:8px 0 0;font-size:12.5px">${window._connRevisando ? "Revisando ahora…" : ult ? `Revisado ${hace(ult)} · se revisa cada 3 horas` : "Aún sin revisar"}
      · <a href="#" onclick="revisarConexiones();return false">Revisar ahora</a></p></div>
    <div class="panel-h" style="border-top:1px solid var(--line)"><h2>${ic("refresh")}Actividad</h2>${_usuario?.rol === "admin" ? `<button class="btn ghost sm" onclick="openTab('sistema')">Ver todo</button>` : ""}</div>
    <div class="panel-b"><div class="feed">${feed || `<p class="muted" style="margin:0">Aún no ha corrido ninguna tarea.</p>`}</div></div></div>`;
}

function resumenTarea(msg) {
  let s = String(msg);
  const i = s.lastIndexOf("}");
  const tail = i >= 0 ? s.slice(i + 1).replace(/^[,\s]+/, "") : "";
  try {
    const o = JSON.parse(i >= 0 ? s.slice(0, i + 1) : s);
    const parts = Object.entries(o).map(([k, v]) => {
      const txt = String(typeof v === "object" ? JSON.stringify(v) : v).replace(/^error:\s*/i, "").replace(/:\s*python -m .*$/, "").trim();
      return txt ? `${k}: ${txt}` : k;
    });
    s = [parts.join(" · "), tail].filter(Boolean).join(" · ") || "sin novedades";
  } catch {}
  return s.slice(0, 140);
}

function recientes(apps) {
  const rows = apps.slice(0, 7).map((a) => `<tr class="click" onclick="verPost(${a.id})" tabindex="0" onkeydown="if(event.key==='Enter')verPost(${a.id})">
      <td><div class="who">${avatar(a.company_name)}<div><div class="t">${esc(a.company_name)}</div><div class="s">${esc(a.title).slice(0, 60)}</div></div></div></td>
      <td class="hide-sm m">${esc(a.portal)}</td>
      <td><span class="chip ${STATUS_TONE[a.status] || ""}">${esc(STATUS_TXT[a.status] || a.status)}</span></td>
      <td class="r m num hide-sm">${fmtDate(a.last_update_at)}</td></tr>`).join("");
  return `<div class="panel o4"><div class="panel-h"><h2>${ic("send")}Postulaciones recientes</h2>
      <button class="btn ghost sm" onclick="openTab('postulaciones')">Ver todas</button></div>
    ${rows ? `<table class="tbl"><thead><tr><th>Empresa</th><th class="hide-sm">Vía</th><th>Estado</th><th class="r hide-sm">Actualizada</th></tr></thead><tbody>${rows}</tbody></table>`
      : empty("briefcase", "Todavía no hay postulaciones")}</div>`;
}

// ---------- Correos ----------
function emailItem(e) {
  const urgent = e.deadline && d(e.deadline) - new Date() < 72 * 36e5;
  const quien = e.company || e.sender_name || e.sender;
  (window._mails ||= {})[e.id] = e;
  return `<div class="item ${urgent ? "urgent" : ""} ${e.pinned ? "pinned" : ""}">${avatar(quien)}
    <div class="body">
      <div class="t">${esc(e.subject || "(sin asunto)")}</div>
      <div class="s">${esc(e.sender_name || e.sender)} · ${e.account === "outlook" ? "Outlook U" : "Gmail"} · ${fmt(e.received_at)}</div>
      ${e.summary ? `<div class="p">${esc(e.summary)}</div>` : ""}
      ${e.deadline ? `<div class="due">${ic("clock", "sm")}Fecha límite ${fmt(e.deadline)} · <b>${countdown(e.deadline)}</b></div>` : ""}
      ${e.attention_reason ? `<div class="note">${ic("alert", "sm")}<span>${esc(e.attention_reason)}</span></div>` : ""}
      ${e.reply_sent ? `<div class="note ok">${ic("check", "sm")}<span>Respondido solo</span></div>` : ""}
      <div class="acts">
        <button class="btn sm" onclick="verCorreo(${e.id})">${ic("mail")}Leer</button>
        <button class="btn sm as-btn" onclick="asesor(${e.id})" title="DeepSeek te explica el correo y te dice qué hacer">${ic("sparkle")}Asesor</button>
        ${(e.needs_attention && !e.done) || e.pinned ? `<button class="btn sm primary" onclick="accionAsesor(${e.id},'hecho')">${ic("check")}Ya lo atendí</button>` : ""}
      </div>
      <div class="asesor" id="as-${e.id}" hidden></div>
    </div>
    <div class="tags">${e.pinned ? `<span class="chip blue">${ic("pin")}Fijado</span>` : ""}${e.category ? `<span class="chip ${CAT_TONE[e.category] || ""}">${esc(CAT[e.category] || e.category)}</span>` : ""}${areaChip(e.area, e.category)}</div>
  </div>`;
}
// ---------- Asesor: mini chat con DeepSeek dentro de cada correo ----------
const AS = {};   // conversación por correo (se conserva mientras el panel esté abierto)
const AS_ACC = {
  abrir: ["mail", "Abrir el correo"], fijar: ["pin", "Fijar arriba"], no_relevante: ["x", "No es relevante"], hecho: ["check", "Ya lo atendí"],
};
const AS_REL = { si: ["ok", "Tiene que ver con tus prácticas"], no: ["bad", "No tiene que ver con tus prácticas"], dudoso: ["warn", "Puede o no tener que ver"] };
function asesor(id) {
  const box = document.getElementById(`as-${id}`); if (!box) return;
  box.hidden = !box.hidden;
  if (!box.hidden) { pintarAsesor(id); if (!AS[id]) preguntarAsesor(id, null); }
}
function pintarAsesor(id) {
  const box = document.getElementById(`as-${id}`); if (!box) return;
  const st = AS[id] || { msgs: [], cargando: true };
  const ult = [...st.msgs].reverse().find((m) => m.rol === "asesor");
  const fijado = !!(window._mails || {})[id]?.pinned;
  const acc = Object.keys(AS_ACC).filter((a) => !(a === "fijar" && fijado));
  box.innerHTML = `<div class="as-h">${ic("sparkle", "sm")}<b>Asesor</b>
      ${ult?.relevante ? `<span class="chip ${AS_REL[ult.relevante][0]}">${AS_REL[ult.relevante][1]}</span>` : ""}
      <span class="grow"></span><button class="icon-btn" aria-label="Cerrar asesor" onclick="asesor(${id})">${ic("x")}</button></div>
    <div class="as-msgs" id="asm-${id}">${st.msgs.map((m) => `<div class="as-m ${m.rol}">${esc(m.texto)}</div>`).join("")}
      ${st.cargando ? `<div class="as-m asesor typing"><span></span><span></span><span></span></div>` : ""}</div>
    ${ult ? `<div class="as-acts">${acc.map((a) => `<button class="btn sm ${(ult.acciones || []).includes(a) ? "primary" : "ghost"}"
      onclick="accionAsesor(${id},'${a}')">${ic(AS_ACC[a][0])}${AS_ACC[a][1]}</button>`).join("")}
      ${fijado ? `<button class="btn sm ghost" onclick="accionAsesor(${id},'desfijar')">Quitar de fijados</button>` : ""}</div>` : ""}
    <form class="as-in" onsubmit="event.preventDefault();preguntarAsesor(${id}, this.q.value);this.q.value=''">
      <input name="q" placeholder="Pregúntale algo sobre este correo…" aria-label="Pregunta para el asesor" autocomplete="off" ${st.cargando ? "disabled" : ""}>
      <button class="btn sm primary" ${st.cargando ? "disabled" : ""}>${ic("send")}Preguntar</button></form>`;
  const m = document.getElementById(`asm-${id}`); if (m) m.scrollTop = m.scrollHeight;
  if (!st.cargando) box.querySelector("input")?.focus({ preventScroll: true });
}
async function preguntarAsesor(id, pregunta) {
  pregunta = (pregunta || "").trim();
  const st = (AS[id] ||= { msgs: [] });
  if (pregunta) st.msgs.push({ rol: "angel", texto: pregunta });
  st.cargando = true; pintarAsesor(id);
  try {
    const r = await api(`/correos/${id}/asesor`, { method: "POST",
      body: { historial: st.msgs.slice(0, pregunta ? -1 : undefined), pregunta } });
    st.msgs.push({ rol: "asesor", ...r });
  } catch (e) {
    st.msgs.push({ rol: "asesor", texto: "No pude hablar con DeepSeek ahora mismo. Revisa la conexión en Conexiones e intenta de nuevo.", acciones: [] });
  }
  st.cargando = false; pintarAsesor(id);
}
async function accionAsesor(id, a) {
  if (a === "abrir") return verCorreo(id);
  await api(`/correos/${id}/marcar`, { method: "POST", body: { accion: a } });
  toast({ fijar: "Fijado: queda de primero en Inicio", desfijar: "Ya no está fijado", no_relevante: "Marcado como no relevante",
    hecho: "Marcado como atendido" }[a]);
  refresh();
}
async function verCorreo(id) {
  const e = await modalCargando("correo", api(`/correos/${id}`));
  const links = (e.links || []).map((l) => { const [lab, url] = l.includes(" | ") ? l.split(" | ") : ["", l];
    return `<li><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(lab || url).slice(0, 90)}</a></li>`; }).join("");
  modal(`<h3>${esc(e.subject || "(sin asunto)")}</h3><div class="s">${esc(e.sender)} · ${fmt(e.received_at)}</div>
    ${e.reply_sent ? `<div class="sent"><b>Respuesta enviada</b>${esc(e.reply_sent)}</div>` : ""}
    <div class="mail-body">${esc(e.body_text)}</div>${links ? `<h4>Enlaces</h4><ul class="links">${links}</ul>` : ""}
    ${e.is_noreply ? "" : `<div id="rp-box" style="margin-top:14px"><button class="btn primary" onclick="redactar(${id})">${ic("sparkle")}${e.reply_sent ? "Escribir otra respuesta con IA" : "Escribir respuesta con IA"}</button></div>`}`);
}

// ---------- Responder con DeepSeek: borrador editable, cambios a pedido y envío solo cuando el usuario lo decide ----------
async function redactar(id, instruccion = "") {
  const box = $("#rp-box");
  const borrador = $("#rp-cuerpo")?.value || "";
  const espera = instruccion ? "Aplicando tus cambios…" : "DeepSeek está escribiendo la respuesta…";
  if (!$("#rp-cuerpo")) box.innerHTML = `<div class="con-wait"><span class="spin" aria-hidden="true"></span>${espera}</div>`;
  else { $("#rp-estado").innerHTML = `<span class="spin" aria-hidden="true"></span>${espera}`; }
  try {
    const r = await api(`/correos/${id}/redactar`, { method: "POST", body: { borrador, instruccion } });
    const adj = $("#rp-cv")?.checked || false;
    box.innerHTML = `<h4 style="margin:0 0 6px">Respuesta para ${esc(r.para)}</h4>
      <textarea id="rp-cuerpo" rows="12" style="width:100%">${esc(r.cuerpo)}</textarea>
      ${(r.faltan || []).length ? `<div class="p" style="color:var(--amber);margin-top:6px">${ic("alert")}Completa antes de enviar: ${r.faltan.map(esc).join(" · ")}</div>` : ""}
      ${r.nota ? `<div class="p muted" style="margin-top:6px">${esc(r.nota)}</div>` : ""}
      <div class="row2" style="margin-top:8px;align-items:center">
        <input id="rp-inst" placeholder="Pídele cambios: «agrégale que puedo el jueves», «más corta», «en inglés»…"
          onkeydown="if(event.key==='Enter'){redactar(${id}, this.value)}">
        <button class="btn" onclick="redactar(${id}, $('#rp-inst').value)">${ic("refresh")}Pedir cambio</button></div>
      <div class="acts" style="margin-top:10px;align-items:center">
        ${r.puede_adjuntar ? `<label style="display:flex;gap:6px;align-items:center;font-size:13px"><input type="checkbox" id="rp-cv" ${adj ? "checked" : ""}>Adjuntar mi hoja de vida</label>` : ""}
        <span id="rp-estado" class="muted" style="font-size:12.5px"></span>
        <button class="btn primary" id="rp-enviar" onclick="enviarRespuesta(${id}, '${esc(r.para)}')">${ic("send")}Enviar</button></div>`;
  } catch (err) {
    box.innerHTML = `<div class="p" style="color:var(--red)">No pude escribir la respuesta: ${esc(err.message)}</div>
      <button class="btn" onclick="redactar(${id})">${ic("refresh")}Intentar de nuevo</button>`;
  }
}
async function enviarRespuesta(id, para) {
  const b = $("#rp-enviar");
  if (!b.dataset.confirmar) {            // primer clic: pide confirmación, segundo clic: envía
    b.dataset.confirmar = "1"; b.innerHTML = `${ic("send")}Confirmar: enviar a ${esc(para)}`;
    setTimeout(() => { if (b.isConnected) { delete b.dataset.confirmar; b.innerHTML = `${ic("send")}Enviar`; } }, 6000);
    return;
  }
  b.disabled = true; b.textContent = "Enviando…";
  try {
    await api(`/correos/${id}/responder`, { method: "POST", body: { cuerpo: $("#rp-cuerpo").value, adjuntar_cv: $("#rp-cv")?.checked || false } });
    toast(`Respuesta enviada a ${para}`); $("#modal").close(); refresh();
  } catch (err) {
    b.disabled = false; delete b.dataset.confirmar; b.innerHTML = `${ic("send")}Enviar`;
    $("#rp-estado").textContent = err.message.replace(/^\d+ /, "").replace(/^\{"detail":"|"\}$/g, "");
  }
}
async function hecho(id) { await api(`/correos/${id}/hecho`, { method: "POST" }); toast("Marcado como atendido"); refresh(); }

// ---------- Agenda ----------
loaders.agenda = async () => {
  const [evs] = await Promise.all([api("/agenda"), loadResumen()]);
  let h = `<div class="page-head"><div>${volver("agenda")}<h1>Agenda</h1><div class="sub">Entrevistas, pruebas y reuniones de trabajo que llegaron por correo, y lo que agregues tú.</div></div>
    <div class="actions"><button class="btn primary" onclick="nuevoEvento()">${ic("plus")}Agregar evento</button></div></div><div class="panel">`;
  if (!evs.length) h += empty("calendar", "No hay compromisos de trabajo agendados", "Cuando una empresa te invite, el programa la agenda aquí sola.");
  let last = "";
  h += `<div class="list">`;
  for (const e of evs) {
    const day = fmtDay(e.start);
    if (day !== last) { h += `<div class="toolbar" style="background:var(--bg-2)"><b style="text-transform:capitalize">${day}</b></div>`; last = day; }
    const soon = d(e.start) - new Date() < 864e5;
    h += `<div class="item ${soon ? "urgent" : ""}"><div class="score" style="width:64px">${hora(e.start)}</div><div class="body">
      <div class="t">${esc(e.title)}</div><div class="s">${esc(e.company || "")}${e.location ? " · " + esc(e.location) : ""}</div>
      <div class="acts">${e.link ? `<a class="btn sm primary" href="${esc(e.link)}" target="_blank" rel="noopener">${ic("video")}Unirse</a>` : ""}${btnComoLlegar(e)}
      ${e.email_id ? `<button class="btn sm" onclick="verCorreo(${e.email_id})">${ic("mail")}Ver correo</button>` : ""}
      <button class="btn sm ghost danger" onclick="borrarEvento(${e.id})">${ic("x")}Quitar</button></div></div>
      <div class="tags">${chipModo(e)}${e.confirmed ? `<span class="chip ok">${ic("check")}Confirmada</span>` : `<span class="chip warn">Sin confirmar</span>`}</div></div>`;
  }
  $("#agenda").innerHTML = h + "</div></div>";
};
async function borrarEvento(id) { await api(`/agenda/${id}`, { method: "DELETE" }); loaders.agenda(); }
function nuevoEvento() {
  modal(`<h3>Nuevo evento</h3><div class="mt"></div>
    <div class="field"><label for="ev-t">Título</label><input id="ev-t" placeholder="Entrevista con..."></div>
    <div class="row2"><div class="field"><label for="ev-s">Fecha y hora</label><input id="ev-s" type="datetime-local"></div>
    <div class="field"><label for="ev-c">Empresa</label><input id="ev-c"></div></div>
    <div class="field"><label for="ev-l">Enlace de la reunión</label><input id="ev-l" placeholder="https://"></div>
    <button class="btn primary" onclick="guardarEvento()">Guardar</button>`);
}
async function guardarEvento() {
  if (!$("#ev-t").value || !$("#ev-s").value) return toast("Pon al menos título y fecha");
  await api("/agenda", { method: "POST", body: { title: $("#ev-t").value, start: $("#ev-s").value, company: $("#ev-c").value, link: $("#ev-l").value } });
  $("#modal").close(); loaders.agenda();
}

// ---------- Vacantes (cola) ----------
const COLA_ESTADO = {
  nuevo: ["Por revisar", "La encontró la búsqueda; espera que la apruebes o que el piloto automático la tome"],
  aprobada: ["Aprobada", "Se envía sola en los próximos 20 minutos"],
  enviando: ["Enviándose", "El programa la está enviando ahora"],
  enviada: ["Enviada", "Ya te postulaste"],
  manual: ["Necesita tu clic", "El programa no pudo terminarla solo: ábrela y termínala"],
  error: ["Falló", "Hubo un error al enviarla; puedes abrirla y terminarla tú"],
  cerrada: ["Cerrada", "La empresa ya cerró la vacante"],
  descartada: ["Descartada", "No te sirve (o la quitaste)"],
};
const FILTRO_AYUDA = {
  apta: "Encaja contigo y la empresa está verificada en el RUES",
  por_verificar: "Encaja contigo, pero la empresa aún no se ha verificado en el RUES",
  confidencial: "No dice qué empresa es: decides tú",
  descartada: "El filtro la sacó (otra carrera, solo SENA, senior, otra ciudad…)",
};
loaders.cola = async () => {
  const [jobs, pil] = await Promise.all([api(`/cola?filtro=apta,por_verificar,confidencial,descartada&estado=${Object.keys(COLA_ESTADO).join(",")}`), api("/piloto").catch(() => null), loadResumen()]);
  const v = vista("cola", { estado: "nuevo", filtro: "sirve", orden: "puntaje" });
  v.data = jobs;
  VCFG.cola = {
    placeholder: "Buscar cargo, empresa o ciudad",
    buscar: (j) => `${j.title} ${j.company_name} ${j.location || ""}`,
    filtros: [
      { k: "estado", label: "Estado", todos: "Todos los estados", valor: (j) => j.queue_state,
        opciones: Object.entries(COLA_ESTADO).map(([k, [l]]) => [k, l]), ayuda: "En qué va cada vacante" },
      { k: "filtro", label: "Filtro", todos: "Todas, incluso descartadas", valor: (j) => (j.filter_status === "descartada" ? "descartada" : "sirve"),
        opciones: [["sirve", "Las que encajan contigo"], ["descartada", "Descartadas por el filtro"]], ayuda: "Qué dijo el filtro automático" },
      { k: "fuente", label: "Portal", todos: "Todos los portales", valor: (j) => j.source },
    ],
    chips: [
      { k: "area", label: "Área", valor: (j) => j.area || "general",
        opciones: Object.entries(AREA).map(([k, [icono, nombre, cls]]) => [k, nombre.replace(" de software", "").replace(" e infraestructura", "").replace(" TI y redes", ""), icono, cls]) },
      { k: "edad", label: "Publicada", valor: (j) => edadVacante(j),
        opciones: [["3d", "Últimos 3 días", "clock"], ["semana", "Esta semana"], ["mes", "Este mes"], ["vieja", "Hace más de un mes"]],
        ayuda: (v) => ({ "3d": "Publicadas hace 3 días o menos: las más frescas", semana: "Entre 4 y 7 días", mes: "Entre 8 y 30 días", vieja: "Más de 30 días: puede que ya estén cerradas" }[v]) },
      { k: "encaje", label: "Qué tanto encaja", valor: (j) => encaje(j.score)[0],
        opciones: [["muy", "Muy afín", "sparkle", "e-muy"], ["afin", "Afín", "check", "e-afin"], ["poco", "Poco afín", "", "e-poco"]],
        ayuda: (v) => ENCAJE_AYUDA[v] },
    ],
    extra: (v) => `<label class="vf"><span>Orden</span><select aria-label="Orden" onchange="vista('cola').f.orden=this.value;pintarVista('cola')">
      <option value="puntaje" ${v.f.orden !== "recientes" ? "selected" : ""}>Mejor puntaje primero</option>
      <option value="recientes" ${v.f.orden === "recientes" ? "selected" : ""}>Más recientes primero</option></select></label>`,
    orden: (rows, v) => v.f.orden === "recientes"
      ? [...rows].sort((x, y) => String(y.found_at || "").localeCompare(String(x.found_at || ""))) : rows,
    render: (pag) => barraSeleccion(pag) + `<div class="list">${pag.map(jobItem).join("")}</div>`,
    vacio: ["layers", "No hay vacantes con estos filtros", "Cambia los filtros o dale a Buscar ahora."],
    ayuda: `<p><b>Qué tanto encaja:</b> <b>Muy afín</b> (60 o más), <b>Afín</b> (35 a 59: el piloto se postula solo desde 35) y <b>Poco afín</b> (menos de 35).</p>
      <p><b>Puntaje (0 a 100):</b> qué tanto encaja contigo. Suma por las áreas que pusiste en tu perfil (las primeras pesan más),
      tu ciudad o remoto, modalidad híbrida, salario igual o mayor a tu aspiración y que sea reciente.</p>
      <p><b>Estado:</b> ${Object.values(COLA_ESTADO).map(([l, t]) => `<b>${l}</b>: ${t}`).join(" · ")}.</p>
      <p><b>Filtro:</b> ${Object.entries(FILTRO_TXT).map(([k, l]) => `<b>${l}</b>: ${FILTRO_AYUDA[k]}`).join(" · ")}.</p>`,
  };
  $("#cola").innerHTML = `<div class="page-head"><div><h1>Vacantes</h1><div class="sub">Lo que encontró la búsqueda. El piloto automático aprueba solo las que encajan; aquí ves todas.</div></div>
    <div class="actions"><button class="btn" onclick="buzon()">${ic("plus")}Agregar publicación</button>
      <button class="btn" data-task="buscar">${ic("search")}Buscar ahora</button></div></div>
    <div id="piloto-franja"></div>
    <div class="panel"><div id="vbox-cola"></div></div>`;
  if (pil) pintarFranja(pil);
  montarVista("cola");
  bindTasks($("#cola"));
};
// Los errores técnicos se traducen a algo entendible (el texto original queda al pasar el mouse)
function notaClara(n) {
  if (/Timeout/i.test(n)) return "El portal no respondió a tiempo al intentar enviarla. Toca «Abrir y llenar» para terminarla tú.";
  if (/Error:|Exception|Traceback/.test(n)) return "Algo falló al enviarla. Toca «Abrir y llenar» para terminarla tú.";
  if (/paso que no reconozco/.test(n)) return "El formulario tiene un paso que el programa no supo llenar. Toca «Abrir y llenar» y termínalo tú.";
  return n;
}
// ---------- Misma vacante en varios portales ----------
const ST_CORTO = { enviada: "Postulado", vista: "Vista", prueba: "Prueba", entrevista: "Entrevista", oferta: "Oferta",
  rechazada: "No siguió", retirada: "Retirada", sin_respuesta: "Sin respuesta" };
function portalesChips(lista, actual) {
  // actual: {portal, status, fecha} de esta misma tarjeta (o null si aún no te postulas por aquí)
  const todos = [...(actual ? [{ ...actual, esta: true }] : []), ...(lista || [])];
  if (!todos.length) return "";
  return `<div class="portales" aria-label="Portales donde te postulaste a esta vacante">${todos.map((x) => `<span class="pchip ${x.esta ? "esta" : ""} ${["rechazada", "retirada", "sin_respuesta"].includes(x.status) ? "off" : ""}"
      title="${esc(x.portal)}: ${esc(ST_CORTO[x.status] || x.status)}${x.fecha ? " desde el " + fmtDate(x.fecha) : ""}">
      ${ic("check", "sm")}<b>${esc(x.portal)}</b><span>${esc(ST_CORTO[x.status] || x.status)}${x.fecha ? " · " + fmtDate(x.fecha) : ""}</span></span>`).join("")}</div>`;
}
function yaEnAviso(j) {
  if (!(j.ya_en || []).length || j.queue_state === "enviada") return "";
  const ps = [...new Set(j.ya_en.map((x) => x.portal))];
  return `<div class="ya-en">${ic("layers", "sm")}<span>Ya te postulaste a esta misma vacante por <b>${ps.map(esc).join(", ")}</b>.
    Postularte también por ${esc(j.portal)} suma otra entrada.</span></div>${portalesChips(j.ya_en)}`;
}

// Estado de la ventana de «Abrir y llenar»
const VENT = {
  abriendo: ["spin", "Abriendo…", "blue"], abierta: ["spin", "Ventana abierta, llenando", "blue"],
  tu_turno: ["alert", "Te toca en la ventana", "warn"], enviada: ["check", "Enviada", "ok"],
  sin_terminar: ["x", "Se cerró sin enviar", "warn"], fallo: ["x", "Falló al abrir", "bad"],
  no_pudo: ["alert", "El programa no pudo seguir", "warn"], cerrada: ["x", "Vacante cerrada", "off"],
};
const VENT_VIVA = ["abriendo", "abierta", "tu_turno"];
function ventanaEstado(v) {
  if (!v) return "";
  const [i, t, c] = VENT[v.estado] || ["alert", v.estado, ""];
  return `<div class="vent ${c}" role="status">${i === "spin" ? `<span class="spin" aria-hidden="true"></span>` : ic(i, "sm")}
    <b>${t}</b><span>${esc(VENT_VIVA.includes(v.estado) ? (v.msg || "") : notaClara(v.msg || ""))}</span></div>`;
}
let ventPoll = null;
function vigilarVentanas() {
  if (ventPoll) return;
  ventPoll = setInterval(async () => {
    let v; try { v = await api("/ventanas"); } catch { return; }
    const vivas = Object.values(v).filter((x) => VENT_VIVA.includes(x.estado));
    const antes = window._ventAntes || {};
    for (const [k, x] of Object.entries(v)) {
      if (antes[k] && antes[k] !== x.estado && !VENT_VIVA.includes(x.estado))
        toast({ enviada: "¡Postulación enviada!", sin_terminar: "La ventana se cerró sin enviar", fallo: "No se pudo abrir la vacante",
          no_pudo: "El programa no pudo seguir: mira la tarjeta", cerrada: "Esa vacante ya está cerrada: la quité de la lista" }[x.estado] || x.estado);
    }
    window._ventAntes = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x.estado]));
    const firma = JSON.stringify(v);
    if (firma !== window._ventFirma) { window._ventFirma = firma; refresh(); }
    if (!vivas.length) { clearInterval(ventPoll); ventPoll = null; }
  }, 3000);
}

// Qué tanto encaja (en palabras, no solo el número)
const ENCAJE_AYUDA = {
  muy: "Muy afín (60 o más): es de lo que buscas, en tu área y tu ciudad, con buen salario",
  afin: "Afín (35 a 59): te sirve. El piloto automático se postula solo desde 35",
  poco: "Poco afín (menos de 35): cumple lo mínimo, pero tiene poco de lo que buscas",
};
function encaje(score) {
  const s = Math.round(score ?? 0);
  return s >= 60 ? ["muy", "Muy afín", s] : s >= 35 ? ["afin", "Afín", s] : ["poco", "Poco afín", s];
}
function edadVacante(j) {
  const f = j.posted_at || j.found_at; if (!f) return "mes";
  const dias = (Date.now() - d(f)) / 864e5;
  return dias <= 3 ? "3d" : dias <= 7 ? "semana" : dias <= 30 ? "mes" : "vieja";
}
// Barra arriba de la lista: seleccionar de una vez las que estás viendo
function barraSeleccion(pag) {
  const sel = pag.filter((j) => j.queue_state === "nuevo").length;
  if (!sel) return "";
  return `<div class="selbar" id="selbar"><label class="chk selall"><input type="checkbox" id="sel-todas" onchange="selTodas(this.checked)">
      <span>Seleccionar las <b>${sel}</b> que estás viendo</span></label>
    <span class="selcount" id="sel-n" hidden></span><span class="grow"></span>
    <button class="btn sm" id="sel-desc" disabled onclick="lote('descartar')">${ic("x")}Descartar</button>
    <button class="btn sm primary" id="sel-apr" disabled onclick="lote('aprobar')">${ic("check")}Aprobar</button></div>`;
}
function selTodas(on) { document.querySelectorAll("#v-cola .sel").forEach((c) => (c.checked = on)); selCambio(); }
function selCambio() {
  const todas = [...document.querySelectorAll("#v-cola .sel")], n = todas.filter((c) => c.checked).length;
  const t = $("#sel-todas"); if (t) { t.checked = n && n === todas.length; t.indeterminate = n > 0 && n < todas.length; }
  const lab = $("#sel-n"); if (lab) { lab.hidden = !n; lab.textContent = `${n} ${n === 1 ? "seleccionada" : "seleccionadas"}`; }
  ["#sel-desc", "#sel-apr"].forEach((x) => { const b = $(x); if (b) b.disabled = !n; });
  $("#selbar")?.classList.toggle("activa", n > 0);
  document.querySelectorAll("#v-cola .sel").forEach((c) => c.closest(".item")?.classList.toggle("marcada", c.checked));
}
function jobItem(j) {
  if (j.ventana && VENT_VIVA.includes(j.ventana.estado)) setTimeout(vigilarVentanas);
  const st = { apta: "ok", por_verificar: "warn", confidencial: "warn", descartada: "bad" }[j.filter_status] || "";
  const [ek, etxt, sc] = encaje(j.score);
  return `<div class="item ${j.queue_state === "error" ? "urgent" : ""}">
    ${j.queue_state === "nuevo" ? `<input type="checkbox" class="sel" value="${j.id}" aria-label="Seleccionar ${esc(j.title)}" onchange="selCambio()">` : ""}
    <span class="encaje e-${ek}" title="${esc(ENCAJE_AYUDA[ek])} · puntaje ${sc} de 100"><span class="ering" style="--p:${sc}"><b>${sc}</b></span><span class="etxt">${etxt}</span></span>
    <div class="body">
      <div class="t">${esc(j.title)}</div>
      <div class="s">${esc(j.company_name)}${j.location ? " · " + esc(j.location) : ""} · ${esc(j.source)}${j.salary ? " · " + esc(j.salary) : ""}${j.posted_at ? " · " + fmtDate(j.posted_at) : ""}</div>
      ${j.filter_reason ? `<div class="p">${esc(j.filter_reason)}</div>` : ""}
      ${yaEnAviso(j)}
      ${j.ventana ? ventanaEstado(j.ventana) : j.queue_note ? `<div class="note">${ic("alert", "sm")}<span title="${esc(j.queue_note)}">${esc(notaClara(j.queue_note))}</span></div>` : ""}
      <div class="acts">
        <a class="btn sm" href="${esc(j.url)}" target="_blank" rel="noopener">${ic("external")}Ver vacante</a>
        ${j.queue_state === "nuevo" ? `<button class="btn sm primary" onclick="accion(${j.id},'aprobar')">${ic("check")}Aprobar</button>
          <button class="btn sm" onclick="accion(${j.id},'descartar')">Descartar</button>` : ""}
        ${["manual", "error"].includes(j.queue_state) || (j.ventana && VENT_VIVA.includes(j.ventana.estado)) ? `<button class="btn sm primary" onclick="accion(${j.id},'abrir', this)" ${j.ventana && VENT_VIVA.includes(j.ventana.estado) ? "disabled" : ""}>${j.ventana && VENT_VIVA.includes(j.ventana.estado) ? "Ventana abierta" : j.ventana ? "Abrir de nuevo" : "Abrir y llenar"}</button>
          <button class="btn sm" onclick="accion(${j.id},'enviada_a_mano')">Ya la envié</button>
          <button class="btn sm" onclick="accion(${j.id},'descartar')">Descartar</button>` : ""}
        <button class="btn sm ghost" onclick="respuestas(${j.id})">${ic("file")}Respuestas y carta</button>
      </div>
    </div>
    <div class="tags"><span class="chip ${st}" title="${esc(FILTRO_AYUDA[j.filter_status] || "")}">${esc(FILTRO_TXT[j.filter_status] || j.filter_status)}</span>
      <span class="chip ${{ enviada: "ok", aprobada: "blue", manual: "warn", error: "bad" }[j.queue_state] || ""}" title="${esc((COLA_ESTADO[j.queue_state] || [])[1] || "")}">${esc((COLA_ESTADO[j.queue_state] || [j.queue_state])[0])}</span>${areaChip(j.area)}</div>
  </div>`;
}
async function accion(id, a, btn) {
  if (btn) { btn.disabled = true; if (a === "abrir") btn.innerHTML = `<span class="spin" aria-hidden="true"></span>Abriendo…`; }
  let r;
  try { r = await api(`/cola/${id}/${a}`, { method: "POST" }); }
  catch (e) { if (btn) btn.disabled = false; return toast("No funcionó: " + e.message.slice(0, 90)); }
  toast(r.msg || "Listo"); if (a === "aprobar") api("/tareas/postular", { method: "POST" });
  if (a === "abrir") vigilarVentanas();
  refresh();
}
async function lote(a) {
  const ids = [...document.querySelectorAll("#v-cola .sel:checked")].map((c) => +c.value);
  if (!ids.length) return toast("Selecciona al menos una");
  await api("/cola/lote", { method: "POST", body: { accion: a, ids } });
  toast(`${ids.length} ${a === "aprobar" ? "aprobadas, enviando" : "descartadas"}`); loaders.cola();
}
async function respuestas(id) {
  const j = await modalCargando("carta", api(`/vacantes/${id}`).then((x) => (x.prepared ? x : api(`/cola/${id}/preparar`, { method: "POST" }))));
  const rows = Object.entries(j.prepared || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("");
  modal(`<h3>${esc(j.title)}</h3><div class="s">${esc(j.company_name)}</div>
    <h4>Carta</h4><textarea id="carta" readonly>${esc(j.cover_letter || "")}</textarea>
    <div class="acts" style="margin-top:10px"><button class="btn sm" onclick="navigator.clipboard.writeText($('#carta').value);toast('Carta copiada')">Copiar carta</button></div>
    <h4>Respuestas</h4><table class="kv" style="width:100%;border-collapse:collapse">${rows || `<tr><td class="muted">Sin respuestas preparadas</td></tr>`}</table>
    ${j.description ? `<h4>Descripción</h4><div class="mail-body" style="border:0;padding:0;margin:0">${esc(j.description).slice(0, 4000)}</div>` : ""}`);
}

// ---------- Postulaciones ----------
let postModo = "tabla";
const ACTIVAS = ["enviada", "vista", "prueba", "entrevista"];
const STATUS_AYUDA = { enviada: "La empresa la recibió; aún no hay respuesta", vista: "La empresa abrió tu hoja de vida",
  prueba: "Te mandaron una prueba", entrevista: "Te citaron a entrevista", oferta: "Te hicieron una oferta",
  rechazada: "No siguió el proceso", sin_respuesta: "Más de 10 días sin respuesta", retirada: "Te retiraste" };
loaders.postulaciones = async () => {
  const [apps, m, r] = await Promise.all([api("/postulaciones"), api("/metricas"), loadResumen()]);
  const sem = Object.entries(m.por_semana), maxS = Math.max(1, ...sem.map(([, n]) => n));
  window._apps = Object.fromEntries(apps.map((a) => [a.id, a]));
  const v = vista("post", {});
  v.data = apps;
  VCFG.post = {
    placeholder: "Buscar empresa o cargo",
    buscar: (a) => `${a.company_name} ${a.title}`,
    filtros: [
      { k: "estado", label: "Estado", todos: "Todos los estados", valor: (a) => a.status,
        opciones: STATUS.map((x) => [x, STATUS_TXT[x]]), ayuda: "En qué va cada postulación" },
      { k: "fase", label: "Fase", todos: "Todas", valor: (a) => (ACTIVAS.includes(a.status) ? "activa" : "cerrada"),
        opciones: [["activa", "En proceso (activas)"], ["cerrada", "Terminadas o sin respuesta"]],
        ayuda: "Activas: enviadas, vistas, con prueba o con entrevista" },
      { k: "portal", label: "Por dónde", todos: "Todos", valor: (a) => a.portal },
    ],
    render: (pag) => `<table class="tbl"><thead><tr><th>Empresa y cargo</th><th class="hide-sm" title="Portal o medio por el que te postulaste">Por dónde</th>
      <th title="En qué va el proceso">Estado</th><th class="hide-sm" title="Cuándo te postulaste">Postulado</th><th class="r hide-sm" title="Último cambio de estado">Última novedad</th></tr></thead><tbody>
      ${pag.map((a) => `<tr class="click" tabindex="0" onclick="verPost(${a.id})" onkeydown="if(event.key==='Enter')verPost(${a.id})">
        <td><div class="who">${avatar(a.company_name)}<span style="min-width:0"><span class="t">${esc(a.company_name)}</span><span class="s" style="display:block">${esc(a.title).slice(0, 80)}</span><span class="area-mini">${areaChip(a.area)}</span></span></div></td>
        <td class="m hide-sm">${esc(a.portal_txt || a.portal || "")}${(a.tambien || []).length ? `<span class="mas-portales" title="También: ${esc(a.tambien.map((x) => x.portal).join(", "))}">+${a.tambien.length}</span>` : ""}</td>
        <td><span class="chip ${STATUS_TONE[a.status] || ""}" title="${esc(STATUS_AYUDA[a.status] || "")}"><i class="dot" style="background:${STATUS_COLOR[a.status]}"></i>${esc(STATUS_TXT[a.status] || a.status)}</span></td>
        <td class="m num hide-sm">${a.applied_at ? fmtDate(a.applied_at) : "—"}</td>
        <td class="m num r hide-sm">${a.last_update_at ? hace(a.last_update_at) : "—"}</td></tr>`).join("")}</tbody></table>`,
    vacio: ["send", "No hay postulaciones con estos filtros", ""],
    ayuda: `<p>Cada fila es una postulación tuya, hecha por el programa o a mano. Toca una para ver su historial.</p>
      <p>${STATUS.map((x) => `<b>${STATUS_TXT[x]}</b>: ${STATUS_AYUDA[x]}`).join(" · ")}.</p>`,
  };
  const groups = {};
  apps.forEach((a) => (groups[a.status] ||= []).push(a));
  const tablero = `<div class="board">${STATUS.map((st) => { const list = groups[st] || [];
    return `<div class="col"><div class="col-h"><i class="dot" style="background:${STATUS_COLOR[st]}"></i>${STATUS_TXT[st]}<span class="n">${list.length}</span></div>
      <div class="col-b">${list.length ? list.map((a) => `<button class="mini" onclick="verPost(${a.id})">${avatar(a.company_name)}<span style="min-width:0">
        <span class="t" style="display:block">${esc(a.company_name)}</span><span class="s" style="display:block">${esc(a.title).slice(0, 70)}</span>
        <span class="s" style="display:block">${esc(a.portal)} · ${fmtDate(a.last_update_at)}</span></span></button>`).join("") : `<div class="col-empty">Ninguna</div>`}</div></div>`; }).join("")}</div>`;
  $("#postulaciones").innerHTML = `<div class="page-head"><div><h1>Postulaciones</h1><div class="sub">${apps.length} en total. Toca una para ver su historial.</div></div>
    <div class="actions"><div class="seg" role="tablist" aria-label="Vista">
      <button role="tab" aria-selected="${postModo === "tabla"}" class="${postModo === "tabla" ? "on" : ""}" onclick="postModo='tabla';loaders.postulaciones()">Tabla</button>
      <button role="tab" aria-selected="${postModo === "tablero"}" class="${postModo === "tablero" ? "on" : ""}" onclick="postModo='tablero';loaders.postulaciones()">Por estado</button></div>
      <button class="btn primary" onclick="nuevaPost()">${ic("plus")}Agregar a mano</button></div></div>
    ${postModo === "tabla" ? `<div class="panel"><div id="vbox-post"></div></div>` : tablero}
    <div class="grid g-main mt">
      <div class="panel"><div class="panel-h"><h2>Postulaciones por semana</h2><span class="meta muted num">${m.total} en total · ${m.tasa_respuesta}% con respuesta</span></div>
        <div class="panel-b">${sem.length ? `<div class="bars">${sem.map(([, n]) => `<div class="bar"><b>${n}</b><i style="height:${(n / maxS) * 100}%"></i></div>`).join("")}</div>
          <div class="bar-l">${sem.map(([w]) => `<span>${esc(w.replace(/^\d{4}-S/, "Sem "))}</span>`).join("")}</div>` : `<p class="muted">Sin datos todavía.</p>`}</div></div>
      ${embudo(r.postulaciones, m)}
    </div>`;
  if (postModo === "tabla") montarVista("post");
};
function verPost(id) {
  const a = window._apps[id];
  modal(`<div class="who" style="display:flex;gap:14px;align-items:center">${avatar(a.company_name)}<div><h3>${esc(a.company_name)}</h3><div class="s">${esc(a.title)}</div></div></div>
    <div style="margin-top:10px">${areaChip(a.area)}</div>
    <h4>Cómo va</h4>${lineaTiempo(a)}
    <h4>Dónde te postulaste</h4>
    ${portalesChips(a.tambien, { portal: a.portal_txt || a.portal, status: a.status, fecha: a.applied_at || a.last_update_at })}
    <p class="muted" style="font-size:12.5px;margin:6px 0 0">${(a.tambien || []).length ? "Es la misma vacante publicada en varios portales. Cada uno sigue su propio proceso." : "Solo por este portal, por ahora."}
      ${a.portal_url ? ` <a href="${esc(a.portal_url)}" target="_blank" rel="noopener">Abrir en ${esc(a.portal_txt || a.portal)}</a>` : ""}</p>
    <div class="acts" style="display:flex;gap:10px;align-items:center;margin-top:16px"><label for="st" class="muted">Estado</label>
      <select id="st">${STATUS.map((s) => `<option value="${s}" ${s === a.status ? "selected" : ""}>${STATUS_TXT[s]}</option>`).join("")}</select>
      <button class="btn primary sm" onclick="cambiarEstado(${id})">Guardar</button></div>
    ${a.notes ? `<p class="s" style="margin-top:14px;max-width:75ch">${esc(a.notes)}</p>` : ""}
    <h4>Historial</h4><table class="kv" style="width:100%;border-collapse:collapse">${a.eventos.map((e) => `<tr><td class="num">${fmt(e.at)}</td><td>${esc(STATUS_TXT[e.status] || e.status)} · ${esc(e.source)}${e.detail ? `<div class="s">${esc(e.detail)}</div>` : ""}</td></tr>`).join("")}</table>`);
}
async function cambiarEstado(id) { await api(`/postulaciones/${id}`, { method: "PATCH", body: { status: $("#st").value } }); $("#modal").close(); toast("Estado guardado"); refresh(); }
function nuevaPost() {
  modal(`<h3>Postulación hecha a mano</h3><div class="mt"></div>
    <div class="field"><label for="np-c">Empresa</label><input id="np-c"></div>
    <div class="field"><label for="np-t">Cargo</label><input id="np-t"></div>
    <div class="row2"><div class="field"><label for="np-u">Enlace</label><input id="np-u" placeholder="https://"></div>
    <div class="field"><label for="np-p">Portal</label><input id="np-p" placeholder="linkedin, workday, correo..."></div></div>
    <button class="btn primary" onclick="guardarPost()">Guardar</button>`);
}
async function guardarPost() {
  if (!$("#np-c").value || !$("#np-t").value) return toast("Pon empresa y cargo");
  await api("/postulaciones", { method: "POST", body: { company_name: $("#np-c").value, title: $("#np-t").value, portal_url: $("#np-u").value, portal: $("#np-p").value || "manual" } });
  $("#modal").close(); loaders.postulaciones();
}

// ---------- Piloto automático (ajustes y ejecución a mano) ----------
const PIL_MODOS = {
  completo: ["Jornada completa", "Busca, escoge las afines y se postula una por una hasta la meta."],
  aprobar: ["Sin buscar", "Toma las vacantes que ya encontró, escoge las afines y las envía."],
  enviar: ["Solo enviar aprobadas", "Envía ya las que aprobaste tú a mano."],
};
const horaTxt = (h, m = 0) => { const x = new Date(); x.setHours(h, m, 0, 0); return x.toLocaleTimeString("es-CO", { hour: "numeric", minute: "2-digit" }); };
const cuando = (iso) => { if (!iso) return "—"; const x = d(iso), hoy = new Date(), man = new Date(); man.setDate(hoy.getDate() + 1);
  return `${sameDay(x, hoy) ? "hoy" : sameDay(x, man) ? "mañana" : DIAS[x.getDay()]} a las ${hora(iso)}`; };
const RES = { enviada: ["ok", "check", "Enviada"], atencion: ["warn", "alert", "Necesita tu atención"], cerrada: ["", "x", "Ya estaba cerrada"] };
const FASES = [["buscar", "Buscar vacantes nuevas"], ["escoger", "Escoger las afines"], ["postular", "Postularme una por una"]];
const minDesde = (iso) => Math.max(0, Math.round((Date.now() - d(iso)) / 60000));
let pilForm = null;
// Estado de la jornada de hoy en palabras (lo usan la franja de Vacantes y la página del piloto)
function estadoJornada(p) {
  const c = p.config, J = p.jornada || {};
  const env = p.enviadas_hoy, meta = c.max_por_dia, pct = meta ? Math.min(100, (env / meta) * 100) : 0;
  const trabajando = J.estado === "trabajando" || p.en_curso.includes("jornada");
  const ocupado = trabajando || p.en_curso.some((t) => ["buscar", "piloto", "postular"].includes(t));
  const horaJ = horaTxt(c.hora, c.minuto);
  let chip, titulo, sub;
  if (trabajando) { chip = ["blue", "Trabajando"]; titulo = "Me estoy postulando"; sub = `Empecé ${J.inicio ? `a las ${hora(J.inicio)}` : "hace un momento"} · esta página se actualiza sola`; }
  else if (J.estado === "completa") { chip = ["ok", "Completa"]; titulo = "Jornada de hoy completa"; sub = `Terminé a las ${hora(J.fin)} · la próxima: ${cuando(p.proximas.jornada)}`; }
  else if (J.estado === "corta") { chip = ["warn", "Se quedó corta"]; titulo = `Terminé con ${env} de ${meta}`; sub = `Terminé a las ${hora(J.fin)} · abajo te explico por qué no llegué a ${meta}`; }
  else if (J.estado === "interrumpida") { chip = ["warn", "Interrumpida"]; titulo = "La jornada se cortó"; sub = J.mensaje; }
  else if (!p.listo.ok) { chip = ["warn", "Falta tu perfil"]; titulo = "Todavía no puedo postularme por ti"; sub = `${p.listo.motivo.replace(/^./, (x) => x.toUpperCase())}. Complétalo en Perfil y documentos y enciende el piloto.`; }
  else if (!c.activo) { chip = ["", "Pausado"]; titulo = "El piloto está pausado"; sub = "No se postula solo. Puedes darle Postularme ahora cuando quieras."; }
  else { chip = ["", "Esperando"]; titulo = `Empiezo ${cuando(p.proximas.jornada)}`; sub = `Cada día a las ${horaJ} busco y me postulo hasta llegar a ${meta}. El PC tiene que estar prendido; si está apagado a esa hora, empiezo apenas lo prendas.`; }
  return { env, meta, pct, trabajando, ocupado, horaJ, chip, titulo, sub };
}
// Franja del piloto arriba de Vacantes: cómo va el día, encender o pausar, y la puerta a los ajustes
function pintarFranja(p) {
  const caja = $("#piloto-franja"); if (!caja) return;
  const e = estadoJornada(p), activo = p.config.activo;
  caja.innerHTML = `<div class="panel franja">
      <div class="fr-tx"><div class="fr-t">${ic("sparkle")}<b>${esc(e.titulo)}</b><span class="chip ${e.chip[0]}">${e.chip[1]}</span></div>
        <div class="muted fr-s">${esc(e.trabajando && p.jornada.actual ? `${p.jornada.actual.empresa}: ${p.jornada.actual.paso || "trabajando…"}` : e.sub || "")}</div></div>
      <div class="fr-n"><span><b class="num">${e.env}</b> <span class="muted">de ${e.meta} enviadas hoy</span></span>
        <div class="pbar" role="progressbar" aria-label="Postulaciones de hoy" aria-valuemin="0" aria-valuenow="${e.env}" aria-valuemax="${e.meta}"><span style="width:${e.pct}%"></span></div></div>
      <div class="acts">
        <button class="btn primary" ${e.ocupado ? "disabled" : ""} onclick="pilEjecutar('completo')">${e.ocupado ? `<span class="spin" aria-hidden="true"></span>Trabajando…` : `${ic("send")}Postularme ahora`}</button>
        <button class="btn" onclick="pilEncender(${!activo}, this)">${activo ? "Pausar piloto" : "Encender piloto"}</button>
        <button class="btn ghost" onclick="openTab('piloto')">${ic("gear")}Detalle y ajustes</button></div></div>`;
  clearTimeout(window._franT);
  if (e.ocupado) window._franT = setTimeout(async () => {
    if (_tab !== "cola") return;
    try { pintarFranja(await api("/piloto")); } catch {}
  }, 3000);
}
async function pilEncender(activo, btn) {
  btn.disabled = true;
  try {
    const r = await api("/piloto", { method: "PUT", body: { activo } });
    toast(activo ? `Piloto encendido: se postula cada día a las ${horaTxt(r.config.hora, r.config.minuto)}` : "Piloto pausado: no se postula solo");
    pintarFranja(await api("/piloto"));
  } catch (e) { btn.disabled = false; toast("No pude cambiarlo: " + e.message.slice(0, 80)); }
}
loaders.piloto = async () => {
  const [p] = await Promise.all([api("/piloto"), loadResumen()]);
  const c = p.config, J = p.jornada || {};
  pilForm = { activo: c.activo, max_por_dia: c.max_por_dia, hora: c.hora, minuto: c.minuto, puntaje_minimo: c.puntaje_minimo, portales: [...c.portales] };
  const { env, meta, pct, trabajando, ocupado, horaJ, chip, titulo, sub } = estadoJornada(p);
  const items = [...(J.items || [])], aten = items.filter((x) => x.resultado === "atencion");
  // las enviadas hoy fuera de la jornada (antes de empezar, o a mano) también salen en la lista
  const yaEnLista = new Set(items.filter((x) => x.resultado === "enviada").map((x) => x.empresa));
  p.hoy.enviadas.filter((a) => !yaEnLista.has(a.empresa)).forEach((a) => items.unshift({ empresa: a.empresa, cargo: a.cargo,
    portal: a.portal || "", resultado: "enviada", hora: a.hora }));

  const faseIdx = FASES.findIndex(([k]) => k === J.fase);
  const fases = (trabajando || J.estado) ? `<ol class="jfases">${FASES.map(([k, t], n) => {
      const st = J.estado && J.estado !== "trabajando" ? "ok" : n < faseIdx ? "ok" : n === faseIdx ? "now" : "";
      const det = k === "buscar" && J.busqueda ? (J.busqueda.error ? "falló la búsqueda, sigo con lo que ya había" : `${J.busqueda.nuevas || 0} nuevas, ${J.busqueda.aptas || 0} afines`)
        : k === "escoger" && (J.escogidas || st === "ok") ? `${J.escogidas || 0} escogidas` : k === "postular" && (J.items || []).length ? `${J.items.length} intentadas` : "";
      return `<li class="${st}"><span class="jdot">${st === "ok" ? ic("check", "sm") : st === "now" ? `<span class="spin" aria-hidden="true"></span>` : n + 1}</span><b>${t}</b>${det ? `<span class="muted">${esc(det)}</span>` : ""}</li>`; }).join("")}</ol>` : "";

  const a = J.actual;
  const ahora = trabajando ? `<div class="jahora">${a ? `<div class="who">${avatar(a.empresa)}<span style="min-width:0"><span class="muted" style="font-size:12px">Ahora mismo · ${esc(a.portal)} · lleva ${minDesde(a.desde)} min</span>
        <span class="t" style="display:block">${esc(a.empresa)}</span><span class="s" style="display:block">${esc((a.cargo || "").slice(0, 90))}</span></span></div>
        <div class="jpaso"><span class="spin" aria-hidden="true"></span>${esc(a.paso || "Trabajando…")}</div>`
      : `<div class="jpaso"><span class="spin" aria-hidden="true"></span>${esc(J.mensaje || "Trabajando…")}</div>`}</div>` : "";

  const razones = J.estado === "corta" && (J.razones || []).length ? `<div class="notice warn" style="margin-top:14px">${ic("alert")}<div><b>Por qué no llegué a ${meta}</b>
      <ul class="jraz">${J.razones.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div></div>` : "";

  const fila = (x) => { const [cl, ico, txt] = RES[x.resultado] || RES.atencion;
    return `<div class="jit ${x.resultado}"><span class="jico ${cl}">${ic(ico, "sm")}</span>
      <span class="jtx"><b>${esc(x.empresa)}</b> <span class="muted">· ${esc(x.portal)} · ${hora(x.hora)}</span>
        <span class="s">${esc((x.cargo || "").slice(0, 90))}</span>
        ${x.resultado !== "enviada" && x.nota ? `<span class="jnota">${esc(x.nota)}</span>` : ""}</span>
      <span class="jacc">${x.resultado === "atencion" ? `<button class="btn sm" onclick="accion(${x.job_id}, 'abrir', this)">${ic("send")}Abrir y llenar</button>` : `<span class="chip ${cl}">${txt}</span>`}</span></div>`; };
  // primero las amarillas, luego el resto en orden
  const lista = items.length ? [...aten, ...items.filter((x) => x.resultado !== "atencion").sort((x, y) => (y.hora || "").localeCompare(x.hora || ""))].map(fila).join("")
    : empty("send", trabajando ? "Todavía no he terminado ninguna" : "Hoy todavía no me he postulado", trabajando ? "Aquí aparecen a medida que las termino." : "");

  $("#piloto").innerHTML = `<div class="page-head"><div>${volver("piloto")}<h1>Piloto automático</h1>
      <div class="sub">${c.activo ? `Cada día a las ${horaJ} se postula hasta llegar a ${meta}.` : "Pausado: no se postula solo."}</div></div>
    <div class="actions"><button class="btn primary" ${ocupado ? "disabled" : ""} onclick="pilEjecutar('completo')">${ocupado ? `<span class="spin" aria-hidden="true"></span>Trabajando…` : `${ic("send")}Postularme ahora`}</button></div></div>

    <div class="grid g-main">
      <div class="stack">
        <div class="panel jornada"><div class="panel-h"><h2>${ic("clock")}Jornada de hoy</h2><span class="chip ${chip[0]}">${chip[1]}</span></div>
          <div class="panel-b">
            <div class="jtit">${esc(titulo)}</div><div class="muted" style="font-size:13px">${esc(sub || "")}</div>
            <div class="pil-meta" style="margin-top:16px"><div><span class="big num">${env}</span><span class="muted"> de ${meta} enviadas hoy</span>
              ${aten.length ? `<span class="chip warn" style="margin-left:8px">${aten.length} en amarillo</span>` : ""}</div>
              <div class="pbar" role="progressbar" aria-valuenow="${env}" aria-valuemax="${meta}"><span style="width:${pct}%"></span></div></div>
            ${fases}${ahora}${razones}
          </div></div>

        <div class="panel"><div class="panel-h"><h2>${ic("check")}Lo que hice hoy</h2><span class="meta muted num">${items.length}</span></div>
          <div class="panel-b flush jlista">${lista}</div>
</div>

        <details class="panel"><summary class="panel-h"><h2>${ic("gear")}Otras formas de correrlo</h2></summary>
          <div class="panel-b"><div class="pil-run">${Object.entries(PIL_MODOS).filter(([k]) => k !== "completo").map(([k, [t, ex]]) => `<button class="runcard" ${ocupado ? "disabled" : ""} onclick="pilEjecutar('${k}')">
              <b>${t}</b><span>${ex}</span></button>`).join("")}</div></div></details>
      </div>

      <div class="panel pil-aj"><div class="panel-h"><h2>${ic("gear")}Ajustes</h2></div>
        <div class="panel-b pil-form">
          <label class="sw"><input type="checkbox" ${c.activo ? "checked" : ""} onchange="pilForm.activo=this.checked;pilSucio()">
            <span class="sw-ui" aria-hidden="true"></span><span><b>Postularme solo cada día</b><span class="muted">Apagado, no se postula por su cuenta (lo que apruebes tú sí se envía).</span></span></label>

          <div class="field"><label for="pil-hora">A qué hora empieza cada día</label>
            <div class="numrow"><select id="pil-hora" onchange="pilForm.hora=+this.value;pilSucio()">${Array.from({ length: 17 }, (_, n) => n + 6).map((h) => `<option value="${h}" ${c.hora === h ? "selected" : ""}>${horaTxt(h)}</option>`).join("")}</select>
              <select aria-label="Minuto" onchange="pilForm.minuto=+this.value;pilSucio()">${[0, 15, 30, 45].map((m) => `<option value="${m}" ${c.minuto === m ? "selected" : ""}>:${String(m).padStart(2, "0")}</option>`).join("")}</select></div>
            <span class="hint">A esa hora busca y se postula una por una hasta la meta. Cada una tarda de 1 a 3 minutos.</span></div>

          <div class="field"><label for="pil-max">Meta de postulaciones por día</label>
            <input id="pil-max" type="number" min="0" max="100" value="${c.max_por_dia}" oninput="pilForm.max_por_dia=+this.value;pilSucio()">
            <span class="hint">Cuenta todas las enviadas en el día, también las tuyas.</span></div>

          <div class="field"><label for="pil-pts">Puntaje mínimo: <b id="pil-pts-v">${c.puntaje_minimo}</b> de 100</label>
            <input id="pil-pts" type="range" min="0" max="90" step="5" value="${c.puntaje_minimo}" oninput="pilForm.puntaje_minimo=+this.value;$('#pil-pts-v').textContent=this.value;pilSucio()">
            <span class="hint">Más bajo: más postulaciones, pero menos afines.</span></div>

          <div class="field"><span class="lab">En qué portales se postula solo</span>
            ${Object.entries(p.portales_disponibles).map(([k, l]) => `<label class="chk" style="display:flex;margin:6px 0"><input type="checkbox" ${c.portales.includes(k) ? "checked" : ""}
              onchange="pilPortal('${k}', this.checked)"> ${esc(l)}</label>`).join("")}
            <span class="hint">Las que no pueda terminar solo quedan en Inicio, en «Te toca a ti».</span></div>

          <div class="acts"><button id="pil-save" class="btn primary" disabled onclick="pilGuardar(this)">${ic("check")}Guardar cambios</button>
            <button class="btn ghost" onclick="loaders.piloto()">Deshacer</button></div>
        </div></div>
    </div>`;
  clearTimeout(window._pilT);
  if (ocupado) window._pilT = setTimeout(() => {
    if (_tab === "piloto" && !document.querySelector("dialog[open]") && $("#pil-save")?.disabled) loaders.piloto();
  }, 3000);
};
function pilSucio() { const b = $("#pil-save"); if (b) b.disabled = false; }
function pilPortal(k, on) { pilForm.portales = on ? [...new Set([...pilForm.portales, k])] : pilForm.portales.filter((x) => x !== k); pilSucio(); }
async function pilGuardar(btn) {
  btn.disabled = true;
  try { await api("/piloto", { method: "PUT", body: pilForm }); toast("Ajustes guardados, ya rigen"); loaders.piloto(); }
  catch (e) { btn.disabled = false; toast("No pude guardar: " + e.message.slice(0, 80)); }
}
async function pilEjecutar(modo) {
  document.querySelectorAll("#piloto .runcard, #piloto .page-head .btn, #piloto-franja .btn.primary").forEach((b) => (b.disabled = true));
  const r = await api("/piloto/ejecutar", { method: "POST", body: { modo } }).catch(() => ({}));
  toast(r.iniciada ? "Empecé. Aquí ves en qué voy." : "Ya está trabajando, espera a que termine");
  setTimeout(refresh, 1200);
}

// ---------- Bandeja ----------
const RUIDO = ["otro", "alerta_empleo"];
loaders.bandeja = async () => {
  const [list] = await Promise.all([api(`/correos?todos=true`), loadResumen()]);
  const v = vista("bandeja", { tipo: "importante" });
  v.data = list;
  VCFG.bandeja = {
    placeholder: "Buscar por asunto, remitente o empresa",
    buscar: (e) => `${e.subject} ${e.sender} ${e.sender_name || ""} ${e.company || ""}`,
    filtros: [
      { k: "tipo", label: "Mostrar", todos: "Todos los correos", valor: (e) => (RUIDO.includes(e.category) ? "ruido" : "importante"),
        opciones: [["importante", "De prácticas, empresas y la U"], ["ruido", "Publicidad y alertas"]] },
      { k: "categoria", label: "Tipo", todos: "Todos los tipos", valor: (e) => e.category, opciones: Object.entries(CAT) },
      { k: "cuenta", label: "Cuenta", todos: "Las dos cuentas", valor: (e) => e.account,
        opciones: [["gmail", "Gmail"], ["outlook", "Outlook de la U"]] },
      { k: "atencion", label: "Atención", todos: "Todos", valor: (e) => (e.needs_attention && !e.done ? "si" : "no"),
        opciones: [["si", "Requieren tu atención"], ["no", "Ya atendidos o informativos"]] },
    ],
    render: (pag) => `<div class="list">${pag.map(emailItem).join("")}</div>`,
    vacio: ["inbox", "Sin correos con estos filtros", ""],
    ayuda: `<p>Los correos de tus dos cuentas, leídos y clasificados por el programa. Por defecto ves solo lo que tiene que ver con prácticas, empresas y la universidad; la publicidad y las alertas automáticas quedan en <b>Publicidad y alertas</b>.</p>`,
  };
  $("#bandeja").innerHTML = `<div class="page-head"><div><h1>Correos</h1><div class="sub">Los correos de las dos cuentas, ya clasificados.</div></div>
    <div class="actions"><button class="btn" data-task="correo">${ic("mail")}Revisar correo</button></div></div>
    <div class="panel"><div id="vbox-bandeja"></div></div>`;
  montarVista("bandeja");
  bindTasks($("#bandeja"));
};

loaders.linkedin = cargarLinkedin;      // web/linkedin.js

// ---------- Preguntas ----------
// Cada pregunta trae una respuesta sugerida por DeepSeek (con todo tu perfil): la apruebas, la editas o la descartas
const SUG = {};          // id -> {estado: cargando|lista|error|descartada|editando, ...sugerencia}
loaders.preguntas = async () => {
  const [qs] = await Promise.all([api("/preguntas"), loadResumen()]);
  window._qs = qs;
  $("#preguntas").innerHTML = `<div class="page-head"><div>${volver("preguntas")}<h1>Preguntas</h1><div class="sub">Preguntas de formularios que el programa no supo responder. DeepSeek te sugiere una respuesta con tus datos: apruébala, edítala o escribe la tuya. Quedan guardadas para siempre.</div></div></div>
    <div class="panel">` + (qs.length ? `<div class="list">${qs.map((q) => `<div class="item preg" id="pq-${q.id}"></div>`).join("")}</div>`
      : empty("check", "No hay preguntas pendientes", "", "ok")) + `</div>`;
  qs.forEach(pintarPregunta);
  for (const q of qs) if (!SUG[q.id]) await pedirSugerencia(q.id);      // una a la vez, sin saturar DeepSeek
};
async function pedirSugerencia(id, otra = false) {
  SUG[id] = { estado: "cargando" }; pintarPregunta(id);
  try { SUG[id] = { estado: "lista", ...(await api(`/preguntas/${id}/sugerir`, { method: "POST", body: { otra } })) }; }
  catch (e) { SUG[id] = { estado: "error" }; }
  pintarPregunta(id);
}
function pintarPregunta(qOrId) {
  const q = typeof qOrId === "object" ? qOrId : (window._qs || []).find((x) => x.id === qOrId);
  const el = q && $(`#pq-${q.id}`); if (!el) return;
  const s = SUG[q.id] || { estado: "cargando" };
  const conf = { alta: ["ok", "Muy segura"], media: ["warn", "Revísala"], baja: ["bad", "Poco segura"] }[s.confianza] || ["", ""];
  let caja = "";
  if (s.estado === "cargando") caja = `<div class="sug cargando"><span class="spin" aria-hidden="true"></span>DeepSeek está pensando una respuesta con tus datos…</div><div class="sug-sk" aria-hidden="true">${sk("92%")}${sk("64%")}</div>`;
  else if (s.estado === "error") caja = `<div class="sug"><span class="muted">DeepSeek no respondió.</span> <button class="btn sm ghost" onclick="pedirSugerencia(${q.id}, true)">${ic("refresh")}Reintentar</button></div>`;
  else if (s.estado === "lista" && s.sin_sentido) caja = `<div class="sug rara">${ic("alert", "sm")}<div><b>Esto no parece una pregunta de verdad.</b> <span class="muted">${esc(s.explicacion || "Parece un texto suelto del formulario.")}</span>
      <div class="acts"><button class="btn sm primary" onclick="quitarPregunta(${q.id})">${ic("x")}Quitar pregunta</button>
      <button class="btn sm ghost" onclick="SUG[${q.id}].estado='descartada';pintarPregunta(${q.id})">Sí es pregunta, la respondo</button></div></div></div>`;
  else if (s.estado === "lista" && s.respuesta) caja = `<div class="sug">
      <div class="sug-h">${ic("sparkle", "sm")}<b>Sugerencia de DeepSeek</b>${conf[1] ? `<span class="chip ${conf[0]}">${conf[1]}</span>` : ""}</div>
      <div class="sug-r">${esc(s.respuesta)}</div>
      ${s.explicacion ? `<div class="sug-e muted">${esc(s.explicacion)}</div>` : ""}
      <div class="acts"><button class="btn sm primary" onclick="aprobarSug(${q.id})">${ic("check")}Aprobar</button>
        <button class="btn sm" onclick="editarSug(${q.id})">${ic("gear")}Editar</button>
        <button class="btn sm ghost" onclick="SUG[${q.id}].estado='descartada';pintarPregunta(${q.id})">${ic("x")}Descartar sugerencia</button>
        <button class="btn sm ghost" onclick="pedirSugerencia(${q.id}, true)" title="Pedir otra respuesta">${ic("refresh")}Otra</button></div></div>`;
  else if (s.estado === "lista") caja = `<div class="sug">${ic("alert", "sm")} <b>DeepSeek no puede responderla por ti.</b> <span class="muted">${esc(s.explicacion || "Es un dato que no está en tu perfil.")}</span></div>`;
  const manual = s.estado === "descartada" || s.estado === "editando" || (s.estado === "lista" && !s.respuesta && !s.sin_sentido) || s.estado === "error";
  el.innerHTML = `<span class="av" style="background:var(--amber-bg);color:var(--amber)">${ic("help")}</span><div class="body">
      <label class="t" for="q-${q.id}">${esc(q.question_raw)}</label>
      ${(s.donde || []).length ? `<div class="s">Salió en: ${s.donde.map(esc).join(" · ")}</div>` : ""}
      ${s.estado === "descartada" || s.estado === "editando" ? "" : caja}
      ${manual ? `<textarea id="q-${q.id}" placeholder="Tu respuesta" style="margin-top:10px">${s.estado === "editando" ? esc(s.respuesta || "") : ""}</textarea>
        <div class="acts"><button class="btn sm primary" onclick="responder(${q.id})">${ic("check")}Guardar respuesta</button>
          ${s.estado === "descartada" || s.estado === "editando" ? `<button class="btn sm ghost" onclick="SUG[${q.id}].estado='lista';pintarPregunta(${q.id})">Ver la sugerencia</button>` : ""}
          <button class="btn sm ghost" onclick="quitarPregunta(${q.id})" title="Es un texto sin sentido del formulario">Quitar pregunta</button></div>` : ""}
    </div>`;
  if (s.estado === "editando") { const t = $(`#q-${q.id}`); t.focus(); t.setSelectionRange(t.value.length, t.value.length); }
}
function editarSug(id) { SUG[id].estado = "editando"; pintarPregunta(id); }
async function aprobarSug(id) { await guardarPregunta(id, SUG[id].respuesta, "deepseek_aprobada"); }
async function responder(id) {
  const v = $(`#q-${id}`).value.trim(); if (!v) return toast("Escribe la respuesta primero");
  const s = SUG[id] || {};
  await guardarPregunta(id, v, s.estado === "editando" ? (v === s.respuesta ? "deepseek_aprobada" : "deepseek_editada") : "angel");
}
async function guardarPregunta(id, answer, fuente) {
  await api(`/preguntas/${id}`, { method: "POST", body: { answer, fuente } });
  delete SUG[id]; toast("Guardada: la próxima vez se responde sola"); loaders.preguntas();
}
async function quitarPregunta(id) {
  await api(`/preguntas/${id}`, { method: "DELETE" }); delete SUG[id]; toast("Quitada: no se volverá a preguntar"); loaders.preguntas();
}

// ---------- Sistema ----------
loaders.sistema = async () => {
  const [t, m, cuentas, emp] = await Promise.all([api("/tareas"), api("/metricas"), api("/cuentas"), api("/empresas"), loadResumen()]);
  const fuentes = Object.entries(m.vacantes_por_fuente).sort((a, b) => b[1] - a[1]);
  const maxF = Math.max(1, ...fuentes.map(([, n]) => n));
  const totalV = fuentes.reduce((a, [, n]) => a + n, 0);
  $("#sistema").innerHTML = `<div class="page-head"><div><h1>Sistema</h1><div class="sub">Tareas automáticas, empresas verificadas, de dónde salen las vacantes y cuentas en portales.</div></div></div>
    <div class="panel"><div class="panel-h"><h2>Tareas</h2></div>
      <div class="toolbar" style="border-top:1px solid var(--line)">${Object.entries(t.disponibles).map(([k, v]) => `<button class="btn sm" onclick="runTask('${k}', this)">${ic("refresh")}${esc(v)}</button>`).join("")}</div>
      <div id="vbox-tareas"></div></div>
    <div class="grid g-main mt">
      <div class="panel"><div class="panel-h"><h2>Empresas</h2><span class="meta muted num">${emp.length}</span></div><div id="vbox-emp"></div></div>
      <div class="stack">
      <div class="panel"><div class="panel-h"><h2>Vacantes encontradas</h2><span class="meta muted num">${totalV}</span></div>
        <div class="panel-b"><div class="funnel">${fuentes.map(([f, n]) => `<div class="fr"><span class="l">${esc(f)}</span><span class="track"><span style="width:${(n / maxF) * 100}%;background:var(--accent)"></span></span><span class="v">${n}</span></div>`).join("")}</div></div></div>
      <div class="panel"><div class="panel-h"><h2>Cuentas en portales</h2></div>
        ${cuentas.length ? `<table class="tbl"><tbody>${cuentas.map((c) => `<tr><td>${esc(c.portal_key)}</td><td>${esc(c.status)}</td><td class="m">${esc(c.last_error || "")}</td></tr>`).join("")}</tbody></table>`
          : empty("user", "Ninguna cuenta creada por el programa", "Tus sesiones de LinkedIn, Computrabajo, elempleo y Outlook están en Conexiones (arriba a la derecha). Aquí aparecerían cuentas nuevas que el programa cree solo en otros portales.")}</div></div>
    </div>`;
  montarSistemaVistas(t, emp);
};
async function verificarEmp(id) { await api(`/empresas/${id}/verificar`, { method: "POST", body: {} }); loaders.sistema(); }
const RUES_TXT = { activa: ["Verificada", "ok", "Aparece activa en el RUES (registro de empresas de Colombia)"],
  no_encontrada: ["No aparece", "bad", "No se encontró en el RUES: puede ser extranjera o tener otro nombre legal"],
  por_verificar: ["Sin revisar", "", "Aún no se ha buscado en el RUES"] };
function montarSistemaVistas(t, emp) {
  const vt = vista("tareas", {});
  vt.data = t.historial;
  const RES = (r) => (r.ok === null ? "curso" : conError(r) ? "errores" : r.ok ? "bien" : "fallo");
  VCFG.tareas = {
    filtros: [
      { k: "tarea", label: "Tarea", todos: "Todas las tareas", valor: (r) => r.name, opciones: Object.entries(t.disponibles) },
      { k: "res", label: "Resultado", todos: "Cualquier resultado", valor: RES,
        opciones: [["bien", "Bien"], ["errores", "Con errores"], ["fallo", "Falló"], ["curso", "En curso"]] },
    ],
    render: (pag) => `<table class="tbl"><thead><tr><th>Cuándo</th><th>Tarea</th><th>Resultado</th><th class="hide-sm">Detalle</th></tr></thead><tbody>
      ${pag.map((r) => `<tr><td class="m num">${fmt(r.started_at)}</td><td>${esc(t.disponibles[r.name] || r.name)}</td>
        <td>${{ curso: `<span class="chip blue">En curso</span>`, errores: `<span class="chip warn">${ic("alert")}Con errores</span>`,
          bien: `<span class="chip ok">${ic("check")}Bien</span>`, fallo: `<span class="chip bad">${ic("x")}Falló</span>` }[RES(r)]}</td>
        <td class="m hide-sm">${esc(resumenTarea(r.message || ""))}</td></tr>`).join("")}</tbody></table>`,
    vacio: ["refresh", "No hay ejecuciones con estos filtros", ""],
    ayuda: `<p>Cada vez que el programa hace algo solo (leer correo, buscar, postular, revisar conexiones) queda una fila aquí con lo que pasó.</p>`,
  };
  montarVista("tareas");
  const ve = vista("emp", {});
  ve.data = emp;
  VCFG.emp = {
    placeholder: "Buscar empresa o NIT",
    buscar: (c) => `${c.name} ${c.nit || ""}`,
    filtros: [
      { k: "rues", label: "RUES", todos: "Todas", valor: (c) => c.rues_status || "por_verificar",
        opciones: Object.entries(RUES_TXT).map(([k, [l]]) => [k, l]), ayuda: "Si la empresa existe en el registro mercantil" },
      { k: "post", label: "Postulaciones", todos: "Todas", valor: (c) => (c.postulaciones ? "si" : "no"),
        opciones: [["si", "Con postulación tuya"], ["no", "Sin postulación"]] },
    ],
    orden: (rows) => [...rows].sort((a, b) => (b.postulaciones - a.postulaciones) || (b.vacantes - a.vacantes) || a.name.localeCompare(b.name)),
    render: (pag) => `<table class="tbl"><thead><tr><th>Empresa</th><th class="hide-sm">NIT</th>
      <th title="Verificación en el registro de empresas de Colombia">RUES</th><th class="r" title="Vacantes encontradas de esta empresa">Vacantes</th>
      <th class="r" title="Veces que te has postulado">Postul.</th><th></th></tr></thead><tbody>
      ${pag.map((c) => { const [l, tone, help] = RUES_TXT[c.rues_status || "por_verificar"] || RUES_TXT.por_verificar;
        return `<tr><td><div class="who">${avatar(c.name)}<span class="t">${esc(c.name)}</span></div></td><td class="m num hide-sm">${esc(c.nit || "—")}</td>
        <td><span class="chip ${tone}" title="${esc(help)}">${l}</span></td><td class="num r">${c.vacantes}</td><td class="num r">${c.postulaciones || "—"}</td>
        <td class="r">${c.rues_status !== "activa" ? `<button class="btn sm" onclick="verificarEmp(${c.id})" title="Si sabes que la empresa es real">Marcar verificada</button>` : ""}</td></tr>`; }).join("")}</tbody></table>`,
    vacio: ["user", "No hay empresas con estos filtros", ""],
    ayuda: `<p>Las empresas de las vacantes encontradas. <b>RUES</b>: ${Object.values(RUES_TXT).map(([l, , h]) => `<b>${l}</b>: ${h}`).join(" · ")}. Primero salen las empresas donde te has postulado.</p>`,
  };
  montarVista("emp");
}

// ---------- Menú de la cuenta (círculo AG) ----------
function menuCuenta(ev) {
  ev?.stopPropagation();
  const m = $("#me-menu"); const abierto = m.hidden;
  m.hidden = !abierto; $("#me-btn").setAttribute("aria-expanded", String(abierto));
  if (abierto) m.querySelector("button")?.focus();
}
document.addEventListener("click", (e) => { const m = $("#me-menu"); if (m && !m.hidden && !e.target.closest(".me")) menuCuenta(); });
document.addEventListener("keydown", (e) => { const m = $("#me-menu"); if (e.key === "Escape" && m && !m.hidden) { menuCuenta(); $("#me-btn").focus(); } });

// ---------- Perfil: todo lo que la app sabe de ti, editable ----------
const PEND_TXT = { certificado_notas_pdf: "Certificado de notas (PDF)", cv_pdf: "Hoja de vida (PDF)" };
const pendTxt = (x) => PEND_TXT[x] || x.replace(/_/g, " ");
const SECC = {
  personal: ["user", "Datos personales", "Lo que piden casi todos los formularios."],
  educacion: ["briefcase", "Estudios", "Tu carrera en la universidad."],
  experiencia: ["layers", "Experiencia", "Tus trabajos; así aparecen en las hojas de vida de los portales."],
  habilidades: ["sparkle", "Habilidades", "Tecnologías e idiomas (separa varios con comas)."],
  busqueda: ["search", "Qué buscas", "Lo que usa la búsqueda y el filtro para escoger vacantes."],
  banco_respuestas: ["help", "Respuestas frecuentes", "Respuestas listas para preguntas que se repiten en los formularios."],
  proyecto_grado: ["file", "Proyecto de grado", ""],
  horario: ["clock", "Horario para entrevistas", ""],
};
const ETQ = {
  nombre_completo: "Nombre completo", correo_personal: "Correo personal", correo_institucional: "Correo de la U",
  correo_postulaciones: "Correo para postulaciones", autorizado_trabajar_colombia: "Autorizado para trabajar en Colombia",
  tipo_documento: "Tipo de documento", numero_documento: "Número de documento", fecha_nacimiento: "Fecha de nacimiento",
  ciudad_residencia: "Ciudad donde vives", ciudad_nacimiento: "Ciudad de nacimiento", puede_contrato_aprendizaje: "¿Puedes firmar contrato de aprendizaje?",
  ha_tenido_contrato_aprendizaje: "¿Has tenido contrato de aprendizaje?", aval_universidad: "¿Tienes el aval de la U?",
  disponible_presencial: "¿Puedes ir presencial?", inicio_inmediato: "¿Puedes iniciar de inmediato?", licencia_conduccion: "Licencia de conducción",
  telefono: "Teléfono", linkedin: "LinkedIn", genero: "Género", estado_civil: "Estado civil", direccion: "Dirección", discapacidad: "Discapacidad",
  semestre: "Semestre", grado_estimado: "Grado estimado", titulo: "Título que obtendrás", escala_promedio: "Escala del promedio",
  rango_promedio: "Rango del promedio", titulo_obtenido: "¿Ya te graduaste?", tarjeta_profesional: "Tarjeta profesional",
  cargo: "Cargo", empresa: "Empresa", inicio: "Inicio", fin: "Fin (vacío si sigue)", profesional: "¿Experiencia profesional?", logros: "Logros", funciones: "Funciones",
  tecnologias: "Tecnologías", ia_llm: "Herramientas de IA", ingles: "Inglés", excel: "Excel", sql: "SQL",
  duracion_meses: "Duración de la práctica (meses)", jornada: "Jornada", inicio_preferido: "Cuándo puedes iniciar", inicio_fecha: "Fecha de inicio",
  aspiracion_salarial_cop: "Salario mínimo que aceptas (COP)", salario_preferido_cop: "Salario preferido (COP)", acepta_salario_minimo: "¿Aceptas 1 salario mínimo?",
  prefiere_hibrido: "¿Prefieres híbrido?", zonas_preferidas: "Zonas preferidas", acepta_aprendiz_universitario: "¿Aceptas aprendiz universitario?",
  disponible_viajar: "¿Puedes viajar?", disponible_cambiar_residencia: "¿Puedes cambiar de ciudad?", ubicaciones: "Ciudades", palabras_busqueda: "Palabras que busca",
  estudia_sistemas_o_afin: "¿Estudias sistemas o afín?", expectativa_salarial: "Expectativa salarial", experiencia_previa: "Experiencia previa",
  anios_experiencia: "Años de experiencia", como_se_entero: "Cómo te enteraste", experiencia_ia_llm: "Experiencia con IA", experiencia_python: "Experiencia con Python",
  descripcion_publica: "Descripción", companero: "Compañero", director: "Director", fase: "Fase", zona: "Zona horaria", margen_minutos: "Margen entre citas (min)",
};
const OCULTOS = new Set(["portal_cargo_equivalente", "portal_sector", "prioridades", "inicio_opciones", "disponible", "piloto_automatico"]);
const etq = (k) => ETQ[k] || (k.charAt(0).toUpperCase() + k.slice(1)).replace(/_/g, " ");
let perfilCambios = {};

function campo(path, k, v) {
  if (OCULTOS.has(k) || (v && typeof v === "object" && !Array.isArray(v))) return "";
  if (Array.isArray(v) && v.some((x) => x && typeof x === "object")) return "";
  const id = "pf-" + path.replace(/\W/g, "-");
  const falta = (v === null || v === "") && k !== "fin";
  let input;
  if (typeof v === "boolean") {
    input = `<select id="${id}" data-path="${path}" data-tipo="bool" onchange="perfilCambio(this)">
      <option value="true" ${v ? "selected" : ""}>Sí</option><option value="false" ${!v ? "selected" : ""}>No</option></select>`;
  } else if (Array.isArray(v)) {
    input = `<input id="${id}" data-path="${path}" data-tipo="lista" value="${esc(v.join(", "))}" oninput="perfilCambio(this)">`;
  } else if (typeof v === "string" && v.length > 70) {
    input = `<textarea id="${id}" data-path="${path}" rows="3" oninput="perfilCambio(this)">${esc(v)}</textarea>`;
  } else {
    input = `<input id="${id}" data-path="${path}" data-tipo="${typeof v === "number" ? "num" : "txt"}" value="${esc(v ?? "")}"
      ${falta ? 'placeholder="Falta este dato"' : ""} oninput="perfilCambio(this)">`;
  }
  return `<div class="field ${falta ? "falta" : ""} ${typeof v === "string" && v.length > 70 ? "wide" : ""}"><label for="${id}">${esc(etq(k))}${falta ? ` <span class="bang" title="Falta">!</span>` : ""}</label>${input}</div>`;
}
function seccionPerfil(key, val) {
  const [icono, titulo, sub] = SECC[key] || ["user", etq(key), ""];
  let cuerpo;
  if (Array.isArray(val)) {
    cuerpo = val.map((it, i) => `<div class="pf-card"><div class="pf-card-h">${avatar(it.empresa)}<b>${esc(it.cargo || "")}</b><span class="muted">${esc(it.empresa || "")}</span></div>
      <div class="pf-grid">${Object.entries(it).map(([k, v]) => campo(`${key}.${i}.${k}`, k, v)).join("")}</div></div>`).join("");
  } else {
    cuerpo = `<div class="pf-grid">${Object.entries(val).map(([k, v]) => campo(`${key}.${k}`, k, v)).join("")}</div>`;
  }
  return `<div class="panel mt" id="pf-${key}"><div class="panel-h"><h2>${ic(icono)}${titulo}</h2>${sub ? `<span class="meta muted">${sub}</span>` : ""}</div>
    <div class="panel-b">${cuerpo}</div></div>`;
}
loaders.perfil = async () => {
  const [p, cv] = await Promise.all([api("/perfil"), api("/cvs"), loadResumen()]);
  perfilCambios = {};
  const faltan = p.documentos.filter((x) => !x.ok).length + p.pendientes.filter((x) => !PEND_TXT[x]).length;
  const n = p.secciones.personal || {};
  $("#perfil").innerHTML = `<div class="page-head"><div class="pf-who">${avatar(n.nombre_completo || _usuario?.nombre || "?", "lg")}<div><h1>${esc(n.nombre_completo || "Tu perfil")}</h1>
      <div class="sub">Todo lo que la app sabe de ti. Con esto llena los formularios y las hojas de vida de los portales.</div></div></div>
    <div class="actions"><button id="pf-save" class="btn primary" disabled onclick="guardarPerfil(this)">${ic("check")}Guardar cambios</button></div></div>
    ${faltan ? `<div class="notice warn-n">${ic("alert")}<div><b>${faltan === 1 ? "Falta 1 dato" : `Faltan ${faltan} datos`}.</b> Mientras falten, las postulaciones que los pidan se quedan esperando por ti. Los marcamos con <span class="bang">!</span>.</div></div>` : ""}
    ${panelDocumentos(p, cv.cvs)}
    ${Object.entries(p.secciones).map(([k, v]) => seccionPerfil(k, v)).join("")}
    <p class="muted" style="font-size:12.5px;margin-top:16px">Los cambios se guardan en tu computador, en data/perfil_editado.json (el archivo original data/profile.yaml no se toca).</p>`;
  if (window._perfilFoco) { document.getElementById(window._perfilFoco)?.scrollIntoView({ block: "start" }); window._perfilFoco = null; }
};
function abrirPerfil(foco) { window._perfilFoco = foco || null; $("#me-menu").hidden = true; openTab("perfil"); }
function perfilCambio(el) {
  const t = el.dataset.tipo; let v = el.value;
  if (t === "bool") v = v === "true";
  else if (t === "lista") v = v.split(",").map((x) => x.trim()).filter(Boolean);
  else if (t === "num") v = v === "" ? null : Number(v);
  perfilCambios[el.dataset.path] = v;
  $("#pf-save").disabled = false;
}
async function guardarPerfil(btn) {
  btn.disabled = true;
  try { await api("/perfil", { method: "PUT", body: perfilCambios }); toast("Perfil guardado"); loaders.perfil(); }
  catch (e) { btn.disabled = false; toast("No pude guardar: " + e.message.slice(0, 80)); }
}
function subirDoc(tipo, input) {
  const f = input.files[0]; if (!f) return;
  if (f.size > 10 * 1024 * 1024) return toast("El PDF pesa más de 10 MB");
  const r = new FileReader();
  r.onload = async () => {
    try {
      await api(`/perfil/documento/${tipo}`, { method: "POST", body: { contenido: String(r.result).split(",")[1] } });
      toast("Documento guardado. Las postulaciones que lo esperaban vuelven a la fila."); loaders.perfil();
    } catch (e) { toast("No pude subirlo: " + e.message.replace(/^\d+ /, "").slice(0, 90)); }
  };
  r.readAsDataURL(f);
}

// ---------- Hojas de vida por enfoque y documentos ----------
const pdfIco = (ok) => `<div class="pdf-ico ${ok ? "" : "off"}" aria-hidden="true"><span>PDF</span></div>`;
function zonaSubir(onfile, texto) {
  return `<label class="drop" ondragover="event.preventDefault();this.classList.add('over')" ondragleave="this.classList.remove('over')"
      ondrop="event.preventDefault();this.classList.remove('over');${onfile}(event.dataTransfer.files[0])">
    ${ic("plus")}<b>${texto}</b><span>Arrástralo aquí o haz clic · PDF, máximo 10 MB</span>
    <input type="file" accept="application/pdf,.pdf" hidden onchange="${onfile}(this.files[0])"></label>`;
}
function leerPdf(f) {
  return new Promise((ok, mal) => {
    if (!f) return mal(new Error("Sin archivo"));
    if (!/\.pdf$/i.test(f.name) && f.type !== "application/pdf") return mal(new Error("Solo se aceptan PDF"));
    if (f.size > 10 * 1024 * 1024) return mal(new Error("El PDF pesa más de 10 MB"));
    const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1]); r.onerror = mal; r.readAsDataURL(f);
  });
}
function tarjetaCV(x) {
  const fn = `subirCV_${x.id}`;
  window[fn] = async (f) => {
    try { await api(`/cvs/${x.id}/archivo`, { method: "POST", body: { contenido: await leerPdf(f) } }); toast(`Hoja de vida «${x.nombre}» guardada`); loaders.perfil(); }
    catch (e) { toast("No pude subirla: " + e.message.replace(/^\d+ \{"detail":"?|"?\}$/g, "").slice(0, 90)); }
  };
  return `<article class="cvcard ${x.ok ? "" : "vacia"}">
    <div class="cv-top">${pdfIco(x.ok)}<div class="cv-t"><b>${esc(x.nombre)}</b>
      <span class="muted">${x.ok ? `${x.auto ? "Hecha por la app" : "Subida por ti"} · ${fmtDate(x.fecha)}` : "Sin archivo todavía"}</span></div>
      <div class="cv-tools"><button class="icon-btn" aria-label="Editar ${esc(x.nombre)}" title="Editar nombre, enfoque y palabras" onclick="editarCV('${x.id}')">${ic("gear")}</button>
        ${x.id !== "general" ? `<button class="icon-btn" aria-label="Quitar ${esc(x.nombre)}" title="Quitar esta hoja de vida" onclick="borrarCV('${x.id}')">${ic("x")}</button>` : ""}</div></div>
    ${x.id === "general" ? `<span class="chip cv-tag">Por defecto</span>` : x.auto ? `<span class="chip blue cv-tag">${ic("sparkle")}Automática</span>` : ""}
    <p class="cv-enf">${esc(x.enfoque || "Sin descripción. Edítala para decir qué destaca esta versión.")}</p>
    ${(x.palabras || []).length ? `<div class="cv-kw" title="Si la vacante menciona estas palabras, se usa esta hoja de vida">${x.palabras.slice(0, 8).map((p) => `<span>${esc(p)}</span>`).join("")}${x.palabras.length > 8 ? `<span class="mas">+${x.palabras.length - 8}</span>` : ""}</div>` : ""}
    ${x.ok ? `<div class="cv-acts"><a class="btn sm" href="/api/cvs/${x.id}/archivo" target="_blank" rel="noopener">${ic("external")}Ver</a>
        ${x.auto ? `<button class="btn sm" onclick="regenerarCV('${x.id}', this)" title="La vuelve a armar con los datos de tu perfil">${ic("refresh")}Rehacer</button>` : ""}
        <label class="btn sm">${ic("plus")}Cambiar PDF<input type="file" accept="application/pdf,.pdf" hidden onchange="${fn}(this.files[0])"></label></div>`
      : zonaSubir(fn, "Sube el PDF de esta versión")}
  </article>`;
}
async function regenerarCV(id, btn) {
  btn.disabled = true; btn.innerHTML = `${ic("refresh")}Armando…`;
  try { await api(`/cvs/${id}/regenerar`, { method: "POST" }); toast("Hoja de vida rehecha con tu perfil actual"); loaders.perfil(); }
  catch (e) { btn.disabled = false; toast("No pude rehacerla"); }
}
function editarCV(id) {
  const x = (window._cvs || []).find((c) => c.id === id) || { id: "", nombre: "", enfoque: "", palabras: [] };
  modal(`<h3>${id ? "Editar hoja de vida" : "Nueva hoja de vida"}</h3><div class="s">Cada versión destaca un aspecto distinto de tu perfil. Al postular, la app usa la que más encaja con la vacante.</div><div class="mt"></div>
    <div class="field"><label for="cv-n">Nombre</label><input id="cv-n" value="${esc(x.nombre)}" placeholder="Ej. Cloud e infraestructura"></div>
    <div class="field"><label for="cv-e">Qué optimiza esta hoja de vida</label><textarea id="cv-e" rows="3" placeholder="Ej. Destaca AWS, Docker y Linux; para prácticas de cloud y DevOps">${esc(x.enfoque || "")}</textarea></div>
    <div class="field"><label for="cv-p">Palabras de la vacante que la activan <span class="muted">(separadas por comas)</span></label>
      <input id="cv-p" value="${esc((x.palabras || []).join(", "))}" placeholder="cloud, aws, devops, infraestructura"></div>
    <div class="acts"><button class="btn primary" onclick="guardarCV('${id}')">${ic("check")}${id ? "Guardar" : "Crear espacio"}</button></div>`);
}
async function guardarCV(id) {
  const body = { nombre: $("#cv-n").value, enfoque: $("#cv-e").value, palabras: $("#cv-p").value.split(",") };
  if (!body.nombre.trim()) return toast("Ponle un nombre");
  await api(id ? `/cvs/${id}` : "/cvs", { method: id ? "PUT" : "POST", body });
  $("#modal").close(); toast(id ? "Guardado" : "Espacio creado: ahora sube el PDF"); loaders.perfil();
}
async function borrarCV(id) {
  const x = (window._cvs || []).find((c) => c.id === id);
  modal(`<h3>¿Quitar «${esc(x?.nombre || "")}»?</h3><div class="s">Las postulaciones dejarán de usar esta versión. El archivo PDF se queda en tu computador, en data\\cv.</div>
    <div class="acts" style="margin-top:16px"><button class="btn primary" onclick="borrarCVsi('${id}')">Sí, quitarla</button><button class="btn ghost" onclick="$('#modal').close()">Cancelar</button></div>`);
}
async function borrarCVsi(id) { await api(`/cvs/${id}`, { method: "DELETE" }); $("#modal").close(); toast("Quitada"); loaders.perfil(); }
async function subirCert(f) {
  try { await api(`/perfil/documento/certificado_notas`, { method: "POST", body: { contenido: await leerPdf(f) } });
    toast("Certificado guardado. Las postulaciones que lo esperaban vuelven a la fila."); loaders.perfil(); }
  catch (e) { toast("No pude subirlo: " + e.message.replace(/^\d+ \{"detail":"?|"?\}$/g, "").slice(0, 90)); }
}
function panelDocumentos(p, cvs) {
  window._cvs = cvs;
  const cert = p.documentos.find((x) => x.k === "certificado_notas");
  return `<div class="panel mt" id="pf-documentos"><div class="panel-h"><h2>${ic("file")}Hojas de vida</h2>
      <span class="meta muted">Al postular se adjunta la que más encaja con la vacante</span></div>
    <div class="panel-b"><div class="cvgrid">${cvs.map(tarjetaCV).join("")}
      <button class="cvcard nueva" onclick="editarCV('')">${ic("plus")}<b>Agregar otra versión</b><span>Por ejemplo cloud, soporte TI o QA</span></button></div></div></div>
    <div class="panel mt" id="pf-otros"><div class="panel-h"><h2>${ic("file")}Otros documentos</h2></div>
    <div class="panel-b"><div class="cvgrid">
      <article class="cvcard ${cert.ok ? "" : "vacia falta"}"><div class="cv-top">${pdfIco(cert.ok)}<div class="cv-t"><b>Certificado de notas ${cert.ok ? "" : `<span class="bang">!</span>`}</b>
        <span class="muted">${cert.ok ? `${esc(cert.archivo)} · ${fmtDate(cert.fecha)}` : "Falta: algunas postulaciones lo piden obligatorio"}</span></div></div>
        <p class="cv-enf">${esc(cert.para)}. Se adjunta solo en los campos que piden notas o «transcript».</p>
        ${cert.ok ? `<div class="cv-acts"><a class="btn sm" href="/api/perfil/documento/certificado_notas" target="_blank" rel="noopener">${ic("external")}Ver</a>
          <label class="btn sm">${ic("plus")}Reemplazar<input type="file" accept="application/pdf,.pdf" hidden onchange="subirCert(this.files[0])"></label></div>`
          : zonaSubir("subirCert", "Sube tu certificado de notas")}</article>
    </div></div></div>`;
}

// ---------- Entrar y cerrar sesión ----------
let _usuario = null, _modoAuth = "entrar";
const authErr = async (e) => { try { return JSON.parse(e.message.slice(4)).detail; } catch { return "No se pudo, intenta de nuevo."; } };
let _primera = false;
const _codigoUrl = new URLSearchParams(location.search).get("invitacion") || "";
const _tokenUrl = new URLSearchParams(location.search).get("restablecer") || "";
// Página principal (sin sesión). «Atrás» del navegador vuelve del formulario a la página.
function mostrarPortada() {
  olvidarSesion();
  _usuario = null; document.body.classList.add("sin-sesion"); $("#auth").hidden = true; $("#portada").hidden = false;
  if ($("#modal").open) $("#modal").close();
  $("#auth-form").reset(); ocultarClaves(); scrollTo(0, 0);
}
async function abrirEntrada(modo) {
  history.pushState({ entrada: 1 }, "");
  if (modo === "registro") try { _primera = (await api("/auth/estado")).registro_abierto; } catch {}
  mostrarEntrada(modo); scrollTo(0, 0);
}
function volverPortada() { if (history.state?.entrada) history.back(); else mostrarPortada(); }
addEventListener("popstate", () => { if (!_usuario && !$("#auth").hidden) mostrarPortada(); });
const poIr = (id) => document.getElementById(id).scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
// Sin sesión no queda nada de la cuenta anterior en pantalla
function olvidarSesion() { vaciarSecciones(); $("#alerta-conn").hidden = true; try { localStorage.removeItem("con-sesion"); } catch {} }
async function mostrarEntrada(modo) {
  olvidarSesion();
  $("#portada").hidden = true;
  _usuario = null; document.body.classList.add("sin-sesion"); $("#auth").hidden = false;
  if ($("#modal").open) $("#modal").close();
  if (!modo) {
    try { _primera = (await api("/auth/estado")).registro_abierto; } catch {}
    modo = _primera || _codigoUrl ? "registro" : "entrar";
  }
  _modoAuth = modo; ocultarClaves();
  const reg = modo === "registro", rec = modo === "recuperar", rest = modo === "restablecer";
  $("#auth-titulo").textContent = reg ? "Crea tu cuenta" : rec ? "Recupera tu contraseña" : rest ? "Pon una contraseña nueva" : "Entrar";
  $("#auth-sub").textContent = rec ? "Escribe el correo de tu cuenta y te mando un enlace para poner una contraseña nueva."
    : rest ? "Al guardarla se cierran todas tus otras sesiones." : !reg ? ""
    : _primera ? "Es la primera cuenta: quedas como administrador y dueño de los datos que ya hay."
    : "Necesitas el código de invitación que te dio el administrador.";
  $("#auth-f-nombre").hidden = !reg; $("#auth-f-clave2").hidden = !(reg || rest); $("#auth-f-codigo").hidden = !reg || _primera;
  $("#auth-f-correo").hidden = rest; $("#auth-f-clave").hidden = rec;
  $("#auth-l-clave").textContent = rest ? "Contraseña nueva" : "Contraseña";
  if (_codigoUrl && !$("#auth-codigo").value) $("#auth-codigo").value = _codigoUrl;
  $("#auth-clave").autocomplete = reg || rest ? "new-password" : "current-password";
  $("#auth-ok").textContent = reg ? "Crear cuenta" : rec ? "Enviarme el enlace" : rest ? "Guardar y entrar" : "Entrar";
  $("#auth-error").hidden = true;
  $("#auth-olvide").hidden = modo !== "entrar";
  $("#auth-cambiar").hidden = _primera || rest;
  $("#auth-cambiar").textContent = reg || rec ? "Ya tengo cuenta: entrar" : "¿Te invitaron? Crea tu cuenta";
  (reg ? $("#auth-nombre") : rest ? $("#auth-clave") : $("#auth-correo")).focus();
}
// Ojo de los campos de contraseña: muestra u oculta lo escrito.
function verClave(b, ver = b.getAttribute("aria-pressed") !== "true") {
  const t = `${ver ? "Ocultar" : "Mostrar"} ${b.dataset.que}`;
  $("#" + b.getAttribute("aria-controls")).type = ver ? "text" : "password";
  b.setAttribute("aria-pressed", ver); b.setAttribute("aria-label", t); b.title = t;
}
const ocultarClaves = () => document.querySelectorAll("#auth .ojo").forEach((b) => verClave(b, false));
function authCambiar() { mostrarEntrada(_modoAuth === "entrar" ? "registro" : "entrar"); }
async function authEnviar(ev) {
  ev.preventDefault();
  const reg = _modoAuth === "registro", f = ev.target, err = $("#auth-error"), b = $("#auth-ok");
  const datos = { nombre: f.nombre.value.trim(), correo: f.correo.value.trim(), clave: f.clave.value, codigo: f.codigo.value.trim() };
  const falla = (m) => { err.textContent = m; err.hidden = false; };
  if (_modoAuth === "recuperar") {
    if (!datos.correo) return falla("Escribe tu correo.");
    b.disabled = true;
    try { await api("/auth/recuperar", { method: "POST", body: { correo: datos.correo } });
      mostrarEntrada("entrar"); $("#auth-sub").textContent = "Si ese correo tiene cuenta, te llegó un enlace. Revisa también el spam."; }
    catch (e) { falla(await authErr(e)); } finally { b.disabled = false; }
    return;
  }
  if (_modoAuth === "restablecer") {
    if (datos.clave.length < 10) return falla("La contraseña debe tener al menos 10 caracteres.");
    if (datos.clave !== f.clave2.value) return falla("Las contraseñas no coinciden.");
    b.disabled = true; ocultarClaves();
    try { const u = await api("/auth/restablecer", { method: "POST", body: { token: _tokenUrl, clave: datos.clave } });
      f.reset(); history.replaceState(null, "", location.pathname); entrarAlPanel(u); toast("Contraseña nueva guardada"); }
    catch (e) { falla(await authErr(e)); } finally { b.disabled = false; }
    return;
  }
  if (!datos.correo || !datos.clave || (reg && !datos.nombre)) return falla("Llena todos los campos.");
  if (reg && !_primera && !datos.codigo) return falla("Escribe el código de invitación.");
  if (reg && datos.clave.length < 10) return falla("La contraseña debe tener al menos 10 caracteres.");
  if (reg && datos.clave !== f.clave2.value) return falla("Las contraseñas no coinciden.");
  b.disabled = true; err.hidden = true; ocultarClaves();
  try {
    const u = await api(reg ? "/auth/registro" : "/auth/entrar", { method: "POST", body: datos });
    f.reset(); if (_codigoUrl) history.replaceState(null, "", location.pathname + location.hash); entrarAlPanel(u);
  } catch (e) { falla(await authErr(e)); f.clave.select(); } finally { b.disabled = false; }
}
async function cerrarSesion() {
  $("#me-menu").hidden = true;
  await avisosApagarAqui();
  try { await api("/auth/salir", { method: "POST" }); } catch {}
  mostrarPortada();
}

// ---------- Arranque ----------
function refresh() { if (!_usuario && !window.DEMO_API) return; cargar(_tab); }
let _arrancado = false;
// ---------- Primeros pasos: asistente para una cuenta nueva ----------
const PASO_AYUDA = {
  datos: "Nombre, teléfono y ciudad: lo que piden todos los formularios.",
  estudios: "Tu carrera y universidad. Con eso sé qué prácticas buscarte.",
  cv: "El PDF que adjunto en cada postulación.",
  correo: "Para leer las respuestas de las empresas y avisarte de entrevistas.",
  piloto: "Cuando lo enciendes me postulo solo cada día, a la hora que escojas.",
};
function pasosPanel(pp) {
  if (!pp || pp.pasos.every((x) => x.hecho)) return "";
  const hechos = pp.pasos.filter((x) => x.hecho).length;
  return `<div class="panel mt pasos"><div class="panel-h"><h2>${ic("sparkle")}Primeros pasos</h2><span class="meta muted">${hechos} de ${pp.pasos.length} listos</span></div>
    <div class="panel-b"><ol class="pasos-l">${pp.pasos.map((x) => `<li class="${x.hecho ? "ok" : ""}">
      <span class="jdot">${x.hecho ? ic("check", "sm") : ""}</span><div><b>${esc(x.titulo)}</b><span class="muted">${esc(PASO_AYUDA[x.k] || "")}</span></div>
      ${x.hecho ? "" : `<button class="btn sm" onclick="pasoIr('${x.k}')">${x.k === "correo" ? "Conectar" : x.k === "piloto" ? "Ir al piloto" : "Llenar"}</button>`}</li>`).join("")}</ol></div></div>`;
}
function pasoIr(k) {
  if (k === "correo") return verConexiones();
  if (k === "piloto") return openTab("piloto");
  asistente(k);
}
let _asis = null;
const ASIS_PASOS = ["datos", "estudios", "busqueda", "cv"];
async function asistente(desde) {
  const pp = await api("/primeros-pasos");
  _asis = { d: pp.datos, i: Math.max(0, ASIS_PASOS.indexOf(desde || "datos")) };
  asisPintar();
}
function asisCampo(k, label, opts = {}) {
  const v = _asis.d[k];
  const val = Array.isArray(v) ? v.join(", ") : v ?? "";
  return `<div class="field ${opts.wide ? "wide" : ""}"><label for="as-${k}">${label}${opts.opc ? ` <span class="muted">(opcional)</span>` : ""}</label>
    <input id="as-${k}" ${opts.tipo ? `type="${opts.tipo}"` : ""} value="${esc(String(val))}" ${opts.ph ? `placeholder="${esc(opts.ph)}"` : ""} ${opts.auto ? `autocomplete="${opts.auto}"` : ""}></div>`;
}
function asisPintar() {
  const k = ASIS_PASOS[_asis.i], n = ASIS_PASOS.length;
  const cab = `<div class="asis-prog">${ASIS_PASOS.map((_, i) => `<span class="${i <= _asis.i ? "on" : ""}"></span>`).join("")}</div>`;
  let cuerpo;
  if (k === "datos") cuerpo = `<h3>Tus datos</h3><div class="s">Con esto lleno los formularios de postulación. Solo lo ves tú.</div>
    <div class="pf-grid mt">${asisCampo("nombres", "Nombres", { auto: "given-name" })}${asisCampo("apellidos", "Apellidos", { auto: "family-name" })}
      ${asisCampo("telefono", "Celular", { tipo: "tel", ph: "+57 300 123 4567", auto: "tel" })}${asisCampo("ciudad", "Ciudad donde vives", { ph: "Bogotá" })}
      ${asisCampo("departamento", "Departamento", { opc: 1, ph: "Bogotá D.C." })}${asisCampo("linkedin", "Tu LinkedIn", { opc: 1, ph: "https://www.linkedin.com/in/…" })}</div>`;
  else if (k === "estudios") cuerpo = `<h3>Tus estudios</h3><div class="s">Con tu carrera sé qué prácticas buscarte y cómo presentarte.</div>
    <div class="pf-grid mt">${asisCampo("universidad", "Universidad", { ph: "Universidad Nacional de Colombia" })}${asisCampo("carrera", "Carrera", { ph: "Ingeniería Industrial" })}
      ${asisCampo("semestre", "Semestre que cursas", { tipo: "number", ph: "8" })}${asisCampo("grado_estimado", "Cuándo te gradúas", { opc: 1, ph: "2027-06" })}
      ${asisCampo("correo_institucional", "Correo de la universidad", { opc: 1, tipo: "email" })}${asisCampo("ingles", "Nivel de inglés", { opc: 1, ph: "B1" })}</div>`;
  else if (k === "busqueda") cuerpo = `<h3>Qué buscas</h3><div class="s">Las áreas van en orden: la primera es la que más te interesa. Si las dejas vacías busco prácticas de tu carrera.</div>
    <div class="pf-grid mt">${asisCampo("areas", "Áreas que te interesan, separadas por comas", { opc: 1, wide: 1, ph: "logística, calidad, producción" })}
      ${asisCampo("aspiracion", "Aspiración salarial en pesos", { opc: 1, ph: "1750905" })}</div>
    <h4 style="margin:14px 0 4px">Tu trabajo actual <span class="muted" style="font-weight:400">(opcional)</span></h4>
    <div class="pf-grid">${asisCampo("exp_empresa", "Empresa")}${asisCampo("exp_cargo", "Cargo")}${asisCampo("exp_inicio", "Desde (año-mes)", { ph: "2025-02" })}</div>`;
  else cuerpo = `<h3>Tu hoja de vida</h3><div class="s">Súbela en PDF. La adjunto en cada postulación; puedes cambiarla cuando quieras en Perfil y documentos.</div>
    <label class="btn mt">${ic("file")}Escoger el PDF<input type="file" accept="application/pdf" hidden onchange="asisCv(this.files[0])"></label>
    <div id="as-cv" class="muted mt" style="font-size:13px"></div>`;
  modal(`${cab}${cuerpo}<div id="as-err" class="auth-err" role="alert"></div>
    <div class="acts" style="margin-top:16px">
      ${_asis.i > 0 ? `<button class="btn" onclick="_asis.i--; asisPintar()">Atrás</button>` : ""}
      <span style="flex:1"></span>
      ${k === "cv" ? `<button class="btn primary" onclick="asisFin()">Listo</button>`
        : `<button class="btn primary" id="as-ok" onclick="asisSiguiente()">Guardar y seguir</button>`}
    </div><p class="muted" style="font-size:12px;margin:10px 0 0">Paso ${_asis.i + 1} de ${n}</p>`);
  $("#modal-body input:not([type=file])")?.focus();
}
async function asisSiguiente() {
  const k = ASIS_PASOS[_asis.i], body = { paso: k };
  document.querySelectorAll("#modal-body input[id^=as-]:not([type=file])").forEach((el) => {
    const c = el.id.slice(3);
    body[c] = c === "areas" ? el.value.split(",").map((x) => x.trim()).filter(Boolean) : el.value.trim();
  });
  const btn = $("#as-ok"); btn.disabled = true;
  try { const pp = await api("/primeros-pasos", { method: "PUT", body }); _asis.d = pp.datos; _asis.i++; asisPintar(); }
  catch (e) { btn.disabled = false; $("#as-err").textContent = _errTxt(e); }
}
async function asisCv(f) {
  $("#as-cv").textContent = "Subiendo…";
  try { await api("/cvs/general/archivo", { method: "POST", body: { contenido: await leerPdf(f) } }); $("#as-cv").textContent = `Listo: ${f.name}`; }
  catch (e) { $("#as-cv").textContent = ""; $("#as-err").textContent = _errTxt(e); }
}
function asisFin() {
  $("#modal").close(); _asis = null;
  toast("Perfil guardado. Te falta conectar el correo y encender el piloto");
  refresh();
}

// ---------- Confirmar con contraseña y Seguridad y sesiones ----------
function pedirClave() {
  return new Promise((listo) => {
    const dlg = $("#reauth"), f = $("#reauth-f"), inp = $("#reauth-clave"), err = $("#reauth-err");
    inp.value = ""; err.textContent = "";
    const fin = (ok) => { f.onsubmit = null; $("#reauth-no").onclick = null; dlg.oncancel = null; dlg.close(); listo(ok); };
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      if (!inp.value) { err.textContent = "Escribe tu contraseña"; return; }
      $("#reauth-ok").disabled = true;
      try { await api("/auth/confirmar", { method: "POST", body: { clave: inp.value } }); fin(true); }
      catch (e) { err.textContent = _errTxt(e); inp.select(); }
      finally { $("#reauth-ok").disabled = false; }
    };
    $("#reauth-no").onclick = () => fin(false);
    dlg.oncancel = (ev) => { ev.preventDefault(); fin(false); };
    dlg.showModal(); inp.focus();
  });
}
async function misSesiones() {
  $("#me-menu").hidden = true;
  const ss = await modalCargando("lista", api("/auth/sesiones"));
  const otras = ss.filter((x) => !x.actual).length;
  modal(`<h3>Seguridad y sesiones</h3>
    <div class="s">Dónde está abierta tu cuenta. Si ves algo que no reconoces, ciérralo y cambia tu contraseña.</div>
    <div class="ses-l mt">${ss.map((x) => `<div class="ses">${ic("shield")}<div>
        <b>${esc(x.dispositivo)}</b>${x.actual ? ` <span class="chip ok">Este navegador</span>` : ""}
        <span class="muted">Último uso ${fmt(x.ultimo_uso)}${x.ip ? ` · ${esc(x.ip)}` : ""} · abierta el ${fmt(x.creada)}</span></div>
        ${x.actual ? "" : `<button class="btn sm" onclick="sesionCerrar(${x.id})">Cerrar</button>`}</div>`).join("")}</div>
    ${otras ? `<div class="acts mt"><button class="btn" onclick="sesionesOtras()">${ic("x")}Cerrar las otras ${otras}</button></div>` : ""}
    <h4 style="margin:22px 0 4px">Cambiar contraseña</h4>
    <div class="s">Al cambiarla se cierran todas tus otras sesiones.</div>
    <div class="pf-grid mt"><div class="field"><label for="cc-nueva">Contraseña nueva</label><input id="cc-nueva" type="password" autocomplete="new-password" minlength="10"></div>
      <div class="field"><label for="cc-nueva2">Repítela</label><input id="cc-nueva2" type="password" autocomplete="new-password"></div></div>
    <div id="cc-err" class="auth-err" role="alert"></div>
    <div class="acts"><button class="btn primary" id="cc-ok" onclick="cambiarClave()">Cambiar contraseña</button></div>`);
}
async function sesionCerrar(id) {
  try { await api(`/auth/sesiones/${id}`, { method: "DELETE" }); toast("Sesión cerrada"); misSesiones(); }
  catch (e) { if (e.message !== "Cancelado") toast(_errTxt(e)); }
}
async function sesionesOtras() {
  try { const r = await api("/auth/sesiones/cerrar-otras", { method: "POST" }); toast(`Cerré ${r.cerradas} ${r.cerradas === 1 ? "sesión" : "sesiones"}`); misSesiones(); }
  catch (e) { if (e.message !== "Cancelado") toast(_errTxt(e)); }
}
async function cambiarClave() {
  const a = $("#cc-nueva").value, b = $("#cc-nueva2").value, err = $("#cc-err");
  if (a.length < 10) return (err.textContent = "Usa al menos 10 caracteres");
  if (a !== b) return (err.textContent = "Las dos contraseñas no coinciden");
  $("#cc-ok").disabled = true;
  try { const r = await api("/auth/clave", { method: "POST", body: { nueva: a } });
    toast(r.cerradas ? `Contraseña cambiada. Cerré ${r.cerradas} ${r.cerradas === 1 ? "sesión" : "sesiones"} más` : "Contraseña cambiada"); misSesiones(); }
  catch (e) { $("#cc-ok").disabled = false; if (e.message !== "Cancelado") err.textContent = _errTxt(e); }
}

// ---------- Administrar cuentas (solo admin) ----------
async function administrar() {
  $("#me-menu").hidden = true;
  const r = await modalCargando("lista", api("/admin/usuarios"));
  modal(`<h3>Administrar cuentas</h3>
    <div class="s">Quién usa el programa. Desactivar una cuenta no borra sus datos: solo deja de poder entrar y el piloto deja de trabajar por ella.</div>
    <div class="ses-l mt">${r.usuarios.map((x) => `<div class="ses adm ${x.activo ? "" : "off"}">
      <span class="av">${esc(x.iniciales)}</span>
      <div><b>${esc(x.nombre)}</b> ${x.rol === "admin" ? `<span class="chip blue">Admin</span>` : ""} ${x.tu ? `<span class="chip ok">Tú</span>` : ""} ${x.activo ? "" : `<span class="chip warn">Desactivada</span>`}
        <span class="muted">${esc(x.correo)} · ${x.ultimo_ingreso ? `último ingreso ${fmt(x.ultimo_ingreso)}` : "nunca ha entrado"} · ${x.sesiones} ${x.sesiones === 1 ? "sesión abierta" : "sesiones abiertas"}</span>
        <span class="muted">IA hoy: ${x.uso_ia}${x.limite_ia === null ? " (sin límite, es tu clave)" : ` de <input class="adm-lim" type="number" min="0" max="10000" value="${x.limite_ia}" aria-label="Límite diario de IA de ${esc(x.nombre)}" onchange="admLimite(${x.id}, this.value)"> consultas`}</span></div>
      <div class="adm-acts">
        ${x.sesiones && !x.tu ? `<button class="btn sm" onclick="admCerrar(${x.id})">Cerrar sesiones</button>` : ""}
        ${x.tu ? "" : `<button class="btn sm" onclick="admActivo(${x.id}, ${!x.activo})">${x.activo ? "Desactivar" : "Activar"}</button>`}
      </div></div>`).join("")}</div>
    <div class="acts mt" style="align-items:center;gap:10px">
      <label class="muted" for="adm-lim-def" style="font-size:13px">Límite de IA para cuentas nuevas (consultas al día)</label>
      <input id="adm-lim-def" class="adm-lim" type="number" min="0" max="10000" value="${r.ia_limite_diario}" onchange="admLimiteDef(this.value)">
      <span style="flex:1"></span><button class="btn" onclick="invitar()">${ic("plus")}Invitar a alguien</button></div>`);
}
async function admAccion(fn, ok) {
  try { await fn(); if (ok) toast(ok); administrar(); }
  catch (e) { if (e.message !== "Cancelado") toast(_errTxt(e)); }
}
const admActivo = (id, activo) => admAccion(() => api(`/admin/usuarios/${id}`, { method: "PUT", body: { activo } }), activo ? "Cuenta activada" : "Cuenta desactivada");
const admLimite = (id, v) => admAccion(() => api(`/admin/usuarios/${id}`, { method: "PUT", body: { limite_ia: v === "" ? null : Number(v) } }), "Límite guardado");
const admCerrar = (id) => admAccion(() => api(`/admin/usuarios/${id}/cerrar-sesiones`, { method: "POST" }), "Sesiones cerradas");
const admLimiteDef = (v) => admAccion(() => api("/admin/ajustes", { method: "PUT", body: { ia_limite_diario: Number(v) } }), "Límite guardado");

function seccionInicial() {
  if (/^#correo-\d+$/.test(location.hash)) return "urgente";          // llegó desde un aviso: avisosArrancar abre el correo
  let s = "urgente"; try { s = location.hash.slice(1) || localStorage.getItem("tab") || "urgente"; } catch {}
  return loaders[s] ? s : "urgente";
}
// Si en este navegador había sesión, el panel se dibuja de una con su silueta en vez de una pantalla vacía
function anticiparPanel() {
  try { if (!localStorage.getItem("con-sesion")) return; } catch { return; }
  const name = seccionInicial();
  document.body.classList.remove("sin-sesion");
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === name));
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === (PADRE[name] || name)));
  const caja = document.getElementById(name);
  caja.innerHTML = silueta(name); caja.setAttribute("aria-busy", "true");
}
function entrarAlPanel(u) {
  _usuario = u; document.body.classList.remove("sin-sesion"); $("#auth").hidden = true; $("#portada").hidden = true;
  $("#me-ini").textContent = u.iniciales; $("#me-nombre").textContent = u.nombre; $("#me-correo").textContent = u.correo;
  $("#me-invitar").hidden = u.rol !== "admin"; $("#me-admin").hidden = u.rol !== "admin"; $("#me-sistema").hidden = u.rol !== "admin";
  try { localStorage.setItem("con-sesion", "1"); } catch {}
  if (_arrancado) return refresh();
  _arrancado = true;
  openTab(seccionInicial()); avisosArrancar();
  if (!window.DEMO_API) api("/primeros-pasos").then((pp) => {
    const llave = `asistente-visto-${u.id}`;
    if (!pp.pasos[0].hecho && !sessionStorage.getItem(llave)) { sessionStorage.setItem(llave, "1"); asistente("datos"); }
  }).catch(() => {});
  setInterval(() => { if (!document.querySelector("dialog[open]") && !document.querySelector(".asesor:not([hidden])")
    && !document.activeElement?.matches("input,textarea,select") && !document.querySelector("#preguntas.active .preg textarea")
    && !document.querySelector("#piloto.active #pil-save:not(:disabled)")) refresh(); }, 60000);
}
if (window.DEMO_API) entrarAlPanel({ nombre: "Modo de prueba", correo: "", iniciales: "AG", rol: "admin" });
else if (_tokenUrl) mostrarEntrada("restablecer");
else { anticiparPanel(); api("/auth/yo").then(entrarAlPanel)
  .catch((e) => (e.message.startsWith("401") ? (_codigoUrl ? mostrarEntrada() : mostrarPortada()) : toast("No pude conectar con el servidor: recarga la página"))); }


// ---------- Buzón de publicaciones (Instagram, Facebook, TikTok, WhatsApp, noticias…) ----------
let _buzonImg = null;
function buzon() {
  _buzonImg = null;
  modal(`<h3>Agregar publicación</h3>
    <div class="s">Lo que te mandan por WhatsApp, Instagram, Facebook o TikTok: pega el texto o el enlace, o sube el pantallazo
      (también puedes pegarlo con Ctrl+V). El programa saca las vacantes y, si traen enlace para postularse, el piloto las envía.
      ${_usuario?.buzon ? `También puedes reenviar el correo a <b>${esc(_usuario.buzon)}</b>.` : ""}</div>
    <textarea id="bz-texto" rows="6" style="width:100%;margin-top:12px" placeholder="Pega aquí el texto de la publicación o el enlace"></textarea>
    <div class="acts" style="margin-top:8px;align-items:center">
      <label class="btn sm">${ic("file")}Subir pantallazo<input type="file" accept="image/*" id="bz-img" hidden onchange="buzonArchivo(this.files[0])"></label>
      <span id="bz-img-nombre" class="muted" style="font-size:12.5px"></span></div>
    <div id="bz-res" style="margin-top:12px"></div>
    <div class="acts" style="margin-top:12px"><button class="btn primary" id="bz-ok" onclick="buzonEnviar()">${ic("sparkle")}Buscar vacantes en la publicación</button></div>
    <hr style="margin:18px 0;border:0;border-top:1px solid var(--line)">
    <h4 style="margin:0 0 4px">Cuentas que reviso cada día</h4>
    <div class="s">Cuentas de Instagram (@usuario o enlace) y páginas o grupos de Facebook (enlace), una por línea. Las reviso una vez al día
      con tu sesión (Conexiones → Instagram y Facebook) y leo también el texto de los afiches.</div>
    <textarea id="bz-cuentas" rows="4" style="width:100%;margin-top:8px" placeholder="@cuenta_de_practicas&#10;https://www.facebook.com/groups/..."></textarea>
    <div class="acts" style="margin-top:8px"><button class="btn sm" onclick="guardarCuentas()">${ic("check")}Guardar cuentas</button></div>`);
  api("/redes/cuentas").then((r) => { $("#bz-cuentas").value = (r.cuentas || []).join("\n"); }).catch(() => {});
  const ta = $("#bz-texto");
  ta.addEventListener("paste", (ev) => {
    const f = [...(ev.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
    if (f) { ev.preventDefault(); buzonArchivo(f.getAsFile()); }
  });
}
function buzonArchivo(f) {
  if (!f) return;
  const r = new FileReader();
  r.onload = () => { _buzonImg = r.result; $("#bz-img-nombre").textContent = `Pantallazo listo (${Math.round(f.size / 1024)} KB)`; };
  r.readAsDataURL(f);
}
async function buzonEnviar() {
  const texto = $("#bz-texto").value.trim();
  if (!texto && !_buzonImg) { toast("Pega un texto o un enlace, o sube un pantallazo"); return; }
  const b = $("#bz-ok"); b.disabled = true; b.textContent = "Leyendo la publicación…";
  try {
    const r = await api("/publicaciones", { method: "POST", body: { texto, imagen: _buzonImg } });
    const l = r.vacantes || [];
    $("#bz-res").innerHTML = l.length ? `<div class="list">${l.map((j) => `<div class="item"><div class="body">
        <div class="t">${esc(j.title)}</div><div class="s">${esc(j.company_name)}${j.location ? " · " + esc(j.location) : ""}</div>
        <div class="p">${j.ya_estaba ? "Ya estaba en tus vacantes." : j.filter_status === "descartada" ? `Descartada: ${esc(j.filter_reason || "")}`
          : j.ats_type === "publicacion" ? "No trae enlace para postularse: queda en Vacantes para que la revises."
          : "Entró a la cola: el piloto intenta enviarla."}</div></div></div>`).join("")}</div>`
      : empty("search", "No encontré vacantes en esa publicación", "Si sí trae una, pega también el texto completo.");
    b.textContent = "Listo"; refresh();
  } catch (e) { toast("No pude leer la publicación: " + e.message); b.disabled = false; b.textContent = "Buscar vacantes en la publicación"; }
}

async function guardarCuentas() {
  const cuentas = $("#bz-cuentas").value.split("\n").map((s) => s.trim()).filter(Boolean);
  const r = await api("/redes/cuentas", { method: "POST", body: { cuentas } });
  $("#bz-cuentas").value = r.cuentas.join("\n");
  toast(`Guardé ${r.cuentas.length} cuenta${r.cuentas.length === 1 ? "" : "s"}: las reviso en la búsqueda diaria`);
}

// ---------- Invitaciones (solo el administrador) ----------
async function invitar() {
  $("#me-menu").hidden = true;
  modal(`<h3>Invitar a alguien</h3>
    <div class="s">Cada código sirve para crear una sola cuenta y vence en 7 días. Esa persona tendrá sus propios datos: no ve los tuyos ni tú los suyos.</div>
    <div class="field"><label for="inv-nota">Para quién es (opcional)</label>
      <input id="inv-nota" maxlength="80" placeholder="Ej.: Laura, compañera de la U"></div>
    <button class="btn primary" id="inv-ok" onclick="invitarCrear()">${ic("plus")}Crear código</button>
    <div id="inv-nuevo"></div>
    <h4 class="inv-h">Invitaciones</h4><div id="inv-lista" class="muted">${skFilas(2)}</div>`);
  invitarLista();
}
async function invitarCrear() {
  const b = $("#inv-ok"); b.disabled = true;
  try {
    const r = await api("/auth/invitaciones", { method: "POST", body: { nota: $("#inv-nota").value.trim() } });
    const local = /^(127\.|localhost)/.test(location.hostname);
    const enlace = `${location.origin}/?invitacion=${encodeURIComponent(r.codigo)}`;
    $("#inv-nuevo").innerHTML = `<div class="inv-code"><div class="muted">Código (cópialo ahora: después no se vuelve a mostrar)</div>
      <b id="inv-cod">${esc(r.codigo)}</b>
      <div class="acts"><button class="btn sm" onclick="navigator.clipboard.writeText('${esc(r.codigo)}');toast('Código copiado')">Copiar código</button>
      ${local ? "" : `<button class="btn sm" onclick="navigator.clipboard.writeText('${esc(enlace)}');toast('Enlace copiado')">Copiar enlace</button>`}</div>
      ${local ? `<div class="muted">El programa corre solo en este PC: la persona podrá usar el código cuando esté en el servidor.</div>` : ""}</div>`;
    $("#inv-nota").value = ""; invitarLista();
  } catch (e) { toast("No pude crear el código: " + e.message); } finally { b.disabled = false; }
}
async function invitarLista() {
  const l = await api("/auth/invitaciones");
  const txt = { vigente: "Vigente", usada: "Usada", vencida: "Vencida" };
  $("#inv-lista").innerHTML = !l.length ? "Todavía no has invitado a nadie." : `<div class="list">${l.map((i) => `<div class="item"><div class="body">
      <div class="t">…${esc(i.pista)}${i.nota ? " · " + esc(i.nota) : ""}</div>
      <div class="s">${txt[i.estado]}${i.estado === "usada" ? ` por ${esc(i.usada_por)} el ${fmtDate(i.usada_en)}` : i.estado === "vigente" ? ` hasta el ${fmtDate(i.vence)}` : ""}</div></div>
      ${i.estado !== "usada" ? `<button class="btn sm ghost" onclick="invitarBorrar(${i.id})">Borrar</button>` : ""}</div>`).join("")}</div>`;
}
async function invitarBorrar(id) { await api(`/auth/invitaciones/${id}`, { method: "DELETE" }); invitarLista(); }
