"""Pandapé (portal de empleo de las empresas en Computrabajo: <empresa>.pandape.computrabajo.com).

Flujo real (1 dic 2026):
  /Detail/<id>  -> menú «APLICAR A ESTE PROCESO» -> opción Computrabajo = /ApplyCT/<id>
  /ApplyCT/<id> -> «¿Cuál es tu correo?» -> CONTINUAR
  /Apply        -> una sola página larga: «Importar datos» desde Computrabajo, datos personales, perfil,
                   salario, dos casillas de autorización y SIGUIENTE
  cuestionario  -> preguntas de opción (una por pantalla) con «Siguiente pregunta» y «Concluir la Aplicación»

Los campos se llenan por su nombre interno (estable), no por la etiqueta (las listas no tienen etiqueta enlazada).
El número de documento es opcional en Pandapé y NO se escribe."""
import logging
import re

from playwright.sync_api import Page
from sqlmodel import Session

from app import profile
from app.browser import NeedsHuman
from app.portals import answers, forms

log = logging.getLogger(__name__)
LISTO_RE = re.compile(r"candidatura confirmada|resumesent|(candidatura|aplicaci[oó]n|postulaci[oó]n|inscripci[oó]n) (ha sido |fue )?(enviada|registrada|realizada|"
                      r"completada|recibida)|ya (te has inscrito|aplicaste|est[aá]s inscrito)|gracias por (tu inter[eé]s|aplicar|postularte)", re.I)


def es_pandape(url: str) -> bool:
    return "pandape" in (url or "")


def _p() -> dict:
    return profile.load_profile()


def _set(page: Page, name: str, valor: str, forzar: bool = False) -> None:
    el = page.locator(f"input[name='{name}']:visible, textarea[name='{name}']:visible").first
    if not el.count() or valor in (None, ""):
        return
    if forzar or not (el.input_value() or "").strip():
        el.fill(str(valor))


def _elegir(page: Page, name: str, texto: str, forzar: bool = False) -> None:
    el = page.locator(f"select[name='{name}']:visible").first
    if not el.count() or not texto:
        return
    actual = el.evaluate("e => e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ''")
    if not forzar and actual and not re.match(r"^\s*seleccione", actual, re.I):
        return
    opciones = el.evaluate("e => [...e.options].map(o => o.text.trim())")
    op = answers.pick_option(texto, opciones)
    if op:
        el.select_option(label=op)


def _js_elegir(page: Page, selector: str, patron: str) -> bool:
    """Escoge en un <select> (aunque esté en una sección plegada) la primera opción que cumpla el patrón."""
    return page.evaluate("""([sel, pat]) => {
      const s = document.querySelector(sel); if (!s) return false;
      const cur = s.options[s.selectedIndex];
      if (cur && cur.value && !/^\\s*seleccione/i.test(cur.text)) return true;
      const rx = new RegExp(pat, 'i'); const o = [...s.options].find(o => rx.test(o.text));
      if (!o) return false;
      s.value = o.value; s.dispatchEvent(new Event('change', {bubbles: true})); return true; }""", [selector, patron])


def _js_poner(page: Page, selector: str, valor: str, forzar: bool = False) -> None:
    page.evaluate("""([sel, v, f]) => { const e = document.querySelector(sel); if (!e) return;
      if (f || !e.value.trim()) { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true}));
        e.dispatchEvent(new Event('change', {bubbles: true})); e.dispatchEvent(new Event('blur', {bubbles: true})); } }""",
                  [selector, valor, forzar])


AREA_EXPERIENCIA = [  # cargo -> área en Pandapé
    (r"desarroll|software|sistemas|program|ingenier|tecnolog|seguridad|datos|analista de datos", r"inform[aá]tica|tecnolog|sistemas"),
    (r"venta|sales|comercial|account|closer|asesor comercial", r"venta|comercial"),
    (r"agente|call|cliente|servicio|soporte|analista y agente|atenci", r"atenci[oó]n|call|cliente|servicio"),
]


