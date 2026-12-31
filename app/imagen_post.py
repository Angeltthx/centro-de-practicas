"""La imagen propia de una publicación, para cuando el artículo no trae una que se pueda usar: un dibujo hecho por el programa,
distinto en cada tema, con de qué trata en letra grande. Se dibuja en el navegador que ya usa el resto del programa."""
import base64
import html

from app.config import ROOT

ANCHO, ALTO = 1200, 900
# fondo, letra, colores del dibujo
PALETAS = [("#0c1530", "#f4f7ff", ["#5b8cff", "#8fd3ff", "#ffb84d"]), ("#10261f", "#f2fbf3", ["#3ddc97", "#d6f26b", "#1f8a70"]),
           ("#2a1030", "#fff4f1", ["#ff6f61", "#ffb199", "#9b5de5"]), ("#f3ede1", "#1b1d2a", ["#e4572e", "#1b1d2a", "#2e86ab"]),
           ("#e6eefc", "#0f1b3d", ["#2456e6", "#0f1b3d", "#ff7a59"])]
DIBUJO = """
(([semilla, colores, forma]) => {
  let s = semilla * 2654435761 >>> 0; const az = () => (s = (s * 1664525 + 1013904223) >>> 0) / 4294967296;
  for (let i = 0; i < 5; i++) az();
  const c = document.querySelector("canvas"), x = c.getContext("2d"), W = 1200, H = 520;
  c.width = W * 2; c.height = H * 2; x.scale(2, 2);
  const f1 = 1 + az() * 1.6, f2 = 2 + az() * 2, d1 = az() * 6.28, d2 = az() * 6.28, px = W * (.3 + az() * .5), py = H * (.3 + az() * .35);
  if (forma === 0) {                                   // trama de puntos que respira
    for (let a = 0; a < 60; a++) for (let b = 0; b < 26; b++) {
      const X = a * 20 + 10, Y = b * 20 + 10, r = Math.hypot(X - px, Y - py), o = Math.sin(r / 34 * f1 + d1) * Math.exp(-r / 620);
      x.fillStyle = colores[o > .45 ? 2 : o > 0 ? 0 : 1]; x.beginPath(); x.arc(X, Y, 1.2 + Math.abs(o) * 8.6, 0, 7); x.fill(); }
  } else if (forma === 1) {                            // capas de líneas, como un relieve
    for (let l = 0; l < 46; l++) {
      x.strokeStyle = colores[l % 9 === 4 ? 2 : l % 3 ? 0 : 1]; x.lineWidth = l % 9 === 4 ? 4 : 1.8; x.beginPath();
      for (let X = 0; X <= W; X += 6) { const t = X / W * 6.28, e = Math.exp(-(((X - px) / 330) ** 2));
        const Y = 84 + l * 7.6 + e * 70 * Math.sin(t * f2 + l * .085 + d1) + 14 * Math.sin(t * f1 + d2 + l * .05); X ? x.lineTo(X, Y) : x.moveTo(X, Y); }
      x.stroke(); }
  } else {                                             // red de nodos: cada uno unido a sus vecinos
    const n = Array.from({ length: 78 }, () => [az() * W, 20 + az() * (H - 40), az()]);
    x.lineWidth = 1.6;
    n.forEach((a, i) => n.map((b, j) => [Math.hypot(a[0] - b[0], a[1] - b[1]), j]).sort((p, q) => p[0] - q[0]).slice(1, 4).forEach(([, j]) => {
      x.strokeStyle = colores[1]; x.globalAlpha = .55; x.beginPath(); x.moveTo(a[0], a[1]); x.lineTo(n[j][0], n[j][1]); x.stroke(); }));
    x.globalAlpha = 1;
    n.forEach(([X, Y, t]) => { x.fillStyle = colores[t > .9 ? 2 : 0]; x.beginPath(); x.arc(X, Y, t > .9 ? 24 : 4 + t * 9, 0, 7); x.fill(); });
  }
  const h = document.querySelector("h1"); let z = 104;
  while (z > 36 && h.scrollHeight > 262) h.style.fontSize = --z + "px";
})
"""


def _pagina(titulo: str, pie: str, fondo: str, letra: str) -> str:
    fuente = base64.b64encode((ROOT / "web" / "fonts" / "figtree-latin.woff2").read_bytes()).decode()
    return f"""<!doctype html><meta charset="utf-8"><style>@font-face{{font-family:F;font-weight:300 900;src:url(data:font/woff2;base64,{fuente})}}
*{{margin:0;box-sizing:border-box}} body{{width:{ANCHO}px;height:{ALTO}px;background:{fondo};color:{letra};font-family:F,sans-serif;position:relative;overflow:hidden}}
canvas{{display:block;width:1200px;height:520px}}
h1{{position:absolute;left:64px;top:556px;width:1072px;max-height:262px;font-size:104px;line-height:1.06;font-weight:750;letter-spacing:-.025em;text-wrap:balance}}
p{{position:absolute;left:64px;bottom:36px;font-size:26px;font-weight:500;opacity:.75}}</style>
<canvas></canvas><h1>{html.escape(titulo)}</h1><p>{html.escape(pie)}</p>"""


def crear(textos: list[tuple[str, str]], semilla: int) -> list[bytes]:
    """Una imagen por cada (título, pie), todas con el mismo dibujo."""
    from playwright.sync_api import sync_playwright
    fondo, letra, colores = PALETAS[semilla % len(PALETAS)]
    with sync_playwright() as p:
        nav = p.chromium.launch(headless=True)
        try:
            pag = nav.new_page(viewport={"width": ANCHO, "height": ALTO}, device_scale_factor=1.5)
            hechas = []
            for titulo, pie in textos:
                pag.set_content(_pagina(titulo, pie, fondo, letra))
                pag.evaluate("document.fonts.load('750 104px F').then(() => 1)")
                pag.evaluate(f"(a) => ({DIBUJO.strip()})(a)", [semilla, colores, semilla % 3])
                hechas.append(pag.screenshot(type="png"))
            return hechas
        finally:
            nav.close()
