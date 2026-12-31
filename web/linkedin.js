// ---------- Sección LinkedIn: una publicación a la vez y los temas que el programa encontró en internet ----------
const LI_NUM = { 3: "tres", 4: "cuatro" };
const liMay = (t) => t[0].toUpperCase() + t.slice(1);
const liUrl = (u) => (String(u || "").startsWith("https://") ? esc(u) : "");
const LI_SEM = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
const liF = (x) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
const liH = (s) => s.slice(11, 16);
const liCuando = (s) => `${DIAS[d(s).getDay()]} ${d(s).getDate()} de ${MESES[d(s).getMonth()]}, ${hora(s)}`;
const liPaso = (p) => d(p.cuando) <= new Date();
const d_ = (p) => new Date(p.cuando);
let LI = null, liSel = null, _liT = null;

// Día y hora de esta publicación. Escoger un día que ya tiene otra las cambia de puesto.
function liTurno(p) {
  const de = {}; LI.pendientes.forEach((x) => { if (x.id !== p.id) de[x.cuando.slice(0, 10)] = 1; });
  const hoy = new Date(), dias = Array.from({ length: 21 }, (_, i) => new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate() + i, 12));
  const mio = p.cuando.slice(0, 10);
  if (!dias.some((x) => liF(x) === mio)) dias.push(new Date(mio + "T12:00:00"));
  return `<div class="li-cuando"><label for="li-dia">Sale el</label>
    <select id="li-dia" onchange="liMover(${p.id})">${dias.map((x) => `<option value="${liF(x)}" ${liF(x) === mio ? "selected" : ""}>${DIAS[x.getDay()]} ${x.getDate()} de ${MESES[x.getMonth()]}${de[liF(x)] ? ", cambiar con la de ese día" : ""}</option>`).join("")}</select>
    <label for="li-hora">a las</label><input id="li-hora" type="time" value="${liH(p.cuando)}" onchange="liMover(${p.id})"></div>`;
}
// Español o inglés. `accion` lleva IDI donde va el idioma escogido
const liIdioma = (cual, accion, nombre, corto) => `<span class="li-idi" role="group" aria-label="${nombre}">${[["es", "Español"], ["en", "Inglés"]].map(([k, n]) =>
  `<button type="button" aria-pressed="${k === cual}" ${corto ? `aria-label="${n}" title="${n}"` : ""} onclick="${accion.replace("IDI", k)}">${corto ? k.toUpperCase() : n}</button>`).join("")}</span>`;
// Mientras cambia, el botón escogido queda marcado y girando
function liGira(b) { b.parentNode.querySelectorAll("button").forEach((x) => { x.disabled = true; x.setAttribute("aria-pressed", x === b); }); b.insertAdjacentHTML("afterbegin", `<span class="spin" aria-hidden="true"></span>`); }
async function liCambiaIdioma(id, idioma, b) {
  const p = LI.pendientes.find((x) => x.id === id); if (p.idioma === idioma) return;
  liGira(b);
  const r = await liPut(id, { idioma });
  if (r?.id) { if (p.estado === "aprobada" && r.estado === "borrador") toast("Léela y apruébala en este idioma para que salga"); Object.assign(p, r); }
  liPintar();
}
async function liTodo(idioma, b) {
  liGira(b);
  await liTry(() => api("/linkedin/idioma", { method: "PUT", body: { idioma } }), idioma === "en" ? "Todo quedó en inglés" : "Todo quedó en español");
  cargar("linkedin");
}
async function liAdorna(id, cambio, b) {
  b.disabled = true; b.innerHTML = `<span class="spin" aria-hidden="true"></span>Un momento…`;
  const r = await liPut(id, cambio);
  if (r?.id) Object.assign(LI.pendientes.find((x) => x.id === id), r);
  liPintar();
}
const liBotones = (p) => `<p class="li-conimg">${p.idea_id || p.imagen ? `<button class="btn sm" onclick="liAdorna(${p.id}, { imagen: ${!p.imagen} }, this)">${p.imagen ? `${ic("x")}Quitar la imagen` : `${ic("plus")}Agregar la imagen`}</button>` : ""}
    ${liPuedeCitar(p) ? `<button class="btn sm" onclick="liAdorna(${p.id}, { articulo: ${!p.articulo} }, this)">${p.articulo ? `${ic("x")}Quitar el enlace` : `${ic("plus")}Agregar el enlace`}</button>` : ""}</p>`;
const liPuedeCitar = (p) => liUrl(p.fuente_url) && !p.fuente_url.startsWith("https://news.google.com");
// Así sale en LinkedIn: el enlace al final del texto y la imagen grande. Con enlace y sin imagen sale como tarjeta
const liTarjeta = (p) => { const u = p.articulo ? liUrl(p.fuente_url) : "";
  if (p.imagen) return `${u ? `<p class="li-enl"><a href="${u}" target="_blank" rel="noopener">${esc(p.fuente_url)}</a></p>` : ""}<img class="li-foto" src="/api/linkedin/publicaciones/${p.id}/imagen?v=${p.idioma}${+p.articulo}" alt="Imagen de la publicación" loading="lazy">`;
  return u ? `<a class="li-art" href="${u}" target="_blank" rel="noopener"><span><b>${esc(p.fuente_titulo || p.tema)}</b><small>${esc(new URL(p.fuente_url).hostname.replace(/^www\./, ""))}</small></span></a>` : ""; };
