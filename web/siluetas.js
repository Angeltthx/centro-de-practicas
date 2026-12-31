// ---------- Siluetas (skeleton) mientras cargan los datos ----------
// Usan las mismas clases que la pantalla real, para que al llegar los datos nada salte de lugar.
const sk = (w = "100%", h = 12, cls = "") => `<span class="sk ${cls}" style="width:${typeof w === "number" ? w + "px" : w};height:${h}px"></span>`;
const skVeces = (n, fn) => Array.from({ length: n }, (_, i) => fn(i)).join("");
const SK_ANCHOS = ["46%", "62%", "38%", "54%", "70%", "42%"];
const skAncho = (i) => SK_ANCHOS[i % SK_ANCHOS.length];

const skCabeza = (botones = [], volver = false) => `<div class="page-head"><div>${volver ? `<div class="sk-volver">${sk(70, 13)}</div>` : ""}
    <div class="sk-h1">${sk(190, 24)}</div><div class="sub sk-sub">${sk(280, 13)}</div></div>
    <div class="actions">${botones.map((w) => sk(w, 34, "bt")).join("")}</div></div>`;
const skTitulo = (w = 130) => `<div class="panel-h">${sk(w, 16)}${sk(64, 12)}</div>`;
const skItem = (i, marca = 36) => `<div class="item">${sk(marca, marca, "bl")}<div class="body">
    ${sk(skAncho(i), 15)}<div class="s">${sk(skAncho(i + 2), 11)}</div><div class="p">${sk(skAncho(i + 4), 12)}</div>
    <div class="acts">${sk(84, 30, "bt")}${sk(98, 30, "bt")}</div></div><div class="tags">${sk(78, 22, "bt")}</div></div>`;
const skFilas = (n) => skVeces(n, (i) => `<div class="sk-fila">${sk(36, 36, "bl")}<div>${sk(skAncho(i), 14)}${sk(skAncho(i + 2), 11)}</div>${sk(72, 22, "bt")}</div>`);
const skBarra = (n = 3) => `<div class="toolbar">${sk(240, 34, "bt")}${skVeces(n, () => sk(150, 34, "bt"))}</div>`;
const skLista = (n, marca) => `<div class="panel">${skBarra()}<div class="list">${skVeces(n, (i) => skItem(i, marca))}</div></div>`;
const skTabla = (n) => `<div class="panel">${skBarra()}<div class="sk-tabla">${skFilas(n)}</div></div>`;
const skSemana = () => `<div class="week"><div></div>${skVeces(7, () => `<div class="day sk-dia">${sk(22, 26)}</div>`)}</div>`;
const skBarras = () => `<div class="bars">${[34, 52, 44, 78, 60, 92, 70].map((h) => `<div class="bar">${sk("100%", h * 1.5)}</div>`).join("")}</div>`;
const skMedidas = (n) => `<div class="funnel">${skVeces(n, (i) => `<div class="fr">${sk(64, 12)}${sk("100%", 9)}${sk(18, 12)}</div>`)}</div>`;

