"""Aira (airavirtual.com): portal de postulación de Falabella, Sodimac, Tottus y otras empresas de LatAm.

Paso 1 «Información personal»: formulario en Vue con listas vue-select (#ID .vs__search) y buscadores
vue-treeselect (ubicación, profesión, institución). Paso 2 «Preguntas empresa»: preguntas propias de la
empresa, que llena el motor genérico. Todos los datos salen del perfil; nada se inventa."""
from __future__ import annotations

import logging
import re
import unicodedata

from playwright.sync_api import Page
from sqlmodel import Session

from app import profile
from app.portals import forms
from app.portals.answers import pick_option

log = logging.getLogger(__name__)


def es_aira(url: str) -> bool:
    return "airavirtual.com" in (url or "")


def _sin(t: str) -> str:
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower().strip()


def _opciones(page: Page, sel: str) -> list[str]:
    return [t.strip() for t in page.locator(sel).all_inner_texts() if t.strip()]


def _elegir(page: Page, opts_sel: str, quiero: list[str], ultima: bool = False) -> str | None:
    opts = _opciones(page, opts_sel)
    for q in quiero:
        exacta = next((o for o in opts if _sin(o) == _sin(q)), None)
        c = exacta or pick_option(q, opts)
        if c:
            cand = page.locator(opts_sel).filter(has_text=c)
            (cand.last if ultima else cand.first).click()
            page.wait_for_timeout(600)
            return c
    return None


def vselect(page: Page, fid: str, quiero: list[str], escribir: str | None = None) -> str | None:
    """Lista vue-select con id fijo. Si ya tiene valor, no la toca."""
    caja = page.locator(f"div.v-select#{fid}")
    if not caja.count():
        return None
    if caja.locator(".vs__selected").count():
        return caja.locator(".vs__selected").first.inner_text().strip()
    if "vs--disabled" in (caja.get_attribute("class") or ""):
        return None
    caja.locator(".vs__dropdown-toggle").click()
    page.wait_for_timeout(500)
    if escribir:
        caja.locator("input.vs__search").fill(escribir)
        page.wait_for_timeout(1200)
    lb = caja.locator(".vs__dropdown-toggle").get_attribute("aria-owns") or ""
    c = _elegir(page, f"[id='{lb}'] li.vs__dropdown-option", quiero)
    if not c:
        log.info("aira %s: opciones %s", fid, _opciones(page, f"[id='{lb}'] li.vs__dropdown-option")[:30])
        page.keyboard.press("Escape")
    return c


def _treeselect_de(page: Page, etiqueta: str):
    """El buscador vue-treeselect que está junto a una etiqueta (no tienen id propio)."""
    lab = page.locator("label").filter(has_text=re.compile(etiqueta, re.I)).first
    if not lab.count():
        return None
    return lab.locator("xpath=ancestor::div[.//div[contains(@class,'vue-treeselect')]][1]").locator(".vue-treeselect").first


def treeselect(page: Page, etiqueta: str, quiero: list[str], escribir: str) -> str | None:
    ts = _treeselect_de(page, etiqueta)
    if ts is None or not ts.count():
        return None
    if ts.locator(".vue-treeselect__single-value, .vue-treeselect__multi-value-item").count():
        return ts.locator(".vue-treeselect__single-value, .vue-treeselect__multi-value-item").first.inner_text().strip()
    ts.locator(".vue-treeselect__control").click()
    page.wait_for_timeout(400)
    inp = ts.locator("input.vue-treeselect__input")
    inp.fill("")
    inp.press_sequentially(escribir, delay=70)
    # árbol: departamento > municipio; los departamentos no se pueden escoger, así que va la hoja (la última)
    sel = (".vue-treeselect__menu .vue-treeselect__option:not(.vue-treeselect__option--hide):not(.vue-treeselect__option--disabled)"
           " .vue-treeselect__label")
    c = None
    for _ in range(12):
        page.wait_for_timeout(700)
        c = _elegir(page, sel, quiero, ultima=True)
        if c:
            break
    if not c:
        log.info("aira %s: opciones %s", etiqueta, _opciones(page, sel)[:30])
        page.keyboard.press("Escape")
    return c