function liPost(p) {
  const con = LI.conexion.ok, paso = liPaso(p), e = p.estado;
  const pie = e === "publicando" ? `<div class="li-listo"><span class="spin" aria-hidden="true"></span><b>Publicando en LinkedIn…</b></div>`
    : e === "revisar" ? `<div class="li-listo"><b>Salió en tu perfil?</b><button class="btn primary" onclick="liEstado(${p.id},'publicada')">Sí, salió</button><button class="btn" onclick="liEstado(${p.id},'borrador')">No salió</button></div>`
    : e === "aprobada" ? `<div class="li-listo">${ic("check")}<b>${con ? `Aprobada, sale sola el ${liCuando(p.cuando)}` : "Aprobada, pero falta el permiso para que salga sola"}</b>${con ? "" : `<button class="btn primary" onclick="liConectar()">Dar permiso</button>`}</div>
        <div class="acts">${con ? `<button class="btn" onclick="liYa(${p.id})">${ic("send")}Publicar ya</button>` : ""}<button class="btn" onclick="liEditar(${p.id})">Editar</button><button class="btn ghost" onclick="liEstado(${p.id},'borrador')">Quitar aprobación</button></div>`
    : `<div class="acts">${paso ? "" : `<button class="btn primary" onclick="liEstado(${p.id},'aprobada')">${ic("check")}Aprobar</button>`}
        ${con ? `<button class="btn ${paso ? "primary" : ""}" onclick="liYa(${p.id})">${ic("send")}Publicar ya</button>` : ""}
        <button class="btn" onclick="liEditar(${p.id})">Editar</button><button class="btn" onclick="liOtra(${p.id})">${ic("refresh")}Otra versión</button>
        <button class="btn ghost" onclick="liEstado(${p.id},'descartada')">Descartar</button></div>`;
  return `<article class="li-post"><p class="li-tema">Sobre ${liUrl(p.fuente_url) ? `<a href="${liUrl(p.fuente_url)}" target="_blank" rel="noopener" title="${esc(p.fuente_titulo)}">${esc(p.tema)}</a>` : esc(p.tema)}</p>${e === "borrador" || e === "aprobada" ? liIdioma(p.idioma || "es", `liCambiaIdioma(${p.id}, 'IDI', this)`, "Idioma de esta publicación") : ""}
    <div class="li-txt" ${p.idioma === "en" ? `lang="en"` : ""}>${esc(p.texto)}</div>${liTarjeta(p)}
    ${e === "borrador" || e === "aprobada" ? liBotones(p) : ""}
    ${p.aviso ? `<div class="li-aviso">${ic("alert", "sm")}<span>${esc(p.aviso)}</span></div>` : ""}
    ${e === "borrador" || e === "aprobada" ? liTurno(p) : ""}
    ${paso && e === "borrador" ? `<div class="li-aviso">${ic("clock", "sm")}<span>Ya pasó su hora. Escoge otra${con ? " o publícala ya" : ""}.</span></div>` : ""}${pie}</article>`;
}
const liIdea = (i) => `<div class="li-idea"><h3>${esc(i.titulo_es)}</h3>
    <p>${esc(i.por_que)}. ${liUrl(i.url) ? `<a href="${liUrl(i.url)}" target="_blank" rel="noopener">${esc(i.fuente)}</a>` : esc(i.fuente)}</p>
    <div class="acts"><button class="btn sm" onclick="liEscribir(${i.id}, this)">${ic("sparkle")}Escribir de esto</button><button class="btn sm ghost" onclick="liQuitar(${i.id})">No me interesa</button></div></div>`;

// ---------- Tu semana: qué sale cada día, en orden, y el horario de siempre ----------
// Los días se quedan quietos y lo que se mueve es la publicación. Lo que ya pasó o se está enviando no se ordena.
const liFilas = () => LI.pendientes.filter((p) => !liPaso(p) && (p.estado === "borrador" || p.estado === "aprobada")).map((p) => ({ c: p.cuando, p }))
  .concat((LI.huecos || []).map((c) => ({ c }))).sort((a, b) => (a.c < b.c ? -1 : 1));