const SILUETA = {
  urgente: () => `${skCabeza([140, 150, 146])}
    <div class="kpis">${skVeces(4, () => `<div class="kpi sk-kpi">${sk(120, 13)}<div class="k-v">${sk(56, 36)}</div><div class="k-f">${sk("70%", 12)}</div></div>`)}</div>
    <div class="grid g-main home"><div class="stack"><div class="panel o1">${skTitulo(110)}<div class="list">${skVeces(4, (i) => skItem(i))}</div></div></div>
      <div class="stack"><div class="panel o2">${skTitulo(130)}<div class="panel-b">${skSemana()}</div></div>
        <div class="panel o5">${skTitulo(110)}<div class="panel-b">${skVeces(8, (i) => `<div class="sk-con">${sk(24, 24, "bl")}${sk(skAncho(i), 13)}</div>`)}</div></div></div></div>`,
  agenda: () => `${skCabeza([140], true)}<div class="panel"><div class="list">${skVeces(4, (i) => skItem(i, 42))}</div></div>`,
  cola: () => `${skCabeza([170, 130])}
    <div class="panel franja"><div>${sk(240, 17)}<div class="fr-s">${sk("80%", 12)}</div></div><div>${sk(140, 16)}<div class="fr-s">${sk("100%", 8)}</div></div>
      <div class="acts">${sk(160, 34, "bt")}${sk(110, 34, "bt")}${sk(130, 34, "bt")}</div></div>${skLista(5, 42)}`,
  postulaciones: () => `${skCabeza([152, 150])}${skTabla(8)}
    <div class="grid g-main mt"><div class="panel">${skTitulo(170)}<div class="panel-b">${skBarras()}</div></div>
      <div class="panel">${skTitulo(90)}<div class="panel-b">${skMedidas(6)}</div></div></div>`,
  bandeja: () => `${skCabeza([140])}${skLista(6)}`,
  linkedin: () => `${skCabeza([110])}<div class="grid g-main"><div class="stack"><div class="panel"><div class="li-dias">${skVeces(3, () => sk("33%", 46, "bt"))}</div>
      <div class="li-post">${sk(260, 13)}<div class="li-txt">${["94%", "88%", "52%", "0", "91%", "70%", "0", "64%"].map((w) => sk(w, 13)).join("")}</div>${sk(200, 34, "bt")}</div></div><div class="panel li-gente">${skTitulo(170)}<div class="li-fila" style="overflow:hidden">${skVeces(4, () => `<div class="li-per">${sk(84, 84, "sk-r")}<b>${sk(110, 14)}</b>${sk(130, 11)}<p>${sk(140, 11)}</p>${sk("100%", 34, "bt")}</div>`)}</div></div></div>
    <div class="stack"><div class="panel">${skTitulo(90)}<div class="panel-b">${skVeces(3, () => `<div class="sk-campo">${sk("100%", 34, "bt")}</div>`)}</div></div><div class="panel">${skTitulo(160)}${skVeces(3, (i) => `<div class="li-idea">${sk(skAncho(i), 14)}<p>${sk(skAncho(i + 2), 11)}</p><div class="acts">${sk(130, 30, "bt")}</div></div>`)}</div></div></div>`,
  preguntas: () => `${skCabeza([], true)}<div class="panel"><div class="list">${skVeces(4, (i) => skItem(i))}</div></div>`,
  piloto: () => `${skCabeza([160], true)}<div class="grid g-main"><div class="stack">
      <div class="panel">${skTitulo(130)}<div class="panel-b">${sk("55%", 22)}<div class="fr-s">${sk("80%", 12)}</div><div class="mt">${sk(150, 30)}</div><div class="fr-s">${sk("100%", 8)}</div></div></div>
      <div class="panel">${skTitulo(120)}<div class="sk-tabla">${skFilas(4)}</div></div></div>
    <div class="panel">${skTitulo(80)}<div class="panel-b">${skVeces(5, (i) => `<div class="sk-campo">${sk(skAncho(i), 13)}${sk("100%", 34, "bt")}</div>`)}</div></div></div>`,
  sistema: () => `${skCabeza()}${skTabla(6)}<div class="grid g-main mt">${skTabla(5)}<div class="panel">${skTitulo(150)}<div class="panel-b">${skMedidas(5)}</div></div></div>`,
  perfil: () => `<div class="page-head"><div class="pf-who">${sk(52, 52, "bl")}<div>${sk(220, 26)}<div class="sub">${sk(280, 13)}</div></div></div></div>
    ${skVeces(3, () => `<div class="panel mt">${skTitulo(150)}<div class="panel-b"><div class="pf-grid">${skVeces(6, (i) => `<div class="sk-campo">${sk(skAncho(i), 12)}${sk("100%", 34, "bt")}</div>`)}</div></div></div>`)}`,
};
const skCaja = (html) => `<div class="sk-caja" role="status"><span class="sr">Cargando…</span><div aria-hidden="true">${html}</div></div>`;
const silueta = (name) => skCaja((SILUETA[name] || SILUETA.bandeja)());

// Ventanas que esperan datos
const SK_MODAL = {
  conexiones: () => `${sk(140, 20)}<div class="s">${sk("85%", 12)}</div><div class="con-list">${skFilas(7)}</div>`,
  correo: () => `${sk("70%", 20)}<div class="s">${sk("45%", 12)}</div><div class="sk-texto">${["96%", "88%", "93%", "60%", "0", "91%", "84%", "38%"].map((w) => sk(w, 12)).join("")}</div>${sk(210, 34, "bt")}`,
  carta: () => `${sk("60%", 20)}<div class="s">${sk("35%", 12)}</div><div class="sk-texto">${sk(60, 14)}${sk("100%", 170, "bl")}${sk(110, 30, "bt")}${sk("100%", 12)}${sk("90%", 12)}${sk("94%", 12)}</div>`,
  lista: () => `${sk(210, 20)}<div class="s">${sk("85%", 12)}</div><div class="mt">${skFilas(3)}</div>`,
};
const skModal = (forma) => skCaja(SK_MODAL[forma]());