def _texto(page: Page, fid: str, valor: str | None) -> None:
    loc = page.locator(f"input#{fid}")
    if valor and loc.count() and loc.is_enabled() and not loc.input_value().strip():
        loc.fill(valor)


def _radio(page: Page, name: str, value: str) -> None:
    r = page.locator(f"input[type=radio][name='{name}'][value='{value}']")
    if r.count() and not r.is_checked():
        r.locator("xpath=ancestor::label[1]").click()


def _cerrar_calendario(page: Page) -> None:
    """El calendario de Vue Material se abre al tocar la fecha y tapa el resto: se cierra tocando el fondo
    (el valor escrito se conserva)."""
    for _ in range(3):
        ov = page.locator(".md-overlay")
        if not ov.count():
            return
        try:
            ov.first.click(position={"x": 5, "y": 5}, force=True, timeout=2000)
        except Exception:  # noqa: BLE001
            page.keyboard.press("Escape")
        page.wait_for_timeout(500)


def info_personal(page: Page) -> list[str]:
    """Llena «Información personal». Devuelve lo que no pudo llenar (para avisar al usuario)."""
    p = profile.load_profile()
    per, edu = p.get("personal") or {}, p.get("educacion") or {}
    exp = (p.get("experiencia") or [{}])[0]
    faltan: list[str] = []
    _texto(page, "FIRSTNAME", per.get("nombres"))
    _texto(page, "LASTNAME", per.get("apellidos"))
    if not vselect(page, "MOBILE_COUNTRY", ["Colombia", "+57", "Colombia (+57)"], "Colom"):
        faltan.append("Indicativo del teléfono")
    tel = re.sub(r"\D", "", per.get("telefono") or "")
    tel = tel[2:] if tel.startswith("57") and len(tel) == 12 else tel
    mov = page.locator("input#MOBILE")
    if mov.count() and mov.input_value().strip() != tel:
        mov.fill(tel)
    genero = _sin(per.get("genero") or "")
    if genero:
        _radio(page, "GENDER", "M" if genero.startswith("m") and "mujer" not in genero else "F")
    fn = per.get("fecha_nacimiento") or ""
    fecha = page.locator("input.md-input[pattern]").first
    if re.match(r"\d{4}-\d{2}-\d{2}$", fn) and fecha.count():
        a, m, d = fn.split("-")
        if fecha.input_value().strip() != f"{d}/{m}/{a}":
            # sin tocar el campo: al enfocarlo se abre un calendario que tapa el resto del formulario
            fecha.evaluate("""(el, v) => { el.value = v;
                for (const t of ['input', 'change', 'blur']) el.dispatchEvent(new Event(t, {bubbles: true})); }""",
                           f"{d}/{m}/{a}")
            page.wait_for_timeout(500)
            _cerrar_calendario(page)
    if not vselect(page, "COUNTRY", ["Colombia"], "Colom"):
        faltan.append("País de residencia")
    ciudad = str(per.get("ciudad") or "Bogotá")
    opciones = ["Bogotá, D.C.", "Bogotá D.C.", "Bogotá"] if "bogot" in ciudad.lower() else [ciudad]
    if not treeselect(page, r"^\s*Ubicaci", opciones, ciudad[:5]):
        faltan.append("Ubicación")
    if not vselect(page, "NATIONALITIES", ["Colombiana", "Colombia"], "Colom"):
        faltan.append("Nacionalidad")
    # Visa laboral: es colombiano y trabaja en Colombia, no necesita visa
    page.wait_for_timeout(800)          # con nacionalidad colombiana la visa desaparece
    if page.locator("div.v-select#VISA").count() and not vselect(page, "VISA", ["No", "No requiere", "No necesito",
                                                                                "Ciudadano", "No aplica"]):
        faltan.append("Visa laboral")
    _texto(page, "ID", per.get("numero_documento"))
    _radio(page, "disability", "1" if per.get("discapacidad") else "0")
    _texto(page, "LAST_POSITION", exp.get("cargo"))
    _texto(page, "LAST_COMPANY", exp.get("empresa"))
    if not vselect(page, "EDUCATIONAL_COUNTRY", ["Colombia"], "Colom"):
        faltan.append("País educacional")
    page.wait_for_timeout(800)
    if not vselect(page, "level", ["Universitaria", "Universitario", "Profesional", "Pregrado", "Universidad"]):
        faltan.append("Nivel educacional")
    page.wait_for_timeout(800)
    if not vselect(page, "status", ["En Proceso", "En curso", "Cursando", "En progreso"]):
        faltan.append("Estado educacional")
    carrera = str(edu.get("carrera") or "")
    sistemas = "sistemas" in carrera.lower()
    if not treeselect(page, r"^\s*Profesi", [carrera] + (["Ingeniería de Sistemas", "Ingeniería en Sistemas",
                                              "Ingeniería de Sistemas y Computación", "Ingeniería Informática"] if sistemas else []),
                      "Sistemas" if sistemas else carrera.split()[-1][:8] if carrera else ""):
        faltan.append("Profesión")
    uni = str(edu.get("universidad") or "")
    if not treeselect(page, r"Instituto educacional", [uni, re.sub(r"\bEl\b", "del", uni)],      # unas listas dicen «del»
                      uni.split()[-1][:8] if uni else ""):
        faltan.append("Instituto educacional")
    _texto(page, "URL_LINKEDIN", per.get("linkedin"))
    return [f for f in faltan if f]


