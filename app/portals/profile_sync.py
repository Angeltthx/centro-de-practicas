"""Mantiene la hoja de vida del usuario igual en todos los portales de empleo, a partir de data/profile.yaml.

Uso:  python -m app.cli sincronizar elempleo      (o: todos)

Cada portal tiene su función. Solo escribe datos confirmados del perfil; si algo falta,
lo reporta en vez de inventarlo."""
import logging
import re
from datetime import date

from playwright.sync_api import Page

from app import profile
from app.browser import NeedsHuman, browser, page_of

log = logging.getLogger(__name__)
MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]


def _p() -> dict:
    return profile.load_profile()


def resumen_perfil() -> str:
    """Resumen de perfil laboral en el estilo aprobado (funciones generales, sin listas técnicas)."""
    e = _p().get("educacion") or {}
    sem = e.get("semestre")
    enfoque = profile.presentacion("enfoque")
    inicio = (f"Estudiante de {'octavo' if str(sem) == '8' else str(sem) + '.º'} semestre de {e.get('carrera')} de la "
              f"{e.get('universidad')}" + (f", enfocado en {enfoque}" if enfoque else "") + ". ")
    resto = profile.presentacion("resumen_portales") or "Busco mi práctica profesional para aportar y seguir aprendiendo en un buen equipo."
    return inicio + " ".join(str(resto).split())


def _uni_corta() -> str:
    """'Universidad del Norte' -> 'del Norte' (lo que se escribe en el buscador del portal)."""
    u = str((_p().get("educacion") or {}).get("universidad") or "")
    return re.sub(r"^(universidad|fundaci[oó]n universitaria|corporaci[oó]n universitaria|instituci[oó]n universitaria)\s+(de\s+|del\s+)?", "", u, flags=re.I) or u


def _funciones_defecto() -> str:
    return profile.presentacion("funciones_por_defecto", "") or ""


def _titulo(corto: bool = False) -> str:
    t = profile.presentacion("titulo_corto" if corto else "titulo_portales")
    return t or f"Estudiante de {(_p().get('educacion') or {}).get('carrera') or 'pregrado'}"


# ---------------------------------------------------------------- utilidades
def _fill(page: Page, sel: str, value: str) -> None:
    loc = page.locator(sel).first
    if not loc.is_enabled():          # campos bloqueados por el portal (p. ej. la cédula ya registrada)
        return
    loc.fill("")
    loc.fill(value)


def _select(page: Page, sel: str, label: str) -> None:
    loc = page.locator(sel).first
    if loc.is_enabled():
        loc.select_option(label=label)


def _typeahead(page: Page, sel: str, typed: str, pick: str) -> None:
    """Campos de ciudad con sugerencias: escribe y escoge la sugerencia que contiene `pick`."""
    loc = page.locator(sel).first
    loc.click()
    loc.fill("")
    loc.press_sequentially(typed, delay=100)
    page.wait_for_timeout(2000)
    opt = page.get_by_text(pick, exact=True).last
    opt.click()
    page.wait_for_timeout(800)


def _typeahead_first(page: Page, sel: str, typed: str, prefer: str | None = None) -> str:
    """Autocompletar tipo typeahead.js: escribe, lee las sugerencias (.tt-suggestion) y escoge la que
    contiene `prefer` (o la primera). Devuelve el texto escogido."""
    loc = page.locator(sel).first
    loc.click()
    loc.fill("")
    loc.press_sequentially(typed, delay=90)
    page.wait_for_timeout(2200)
    wrap = loc.locator("xpath=ancestor::span[contains(@class,'twitter-typeahead')][1]")
    sugs = (wrap if wrap.count() else page).locator(".tt-suggestion")
    texts = [t.strip() for t in sugs.all_inner_texts()]
    log.info("sugerencias para %r: %s", typed, texts[:8])
    if not texts:
        loc.press("ArrowDown")
        loc.press("Enter")
        page.wait_for_timeout(800)
        return loc.input_value()
    idx = 0
    if prefer:   # primero coincidencia exacta, luego parcial
        exact = [i for i, t in enumerate(texts) if t.lower() == prefer.lower()]
        part = [i for i, t in enumerate(texts) if prefer.lower() in t.lower()]
        idx = (exact or part or [0])[0]
    sugs.nth(idx).click()
    page.wait_for_timeout(900)
    return texts[idx]


