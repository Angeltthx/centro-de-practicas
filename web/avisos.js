// Notificaciones e instalación en el celular. La parte del servidor está en app/notificaciones.py y la que las recibe, en sw.js
const AVI = { reg: null, instalar: null, datos: null };
const avIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const avInstalada = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const avCelular = () => avIOS() || /android/i.test(navigator.userAgent);
const avSirve = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const avNombre = () => {
  const u = navigator.userAgent, nav = /edg\//i.test(u) ? "Edge" : /firefox/i.test(u) ? "Firefox" : /chrome/i.test(u) ? "Chrome" : /safari/i.test(u) ? "Safari" : "Navegador";
  const ap = /iphone/i.test(u) ? "iPhone" : avIOS() ? "iPad" : /android/i.test(u) ? "Celular Android" : /windows/i.test(u) ? "PC con Windows" : /mac/i.test(u) ? "Mac" : "Computador";
  return `${ap}, ${avInstalada() ? "app instalada" : nav}`;
};
addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); AVI.instalar = e; });
addEventListener("appinstalled", () => { AVI.instalar = null; });

function avisosIr(hash) {
  const c = /^#correo-(\d+)$/.exec(hash || "");
  if (c) { openTab("urgente"); verCorreo(+c[1]); } else if (hash) openTab(hash.slice(1));
}
async function avisosArrancar() {
  if (window.DEMO_API || !("serviceWorker" in navigator)) return;
  const c = location.hash; if (/^#correo-\d+$/.test(c)) { history.replaceState(null, "", "/"); verCorreo(+c.slice(8)); }
  try {
    AVI.reg = await navigator.serviceWorker.register("/sw.js");
    navigator.serviceWorker.addEventListener("message", (e) => { if (typeof e.data?.ir === "string") avisosIr(e.data.ir); });
    // si ya los tenía activados, se renueva la suscripción: el navegador la cambia de vez en cuando
    if (avSirve() && Notification.permission === "granted" && await AVI.reg.pushManager.getSubscription()) await avisosSuscribir();
  } catch {}
}
const avClave = (t) => Uint8Array.from(atob(t.replace(/-/g, "+").replace(/_/g, "/")), (x) => x.charCodeAt(0));
async function avisosSuscribir() {
  AVI.datos = await api("/notificaciones");
  const pm = (await navigator.serviceWorker.ready).pushManager, llave = avClave(AVI.datos.llave);
  let s = await pm.getSubscription();
  const igual = s && s.options.applicationServerKey && String(new Uint8Array(s.options.applicationServerKey)) === String(llave);
  if (s && !igual) { await s.unsubscribe(); s = null; }        // era de otra cuenta en este mismo aparato
  s ||= await pm.subscribe({ userVisibleOnly: true, applicationServerKey: llave });
  await api("/notificaciones/aparatos", { method: "POST", body: { suscripcion: s.toJSON(), nombre: avNombre() } });
  return s;
}
async function avisosApagarAqui() {
  try { const s = await (await navigator.serviceWorker?.getRegistration())?.pushManager?.getSubscription(); await s?.unsubscribe(); return s; } catch {}
}
async function avisosActivar(b) {
  if (b) b.disabled = true;
  try {
    if ((await Notification.requestPermission()) !== "granted") { toast("No diste el permiso, así que no puedo avisarte"); return misAvisos(); }
    AVI.reg ||= await navigator.serviceWorker.register("/sw.js");
    await avisosSuscribir();
    toast("Listo, te aviso en este aparato");
    if (_tab === "urgente") refresh();
  } catch (e) { toast("No pude activarlas: " + _errTxt(e).slice(0, 90)); }
  misAvisos();
}
async function avisosQuitar(id, esteEs) {
  try { if (esteEs) await avisosApagarAqui(); await api(`/notificaciones/aparatos/${id}`, { method: "DELETE" }); toast("Ese aparato ya no recibe avisos"); }
  catch (e) { toast(_errTxt(e)); }
  misAvisos();
}
async function avisosProbar(b) {
  b.disabled = true;
  try { await api("/notificaciones/probar", { method: "POST" }); toast("Enviada, debe llegarte en unos segundos"); }
  catch (e) { toast(_errTxt(e)); } finally { b.disabled = false; }
}
async function avisosInstalar() {
  const e = AVI.instalar; if (!e) return;
  AVI.instalar = null; e.prompt(); await e.userChoice; if ($("#modal").open) misAvisos();
}
async function avisosAjuste(cambio) {
  try { AVI.datos.ajustes = await api("/notificaciones/ajustes", { method: "PUT", body: cambio }); toast("Guardado"); }
  catch (e) { toast(_errTxt(e)); }
}
const AV_TIPOS = {
  entrevistas: "Cuando te citan, un día antes y una hora antes", pruebas: "Cuando llega, dos días antes, un día antes y el mismo día",
  respuestas: "Ofertas, documentos, disponibilidad y lo que te toque responder", posts: "Unas horas antes de que salga, si no lo has aprobado",
  pendientes: "Un portal desconectado o una pregunta que frena postulaciones", resumen: "Cuántas postulaciones salieron y qué te espera",
};
const avHora = (id, v) => `<select id="${id}" aria-label="Hora">${Array.from({ length: 24 }, (_, h) => `<option value="${h}" ${h === v ? "selected" : ""}>${h % 12 || 12}:00 ${h < 12 ? "a. m." : "p. m."}</option>`).join("")}</select>`;
// Qué falta para que lleguen a este aparato, en una frase y con el botón que toca
function avisosEstado(este) {
  const caja = (icono, tono, t, x, btn = "") => `<div class="av-estado ${tono}">${ic(icono)}<div><b>${t}</b><p>${x}</p>${btn}</div></div>`;
  if (!isSecureContext) return caja("alert", "", "Aquí no se pueden activar", "Las notificaciones necesitan una dirección segura (https). Funcionarán cuando el programa esté en el servidor.");
  if (avIOS() && !avInstalada()) return caja("plus", "", "Primero instala la app en tu iPhone", "En Safari toca <b>Compartir</b>, luego <b>Agregar a inicio</b>. Abre el Centro desde ese ícono y activa las notificaciones ahí.");
  if (!avSirve()) return caja("alert", "", "Este navegador no recibe notificaciones", "Ábrelo en Chrome, Edge, Firefox o Safari actualizado.");
  if (Notification.permission === "denied") return caja("alert", "", "Están bloqueadas en este navegador", "Toca el candado junto a la dirección, permite las notificaciones y vuelve a esta pantalla.");
  const inst = AVI.instalar && !avInstalada() ? `<button class="btn" onclick="avisosInstalar()">${ic("plus")}Instalar como app</button>` : "";
  if (este) return caja("check", "ok", "Activadas en este aparato", "Te llegan aunque el Centro esté cerrado.", `<div class="acts"><button class="btn" onclick="avisosProbar(this)">${ic("send")}Enviar una de prueba</button>${inst}</div>`);
  return caja("bell", "", "Actívalas en este aparato", "Te aviso de entrevistas, pruebas y respuestas aunque el Centro esté cerrado.", `<div class="acts"><button class="btn primary" onclick="avisosActivar(this)">${ic("bell")}Activar notificaciones</button>${inst}</div>`);
}
async function misAvisos() {
  $("#me-menu").hidden = true;
  const r = AVI.datos = await modalCargando("lista", api("/notificaciones")), a = r.ajustes;
  const s = avSirve() && await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription().catch(() => null);
  const este = s && Notification.permission === "granted" && r.aparatos.find((x) => x.endpoint === s.endpoint);
  modal(`<h3>Notificaciones</h3>${avisosEstado(este)}
    <h4 class="av-h">Qué te aviso</h4>
    <div class="av-tipos">${Object.entries(r.tipos).map(([k, n]) => `<label><span><b>${esc(n)}</b><small>${AV_TIPOS[k] || ""}</small></span>
      <input type="checkbox" class="av-sw" role="switch" ${a.tipos[k] ? "checked" : ""} onchange="avisosAjuste({tipos:{${k}:this.checked}})"></label>`).join("")}
      <label><span><b>No molestar de noche</b><small>Solo suena lo urgente. Lo demás te llega en la mañana</small></span>
      <input type="checkbox" class="av-sw" role="switch" ${a.silencio ? "checked" : ""} onchange="avisosAjuste({silencio:this.checked})"></label></div>
    <div class="av-horas"><div class="field"><label for="av-d">Silencio desde</label>${avHora("av-d", a.desde_h)}</div><div class="field"><label for="av-a">Hasta</label>${avHora("av-a", a.hasta_h)}</div>
      <div class="field"><label for="av-r">Resumen del día</label>${avHora("av-r", a.resumen_h)}</div></div>
    ${r.aparatos.length ? `<h4 class="av-h">Aparatos que reciben</h4><div class="ses-l">${r.aparatos.map((x) => `<div class="ses">${ic("bell")}<div><b>${esc(x.nombre)}</b>${x === este ? ` <span class="chip ok">Este</span>` : ""}
      <span class="muted">Desde el ${fmt(x.creado_at)}</span></div><button class="btn sm" onclick="avisosQuitar(${x.id}, ${x === este})">Quitar</button></div>`).join("")}</div>` : ""}
    ${r.recientes.length ? `<h4 class="av-h">Las últimas</h4><ul class="av-ult">${r.recientes.map((x) => `<li><b>${esc(x.titulo)}</b><span>${esc(x.texto)}</span><small>${fmt(x.creada_at)}</small></li>`).join("")}</ul>` : ""}`);
  for (const [id, k] of [["av-d", "desde_h"], ["av-a", "hasta_h"], ["av-r", "resumen_h"]]) $("#" + id).onchange = (e) => avisosAjuste({ [k]: +e.target.value });
}
// En el celular, Inicio invita a activarlas hasta que las active o diga que no
function avisosFranja() {
  let no = false; try { no = localStorage.getItem("avisos-no"); } catch {}
  const hechas = "Notification" in window && Notification.permission !== "default";
  if (no || hechas || !isSecureContext || !(avCelular() || avInstalada()) || (!avSirve() && !avIOS())) return "";
  return `<div class="av-franja">${ic("bell")}<div><b>Entérate al momento</b><p>Te aviso cuando te citen a entrevista o te manden una prueba.</p></div>
    <button class="btn sm primary" onclick="misAvisos()">Activar</button><button class="icon-btn" aria-label="Ahora no" onclick="avisosNo(this)">${ic("x")}</button></div>`;
}
function avisosNo(b) { try { localStorage.setItem("avisos-no", "1"); } catch {} b.closest(".av-franja").remove(); }