function liFila({ c, p }, i, todas) {
  const f = d(c), dia = `${DIAS[f.getDay()]} ${f.getDate()}`;
  return `<li><time datetime="${c.slice(0, 16)}"><b>${liMay(DIAS_C[f.getDay()])} ${f.getDate()}</b>${hora(c)}</time>${!p ? `<p class="li-hueco">Libre</p>`
    : `<div class="li-carta ${p.id === liSel ? "on" : ""}" data-id="${p.id}"><span class="li-asa" title="Arrastra para cambiar el día" onpointerdown="liArrastra(event, ${i})">${ic("grip")}</span>
      <button class="li-ver" ${p.id === liSel ? `aria-current="true"` : ""} onclick="liVer(${p.id}, true)"><b>${esc(p.tema)}</b><span class="${p.estado === "aprobada" ? "li-ok" : "li-pend"}">${p.estado === "aprobada" ? "Aprobada" : "Falta aprobar"}<i>, en ${p.idioma === "en" ? "inglés" : "español"}</i></span></button>
      <span class="li-mueve"><button aria-label="Subir la del ${dia}" title="Que salga antes" ${i ? "" : "disabled"} onclick="liOrdena(${i}, ${i - 1}, 0)">${ic("sube")}</button><button aria-label="Bajar la del ${dia}" title="Que salga después" ${i < todas.length - 1 ? "" : "disabled"} onclick="liOrdena(${i}, ${i + 1}, 1)">${ic("baja")}</button></span></div>`}</li>`;
}
function liSemana(d) {
  const filas = liFilas(), corto = innerWidth <= 480, r0 = d.rutina[0].idioma || "es", fondo = d.rutina.find((r) => r.fondo);
  return `<div class="panel li-sem"><div class="panel-h"><h2>Tu semana</h2></div><div class="panel-b">
    ${filas.length ? `<p class="li-ayuda">Arrastra una publicación, o usa las flechas, para cambiar el día en que sale.</p><ol class="li-cola">${filas.map(liFila).join("")}</ol>` : ""}
    <h3>Horario de cada semana</h3>
    <div class="li-hor"><div class="li-cab" aria-hidden="true"><span>Día</span><span>Hora</span><span>Idioma</span><span>Enlace</span></div>${d.rutina.map((r, i) => { const n = LI_SEM[r.dia].toLowerCase(); return `<div>
      <select aria-label="Día, hoy ${n}" onchange="liRutina(${i}, { dia: +this.value })">${LI_SEM.map((x, k) => `<option value="${k}" ${k === r.dia ? "selected" : ""}>${corto ? x.slice(0, 3) : x}</option>`).join("")}</select>
      <input type="time" aria-label="Hora del ${n}" value="${r.hora}" onchange="liRutina(${i}, { hora: this.value })">
      ${liIdioma(r.idioma || "es", `liRutina(${i}, { idioma: 'IDI' }, this)`, `Idioma del ${n}`, true)}
      <input type="checkbox" aria-label="Con enlace al artículo el ${n}" title="Con enlace al artículo" ${r.articulo ? "checked" : ""} onchange="liRutina(${i}, { articulo: this.checked })"></div>`; }).join("")}</div>
    <div class="li-todo"><span>Todo en</span>${liIdioma(d.pendientes.concat(d.rutina).every((x) => (x.idioma || "es") === r0) ? r0 : "", "liTodo('IDI', this)", "Todo en el mismo idioma")}</div>
    <p class="li-ayuda">Lo que cambies aquí también cambia en lo que ya está escrito.${fondo ? ` La del ${LI_SEM[fondo.dia].toLowerCase()} es la idea de fondo.` : ""}</p></div></div>`;
}
// Pone la publicación `de` en el puesto `a` y las demás se corren. Cada puesto conserva su día y su hora
async function liOrdena(de, a, flecha) {
  const filas = liFilas(), ps = filas.map((f) => f.p), [x] = ps.splice(de, 1);
  ps.splice(a, 0, x);
  const body = ps.flatMap((p, i) => (p && p.cuando !== filas[i].c ? [{ id: p.id, cuando: filas[i].c }] : []));
  document.querySelectorAll(".li-mueve button").forEach((b) => { b.disabled = true; });
  if (body.length && await liTry(() => api("/linkedin/orden", { method: "PUT", body }))) toast(`Sale el ${liCuando(filas[a].c)}${x.estado === "borrador" ? ". Falta que la apruebes" : ""}`);
  await cargarLinkedin();
  if (flecha === undefined) return;
  const bs = [...document.querySelectorAll(`.li-carta[data-id="${x.id}"] .li-mueve button`)];
  (bs[flecha]?.disabled ? bs[1 - flecha] : bs[flecha])?.focus({ preventScroll: true });
}
function liArrastra(ev, de) {
  if (ev.button) return;
  ev.preventDefault(); clearTimeout(_liT);              // que no se repinte a mitad de camino
  const asa = ev.currentTarget, carta = asa.closest(".li-carta"), lis = [...asa.closest("ol").children], y0 = ev.clientY + scrollY;
  const medios = lis.map((l) => { const r = l.getBoundingClientRect(); return r.top + r.height / 2 + scrollY; });
  let a = de;
  asa.setPointerCapture(ev.pointerId); carta.classList.add("va");
  asa.onpointermove = (e) => {
    const dy = e.clientY + scrollY - y0, y = medios[de] + dy;
    carta.style.transform = `translateY(${dy}px)`;
    a = medios.reduce((m, v, i) => (Math.abs(v - y) < Math.abs(medios[m] - y) ? i : m), de);
    lis.forEach((l, i) => l.classList.toggle("aqui", i === a && i !== de));
  };
  const fin = (si) => {
    asa.onpointermove = asa.onpointerup = asa.onpointercancel = null;
    carta.classList.remove("va"); carta.style.transform = ""; lis.forEach((l) => l.classList.remove("aqui"));
    if (si && a !== de) liOrdena(de, a); else cargarLinkedin();
  };
  asa.onpointerup = () => fin(true); asa.onpointercancel = () => fin(false);
}