def _accept_cookies(page: Page) -> None:
    btn = page.get_by_role("button", name="Entiendo")
    if btn.count() and btn.first.is_visible():
        btn.first.click()


# ---------------------------------------------------------------- elempleo
ELEMPLEO_HV = "https://www.elempleo.com/co/hoja-de-vida"


def _elempleo_open(page: Page) -> None:
    page.goto(ELEMPLEO_HV, wait_until="domcontentloaded")
    page.wait_for_timeout(6000)
    if "login" in page.url or "ingreso" in page.url.lower():
        raise NeedsHuman("Inicia sesión en elempleo", ELEMPLEO_HV)
    _accept_cookies(page)
    # elempleo apunta algunas listas (área de estudios) a http dentro de una página https y el navegador
    # las bloquea; se reescriben a https, que el mismo servidor sí atiende
    page.evaluate("""() => document.querySelectorAll('[data-target^="http://"]').forEach(e => {
        const u = e.getAttribute('data-target').replace('http://', 'https://');
        e.setAttribute('data-target', u);
        if (window.jQuery) jQuery(e).data('target', u);   // jQuery guarda en caché los data-*
    })""")


def _elempleo_personal(page: Page) -> None:
    per = _p()["personal"]
    nac = date.fromisoformat(per["fecha_nacimiento"])
    edit =[b for b in page.query_selector_all("a, button") if (b.inner_text() or "").strip() == "Editar" and b.is_visible()]
    edit[0].click()
    page.wait_for_timeout(2500)
    _fill(page, "input[name='Name']", per["nombres"])
    _fill(page, "input[name='FirstSurName']", per["primer_apellido"])
    _fill(page, "input[name='SecondSurName']", per["segundo_apellido"])
    _select(page, "select[name='IdentificationType.SelectedIds']", per["tipo_documento"])
    _fill(page, "input[name='IdentificationNumber']", per["numero_documento"])
    _fill(page, "input[name$='-day'][name^='BirthDate']", f"{nac.day:02d}")
    _select(page, "select[name$='-month'][name^='BirthDate']", MESES[nac.month - 1])
    _fill(page, "input[name$='-year'][name^='BirthDate']", str(nac.year))
    page.locator("label", has_text=re.compile(rf"^\s*{per['genero']}\s*$")).first.click()
    _select(page, "select[name='MaritalStatus.SelectedIds']", per["estado_civil"])
    dis = page.locator("input[type=checkbox][name='DisabilityStatus']")
    if dis.is_checked() != bool(per.get("discapacidad")):
        dis.click()
    _typeahead(page, "input[name='AddressCity.typehead']", "Bogot", "Bogotá, Bogotá D.C., Colombia")
    _fill(page, "input[name='Address']", per["direccion"])
    same = page.locator("input[type=checkbox][name='sameAddress']")
    if per["ciudad_nacimiento"] == per["ciudad_residencia"] and not same.is_checked():
        same.click()
        page.wait_for_timeout(800)
    _fill(page, "input[name='PrincipalPhone']", re.sub(r"^\+57\s*", "", per["telefono"]).replace(" ", ""))
    _fill(page, "input[name='EmailAddress']", per["correo_postulaciones"])
    page.locator("button.js-save-personal-info").click()
    page.wait_for_timeout(4000)


def _elempleo_perfil(page: Page) -> None:
    btn = page.locator("button.js-summary-complete:visible")
    if btn.count():
        btn.first.click()
    else:   # el perfil ya existe: segundo "Editar" de la página (el primero es información personal)
        [b for b in page.query_selector_all("a, button")
         if (b.inner_text() or "").strip() == "Editar" and b.is_visible()][1].click()
    page.wait_for_timeout(2500)
    carrera = str(_p()["educacion"]["carrera"])
    log.info("profesión -> %s", _typeahead_first(page, "#profileProfessions", carrera.split()[0][:8],
                                                 prefer=carrera.split()[-1].lower()))
    page.locator("textarea[name='Profile']").fill(resumen_perfil())
    _select(page, "select[name='ExperienceYears.SelectedIds']",
            str(_p()["banco_respuestas"].get("anios_experiencia", "0")))
    sal = (_p().get("busqueda") or {}).get("salario_preferido_cop") or 0
    if 2_500_000 <= sal < 3_000_000:                 # el resto de rangos del portal: a mano
        _select(page, "select[name='Salaries.SelectedIds']", "$2,5 a $3")
    page.locator("button.js-save-professional-profile").click()
    page.wait_for_timeout(4000)


