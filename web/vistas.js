// ---------- Vistas con páginas y filtros (las usan todas las tablas y listas largas) ----------
// Cada vista guarda sus datos, su página, cuántas filas muestra, la búsqueda y los filtros.
const VISTAS = {};
const VCFG = {};
function vista(key, defaults = {}) {
  return (VISTAS[key] ||= { page: 1, size: 10, q: "", f: { ...defaults }, defaults: { ...defaults }, data: [] });
}
function limpiarVista(key) {
  const v = vista(key);
  v.q = ""; v.f = { ...v.defaults }; v.page = 1;
}
function filtrarVista(key) {
  const v = vista(key), cfg = VCFG[key];
  const q = v.q.trim().toLowerCase();
  let rows = filasSin(key, null);
  if (cfg.orden) rows = cfg.orden(rows, v);
  const pages = Math.max(1, Math.ceil(rows.length / v.size));
  v.page = Math.min(Math.max(1, v.page), pages);
  const from = (v.page - 1) * v.size;
  return { rows, pagina: rows.slice(from, from + v.size), total: rows.length, desde: rows.length ? from + 1 : 0,
    hasta: Math.min(from + v.size, rows.length), pages, todos: v.data.length };
}
// Filas que pasan la búsqueda y todos los filtros menos `excepto` (para contar cuántas tendría cada opción)
function filasSin(key, excepto) {
  const v = vista(key), cfg = VCFG[key];
  const q = v.q.trim().toLowerCase();
  return v.data.filter((it) => (!q || (cfg.buscar ? cfg.buscar(it) : "").toLowerCase().includes(q))
    && [...(cfg.filtros || []), ...(cfg.chips || [])].every((f) => f.k === excepto || !v.f[f.k] || String(f.valor(it)) === v.f[f.k]));
}
// Filtros rápidos en botones: tocar uno filtra, tocarlo otra vez lo quita
function chipsVista(key) {
  const v = vista(key), cfg = VCFG[key];
  if (!cfg.chips) return "";
  return `<div class="vchips">${cfg.chips.map((f) => {
    const cnt = {};
    filasSin(key, f.k).forEach((it) => { const x = String(f.valor(it)); cnt[x] = (cnt[x] || 0) + 1; });
    return `<div class="vchip-g" role="group" aria-label="${esc(f.label)}"><span class="vchip-l">${esc(f.label)}</span>
      ${f.opciones.map(([val, lab, icono, cls]) => {
        const on = v.f[f.k] === val, n = cnt[val] || 0;
        return `<button type="button" class="vchip ${cls || ""} ${on ? "on" : ""}" aria-pressed="${on}" ${!n && !on ? "disabled" : ""}
          title="${esc(f.ayuda ? f.ayuda(val) : lab)}"
          onclick="const f=vista('${key}').f;f['${f.k}']=f['${f.k}']==='${val}'?'':'${val}';vista('${key}').page=1;montarVista('${key}')">
          ${icono ? ic(icono, "sm") : ""}${esc(lab)}<span class="n">${n}</span></button>`; }).join("")}</div>`; }).join("")}</div>`;
}
// Barra de búsqueda + filtros. Cada opción muestra cuántos hay, para saber qué esperar antes de escoger.
function barraVista(key) {
  const v = vista(key), cfg = VCFG[key];
  const opciones = (f) => {
    const cnt = {};
    v.data.forEach((it) => { const x = String(f.valor(it)); cnt[x] = (cnt[x] || 0) + 1; });
    const lista = f.opciones || Object.keys(cnt).sort().map((x) => [x, f.etiqueta ? f.etiqueta(x) : x]);
    return lista.filter(([val]) => cnt[val]).map(([val, lab]) =>
      `<option value="${esc(val)}" ${v.f[f.k] === val ? "selected" : ""}>${esc(lab)} · ${cnt[val]}</option>`).join("");
  };
  return `<div class="toolbar vbar">
    ${cfg.buscar ? `<label class="search">${ic("search")}<input type="search" placeholder="${esc(cfg.placeholder || "Buscar")}"
      aria-label="${esc(cfg.placeholder || "Buscar")}" value="${esc(v.q)}"
      oninput="vista('${key}').q=this.value;vista('${key}').page=1;pintarVista('${key}')"></label>` : ""}
    ${(cfg.filtros || []).map((f) => `<label class="vf"><span>${esc(f.label)}</span>
      <select aria-label="${esc(f.label)}" title="${esc(f.ayuda || f.label)}"
        onchange="vista('${key}').f['${f.k}']=this.value;vista('${key}').page=1;pintarVista('${key}')">
        <option value="">${esc(f.todos || "Todos")}</option>${opciones(f)}</select></label>`).join("")}
    ${cfg.extra ? cfg.extra(v) : ""}
    <span class="grow"></span>
    <button class="btn ghost sm" id="vclear-${key}" onclick="limpiarVista('${key}');montarVista('${key}')">Quitar filtros</button>
  </div>${chipsVista(key)}`;
}
function paginador(key, r) {
  const v = vista(key);
  const b = (p, lab, dis, aria) => `<button class="btn sm ghost" ${dis ? "disabled" : ""} aria-label="${aria}"
    onclick="vista('${key}').page=${p};pintarVista('${key}');document.getElementById('v-${key}').scrollIntoView({block:'nearest'})">${lab}</button>`;
  return `<div class="pager">
    <span class="muted num">Mostrando <b>${r.desde}–${r.hasta}</b> de <b>${r.total}</b>${r.total !== r.todos ? ` (filtradas de ${r.todos})` : ""}</span>
    <span class="grow"></span>
    ${r.pages > 1 ? `${b(1, "«", v.page === 1, "Primera página")}${b(v.page - 1, "‹ Anterior", v.page === 1, "Página anterior")}
      <span class="num pg">Página ${v.page} de ${r.pages}</span>
      ${b(v.page + 1, "Siguiente ›", v.page === r.pages, "Página siguiente")}${b(r.pages, "»", v.page === r.pages, "Última página")}` : ""}
    <select aria-label="Filas por página" onchange="vista('${key}').size=+this.value;vista('${key}').page=1;pintarVista('${key}')">
      ${[10, 25, 50, 100].map((n) => `<option value="${n}" ${v.size === n ? "selected" : ""}>${n} por página</option>`).join("")}</select>
  </div>`;
}
// Pinta solo los resultados (la barra no se redibuja: no se pierde lo que estás escribiendo)
function pintarVista(key) {
  const v = vista(key), cfg = VCFG[key], el = document.getElementById(`v-${key}`);
  if (!el) return;
  const r = filtrarVista(key);
  const vacio = cfg.vacio || ["search", "No hay resultados", "Prueba con otros filtros."];
  el.innerHTML = (r.total ? `<div class="vbody ${v.size > 10 ? "scroll" : ""}">${cfg.render(r.pagina, r)}</div>`
    : empty(vacio[0], vacio[1], vacio[2])) + (r.total ? paginador(key, r) : "");
  const clear = document.getElementById(`vclear-${key}`);
  if (clear) clear.hidden = !(v.q || Object.keys(v.f).some((k) => (v.f[k] || "") !== (v.defaults[k] || "")));
  if (cfg.despues) cfg.despues(r);
}
// HTML completo de la vista: explicación + barra + resultados
function htmlVista(key) {
  const cfg = VCFG[key];
  return `${cfg.ayuda ? `<details class="vhelp"><summary>${ic("help", "sm")}¿Qué estoy viendo?</summary><div>${cfg.ayuda}</div></details>` : ""}
    ${barraVista(key)}<div id="v-${key}"></div>`;
}
function montarVista(key) {
  const box = document.getElementById(`vbox-${key}`);
  if (box) box.innerHTML = htmlVista(key);
  pintarVista(key);
}