async function cargarLinkedin() {
  const [d] = await Promise.all([api("/linkedin"), loadResumen()]);
  LI = d;
  if (!d.pendientes.some((p) => p.id === liSel)) liSel = (d.pendientes.find((p) => p.estado === "borrador") || d.pendientes[0])?.id ?? null;
  liPintar();
  clearTimeout(_liT);
  if (d.preparando || d.personas.buscando || d.personas.nuevas.some((p) => p.estado === "siguiendo")) _liT = setTimeout(function otra() {
    if (_tab !== "linkedin") return;
    if ($("#modal").open) _liT = setTimeout(otra, 4000); else cargar("linkedin");
  }, 4000);
}
function liPintar() {
  const d = LI, p = d.pendientes.find((x) => x.id === liSel);
  const aviso = !d.ia ? `<div class="notice warn-n">${ic("alert")}<div><b>Falta conectar la IA.</b> Sin ella no puedo buscar temas ni escribir. Conéctala en <button class="enlace" onclick="verConexiones()">Conexiones</button>.</div></div>`
    : d.error && !d.preparando ? `<div class="notice warn-n">${ic("alert")}<div><b>La última búsqueda falló.</b> ${esc(d.error).slice(0, 160)}</div></div>` : "";
  const buscar = (cls) => (d.preparando ? `<button class="btn" disabled><span class="spin" aria-hidden="true"></span>Buscando y escribiendo…</button>`
    : `<button class="btn ${cls}" ${d.ia ? "" : "disabled"} onclick="liPreparar(this)">${ic("search")}Buscar temas ahora</button>`);
  $("#linkedin").innerHTML = `<div class="page-head"><div><h1>LinkedIn</h1>
      <div class="sub">Te escribo ${LI_NUM[d.rutina.length]} publicaciones por semana. Las que apruebes salen solas a su hora.</div></div>
    <div class="actions">${p || d.ideas.length ? buscar("") : ""}<button class="btn ghost" onclick="liAjustes()">${ic("gear")}Ajustes</button></div></div>${aviso}${liAvisoCon(d)}
    <div class="grid g-main"><div class="stack">
      <div class="panel">${p ? `<div class="li-dias" role="group" aria-label="Tus próximas publicaciones">${d.pendientes.map((x) => `<button aria-pressed="${x.id === liSel}" onclick="liVer(${x.id})">${liMay(DIAS[d_(x).getDay()])} ${d_(x).getDate()}<small>${hora(x.cuando)}, ${x.idioma === "en" ? "inglés" : "español"}</small>${x.estado === "aprobada" ? `${ic("check")}<span class="sr">aprobada</span>` : ""}</button>`).join("")}</div>${liPost(p)}`
        : `${empty("megafono", d.preparando ? "Estoy leyendo noticias de tu área" : "No hay publicaciones listas",
            d.preparando ? "Escojo lo más interesante y te lo escribo. Tardo cerca de un minuto." : "Busco qué está pasando en tu área y te dejo los borradores de la semana para leer.")}<div class="li-cta">${d.ideas.length ? "" : buscar("primary")}</div>`}</div>
      ${liGente(d)}
      ${d.publicadas.length ? `<div class="panel"><div class="panel-h"><h2>Ya publicadas <span class="count">${d.publicadas.length}</span></h2></div>
        <div class="list">${d.publicadas.map((x) => `<details class="li-hecha"><summary><b>${esc(x.tema)}</b><span class="muted">${fmtDate(x.publicada_at)}</span></summary><div class="li-txt">${esc(x.texto)}</div>${/^urn:li:[\w:]+$/.test(x.urn || "") ? `<a href="https://www.linkedin.com/feed/update/${x.urn}/" target="_blank" rel="noopener">Verla en LinkedIn</a>` : ""}</details>`).join("")}</div></div>` : ""}
    </div>
    <div class="stack">${liSemana(d)}
    <div class="panel"><div class="panel-h"><h2>Más temas que encontré</h2>${d.vigilado ? `<span class="muted meta">${hace(d.vigilado)}</span>` : ""}</div>
      ${d.ideas.length ? d.ideas.map(liIdea).join("") : empty("search", "Nada nuevo por ahora", "Reviso cada mañana a las 7.")}</div></div></div>`;
}

// ---------- A quién seguir: gente de su área, gente cercana y empresas, en tarjetas como las sugerencias de Instagram ----------
const LI_GRUPOS = {
  area: { titulo: "Gente de tu área", vacio: "Aquí te muestro gente de tus temas y personas que contratan." },
  cerca: { titulo: "Cerca de ti", vacio: "Aquí te muestro gente de tu universidad, tu carrera y tu ciudad." },
  empresa: { titulo: "Empresas", vacio: "Salen de las vacantes de LinkedIn que encuentro para ti. Aparecen con la próxima búsqueda de vacantes." },
};
const liCara = (p) => (p.foto ? `<img src="/api/linkedin/personas/${p.id}/foto" alt="" width="84" height="84" loading="lazy">`
  : `<span class="li-cara" aria-hidden="true">${esc(p.nombre.split(/\s+/).slice(0, 2).map((x) => [...x][0]).join("").toUpperCase())}</span>`);