def _elempleo_experiencia(page: Page) -> None:
    for exp in _p()["experiencia"]:
        body = page.inner_text("body")
        sec = body[body.rfind("Tu experiencia laboral"):body.rfind("Tus estudios")]
        if exp["empresa"].lower() in sec.lower():
            # ya existe: se edita para dejarla igual al perfil
            block = page.locator(".js-module-summary-wrapper:visible, li:visible, article:visible, div:visible",
                                 has_text=exp["empresa"]).filter(has=page.locator("a:has-text('Editar'), "
                                 "button:has-text('Editar')")).last
            block.locator("a:has-text('Editar'), button:has-text('Editar')").first.click()
        else:
            page.locator("button.js-laboral-experience-btn-add:visible, .js-btn-add-experience:visible, "
                         "button:visible:has-text('Agregar experiencia')").first.click()
        page.wait_for_timeout(2500)
        f = page.locator("form:has(input[name='CompanyName'])").first
        f.locator("input[name='Position']").fill(exp["cargo"])
        eq = f.locator("input[name='EquivalentPositionStructure.typehead']").first
        equiv = exp.get("portal_cargo_equivalente") or exp["cargo"]
        log.info("cargo equivalente -> %s", _typeahead_first(page, f"#{eq.get_attribute('id')}", equiv, prefer=equiv))
        f.locator("input[name='CompanyName']").fill(exp["empresa"])
        sec_in = f.locator("input[name='CompanySector.typehead']").first
        sector = exp.get("portal_sector") or "Servicios"
        log.info("sector -> %s", _typeahead_first(page, f"#{sec_in.get_attribute('id')}", sector[:8], prefer=sector))
        city = f.locator("input[name='City.typehead']").first
        city.click()
        city.fill("")
        city.press_sequentially("Bogot", delay=100)
        page.wait_for_timeout(2000)
        page.get_by_text("Bogotá, Bogotá D.C., Colombia", exact=True).last.click()
        y, m = str(exp["inicio"]).split("-")[:2]
        f.locator("select[name^='StartDate'][name$='-month']").first.select_option(label=MESES[int(m) - 1])
        f.locator("input[name^='StartDate'][name$='-year']").first.fill(y)
        cur = f.locator("input[type=checkbox][name='IsCurrentlyWorking']").first
        if (exp.get("fin") is None) != cur.is_checked():
            cur.click()
        if exp.get("fin"):
            y, m = str(exp["fin"]).split("-")[:2]
            f.locator("select[name^='EndDate'][name$='-month']").first.select_option(label=MESES[int(m) - 1])
            f.locator("input[name^='EndDate'][name$='-year']").first.fill(y)
        f.locator("textarea[name='Achievements']").fill(" ".join((exp.get("funciones") or _funciones_defecto()).split()))
        f.locator("button.js-save-laboral-experience").first.click()
        page.wait_for_timeout(4000)
        _elempleo_open(page)


