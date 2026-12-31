"""Avature (dpdhlgroup.avature.net y otras empresas grandes).

Avature lee la hoja de vida y rellena el registro, pero lo hace mal (empresas como «EXPERIENCIAPROFESIONAL»,
cargos y fechas cruzados, nombre a medias). Aquí se corrige con el perfil, que es la única fuente de verdad:
nombre completo, experiencias (empresa, cargo, fechas), formación y el consentimiento voluntario (va «No»)."""
from __future__ import annotations

import calendar
import logging
import re

from playwright.sync_api import Page

from app import profile

log = logging.getLogger(__name__)


def es_avature(url: str) -> bool:
    return "avature.net" in (url or "")


def _prefijo(page: Page, etiqueta: str) -> str | None:
    """Las filas repetibles de Avature tienen ids «<campo>-<columna>-<fila>»; se busca el campo por su etiqueta."""
    for lab in page.locator("label").all():
        try:
            if re.fullmatch(etiqueta, lab.inner_text().strip(), re.I):
                m = re.match(r"^(\d+)-\d+-\d+$", lab.get_attribute("for") or "")
                if m:
                    return m.group(1)
        except Exception:  # noqa: BLE001
            continue
    return None


def _filas(page: Page, pre: str) -> list[str]:
    ids = page.evaluate(f"""() => [...document.querySelectorAll('[id^="{pre}-1-"]')].map(e => e.id)
        .filter(i => /^\d+-1-\d+$/.test(i))""")
    return [i.rsplit("-", 1)[1] for i in ids]


def _ajustar_filas(page: Page, pre: str, n: int) -> list[str]:
    """Deja exactamente n filas (borra las que sobran, agrega las que faltan)."""
    for _ in range(10):
        filas = _filas(page, pre)
        if len(filas) > n:
            fila = page.locator(f"[id='{pre}-1-{filas[-1]}']")
            borrar = fila.locator(f"xpath=ancestor::*[.//a[@name='removeRowFor_{pre}']][1]").locator(
                f"a[name='removeRowFor_{pre}']").first
            borrar.click()
            page.wait_for_timeout(500)
        elif len(filas) < n:
            page.locator(f"#addRowFor_{pre}").click()
            page.wait_for_timeout(500)
        else:
            break
    return _filas(page, pre)


def _poner(page: Page, sel: str, valor: str | None) -> None:
    loc = page.locator(sel)
    if not loc.count():
        return
    if loc.first.evaluate("e => e.tagName") == "SELECT":
        if valor:
            loc.first.select_option(label=valor)
        return
    if (loc.first.input_value() or "") != (valor or ""):
        loc.first.fill(valor or "")


def _fecha(ym: str | None, fin: bool = False) -> str:
    m = re.match(r"(\d{4})-(\d{2})", str(ym or ""))
    if not m:
        return ""
    a, mes = int(m.group(1)), int(m.group(2))
    return f"{a:04d}-{mes:02d}-{calendar.monthrange(a, mes)[1] if fin else 1:02d}"


def corregir(page: Page) -> None:
    p = profile.load_profile()
    per, edu = p.get("personal") or {}, p.get("educacion") or {}
    # nombre completo
    for etiqueta, valor in ((r"nombre\s*\*?", per.get("nombres")), (r"apellidos?\s*\*?", per.get("apellidos"))):
        lab = page.locator("label").filter(has_text=re.compile(rf"^\s*{etiqueta}\s*$", re.I)).first
        if lab.count() and lab.get_attribute("for"):
            _poner(page, f"[id='{lab.get_attribute('for')}']", valor)
    # experiencia: las del perfil, en orden (la más reciente primero)
    pre = _prefijo(page, r"empresa\s*\*?")
    exps = [e for e in (p.get("experiencia") or []) if e.get("empresa")]
    if pre and exps:
        filas = _ajustar_filas(page, pre, len(exps))
        for f, e in zip(filas, exps):
            _poner(page, f"[id='{pre}-1-{f}']", e.get("empresa"))
            _poner(page, f"[id='{pre}-2-{f}']", e.get("cargo"))
            _poner(page, f"[id='{pre}-3-{f}']", _fecha(e.get("inicio")))
            _poner(page, f"[id='{pre}-4-{f}']", _fecha(e.get("fin"), fin=True))   # vacío = trabajo actual
    # formación: una fila con la carrera en curso
    pre = _prefijo(page, r"asignatura\s*\*?")
    if pre:
        filas = _ajustar_filas(page, pre, 1)
        if filas:
            f = filas[0]
            _poner(page, f"[id='{pre}-1-{f}']", edu.get("carrera"))
            sel = page.locator(f"[id='{pre}-7-{f}']")
            if sel.count():
                opts = [o.strip() for o in sel.first.locator("option").all_inner_texts()]
                tit = next((o for o in opts if re.fullmatch(r"carrera|grado|pregrado|licenciatura|bachelor.*", o, re.I)), None)
                if tit:
                    sel.first.select_option(label=tit)
            _poner(page, f"[id='{pre}-4-{f}']", edu.get("universidad"))
            if edu.get("promedio") is not None:
                _poner(page, f"[id='{pre}-5-{f}']", str(edu.get("promedio")))
    # consentimiento voluntario para guardar los datos y compartirlos con todo el grupo: «No» (no es obligatorio)
    page.evaluate("""() => { for (const r of document.querySelectorAll('input[type=radio]')) {
        let p = r.parentElement, txt = '';
        for (let k = 0; k < 6 && p; k++, p = p.parentElement) { txt = p.innerText || ''; if (txt.length > 80) break; }
        const lab = (document.querySelector(`label[for="${r.id}"]`) || {}).innerText || '';
        if (/voluntari|voluntary/i.test(txt) && /^\s*no\s*$/i.test(lab) && !r.checked) r.click(); } }""")