def _anios_en(area: str) -> int:
    """Años completos de experiencia del perfil en un área (sin redondear hacia arriba: nunca inflar)."""
    from datetime import date
    p = profile.load_profile()
    tec = re.search(r"tecnolog|inform[aá]tic|sistemas|software|desarroll|ti\b", area, re.I)
    meses = 0
    for e in p.get("experiencia") or []:
        cargo = f"{e.get('cargo', '')} {e.get('portal_cargo_equivalente', '')}"
        if not (tec and re.search(r"desarroll|software|sistemas|developer|programad|ingenier", cargo, re.I)):
            continue
        ini = str(e.get("inicio") or "")
        fin = str(e.get("fin") or date.today().strftime("%Y-%m"))
        if re.match(r"\d{4}-\d{2}", ini) and re.match(r"\d{4}-\d{2}", fin):
            meses += (int(fin[:4]) - int(ini[:4])) * 12 + int(fin[5:7]) - int(ini[5:7])
    return min(meses // 12, 5)


def preguntas_empresa(page: Page, session: Session, cover: str | None) -> list[str]:
    """Paso «Preguntas empresa»: hoja de vida, textos, deslizadores de años y lo demás con el motor genérico."""
    from app.portals.answers import answer
    faltan: list[str] = []
    for q in page.locator("[question-id], .question[class*='q-']").all():
        try:
            if not q.is_visible():
                continue
            lab = (q.locator("label.aira-input-label").first.inner_text() if q.locator("label.aira-input-label").count()
                   else "").strip()
            archivo = q.locator("input[type=file]")
            if archivo.count():
                if re.search(r"hoja de vida|curr[ií]cul|\bcv\b|resume", lab, re.I):
                    cv = forms.cv_path()
                    if cv:
                        archivo.first.set_input_files(cv)
                        page.wait_for_timeout(2500)
                continue
            niveles = q.locator("ins.slider-level")
            if niveles.count():
                m = re.search(r"a[nñ]os de experiencia en (?:el |la )?(?:[aá]rea|industria|sector)?\s*(.+)", lab, re.I)
                if m:
                    n = _anios_en(m.group(1))
                else:
                    try:
                        r = answer(session, lab, "select", [t.strip() for t in q.locator("label.slider-label").all_inner_texts()],
                                   None, True)
                    except Exception:  # noqa: BLE001
                        r = None
                    if r is None:
                        faltan.append(lab)
                        continue
                    n = int(re.sub(r"\D", "", str(r)) or 0)
                cand = q.locator(f"ins.slider-level[data-value='{min(n, niveles.count() - 1)}']")
                cand.first.click(force=True)
                page.wait_for_timeout(300)
                continue
            texto = q.locator("input[type=text]:visible, input[type=number]:visible, textarea:visible")
            if texto.count() and not texto.first.input_value().strip():
                try:
                    r = answer(session, lab, "text", None, None, True)
                except Exception:  # noqa: BLE001
                    r = None
                if r:
                    texto.first.fill(str(r))
                else:
                    faltan.append(lab)
        except Exception as e:  # noqa: BLE001
            log.warning("aira pregunta %s: %s", q, e)
    # preguntas de otro tipo (selección, sí/no) que el motor genérico ya sabe responder
    res = forms.fill_page(page, session, cover)
    faltan += [u for u in res.unanswered if not re.search(r"hoja de vida|curr[ií]cul|resume|a[nñ]os de experiencia", u, re.I)]
    return faltan


def _confirmar_modal(page: Page) -> None:
    """«Confirmar sueldo: ¿estás seguro…?» y modales parecidos después de Enviar."""
    for _ in range(3):
        page.wait_for_timeout(1200)
        modal = page.locator(".modal.airaAlert:visible, .modal.open:visible")
        if not modal.count():
            return
        b = modal.first.get_by_text(re.compile(r"^\s*(s[ií]|confirmar|aceptar|enviar|continuar|ok)\b", re.I))
        if b.count():
            b.first.click()
        else:
            return


LISTO_RE = re.compile(r"postulaci[oó]n (fue )?(enviada|completada|exitosa|recibida)|gracias por postular|"
                      r"has postulado|ya postulaste|tu postulaci[oó]n est[aá]|postulaci[oó]n recibida|ha sido enviada", re.I)


def llenar(page: Page, session: Session, cover: str | None, enviar: bool = True) -> str:
    """Recorre los pasos de Aira hasta enviar. Devuelve 'enviada' o lanza NeedsHuman con lo que faltó."""
    from app.portals.adapters import NeedsHuman, _avisar, _captura_form
    for paso in range(8):
        page.wait_for_timeout(2500)
        try:
            texto = page.inner_text("body")[:20000]
        except Exception:  # noqa: BLE001  (la página está navegando: al enviar Aira pasa a «Postulación enviada»)
            page.wait_for_timeout(3000)
            continue
        if LISTO_RE.search(texto):
            return "enviada"
        if page.locator("input#FIRSTNAME:visible").count():
            _avisar("paso", "Aira: llenando tu información personal")
            faltan = info_personal(page)
            if faltan:
                _captura_form(page, "aira, sin llenar: " + ", ".join(faltan))
                raise NeedsHuman("En Aira no pude llenar: " + ", ".join(faltan), page.url)
        else:
            _avisar("paso", f"Aira: llenando las preguntas de la empresa (paso {paso + 1})")
            try:
                faltan = preguntas_empresa(page, session, cover)
            except Exception as e:  # noqa: BLE001
                if "context was destroyed" in str(e) or "navigation" in str(e).lower():
                    continue          # navegó (envió o cambió de paso): se vuelve a mirar
                raise
            if faltan:
                _captura_form(page, "aira, preguntas sin respuesta: " + " | ".join(faltan[:6]))
                raise NeedsHuman("Preguntas nuevas sin respuesta en Aira: " + " | ".join(faltan[:6]), page.url)
        rx = re.compile(r"^\s*(continuar|siguiente|enviar( postulaci[oó]n)?|postular(me)?|finalizar)\s*$", re.I)
        boton = None
        for cand in (page.get_by_role("button", name=rx), page.get_by_role("link", name=rx), page.get_by_text(rx)):
            for i in range(cand.count()):
                if cand.nth(i).is_visible():
                    boton = cand.nth(i)
                    break
            if boton is not None:
                break
        if boton is None:
            break
        if not enviar and re.search(r"enviar|postular|finalizar", boton.inner_text(), re.I):
            return "lista"
        antes = page.url + str(len(texto))
        boton.click()
        _confirmar_modal(page)
        page.wait_for_timeout(3500)
        error = page.locator(".invalid, .error-text, .helper-text[data-error], .textRed, .red-text").filter(
            has_text=re.compile(r"\S")).all_inner_texts()
        if (page.url + str(len(page.inner_text("body")[:20000]))) == antes and error:
            _captura_form(page, "aira, errores: " + " | ".join(e.strip() for e in error[:5]))
            raise NeedsHuman("Aira no dejó continuar: " + " | ".join(e.strip() for e in error[:4]), page.url)
    if LISTO_RE.search(page.inner_text("body")[:20000]) or "list_applications" in page.url:
        return "enviada"
    _captura_form(page, "aira, paso que no reconozco")
    raise NeedsHuman("El formulario de Aira quedó en un paso que no reconozco", page.url)