def _elempleo_estudios(page: Page) -> None:
    e = _p()["educacion"]
    btn = page.locator("button.js-btn-complete:visible")
    if btn.count():
        btn.first.click()
    else:
        [b for b in page.query_selector_all("a, button")
         if (b.inner_text() or "").strip() == "Editar" and b.is_visible()][-1].click()
    page.wait_for_timeout(2500)
    # la página tiene varios formularios ocultos con los mismos nombres: todo dentro del de estudios
    f = page.locator("form:has(select[name='EducationLevels.SelectedId'])").first

    def sel(css: str, label: str) -> None:
        loc = f.locator(css).first
        if loc.is_enabled():
            loc.select_option(label=label)

    def fill(css: str, value: str) -> None:
        loc = f.locator(css).first
        if loc.is_enabled():
            loc.fill(value)

    sel("select[name='EducationLevels.SelectedId']", "Universitaria")
    area = f.locator("select[name='BasicKnowledgeCores.SelectedId']").first
    for _ in range(10):
        page.wait_for_timeout(700)
        if area.locator("option").count() > 1:
            break
    opts = [o.strip() for o in area.locator("option").all_inner_texts()]
    log.info("áreas: %s", opts[:40])
    pick = next((o for o in opts if re.search(r"ingenier[ií]a de sistemas", o, re.I)), None)
    if pick:
        area.select_option(label=pick)
    sel("select[name='EducationStatus.SelectedIds']", "En curso" if e["estado"] == "En curso" else "Culminado")
    y, m = e["inicio"].split("-")
    sel("select[name^='StartDate'][name$='-month']", MESES[int(m) - 1])
    fill("input[name^='StartDate'][name$='-year']", y)
    y, m = e["grado_estimado"].split("-")
    sel("select[name^='EndDate'][name$='-month']", MESES[int(m) - 1])
    fill("input[name^='EndDate'][name$='-year']", y)
    fill("input[name='Degree']", e["titulo"])
    inst = f.locator("input[name='InstituteId.typehead']").first
    log.info("institución -> %s", _typeahead_first(page, f"#{inst.get_attribute('id')}" if inst.get_attribute("id")
                                                    else "input[name='InstituteId.typehead']", _uni_corta(),
                                                    prefer=_p()["educacion"]["universidad"]))
    city = f.locator("input[name='City.typehead']").first
    city.click()
    city.fill("")
    city.press_sequentially("Bogot", delay=100)
    page.wait_for_timeout(2000)
    page.get_by_text("Bogotá, Bogotá D.C., Colombia", exact=True).last.click()
    page.wait_for_timeout(800)
    f.locator("button.js-save-formal-education").first.click()
    page.wait_for_timeout(4000)
    err = [t.strip() for t in f.locator(".field-validation-error, .text-danger").all_inner_texts() if t.strip()]
    if err:
        log.warning("errores del formulario de estudios: %s", err)


def _elempleo_progress(page: Page) -> str:
    m = re.search(r"(\d{1,3})\s*%\s*\n?\s*Última modificación", page.inner_text("body"))
    return m.group(1) + "%" if m else "?"


def sync_elempleo(headless: bool = False, sections: tuple[str, ...] = ("personal",)) -> dict:
    out = {}
    with browser("portal-elempleo-www.elempleo.com", headless=headless) as ctx:
        page = page_of(ctx)
        _elempleo_open(page)
        out["antes"] = _elempleo_progress(page)
        for sec in sections:
            try:
                {"personal": _elempleo_personal, "perfil": _elempleo_perfil,
                 "experiencia": _elempleo_experiencia, "estudios": _elempleo_estudios}[sec](page)
                out[sec] = "ok"
            except Exception as e:  # noqa: BLE001
                log.exception("elempleo %s", sec)
                out[sec] = f"error: {e.__class__.__name__}: {str(e)[:200]}"
            _elempleo_open(page)
        out["despues"] = _elempleo_progress(page)
    return out


# ---------------------------------------------------------------- Computrabajo
# Bloquea el navegador invisible (403): se usa ventana real fuera de la pantalla.
CT_HV = "https://candidato.co.computrabajo.com/candidate/cv/edit/"
CT_PROFILE = "computrabajo"


def _ct_open(page: Page) -> None:
    page.goto(CT_HV, wait_until="domcontentloaded")
    page.wait_for_timeout(5000)
    if "secure.computrabajo.com" in page.url or "acceso" in page.url:
        raise NeedsHuman("Inicia sesión en Computrabajo: python -m app.cli login computrabajo", CT_HV)