const liPersona = (p) => `<li class="li-per ${p.grupo === "empresa" ? "li-emp" : ""}"><button class="li-x" aria-label="Quitar a ${esc(p.nombre)}" title="Quitar" onclick="liPerQuitar(${p.id})">${ic("x")}</button>
    ${liCara(p)}<b title="${esc(p.nombre)}">${esc(p.nombre)}</b>${p.grupo === "empresa" ? `<span class="li-cargo">${esc(p.por_que)}</span><p>${esc(p.cargo)}</p>` : `<span class="li-cargo">${esc(p.cargo)}</span><p>${esc(p.por_que)}</p>`}
    ${p.aviso ? `<p class="li-falla">${esc(p.aviso)}. <a href="${liUrl(p.url)}" target="_blank" rel="noopener">Ver su página</a></p>` : ""}
    ${p.estado === "siguiendo" ? `<button class="btn" disabled><span class="spin" aria-hidden="true"></span>Siguiendo…</button>`
      : `<button class="btn primary" onclick="liPerSeguir(${p.id})">Seguir</button>`}
    ${p.grupo === "empresa" ? "" : `<a class="enlace" href="${liUrl(p.url)}" target="_blank" rel="noopener" onclick="liPerInvitar(${p.id})">Invitar a conectar</a>`}</li>`;
const liGente = (d) => Object.keys(LI_GRUPOS).map((k) => liGrupo(d, k)).join("");
function liGrupo(d, k) {
  const g = d.personas, t = LI_GRUPOS[k], emp = k === "empresa";
  const nuevas = g.nuevas.filter((p) => p.grupo === k), ya = g.enviadas.filter((p) => p.grupo === k), n = nuevas.length;
  const buscar = emp ? "" : g.buscando ? `<button class="btn sm" disabled><span class="spin" aria-hidden="true"></span>Buscando…</button>`
    : n < 12 ? `<button class="btn sm" ${d.ia ? "" : "disabled"} onclick="liPerBuscar(this)">${ic("search")}Buscar más</button>` : "";
  const nota = (x) => `<p class="li-ayuda li-sin">${x}</p>`;
  return `<div class="panel li-gente" id="li-g-${k}"><div class="panel-h"><h2>${t.titulo}${n ? ` <span class="count">${n}</span>` : ""}</h2><div class="acts">${ya.length ? `<button class="btn sm ghost" onclick="liPerEnviadas('${k}')">Ya sigues (${ya.length})</button>` : ""}${buscar}</div></div>
    ${n ? `<ul class="li-fila" tabindex="0" aria-label="${t.titulo}">${nuevas.map(liPersona).join("")}</ul>`
      : nota(emp ? t.vacio : g.buscando ? "Estoy buscando. Tardo cerca de un minuto." : g.error ? `La última búsqueda falló. ${esc(g.error).slice(0, 140)}` : g.buscado ? "No hay más por ahora. Busco de nuevo cada mañana." : t.vacio)}
    ${!emp && g.espera && n < 12 && !g.buscando ? nota("Ya usé las búsquedas gratis de esta hora. Prueba Buscar más en un rato, o espera a mañana que busco solo.") : ""}
    ${k === "cerca" ? nota(`También puedes ver <a href="https://www.linkedin.com/mynetwork/grow/" target="_blank" rel="noopener">las que te recomienda LinkedIn</a>${g.universidad ? ` o <a href="https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(g.universidad)}" target="_blank" rel="noopener">más gente de ${esc(g.universidad)}</a>` : ""}.`) : ""}
    ${k === "area" && g.semana >= 20 ? nota(`Llevas ${g.semana} esta semana. Mejor sigue la otra, LinkedIn limita a quien manda muchas seguidas.`) : ""}</div>`;
}
const liPerPut = (id, estado) => liTry(() => api(`/linkedin/personas/${id}`, { method: "PUT", body: { estado } }));
// Saca la tarjeta de una vez y deja la fila donde estaba
async function liPerSacar(id, estado) {
  const p = LI.personas.nuevas.find((x) => x.id === id); if (!p) return;
  if (!(await liPerPut(id, estado))) return;
  const g = LI.personas, caja = `#li-g-${p.grupo}`, x = $(`${caja} .li-fila`)?.scrollLeft || 0;
  g.nuevas = g.nuevas.filter((q) => q.id !== id);
  if (estado === "enviada") { g.enviadas.unshift({ ...p, enviada_at: new Date().toISOString() }); if (p.grupo !== "empresa") g.semana++; }
  if (!$(caja)) return p;
  $(caja).outerHTML = liGrupo(LI, p.grupo);
  const f = $(`${caja} .li-fila`); if (f) { f.scrollLeft = x; f.focus({ preventScroll: true }); }
  return p;
}
// Seguir lo hace el programa con la sesión del usuario: aquí no se abre nada
async function liPerSeguir(id) {
  if (!(await liPerPut(id, "siguiendo"))) return;
  const p = LI.personas.nuevas.find((q) => q.id === id), k = p.grupo, caja = `#li-g-${k}`, x = $(`${caja} .li-fila`)?.scrollLeft || 0;
  Object.assign(p, { estado: "siguiendo", aviso: null });
  $(caja).outerHTML = liGrupo(LI, k); $(`${caja} .li-fila`).scrollLeft = x;
  clearTimeout(_liT);
  _liT = setTimeout(async function mira() {
    if (_tab !== "linkedin") return;
    const d = await api("/linkedin").catch(() => null), q = d?.personas.nuevas.find((y) => y.id === id);
    if (!d || q?.estado === "siguiendo") return void (_liT = setTimeout(mira, 3000));
    toast(q ? `No pude seguir a ${p.nombre}. ${q.aviso || ""}` : `Ya sigues a ${p.nombre}`);
    LI.personas = d.personas;
    for (const g of Object.keys(LI_GRUPOS)) {          // pudo darle a varios, de distintos grupos
      const c = `#li-g-${g}`, f = $(`${c} .li-fila`)?.scrollLeft || 0;
      if ($(c)) $(c).outerHTML = liGrupo(LI, g);
      if ($(`${c} .li-fila`)) $(`${c} .li-fila`).scrollLeft = f;
    }
    if (LI.personas.nuevas.some((y) => y.estado === "siguiendo")) liEsperar();
  }, 3000);
}
const liEsperar = () => { clearTimeout(_liT); _liT = setTimeout(() => { if (_tab === "linkedin") cargar("linkedin"); }, 4000); };
const liPerQuitar = (id) => liPerSacar(id, "quitada");
// La invitación la manda él en LinkedIn: aquí se abre su perfil con el mensaje ya copiado
function liPerInvitar(id) {
  const p = LI.personas.nuevas.find((x) => x.id === id);
  if (p?.mensaje) navigator.clipboard?.writeText(p.mensaje).then(() => toast("Copié un mensaje para la invitación, pégalo si quieres mandar nota"), () => {});
}
async function liPerBuscar(b) {
  b.disabled = true;
  if (await liTry(() => api("/linkedin/personas", { method: "POST" }), "Buscando personas")) setTimeout(() => cargar("linkedin"), 600); else b.disabled = false;
}
function liPerEnviadas(k) {
  modal(`<h3>Ya sigues</h3><div class="s">A quienes sigues desde aquí.</div>
    <ul class="li-env">${LI.personas.enviadas.filter((p) => p.grupo === k).map((p) => `<li class="${k === "empresa" ? "li-emp" : ""}">${liCara(p)}<div><a href="${liUrl(p.url)}" target="_blank" rel="noopener">${esc(p.nombre)}</a><span>${esc(p.cargo)}</span></div></li>`).join("")}</ul>`);
}

