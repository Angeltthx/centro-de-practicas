"""Hojas de vida por enfoque (ciberseguridad, desarrollo, datos e IA…).

Cada "espacio" de hoja de vida tiene un nombre, una descripción de lo que optimiza, palabras clave y un PDF.
Al postular, se usa la hoja de vida cuyas palabras clave más aparecen en la vacante (si ninguna, la general).
Las versiones automáticas se generan con el mismo diseño y los mismos hechos de la hoja de vida aprobada
(data/cv/cv_es.html); solo cambian el orden, el enfoque del perfil y lo que se destaca. Nada inventado."""
import json
import re
import unicodedata
from datetime import datetime
from html import escape

from app import usuario


def _cv_dir():
    d = usuario.ruta("cv")
    d.mkdir(exist_ok=True)
    return d


def _slots_archivo():
    return usuario.ruta("cvs.json")


# ------------------------------------------------------------------ espacios
def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", (s or "").lower()).encode("ascii", "ignore").decode()


def slots() -> list[dict]:
    try:
        data = json.loads(_slots_archivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = []
    if not any(x["id"] == "general" for x in data):
        data.insert(0, {"id": "general", "nombre": "General", "auto": None, "palabras": [],
                        "enfoque": "La versión completa. Se usa cuando ninguna otra encaja con la vacante.",
                        "archivo": None})
    for x in data:
        f = usuario.archivo(x.get("archivo"))
        x["ok"] = bool(f and f.exists())
        x["fecha"] = datetime.fromtimestamp(f.stat().st_mtime).isoformat() if x["ok"] else None
    return data


def save_slots(data: list[dict]) -> None:
    clean = [{k: v for k, v in x.items() if k not in ("ok", "fecha")} for x in data]
    _slots_archivo().write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")


def pick(texto: str) -> dict | None:
    """La hoja de vida que mejor encaja con el texto de la vacante (título + descripción)."""
    t = _norm(texto)
    best, best_n = None, 0
    for x in slots():
        if not x["ok"] or x["id"] == "general":
            continue
        n = sum(len(re.findall(r"\b" + re.escape(_norm(p)) + r"\b", t)) * (3 if _norm(p) in _norm(texto[:200]) else 1)
                for p in x.get("palabras") or [] if p.strip())
        if n > best_n:
            best, best_n = x, n
    return best or next((x for x in slots() if x["id"] == "general" and x["ok"]), None)


# ------------------------------------------------------------------ versiones por enfoque
def _contenido() -> dict:
    """Lo que dice la hoja de vida: cv/contenido.json, en los datos de cada usuario. Nunca en el código, que es público.
    Trae `cuerpo` (el HTML con {{rol}}, {{stats}}, {{perfil}}, {{logros}}, {{proyectos}}, {{stack}} y {{certs}}), los bloques
    con esos nombres, `variantes` (qué bloques van en cada enfoque y en qué orden) y `archivo` (nombre del PDF)."""
    try:
        return json.loads(usuario.ruta("cv", "contenido.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def variantes() -> dict:
    return _contenido().get("variantes") or {}


def _html(c: dict, v: dict) -> str:
    base = (_cv_dir() / "cv_es.html").read_text(encoding="utf-8")
    partes = {
        "rol": v["rol"], "perfil": v["perfil"],
        "stats": "".join(f'<div class="stat"><b>{t}</b><span>{s}</span></div>' for t, s in v["stats"]),
        "logros": "".join(f"<li>{c['logros'][k]}</li>" for k in v["logros"]),
        "proyectos": "".join(c["proyectos"][k] for k in v["proyectos"]),
        "stack": "".join(f"<dt>{c['stack'][k][0]}</dt><dd>{c['stack'][k][1]}</dd>" for k in v["stack"]),
        "certs": "".join(c["certs"][k] for k in v["certs"]),
    }
    return base[: base.index("<body>")] + re.sub(r"\{\{(\w+)\}\}", lambda m: partes[m[1]], c["cuerpo"])


def disponible() -> bool:
    """Solo para quien tenga su contenido por enfoques. Los demás suben sus PDF."""
    return bool(variantes())


def generar(clave: str) -> dict:
    """Crea (o rehace) la hoja de vida de un enfoque y la deja en su espacio."""
    if not disponible():
        raise PermissionError("Tu cuenta no tiene hojas de vida automáticas: sube tus PDF")
    from playwright.sync_api import sync_playwright
    c = _contenido()
    v = c["variantes"][clave]
    html_path = _cv_dir() / f"cv_{clave}.html"
    pdf_path = _cv_dir() / f"{c.get('archivo') or 'CV'}_{v['nombre'].replace(' ', '_').replace('é', 'e')}.pdf"
    html_path.write_text(_html(c, v), encoding="utf-8")
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page()
        pg.goto(html_path.as_uri(), wait_until="networkidle")
        pg.pdf(path=str(pdf_path), format="A4", print_background=True, prefer_css_page_size=True)
        b.close()
    data = slots()
    slot = next((x for x in data if x.get("auto") == clave), None)
    if not slot:
        slot = {"id": clave, "auto": clave}
        data.append(slot)
    slot.update({"nombre": v["nombre"], "enfoque": v["enfoque"], "palabras": v["palabras"],
                 "archivo": usuario.relativa(pdf_path)})
    save_slots(data)
    return slot