def _ct_form(page: Page, opener_prefix: str, near_text: str | None = None):
    """Abre el popup cuyo botón tiene data-open-popup-form que empieza por `opener_prefix`
    (si hay varios, el que está junto a `near_text`) y devuelve el formulario."""
    openers = page.locator(f"[data-open-popup-form^='{opener_prefix}']")
    target = None
    for i in range(openers.count()):
        o = openers.nth(i)
        if near_text is None:
            target = o
            break
        around = o.evaluate("e=>{let c=e; for(let i=0;i<5 && c.parentElement;i++){c=c.parentElement;"
                            " if(c.innerText.length>40) break;} return c.innerText}")
        if near_text.lower() in around.lower():
            target = o
            break
    if target is None:
        return None
    fid = target.get_attribute("data-open-popup-form")
    target.click()
    page.wait_for_timeout(2000)
    return page.locator(f"#{fid}")


def _ct_radio(form, name: str, value: str) -> None:
    """Los radios están ocultos bajo etiquetas con estilo: se hace clic en la etiqueta para que el
    formulario registre el cambio (si no, el botón Guardar sigue deshabilitado)."""
    inp = form.locator(f"input[type=radio][name='{name}'][value='{value}']").first
    if inp.is_checked():
        return
    lab = inp.locator("xpath=ancestor::label[1]")
    if lab.count():
        lab.first.click()
    else:
        inp.check(force=True)
        inp.dispatch_event("change")


def _ct_confirm(page: Page) -> None:
    """Ventana propia de Computrabajo: '¿Lo quieres eliminar?' -> Aceptar."""
    page.wait_for_timeout(1200)
    ok = page.locator("input[type=button][value='Aceptar']:visible, button:visible:has-text('Aceptar')")
    if ok.count():
        ok.last.click()
        page.wait_for_timeout(3000)


def _ct_save(page: Page, form, label: str = "Guardar") -> None:
    btn = form.locator(f"input[type=submit][value='{label}']").first
    if label == "Guardar" and not btn.is_enabled():
        log.info("sin cambios que guardar en %s", form.get_attribute("id"))
        return
    btn.click()
    page.wait_for_timeout(3500)
    if label == "Eliminar":
        _ct_confirm(page)


def _ct_personal(page: Page) -> None:
    per = _p()["personal"]
    f = _ct_form(page, "personaldataform")
    f.locator("input[name=Surname]").fill(f"{per['primer_apellido']} {per['segundo_apellido']}")
    f.locator("input[name=Phone1]").fill(re.sub(r"^\+57\s*", "", per["telefono"]).replace(" ", ""))
    _ct_save(page, f)


def _ct_resumen(page: Page) -> None:
    f = _ct_form(page, "jobdescriptionform")
    f.locator("input[name=JobTitle]").fill(_titulo(corto=True))
    f.locator("textarea[name=JobDescription]").fill(resumen_perfil())
    f.locator("input[name=MinimumSalary]").fill(str(_p()["busqueda"]["salario_preferido_cop"]))
    _ct_save(page, f)


def _ct_experiencias(page: Page) -> None:
    for exp in _p()["experiencia"]:
        body = page.inner_text("body")
        sec = body[body.find("Mis experiencias profesionales"):body.find("Mis estudios")]
        f = None
        if exp["empresa"].lower() in sec.lower():
            f = _ct_form(page, "experienceform_", near_text=exp["empresa"])
        if f is None:
            page.get_by_text("Añadir nueva experiencia").first.click()
            page.wait_for_timeout(2000)
            fid = page.locator("[data-open-popup-form^='experienceform_']").last.get_attribute("data-open-popup-form")
            f = page.locator(f"#{fid}")
        f.locator("input[name=Position]").fill(exp["cargo"])
        f.locator("input[name=CompanyName]").fill(exp["empresa"])
        f.locator("textarea[name=Description]").fill(" ".join((exp.get("funciones") or _funciones_defecto()).split()))
        y, m = str(exp["inicio"]).split("-")[:2]
        f.locator("select[name=StartMonth]").select_option(str(int(m)), force=True)
        f.locator("select[name=StartYear]").select_option(y, force=True)
        if exp.get("fin") is None:
            _ct_radio(f, "CurrentStatus", "True")
        else:
            _ct_radio(f, "CurrentStatus", "False")
            y, m = str(exp["fin"]).split("-")[:2]
            f.locator("select[name=EndMonth]").select_option(str(int(m)), force=True)
            f.locator("select[name=EndYear]").select_option(y, force=True)
        _ct_save(page, f)
        _ct_open(page)