function liVer(id, semana) {
  liSel = id; liPintar(); $(semana ? ".li-ver[aria-current]" : `.li-dias [aria-pressed="true"]`)?.focus({ preventScroll: true });
  if (semana && $(".li-dias").getBoundingClientRect().top < 0) $(".li-dias").scrollIntoView({ block: "center" });
}

const liTry = async (fn, ok) => { try { const r = await fn(); if (ok) toast(ok); return r ?? true; } catch (e) { toast(_errTxt(e).slice(0, 140)); return null; } };
async function liPreparar(btn) {
  btn.disabled = true;
  if (await liTry(() => api("/linkedin/preparar", { method: "POST" }), "Buscando temas de tu área")) setTimeout(() => cargar("linkedin"), 600);
  else btn.disabled = false;
}
async function liEscribir(id, btn) {
  const antes = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin" aria-hidden="true"></span>Escribiendo…`;
  const p = await liTry(() => api(`/linkedin/ideas/${id}/escribir`, { method: "POST" }));
  if (p) { if (p.id) { liSel = p.id; toast(`Lista para el ${liCuando(p.cuando)}`); } await cargar("linkedin"); scrollTo({ top: 0 }); } else { btn.disabled = false; btn.innerHTML = antes; }
}
async function liQuitar(id) { if (await liTry(() => api(`/linkedin/ideas/${id}`, { method: "DELETE" }))) cargar("linkedin"); }
const LI_DICE = { aprobada: "Aprobada", publicada: "Listo, quedó en tus publicadas", descartada: "Descartada", borrador: "Volvió a borrador" };
const liPut = (id, body, ok) => liTry(() => api(`/linkedin/publicaciones/${id}`, { method: "PUT", body }), ok);
async function liEstado(id, estado) {
  if (!(await liPut(id, { estado }, LI_DICE[estado]))) return;
  if (estado === "aprobada" || estado === "descartada") liSel = LI.pendientes.find((p) => p.id !== id && p.estado === "borrador")?.id ?? id;
  await cargar("linkedin");
  if (estado === "aprobada" && !LI.conexion.ok) liConectar();
}
async function liMover(id) {
  const f = $("#li-dia").value, h = $("#li-hora").value;
  if (!h) return;
  const p = LI.pendientes.find((x) => x.id === id);
  if (`${f}T${h}` === p.cuando.slice(0, 16)) return;
  await liPut(id, { cuando: `${f}T${h}` }, "Fecha cambiada");
  cargar("linkedin");
}
async function liRutina(i, cambio, b) {
  if (cambio.idioma && cambio.idioma === LI.rutina[i].idioma) return;
  if (b) liGira(b);
  const r = LI.rutina.map((x) => ({ ...x }));
  if (cambio.hora === "") return;
  const otro = r.findIndex((x, k) => k !== i && x.dia === cambio.dia);      // escoger un día ocupado los intercambia
  if (otro >= 0) r[otro].dia = r[i].dia;
  Object.assign(r[i], cambio);
  await liTry(() => api("/linkedin/rutina", { method: "PUT", body: r }), "dia" in cambio || "hora" in cambio ? "Rutina guardada, moví tus publicaciones a esos días" : "Guardado");
  cargar("linkedin");
}
async function liYa(id) {
  modal(`<h3>Publicar ahora</h3><div class="s">Sale de una en tu perfil de LinkedIn, visible para todos.</div>
    <div class="acts li-pie"><button class="btn primary" onclick="liYaSi(${id}, this)">${ic("send")}Sí, publicar</button><button class="btn ghost" onclick="$('#modal').close()">Cancelar</button></div>`);
}
async function liYaSi(id, b) {
  b.disabled = true; b.innerHTML = `<span class="spin" aria-hidden="true"></span>Publicando…`;
  const p = await liTry(() => api(`/linkedin/publicaciones/${id}/publicar`, { method: "POST" }));
  $("#modal").close();
  if (p) toast(p.estado === "publicada" ? "Publicada en LinkedIn" : p.aviso || "No se publicó");
  cargar("linkedin");
}