def _es_actual(empresa: str) -> bool:
    """¿El perfil dice que la persona sigue trabajando en esa empresa? (experiencia sin fecha de fin)"""
    n = lambda t: set(re.findall(r"[a-z0-9]{4,}", (t or "").lower()))  # noqa: E731
    return any(not x.get("fin") and n(empresa) & n(x.get("empresa")) for x in _p().get("experiencia") or [] if isinstance(x, dict))


def _arreglar_importados(page: Page) -> None:
    """Lo que viene de Computrabajo a veces llega incompleto y Pandapé no deja seguir: área de cada experiencia,
    nombre de cada estudio y la carrera en curso."""
    exps = page.locator(".js_divExperience")
    for i in range(exps.count()):
        e = exps.nth(i)
        cargo = (e.locator("input[name$='.Job']").first.input_value() or "").lower()
        # leído del PDF, el trabajo actual llega con la misma fecha de inicio y fin: se marca «Actualmente trabajo aquí»
        empresa = e.locator("input[name$='.Company']").first
        aqui = e.locator("input[type=checkbox][name$='.CurrentlyWorking']").first
        if empresa.count() and aqui.count() and _es_actual(empresa.input_value()) and not aqui.is_checked():
            aqui.evaluate("c => { c.click(); if (!c.checked) { c.checked = true; c.dispatchEvent(new Event('change', {bubbles: true})); } }")
        sel = e.locator("select[name$='.IdCategory1']").first
        if not sel.count():
            continue
        nombre = sel.get_attribute("name")
        for pat_cargo, pat_area in AREA_EXPERIENCIA:
            if re.search(pat_cargo, cargo) and _js_elegir(page, f"select[name='{nombre}']", pat_area):
                break
        else:
            _js_elegir(page, f"select[name='{nombre}']", r"otr")
    grado = str((_p().get("educacion") or {}).get("grado_estimado") or "")
    estudios = page.locator(".js_divStudy")
    for i in range(estudios.count()):
        e = estudios.nth(i)
        nivel = e.locator("select[name$='.IdStudy1']").first.evaluate("s => (s.options[s.selectedIndex] || {}).text || ''")
        nom = e.locator("input[name$='.Study']").first
        if nom.count() and not (nom.input_value() or "").strip():
            _js_poner(page, f"input[name='{nom.get_attribute('name')}']", nivel.strip())
        fin = e.locator("input[name$='.EndDate']").first
        if re.search(r"universidad|carrera profesional", nivel, re.I):
            cursando = e.locator("input[type=radio][value=Studying]").first
            if cursando.count() and not cursando.is_checked():
                cursando.evaluate("r => { r.checked = true; r.dispatchEvent(new Event('change', {bubbles: true})); r.click(); }")
            m = re.match(r"(\d{4})-(\d{2})", grado)
            if m and fin.count() and not (fin.input_value() or "").strip():
                _js_poner(page, f"input[name='{fin.get_attribute('name')}']", f"01/{m.group(2)}/{m.group(1)}")


def _marcar(page: Page, name: str) -> None:
    c = page.locator(f"input[type=checkbox][name='{name}']").first
    if c.count() and not c.is_checked():
        try:
            c.check(timeout=3000)
        except Exception:  # noqa: BLE001  (casilla con diseño propio: clic en su etiqueta)
            c.evaluate("e => { const l = e.closest('label') || (e.id && document.querySelector(`label[for=\"${e.id}\"]`)); (l || e).click(); }")


def _errores(page: Page) -> list[str]:
    return [t.strip() for t in page.locator(".field-validation-error:visible, .text-danger:visible, .error:visible").all_inner_texts()
            if t.strip()][:8]