def _ct_estudios(page: Page) -> None:
    e = _p()["educacion"]
    f = _ct_form(page, "educationform_", near_text=e["universidad"])
    f.locator("select[name=StudyLevelId]").select_option("6", force=True)          # Universidad / Carrera Profesional
    _ct_radio(f, "CurrentStatus", "True" if e["estado"] == "En curso" else "False")
    y, m = e["inicio"].split("-")
    f.locator("select[name=StartMonth]").select_option(str(int(m)), force=True)
    f.locator("select[name=StartYear]").select_option(y, force=True)
    _ct_save(page, f)
    # Estudios que el usuario pidió quitar porque no suman (perfil: portales.quitar_estudios)
    for quitar in _p().get("portales", {}).get("quitar_estudios", []):
        _ct_open(page)
        f = _ct_form(page, "educationform_", near_text=quitar)
        if f is not None:
            _ct_save(page, f, "Eliminar")


NIVEL_INGLES = {"A1": "Básico", "A2": "Básico", "B1": "Intermedio", "B2": "Intermedio", "C1": "Avanzado",
                "C2": "Avanzado"}


def _ct_idiomas(page: Page) -> None:
    nivel = NIVEL_INGLES.get(str(_p()["habilidades"]["ingles"]).upper(), "Intermedio")
    actual = [c for c in page.locator("a[data-remove-language]").all()
              if "inglés" in c.evaluate("e=>e.parentElement.innerText").lower()]
    if actual and nivel.lower() in actual[0].evaluate("e=>e.parentElement.innerText").lower():
        return
    for c in actual:
        c.click()
        _ct_confirm(page)
    _ct_open(page)
    page.locator("#add-language-button").click()
    page.wait_for_timeout(1500)
    # listas personalizadas sobre <select> ocultos: se escoge en el select y se avisa con 'change'
    lang = page.locator("select#LanguageSelected")
    lang.select_option(label="Inglés", force=True)
    lang.dispatch_event("change")
    page.wait_for_timeout(1200)
    lvl = page.locator("select[id*='Level'], select[name*='Level']").first
    log.info("niveles de idioma: %s", lvl.locator("option").all_inner_texts())
    lvl.select_option(label=nivel, force=True)
    lvl.dispatch_event("change")
    page.wait_for_timeout(3000)


def _ct_movilidad(page: Page) -> None:
    b = _p()["busqueda"]
    f = _ct_form(page, "additionalinfoform")
    _ct_radio(f, "DispToTravel", "1" if b.get("disponible_viajar") else "0")
    _ct_radio(f, "DispToChangeResidence", "1" if b.get("disponible_cambiar_residencia") else "0")
    _ct_radio(f, "HasDisability", "1" if _p()["personal"].get("discapacidad") else "0")
    _ct_save(page, f)


def _ct_progress(page: Page) -> str:
    m = re.search(r"(\d{1,3})%", page.inner_text("body")[page.inner_text("body").find("HdV Completada"):][:60])
    return m.group(1) + "%" if m else "?"


def sync_computrabajo(sections: tuple[str, ...] = ("personal", "resumen", "experiencias", "estudios", "idiomas",
                                                  "movilidad")) -> dict:
    fns = {"personal": _ct_personal, "resumen": _ct_resumen, "experiencias": _ct_experiencias,
           "estudios": _ct_estudios, "idiomas": _ct_idiomas, "movilidad": _ct_movilidad}
    out = {}
    with browser(CT_PROFILE, offscreen=True) as ctx:
        page = page_of(ctx)
        _ct_open(page)
        out["antes"] = _ct_progress(page)
        for sec in sections:
            try:
                fns[sec](page)
                out[sec] = "ok"
            except Exception as e:  # noqa: BLE001
                log.exception("computrabajo %s", sec)
                out[sec] = f"error: {e.__class__.__name__}: {str(e)[:200]}"
            _ct_open(page)
        out["despues"] = _ct_progress(page)
    return out