// ---------- Conexión oficial para publicar ----------
function liAvisoCon(d) {
  const c = d.conexion;
  if (c.ok && c.dias > 7) return "";
  const t = c.ok ? ["El permiso de LinkedIn vence pronto", `Te quedan ${c.dias} días. Se renueva con un clic.`, "Renovar"]
    : c.app ? ["El permiso de LinkedIn venció", "Lo aprobado espera hasta que lo renueves.", "Renovar"]
    : ["Falta el permiso para publicar por ti", "Tu cuenta de LinkedIn sí está conectada, pero esa sesión solo sirve para buscar vacantes y postularte. Publicar lleva un permiso aparte, que das una vez.", "Dar permiso"];
  return `<div class="li-con"><div><b>${t[0]}</b><span>${t[1]}</span></div><button class="btn primary" onclick="${c.app ? "liPermiso()" : "liConectar()"}">${ic("link")}${t[2]}</button></div>`;
}
async function liConectar() {
  const c = await liTry(() => api("/linkedin/conexion")); if (!c) return;
  modal(`<h3>Permiso para publicar</h3><div class="s">Es aparte de la sesión con la que me postulo. Es la vía oficial de LinkedIn: tú creas una aplicación a tu nombre y le das permiso de publicar.</div>
    <ol class="li-pasos">
      <li>Abre <a href="https://www.linkedin.com/developers/apps/new" target="_blank" rel="noopener">crear aplicación</a>. Ponle un nombre, por ejemplo Mis publicaciones. En <b>LinkedIn Page</b> va una página tuya, no la dirección del paso 3. Si no tienes, <a href="https://www.linkedin.com/company/setup/new/" target="_blank" rel="noopener">créala gratis</a> con cualquier nombre y luego búscala ahí. No uses la de una empresa ajena: no se puede cambiar después. De logo puedes usar <a href="/static/apple-touch-icon.png" download="logo.png">esta imagen</a>.</li>
      <li>Si en <b>Settings</b> sale Verify, úsalo para confirmar que la página es tuya. Después, en <b>Products</b> agrega <b>Share on LinkedIn</b> y <b>Sign In with LinkedIn using OpenID Connect</b>.</li>
      <li>En la pestaña <b>Auth</b>, en Authorized redirect URLs, agrega esta dirección:
        <div class="li-copia"><input id="li-reg" readonly aria-label="Dirección de regreso" value="${esc(c.regreso)}" onclick="this.select()"><button class="btn" type="button" onclick="liCopiaReg()">${ic("copy")}Copiar</button></div></li>
      <li>De esa misma pestaña copia estos dos datos:</li></ol>
    <form onsubmit="event.preventDefault();liPermiso(this)"><div class="row2"><div class="field"><label for="li-id">Client ID</label><input id="li-id" name="id" required autocomplete="off"></div>
      <div class="field"><label for="li-se">Client Secret</label><input id="li-se" name="secreto" type="password" required autocomplete="off"></div></div>
      <div class="acts"><button class="btn primary">${ic("link")}Continuar en LinkedIn</button><button type="button" class="btn ghost" onclick="$('#modal').close()">Después</button></div></form>
    <p class="muted" style="font-size:12px;margin:10px 0 0">Se guardan en el baúl de contraseñas de este computador.</p>`);
}
async function liCopiaReg() { try { await navigator.clipboard.writeText($("#li-reg").value); toast("Copiada"); } catch { $("#li-reg").select(); } }
async function liPermiso(form) {
  const r = await liTry(() => api("/linkedin/conexion", { method: "POST", body: form ? Object.fromEntries(new FormData(form)) : {} }));
  if (r?.url?.startsWith("https://www.linkedin.com/")) location.href = r.url;
}
// Regreso de LinkedIn: dice cómo salió y limpia la dirección
(() => {
  const q = new URLSearchParams(location.search), r = q.get("linkedin"); if (!r) return;
  q.delete("linkedin"); history.replaceState(null, "", location.pathname + (q.size ? `?${q}` : "") + "#linkedin");
  const dice = { ok: "Permiso listo: lo que apruebes sale solo", cancelado: "No diste el permiso en LinkedIn", producto: "Falta agregar Share on LinkedIn en la pestaña Products",
    error: "No pude conectar: revisa el Client Secret y la dirección de regreso" }[r];
  if (dice) addEventListener("load", () => setTimeout(() => toast(dice), 900));
})();
function liEditar(id) {
  const p = LI.pendientes.find((x) => x.id === id);
  modal(`<h3>Editar</h3><div class="s">De lo que cambies aprendo para las próximas.</div>
    <textarea id="li-ed" class="li-ed" rows="14" maxlength="3000" aria-label="Texto de la publicación">${esc(p.texto)}</textarea>
    <div class="acts li-pie"><button class="btn primary" onclick="liGuardar(${id})">${ic("check")}Guardar</button><button class="btn ghost" onclick="$('#modal').close()">Cancelar</button></div>`);
  $("#li-ed").focus();
}
async function liGuardar(id) {
  if (await liTry(() => api(`/linkedin/publicaciones/${id}`, { method: "PUT", body: { texto: $("#li-ed").value } }), "Guardada")) { $("#modal").close(); cargar("linkedin"); }
}
function liOtra(id) {
  modal(`<h3>Otra versión</h3><div class="s">Dime qué quieres distinto o déjalo vacío.</div>
    <form onsubmit="event.preventDefault();liOtraVa(${id}, this)"><textarea id="li-ins" rows="3" maxlength="500" style="margin-top:12px" aria-label="Qué quieres distinto" placeholder="Más corta, menos técnica, con otra opinión…"></textarea>
    <div class="acts li-pie"><button class="btn primary">${ic("refresh")}Escribir otra versión</button><button type="button" class="btn ghost" onclick="$('#modal').close()">Cancelar</button></div></form>`);
  $("#li-ins").focus();
}
async function liOtraVa(id, form) {
  const b = form.querySelector("button"); b.disabled = true; b.innerHTML = `<span class="spin" aria-hidden="true"></span>Escribiendo…`;
  const r = await liTry(() => api(`/linkedin/publicaciones/${id}/otra`, { method: "POST", body: { instruccion: $("#li-ins").value } }), "Lista la nueva versión");
  if (r) { if (form.isConnected) $("#modal").close(); cargar("linkedin"); } else { b.disabled = false; b.innerHTML = `${ic("refresh")}Intentar de nuevo`; }
}