def _perfil_texto(texto_vacante: str) -> str:
    """El perfil de la hoja de vida que mejor encaja con la vacante (mismos textos de los CV, nada inventado)."""
    try:
        from app import cv_builder
        v = cv_builder.pick(texto_vacante or "") or {}
        variante = cv_builder.variantes().get(v.get("auto")) or {}       # el texto está en la variante, no en la ranura
        t = re.sub(r"<[^>]+>", "", variante.get("perfil") or "").replace("&amp;", "&").strip()
        if not t:                                   # hojas de vida subidas por la persona: se arma con su perfil
            from app.queue import _quien_soy
            t = _quien_soy().strip()
        return t
    except Exception:  # noqa: BLE001
        return ""


def _importar(page: Page) -> None:
    """Trae experiencia y estudios. Primero de Computrabajo; si pide otra contraseña (secure.computrabajo.com),
    vuelve al formulario y los saca del PDF de la hoja de vida, que no necesita iniciar sesión."""
    from app.portals.adapters import _avisar, _quitar_cookies
    formulario = getattr(page, "_cp_pandape", None) or page.url   # /Apply abierto directo sale en blanco
    page.click("#btnImportFromCT")
    page.wait_for_timeout(7000)
    if not es_pandape(page.url) or "/Account/Login" in page.url:
        _avisar("paso", "Pandapé: Computrabajo pide otra contraseña; uso el PDF de tu hoja de vida")
        page.goto(formulario, wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        _quitar_cookies(page)
        _poner_correo(page)
    _quitar_cookies(page)
    vacio = lambda: not (page.locator("input[name=Name]").first.input_value() or "").strip()  # noqa: E731
    if page.locator("input[name=Name]").count() and vacio() and page.locator("#CvInputFile").count():
        cv = forms.cv_path()
        if cv:
            page.set_input_files("#CvInputFile", cv)
            for _ in range(12):
                page.wait_for_timeout(2000)
                if page.locator("input[name=Name]").count() and not vacio():
                    break
            _quitar_cookies(page)


def _poner_correo(page: Page) -> None:
    if page.locator("#BtnSendEmail:visible").count():
        page.fill("input[name=Email]", (_p().get("personal") or {}).get("correo_postulaciones", ""))
        page.click("#BtnSendEmail")
        page.wait_for_timeout(6000)


def datos_personales(page: Page, texto_vacante: str = "") -> None:
    per = _p().get("personal") or {}
    if page.locator("#btnImportFromCT:visible").count() and not (page.locator("input[name=Name]").input_value() or "").strip():
        _importar(page)
    _set(page, "Email", per.get("correo_postulaciones"))
    _set(page, "Name", per.get("nombres"), forzar=True)          # leídos de un PDF llegan incompletos
    _set(page, "Surname", per.get("apellidos"), forzar=True)
    fn = str(per.get("fecha_nacimiento") or "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", fn)
    bd = page.locator("input[name=BirthDate]:visible").first
    if m and bd.count() and not (bd.input_value() or "").strip():
        bd.fill(f"{m.group(3)}/{m.group(2)}/{m.group(1)}")        # sin clic: la etiqueta flotante lo tapa
        page.keyboard.press("Escape")
        page.locator("body").click(position={"x": 5, "y": 5})
        page.wait_for_timeout(300)
        # el calendario a veces borra la fecha al cerrarse
        _js_poner(page, "input[name=BirthDate]", f"{m.group(3)}/{m.group(2)}/{m.group(1)}")
    _elegir(page, "IdNationality", "Colombiano")
    _elegir(page, "IdIdentificationDocumentType", "Cédula de ciudadanía" if "dula" in str(per.get("tipo_documento", "")) else "")
    _elegir(page, "IdSex", per.get("genero") or "")
    _elegir(page, "IdMaritalStatus", per.get("estado_civil") or "")
    tel = re.sub(r"\D", "", str(per.get("telefono") or ""))
    tel = tel[2:] if tel.startswith("57") and len(tel) == 12 else tel
    # el prefijo 57 va en su propia casilla: el teléfono solo con los 10 dígitos (corrige si quedó con +57)
    for campo in ("Phone", "Phone2"):
        el = page.locator(f"input[name={campo}]:visible").first
        if el.count() and re.sub(r"\D", "", el.input_value() or "") != tel:
            el.fill(tel)
    _elegir(page, "IdLocation1", "Colombia")
    direccion = str(per.get("direccion") or "")
    if "#" in direccion:
        calle, numero = [x.strip() for x in direccion.split("#", 1)]
        mnum = re.match(r"(\d+)\s*(.*)$", numero)          # «127B-13» -> número 127, complemento «B-13»
        _set(page, "Address", calle, forzar=True)
        _set(page, "AddressNumber", mnum.group(1) if mnum else "", forzar=True)
        if mnum and mnum.group(2):
            _set(page, "AddressComplement", mnum.group(2).strip(" -"), forzar=True)
    else:
        _set(page, "Address", direccion)
    # salario deseado y tipo de vinculación
    b = _p().get("busqueda") or {}
    sal = b.get("aspiracion_salarial_cop")
    if sal:
        _js_poner(page, "input[name=SalaryMin]", str(int(sal)), forzar=True)
        _js_poner(page, "input[name=SalaryMax]", str(int(int(sal) * 1.2)), forzar=True)
    _js_elegir(page, "select[name=IdWorkingHour]", r"beca|pr[aá]ctica")
    _js_elegir(page, "select[name=IdContractWorkType]", r"aprendizaje")
    cargo = f"Practicante de {(_p().get('educacion') or {}).get('carrera') or 'Ingeniería de Sistemas'}"
    _js_poner(page, "input[name=Job]", cargo)
    _js_poner(page, "input[name=PreferredJob]", cargo)
    _js_poner(page, "textarea[name=Summary]", _perfil_texto(texto_vacante))
    _arreglar_importados(page)
    # autorizaciones de datos para la vacante (necesarias para postular)
    _marcar(page, "HasAcceptedTerms")
    _marcar(page, "HasAcceptedIJInformation")


def cuestionario(page: Page, session: Session, cover: str | None, enviar: bool = True) -> tuple[bool, list[str]]:
    """Responde las preguntas una a una. Devuelve (terminado, preguntas vistas). Sin enviar: se detiene antes de
    «Concluir la Aplicación»."""
    vistas = []
    for _ in range(30):
        page.wait_for_timeout(1200)
        if not page.locator("button:visible", has_text=re.compile(r"siguiente pregunta|concluir", re.I)).count():
            return True, vistas
        info = page.evaluate("""() => {
          const btn = [...document.querySelectorAll('button')].find(b => b.getBoundingClientRect().width > 0 &&
                         /siguiente pregunta|concluir/i.test(b.innerText));
          let caja = btn; for (let i = 0; i < 8 && caja; i++) { caja = caja.parentElement;
            if (caja && caja.querySelector('input[type=radio], textarea, input[type=text]')) break; }
          if (!caja) return null;
          const ops = [...caja.querySelectorAll('input[type=radio]')].map(r => {
            const l = (r.id && document.querySelector(`label[for="${CSS.escape(r.id)}"]`)) || r.closest('label') || r.parentElement;
            return { id: r.id, value: r.value, texto: (l ? l.innerText : '').trim() }; });
          const libre = caja.querySelector('textarea, input[type=text]');
          let texto = caja.innerText;
          for (const o of ops) texto = texto.replace(o.texto, '');
          texto = texto.replace(/siguiente pregunta|concluir la aplicaci[oó]n/ig, '').trim();
          return { texto, ops, libre: !!libre, final: /concluir/i.test(btn.innerText) };
        }""")
        if not info:
            return False, vistas
        # el bloque trae encabezado («Para completar la aplicación…», «Pregunta 1 de 2»): la pregunta es la línea
        # con «?» o, si no hay, la última que no sea encabezado
        lineas = [x.strip() for x in (info["texto"] or "").split("\n") if x.strip()]
        lineas = [x for x in lineas if not re.search(r"^pregunta \d+ de \d+$|para completar la aplicaci", x, re.I)]
        pregunta = (next((x for x in lineas if "?" in x), None) or (lineas[-1] if lineas else ""))[:300]
        vistas.append(pregunta)
        if info["ops"]:
            textos = [o["texto"] for o in info["ops"]]
            v = answers.answer(session, pregunta, "radio", textos, cover)
            op = answers.pick_option(v, textos) if v else None
            if not op:
                raise NeedsHuman(f"Pregunta nueva sin respuesta en Pandapé: «{pregunta[:120]}». Respóndela en Preguntas", page.url)
            o = info["ops"][textos.index(op)]
            page.evaluate("""(o) => { const r = document.getElementById(o.id) ||
                [...document.querySelectorAll('input[type=radio]')].find(x => x.value === o.value);
                const l = (r.id && document.querySelector(`label[for="${CSS.escape(r.id)}"]`)) || r.closest('label');
                (l || r).click(); if (!r.checked) { r.checked = true; r.dispatchEvent(new Event('change', {bubbles: true})); } }""", o)
        elif info["libre"]:
            v = answers.answer(session, pregunta, "textarea", None, cover)
            if not v:
                raise NeedsHuman(f"Pregunta nueva sin respuesta en Pandapé: «{pregunta[:120]}». Respóndela en Preguntas", page.url)
            page.locator("textarea:visible, input[type=text]:visible").last.fill(v)
        page.wait_for_timeout(500)
        if info["final"] and not enviar:
            return False, vistas
        page.locator("button:visible", has_text=re.compile(r"siguiente pregunta|concluir", re.I)).first.click()
        if info["final"]:
            page.wait_for_timeout(6000)
            return True, vistas
    return False, vistas


def llenar(page: Page, session: Session, cover: str | None, texto_vacante: str = "", enviar: bool = True) -> str:
    from app.portals.adapters import _avisar, _captura_form, _quitar_cookies
    m = re.search(r"(https://[^/]*pandape[^/]*)/Detail/(\d+)", page.url)
    if m:
        page.goto(f"{m.group(1)}/ApplyCT/{m.group(2)}", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
    page._cp_pandape = page.url
    _quitar_cookies(page)
    if page.locator("#BtnSendEmail:visible").count():
        _avisar("paso", "Pandapé: poniendo tu correo…")
        _poner_correo(page)
        _quitar_cookies(page)
    if LISTO_RE.search(page.inner_text("body")[:8000]):
        return "enviada"
    if not page.locator("#btnSendCV:visible").count():
        _captura_form(page, "Pandapé: no llegué al formulario")
        raise NeedsHuman("Pandapé pidió algo que el programa aún no conoce (mira la ventana)", page.url)
    _avisar("paso", "Pandapé: importando tus datos de Computrabajo y completando el formulario…")
    datos_personales(page, texto_vacante)
    page.wait_for_timeout(800)
    page.click("#btnSendCV")
    page.wait_for_timeout(6000)
    _quitar_cookies(page)
    if page.locator("#btnSendCV:visible").count() and _errores(page):
        errs = _errores(page)
        _captura_form(page, "Pandapé: el formulario marcó errores: " + " | ".join(errs))
        raise NeedsHuman("Pandapé marcó campos con error: " + " | ".join(errs[:4]), page.url)
    _avisar("paso", "Pandapé: respondiendo el cuestionario…")
    terminado, vistas = cuestionario(page, session, cover, enviar=enviar)
    log.info("pandapé preguntas: %s", vistas)
    if not enviar:
        return "ensayo: " + " || ".join(vistas)
    page.wait_for_timeout(3000)
    if terminado and (LISTO_RE.search(page.inner_text("body")[:8000]) or not page.locator("#btnSendCV:visible").count()):
        return "enviada"
    _captura_form(page, "Pandapé: no vi la confirmación")
    raise NeedsHuman("Pandapé no mostró la confirmación de la postulación (mira la ventana)", page.url)