// Ajustes: en una ventana aparte, casi nunca hacen falta
function liAjustes() {
  const a = LI.ajustes, d = LI, temas = [...new Set([...a.opciones, ...a.temas])];
  modal(`<h3>Ajustes de LinkedIn</h3><div class="li-aj"><h4>Temas que busco</h4>
    <div class="li-temas" role="group" aria-label="Temas que busco">${temas.map((t) => `<button aria-pressed="${a.temas.includes(t)}" data-tema="${esc(t)}" onclick="liTema(this.dataset.tema)">${ic(a.temas.includes(t) ? "check" : "plus")}${esc(t)}</button>`).join("")}</div>
    <form class="li-nuevo" onsubmit="event.preventDefault();liTemaNuevo(this)"><input name="t" maxlength="60" aria-label="Agregar otro tema" placeholder="Agregar otro tema"><button class="btn">Agregar</button></form>
    <div class="field"><label for="li-nunca">Nunca mencionar (separado por comas)</label><input id="li-nunca" value="${esc(a.nunca.join(", "))}" onchange="liAjuste({ nunca: this.value.split(',') })"></div>
    ${d.conexion.app ? `<h4>Publicar en LinkedIn</h4><p class="li-ayuda">${d.conexion.ok ? `Conectado${d.conexion.nombre ? ` como ${esc(d.conexion.nombre)}` : ""}, quedan ${d.conexion.dias} días de permiso.` : "Sin permiso."} <button class="enlace" onclick="liConectar()">Volver a configurar</button></p>` : ""}
    <h4>Tu perfil de LinkedIn (opcional)</h4>
    <p class="li-ayuda">${d.perfil ? `Leído ${hace(d.perfil.leido)}, con ${d.perfil.publicaciones} publicaciones tuyas para copiar cómo escribes.`
      : `Si ya has publicado antes, puedo copiar tu forma de escribir. Pide <a href="https://www.linkedin.com/mypreferences/d/download-my-data" target="_blank" rel="noopener">una copia de tus datos</a> en LinkedIn y sube el archivo cuando te llegue. No abro tus mensajes ni tus contactos.`}</p>
    <label class="btn li-subir" tabindex="0" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();this.querySelector('input').click()}">${ic("file")}${d.perfil ? "Subir uno más reciente" : "Subir el archivo .zip"}<input type="file" accept=".zip" hidden onchange="liSubir(this)"></label></div>`);
}
async function liAjuste(cambio) {
  if (await liTry(() => api("/linkedin/ajustes", { method: "PUT", body: cambio }), "Guardado")) { await cargar("linkedin"); if ($("#modal").open && $("#modal-body .li-aj")) liAjustes(); }
}
function liTema(t) {
  const on = LI.ajustes.temas;
  if (on.includes(t) && on.length === 1) return toast("Deja al menos un tema");
  if (!on.includes(t) && on.length >= 6) return toast("Máximo 6 temas: quita uno primero");
  liAjuste({ temas: on.includes(t) ? on.filter((x) => x !== t) : [...on, t] });
}
function liTemaNuevo(f) { const t = f.t.value.trim(); if (t && !LI.ajustes.temas.includes(t)) liTema(t); }
function liSubir(input) {
  const f = input.files[0]; if (!f) return;
  if (f.size > 30 * 1024 * 1024) return toast("El archivo pesa más de 30 MB");
  const r = new FileReader();
  r.onload = async () => { if (await liTry(() => api("/linkedin/perfil", { method: "POST", body: { contenido: String(r.result).split(",")[1] || "" } }), "Listo, ya leí tu perfil")) { await cargar("linkedin"); liAjustes(); } };
  r.readAsDataURL(f);
}
