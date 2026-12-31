"""Motor genérico de formularios: funciona en cualquier portal (Workday, SuccessFactors, Greenhouse,
Computrabajo, Easy Apply...). Lee los campos visibles, los responde con answers.py y los llena."""
import re
import unicodedata
from pathlib import Path
from dataclasses import dataclass, field

from playwright.sync_api import Page
from sqlmodel import Session

from app import profile, usuario
from app.portals.answers import answer, pick_option

COLLECT_JS = r"""
() => {
  const vis0 = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return (r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none') || el.type === 'file'; };
  // radios/casillas escondidos detrás de una etiqueta con diseño propio (Computrabajo y otros): cuenta la etiqueta
  const vis = el => vis0(el) || ((el.type === 'radio' || el.type === 'checkbox') &&
    !!((el.closest('label') && vis0(el.closest('label'))) ||
       (el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`) && vis0(document.querySelector(`label[for="${CSS.escape(el.id)}"]`)))));
  const labelOf = el => {
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return l.innerText; }
    if ((el.getAttribute('aria-label')||'').trim()) return el.getAttribute('aria-label');
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = lb.split(' ').map(i => (document.getElementById(i)||{}).innerText||'').join(' ').trim(); if (t) return t; }
    const wrap = el.closest('label'); if (wrap) return wrap.innerText;
    // etiqueta del mismo bloque aunque su "for" no apunte al campo (Cornerstone y otros)
    let q = el.parentElement;
    for (let i = 0; i < 4 && q; i++, q = q.parentElement) {
      const ls = q.querySelectorAll('label');
      if (ls.length === 1 && !ls[0].contains(el) && !ls[0].querySelector('input,select,textarea')) return ls[0].innerText;
      if (ls.length > 1 || q.tagName === 'FIELDSET') break;
    }
    const fs = el.closest('fieldset'); if (fs && fs.querySelector('legend')) return fs.querySelector('legend').innerText;
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const t = (p.querySelector('label, legend, [class*=label], [class*=question]')||{}).innerText;
      if (t) return t;
    }
    return el.placeholder || el.name || '';
  };
  const out = []; let i = 0; const radios = {};
  document.querySelectorAll('input, select, textarea').forEach(el => {
    let type = (el.tagName === 'SELECT') ? 'select' : (el.tagName === 'TEXTAREA') ? 'textarea' : (el.type || 'text');
    if (['hidden','submit','button','image','reset','search','password'].includes(type) || el.disabled || !vis(el)) return;
    if (/^(workExperience|education)-\d+--/.test(el.id || '')) return;   // bloques de experiencia: aparte
    if ((el.getAttribute('data-automation-id') || '').startsWith('dateSection')
        || el.closest('[data-automation-id=dateInputWrapper]')) return;   // fecha de Workday: se llena aparte
    // campos espejo ocultos de los combobox (react-select y similares)
    if (!['file','checkbox','radio'].includes(type) && (el.getAttribute('aria-hidden') === 'true' || getComputedStyle(el).opacity === '0' || el.tabIndex === -1)) return;
    // buscadores del sitio (cabecera, barra de búsqueda): no son parte del formulario de postulación
    if (type === 'search' || el.closest('header, nav, [role=search], form[action*="buscar" i], form[action*="search" i]')) return;
    // si hay una ventana de postulación abierta (Solicitud sencilla de LinkedIn y similares), solo cuenta lo de adentro
    const modal = document.querySelector('dialog[open]');
    if (modal && !modal.contains(el)) return;
    if (/^(buscar|search)$/i.test((el.getAttribute('aria-label') || el.placeholder || '').trim())) return;
    if (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-autocomplete')
        || el.getAttribute('data-uxi-widget-type') === 'selectinput') type = 'combobox';
    const idx = 'cp' + (i++); el.setAttribute('data-cp-idx', idx);
    if (type === 'radio') {
      const key = el.name || labelOf(el);
      const optLabel = (el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`)||{}).innerText
        || (el.closest('label')||{}).innerText || el.value;
      if (!radios[key]) {
        // la pregunta: leyenda del fieldset, o el primer texto del bloque que no sea una de las opciones
        const grp = el.closest('[role=radiogroup]');
        const grpLb = grp && grp.getAttribute('aria-labelledby');
        let q = (grpLb && grpLb.split(' ').map(i => (document.getElementById(i)||{}).innerText||'').join(' ').trim())
          || el.closest('fieldset')?.querySelector('legend')?.innerText || '';
        if (!q) {
          const opts = [...document.getElementsByName(el.name)].map(r => ((r.closest('label')||{}).innerText||r.value||'').trim());
          let p = (el.closest('label') || el).parentElement;
          for (let k = 0; k < 5 && p && !q; k++, p = p.parentElement) {
            const first = (p.innerText || '').split(String.fromCharCode(10)).map(x => x.trim()).find(x => x && !opts.includes(x));
            if (first) q = first;
          }
        }
        const req = el.required || !!(grp && grp.getAttribute('aria-required') === 'true');
        radios[key] = {idx, type:'radio', name:key, label: q || labelOf(el), required: req, options: [], optIdx: []}; out.push(radios[key]);
      }
      radios[key].options.push((optLabel||'').trim()); radios[key].optIdx.push(idx); return;
    }
    if (type === 'combobox' && el.getAttribute('data-uxi-widget-type') === 'selectinput') {
      const ff = el.closest('[data-automation-id^=formField]') || el.closest('[data-automation-id=multiSelectContainer]') || el.parentElement;
      const instr = ff && ff.querySelector('[data-automation-id=promptAriaInstruction]');
      const n = instr ? parseInt(((instr.innerText || instr.textContent || '').match(/\d+/) || ['0'])[0], 10) : 0;
      const pill = ff && ff.querySelector('[data-automation-id=selectedItem], [data-automation-id=promptSelectionLabel]:not(:empty)');
      if (n > 0 || (pill && (pill.innerText || pill.textContent || '').trim())) return;   // ya tiene una opción escogida
    }
    if (type === 'file') {
      // Greenhouse: el <label> del archivo dice solo «Attach»; el enunciado real está en el grupo
      const grp = el.closest('[role=group][aria-labelledby], .file-upload');
      const gl = grp && (document.getElementById(grp.getAttribute('aria-labelledby') || '') || grp.querySelector('.upload-label, [class*=label]'));
      if (gl && (gl.innerText || '').trim()) {
        const t = gl.innerText.trim();
        out.push({idx, type, name: el.name || el.id || '', label: t.slice(0, 300),
          required: el.required || grp.getAttribute('aria-required') === 'true' || /\*\s*$/.test(t),
          value: '', checked: false, options: []});
        return;
      }
    }
    out.push({idx, type, name: el.name || el.id || '', label: (labelOf(el)||'').trim().slice(0,300),
      required: el.required || el.getAttribute('aria-required') === 'true' || /\*\s*$/.test((labelOf(el)||'').trim()),
      value: el.value || '', checked: !!el.checked,
      options: type === 'select' ? [...el.options].map(o => o.text.trim()) : []});
  });
  // Workday: las listas son botones que abren un menú (aria-haspopup=listbox)
  document.querySelectorAll('button[aria-haspopup=listbox]').forEach(el => {
    if (!vis0(el) || el.disabled || el.closest('header, nav')) return;
    const aria = el.getAttribute('aria-label') || '';
    // el enunciado puede estar en varios sitios según la página de Workday: se toma el primero que sea texto de verdad
    const limpio = (t) => (t || '').replace(/\s*(select one|selecciona( uno| una opci[oó]n)?|required|obligatorio)\s*/gi, ' ')
      .replace(/\s+/g, ' ').trim();
    const esTexto = (t) => t && /\s/.test(t) && !/^[0-9a-f-]{16,}$/i.test(t);
    const ff = el.closest('[data-automation-id^="formField"]');
    const fs = el.closest('fieldset');
    const lbIds = (el.getAttribute('aria-labelledby') || '').split(' ').filter(Boolean);
    const cands = [
      fs && fs.querySelector('legend') && fs.querySelector('legend').innerText,
      ff && ff.querySelector('label, legend') && ff.querySelector('label, legend').innerText,
      el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`) && document.querySelector(`label[for="${CSS.escape(el.id)}"]`).innerText,
      lbIds.map(i => (document.getElementById(i) || {}).innerText || '').join(' '),
      aria,
      labelOf(el),
      ff && (ff.innerText || '').split(String.fromCharCode(10))[0],
      fs && (fs.innerText || '').split(String.fromCharCode(10))[0],
    ].map(limpio);
    let lab = cands.find(esTexto) || cands.find(Boolean) || '';
    const idx = 'cp' + (i++); el.setAttribute('data-cp-idx', idx);
    const val = (el.innerText || '').trim();
    out.push({idx, type: 'listbox', name: el.name || el.id || '', label: lab.slice(0, 300),
      required: el.getAttribute('aria-required') === 'true' || /required/i.test(aria) || /\*\s*$/.test(labelOf(el) || ''),
      value: /^(select one|selecciona|seleccione|--)/i.test(val) ? '' : val, checked: false, options: []});
  });
  return out;
}
"""


@dataclass
class FillResult:
    filled: list[str] = field(default_factory=list)
    unanswered: list[str] = field(default_factory=list)       # preguntas sin respuesta (obligatorias)
    skipped_optional: list[str] = field(default_factory=list)


def doc_path(tipo: str) -> str | None:
    from app import usuario
    p = usuario.archivo((profile.load_profile().get("documentos") or {}).get(tipo))
    return str(p) if p and p.exists() else None


# Vacante que se está llenando: decide qué hoja de vida adjuntar (la pone queue.submit)
VACANTE = usuario.PorHilo(texto="", cv=None)       # cada hilo llena su propia vacante


def cv_path() -> str | None:
    from app import cv_builder
    slot = cv_builder.pick(VACANTE["texto"]) if VACANTE["texto"] else None
    if slot:
        VACANTE["cv"] = slot["nombre"]
        from app import usuario
        f = usuario.archivo(slot.get("archivo"))
        if f and f.exists():
            return str(f)
    return doc_path("cv")


def collect(page: Page) -> list[dict]:
    return page.evaluate(COLLECT_JS)


# Campos que el programa corrige aunque ya tengan algo (el portal o un intento anterior los llenó mal)
CORREGIR_RE = re.compile(r"middle name|highest degree|degree earned|currently pursuing|nivel educativo|father.?s|mother.?s|apellido (paterno|materno)|(primer|segundo) apellido|extension|\bext\b|"
                         r"phone number|n[uú]mero de (tel[eé]fono|celular)", re.I)
TEL_RE = re.compile(r"phone|tel[eé]fono|celular|m[oó]vil|mobile", re.I)


def _nacional(tel: str) -> str:
    """'+57 300 000 0000' -> '3000000000' (cuando el indicativo va en otro campo)."""
    d = re.sub(r"\D", "", tel or "")
    return d[2:] if d.startswith("57") and len(d) == 12 else d


def fill_listbox(page: Page, loc, session: Session, label: str, answer_text: str | None, use_llm: bool) -> bool:
    """Lista de Workday: abre el menú, escoge la opción y la marca."""
    loc.click()
    page.wait_for_timeout(800)
    opts = _options(page)
    choice = pick_option(answer_text, opts) if (answer_text and opts) else None
    if not choice and opts and use_llm:
        a2 = answer(session, label, "select", opts, None, True)
        choice = pick_option(a2, opts) if a2 else None
    if not choice:
        page.keyboard.press("Escape")
        return False
    page.locator("[role=option]", has_text=choice).first.click()
    page.wait_for_timeout(500)
    return True


def fill_fechas_workday(page: Page, session: Session, res: "FillResult") -> None:
    """Workday pide las fechas en casillas separadas (Month / Day / Year) dentro de un dateInputWrapper."""
    cajas = page.locator("[data-automation-id=dateInputWrapper]:visible")
    for i in range(cajas.count()):
        caja = cajas.nth(i)
        if caja.evaluate("e => !!e.closest('[id^=workExperience-], [id^=education-], [data-fkit-id^=workExperience-], [data-fkit-id^=education-]')"):
            continue          # las llena fill_experiencia_workday con los datos del perfil
        try:
            spins = caja.locator("input[role=spinbutton], input[data-automation-id^=dateSection]")
            if not spins.count() or all((spins.nth(k).input_value() or "").strip() for k in range(spins.count())):
                continue
            q = caja.evaluate("""e => {
                const fs = e.closest('fieldset'); if (fs && fs.querySelector('legend')) return fs.querySelector('legend').innerText;
                const ff = e.closest('[data-automation-id^="formField"]');
                if (ff && ff.querySelector('label, legend')) return ff.querySelector('label, legend').innerText;
                let p = e; for (let k = 0; k < 5 && p.parentElement; k++) p = p.parentElement;
                return p.innerText; }""")
            q = re.sub(r"current value is.*$", "", q or "", flags=re.I | re.S).strip()[:400]
            a = answer(session, q, "date", None, None, True)
            mt = re.match(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", a or "")
            if not mt:
                res.unanswered.append(q[:150] or "Fecha")
                continue
            y, mo, d = mt.group(1), int(mt.group(2)), int(mt.group(3) or 1)
            valores = {"month": f"{mo:02d}", "day": f"{d:02d}", "year": y}
            partes = []
            for k in range(spins.count()):
                sp = spins.nth(k)
                tipo = ((sp.get_attribute("aria-label") or "") + " " + (sp.get_attribute("data-automation-id") or "")).lower()
                parte = ("month" if re.search(r"month|mes", tipo) else "day" if re.search(r"day|d[ií]a", tipo)
                         else "year" if re.search(r"year|a[ñn]o", tipo) else None)
                if parte:
                    partes.append((parte, sp))

            def puesta() -> bool:
                # Workday no siempre cambia value: mira aria-valuetext («MM» -> «06») o lo que se ve
                for _p, sp in partes:
                    vt = (sp.get_attribute("aria-valuetext") or sp.input_value() or "").strip()
                    if not vt or not re.search(r"\d", vt):
                        return False
                return bool(partes)

            # 1) como una persona: clic en el mes y escribir todo seguido; Workday pasa solo al día y al año
            #    (las casillas de día y año no aceptan foco directo: tabindex=-1)
            primera = partes[0][1] if partes else None
            if primera is not None:
                try:
                    primera.click(force=True, timeout=3000)
                except Exception:  # noqa: BLE001
                    primera.evaluate("e => e.focus()")
                page.wait_for_timeout(250)
                page.keyboard.type("".join(valores[p] for p, _ in partes), delay=140)
                page.wait_for_timeout(500)
            # 2) parte por parte, enfocando cada casilla
            if not puesta():
                for parte, sp in partes:
                    sp.evaluate("e => e.focus()")
                    page.wait_for_timeout(150)
                    page.keyboard.type(valores[parte], delay=140)
                    page.wait_for_timeout(250)
            # 3) llenado directo de cada casilla
            if not puesta():
                for parte, sp in partes:
                    try:
                        sp.fill(valores[parte], force=True, timeout=3000)
                    except Exception:  # noqa: BLE001
                        pass
            page.keyboard.press("Tab")
            page.wait_for_timeout(700)
            if puesta() or re.search(r"\d{1,2}\D+\d{1,2}\D+\d{4}|\d{1,2}\D+\d{4}", caja.inner_text()):
                res.filled.append(q[:60])
            else:
                res.unanswered.append(f"Fecha (no pude escribirla en el calendario): {q[:100]}")
        except Exception as e:  # noqa: BLE001
            res.unanswered.append(f"Fecha (error al escribirla: {e.__class__.__name__}): {q[:80]}")


def escribir_fecha_workday(page: Page, caja, y: int, mo: int, d: int = 1) -> bool:
    """Escribe la fecha en las casillas de Workday (solo el mes recibe foco; Workday pasa solo al resto)."""
    spins = caja.locator("input[role=spinbutton]")
    partes = []
    for k in range(spins.count()):
        sp = spins.nth(k)
        tipo = ((sp.get_attribute("aria-label") or "") + " " + (sp.get_attribute("data-automation-id") or "")).lower()
        parte = ("month" if re.search(r"month|mes", tipo) else "day" if re.search(r"day|d[ií]a", tipo)
                 else "year" if re.search(r"year|a[ñn]o", tipo) else None)
        if parte:
            partes.append((parte, sp))
    if not partes:
        return False
    val = {"month": f"{mo:02d}", "day": f"{d:02d}", "year": str(y)}

    def bien() -> bool:
        for p, sp in partes:
            vt = (sp.get_attribute("aria-valuetext") or sp.input_value() or "").strip()
            if vt.lstrip("0") != val[p].lstrip("0"):
                return False
        return True
    if bien():
        return True
    try:
        partes[0][1].click(force=True, timeout=3000)
    except Exception:  # noqa: BLE001
        partes[0][1].evaluate("e => e.focus()")
    page.keyboard.press("Control+A")
    page.keyboard.type("".join(val[p] for p, _ in partes), delay=140)
    page.wait_for_timeout(400)
    if not bien():
        for p, sp in partes:
            sp.evaluate("e => e.focus()")
            page.keyboard.type(val[p], delay=140)
            page.wait_for_timeout(200)
    page.keyboard.press("Tab")
    page.wait_for_timeout(300)
    return bien()


def fill_experiencia_workday(page: Page, res: "FillResult") -> None:
    """Bloques «Experiencia laboral» de Workday (workExperience-N--...): se llenan con las experiencias del perfil,
    de la más reciente a la más antigua. Nada inventado: lo que no está en el perfil queda vacío."""
    titulos = page.locator("input[id^=workExperience-][id$='--jobTitle']:visible")
    if not titulos.count():
        return
    exps = sorted((profile.load_profile().get("experiencia") or []), key=lambda e: str(e.get("inicio") or ""), reverse=True)
    for k in range(titulos.count()):
        if k >= len(exps):
            break
        e = exps[k]
        pref = titulos.nth(k).get_attribute("id").rsplit("--", 1)[0]

        def campo(nombre):
            return page.locator(f"[id='{pref}--{nombre}']")
        try:
            for nombre, valor in (("jobTitle", e.get("cargo")), ("companyName", e.get("empresa")),
                                  ("location", e.get("ciudad") or "Bogotá"), ("roleDescription", e.get("funciones"))):
                c = campo(nombre)
                if c.count() and valor and not (c.first.input_value() or "").strip():
                    c.first.fill(str(valor)[:2000])
            actual = not e.get("fin")
            chk = campo("currentlyWorkHere")
            if chk.count():
                if actual and not chk.first.is_checked():
                    chk.first.check(force=True)
                elif not actual and chk.first.is_checked():
                    chk.first.uncheck(force=True)
                page.wait_for_timeout(400)
            for nombre, fecha in (("startDate", e.get("inicio")), ("endDate", None if actual else e.get("fin"))):
                m = re.match(r"(\d{4})-(\d{1,2})", str(fecha or ""))
                caja = page.locator(f"[id='{pref}--{nombre}'] [data-automation-id=dateInputWrapper], "
                                    f"[data-fkit-id='{pref}--{nombre}'] [data-automation-id=dateInputWrapper]").first
                if m and caja.count():
                    escribir_fecha_workday(page, caja, int(m.group(1)), int(m.group(2)))
            res.filled.append(f"Experiencia {k + 1}: {e.get('empresa')}")
        except Exception as ex:  # noqa: BLE001
            res.unanswered.append(f"Experiencia {k + 1} ({e.get('empresa')}): {ex.__class__.__name__}")


def _sin_nombre_repetido(page: Page, campos: list[dict]) -> None:
    """«Nombre(s) de pila: Ana María» + «Segundo nombre: David» = Ana María María. Si el campo de nombres ya
    trae el segundo nombre, el de segundo nombre se vacía (y no se vuelve a llenar)."""
    nombres = next((c for c in campos if re.search(r"de pila|given name|first name|^nombres?\b|nombre\(s\)", c["label"] or "", re.I)
                    and not re.search(r"segundo|middle", c["label"] or "", re.I)), None)
    segundo = next((c for c in campos if re.search(r"segundo nombre|middle name", c["label"] or "", re.I)), None)
    if not (nombres and segundo):
        return
    completo = str((profile.load_profile().get("personal") or {}).get("nombres") or "")
    if len(completo.split()) < 2:
        return
    loc_n = page.locator(f"[data-cp-idx='{nombres['idx']}']")
    loc_s = page.locator(f"[data-cp-idx='{segundo['idx']}']")
    try:
        if not (loc_n.input_value() or "").strip():
            loc_n.fill(completo)
        if completo.split()[1].lower() in (loc_n.input_value() or "").lower():
            if (loc_s.input_value() or "").strip():
                loc_s.fill("")
            campos.remove(segundo)
    except Exception:  # noqa: BLE001
        pass


def fill_page(page: Page, session: Session, cover_letter: str | None = None, use_llm: bool = True) -> FillResult:
    res = FillResult()
    fill_experiencia_workday(page, res)
    fill_fechas_workday(page, session, res)
    campos = collect(page)
    # ¿el indicativo del país va en un campo aparte? Entonces el teléfono va solo con los dígitos nacionales
    IND_RE = r"country phone code|c[oó]digo (telef[oó]nico )?(de )?pa[ií]s|indicativo|country code|^prefijo"
    indicativo_aparte = any(re.search(IND_RE, c["label"] or "", re.I) for c in campos)
    if not indicativo_aparte:       # el campo del indicativo puede estar ya escogido (y no aparece entre los pendientes)
        try:
            indicativo_aparte = bool(re.search(IND_RE.replace("^", ""), page.inner_text("body")[:30000], re.I))
        except Exception:  # noqa: BLE001
            pass
    _sin_nombre_repetido(page, campos)
    for f in campos:
        label, typ = f["label"] or f["name"], f["type"]
        loc = page.locator(f"[data-cp-idx='{f['idx']}']")
        try:
            if typ == "file":
                cv = cv_path()
                low = (label + " " + f["name"]).lower()
                # campo de carta: no se sube la hoja de vida ahí (la carta va escrita donde el formulario lo permite)
                if re.search(r"cover|carta|motivation|motivaci", low):
                    if f.get("required") and cv:
                        loc.set_input_files(cv)
                        res.filled.append(label or "Carta")
                    else:
                        res.skipped_optional.append(label or "Carta")
                    continue
                # documentos que el usuario no tiene (tarjeta profesional, diploma, cédula…): la hoja de vida NO va ahí
                if re.search(r"tarjeta profesional|professional card|matr[ií]cula profesional|diploma|acta de grado|"
                             r"c[eé]dula|identity document|id card|passport|pasaporte|libreta militar|certificad(o|os)?(?! (de notas|acad))\b|certificates?\b|"
                             r"diplomas?|referencias?|references?|portafolio|portfolio|^\s*otros?\b|^\s*other\b", low):
                    (res.unanswered if f.get("required") else res.skipped_optional).append(label or "Documento")
                    continue
                if re.search(r"transcript|notas|calificaciones|grades|certificado acad|academic record", low):
                    notas = doc_path("certificado_notas")
                    if notas:
                        loc.set_input_files(notas)
                        res.filled.append(label or "Certificado de notas")
                    elif f.get("required"):
                        # el texto «certificado de notas» hace que la vacante se reintente sola al subirlo
                        res.unanswered.append("Falta tu certificado de notas: súbelo en Tu perfil y se envía sola")
                    continue
                # la hoja de vida ya está subida en esta página (cada vuelta del formulario la volvía a subir:
                # en un Workday quedó 5 veces)
                if cv and Path(cv).name.lower() in page.inner_text("body").lower():
                    borrar = page.locator("[data-automation-id=delete-file]:visible")
                    for _ in range(max(0, borrar.count() - 1)):
                        try:
                            borrar.last.click(timeout=3000)
                            page.wait_for_timeout(800)
                        except Exception:  # noqa: BLE001
                            break
                    res.filled.append("CV (ya estaba)")
                    continue
                if cv and any(k in (label + f["name"]).lower() for k in ("cv", "resume", "curr", "hoja", "archivo", "file", "document")):
                    loc.set_input_files(cv)
                    res.filled.append(label or "CV")
                elif cv and not res.filled.count("CV"):
                    loc.set_input_files(cv)
                    res.filled.append("CV")
                continue
            if typ == "checkbox":
                low = label.lower()
                if any(k in low for k in ("términos", "terminos", "terms", "privacidad", "privacy", "tratamiento de datos",
                                          "habeas", "acepto", "i agree", "autorizo")):
                    if not f.get("checked"):
                        try:
                            loc.check(timeout=3000)
                        except Exception:  # noqa: BLE001
                            loc.evaluate("e => { const l = e.closest('label') || (e.id && document.querySelector("
                                         "`label[for=\"${e.id}\"]`)); (l || e).click(); }")
                    res.filled.append(label[:60])
                continue
            corregir = bool(CORREGIR_RE.search(label))
            # si el usuario dejó una respuesta guardada para esta pregunta, reemplaza lo que haya escrito antes el programa
            if not corregir and f.get("value") and typ in ("text", "textarea"):
                from app.portals.answers import guardada
                g = guardada(session, label)
                corregir = bool(g and g.strip() != (f.get("value") or "").strip())
            # ya lleno, salvo que solo tenga el indicativo del país (+57) que el portal pone en el teléfono
            if f.get("value") and typ not in ("select", "radio") and not re.fullmatch(r"\s*\+?\d{1,3}\s*", f["value"]) \
                    and not corregir:
                continue      # ya lleno (autollenado del portal o CV)
            a = answer(session, label, typ, f.get("options"), cover_letter, use_llm)
            if a and indicativo_aparte and typ not in ("listbox", "select", "combobox") and TEL_RE.search(label) \
                    and not re.search(r"type|tipo|code|c[oó]digo|indicativo", label, re.I):
                a = _nacional(a)
            if corregir and f.get("value"):
                if a is None and re.search(r"extension|\bext\b|middle name", label, re.I):
                    loc.fill("")                  # extensión mal llenada: se deja vacía
                    continue
                if a is None or a.strip() == f["value"].strip():
                    continue
            if typ == "listbox":
                if f.get("value") and not (corregir and a):
                    continue                      # ya escogida
                if f.get("value") and pick_option(a, [f["value"]]):
                    continue                      # ya tiene la opción correcta
                if fill_listbox(page, loc, session, label, a, use_llm):
                    res.filled.append(label[:60])
                else:
                    (res.unanswered if f.get("required") else res.skipped_optional).append(label)
                continue
            if a is None and f.get("required") and re.search(r"g[eé]nero|gender|sexo", label, re.I):
                ops = f.get("options") or []
                a = next((o for o in ops if re.search(r"prefiero no|prefer not|no (deseo|quiero) (responder|decir)", o, re.I)),
                         None) or (profile.load_profile().get("personal") or {}).get("genero")
            if a is None:
                (res.unanswered if f.get("required") else res.skipped_optional).append(label)
                continue
            if typ == "combobox":
                if not fill_combobox(page, loc, a):
                    (res.unanswered if f.get("required") else res.skipped_optional).append(label)
                    continue
            elif typ == "select":
                opt = pick_option(a, f["options"])
                if not opt:
                    (res.unanswered if f.get("required") else res.skipped_optional).append(label)
                    continue
                loc.select_option(label=opt)
            elif typ == "radio":
                opt = pick_option(a, f["options"])
                if not opt:
                    (res.unanswered if f.get("required") else res.skipped_optional).append(label)
                    continue
                r = page.locator(f"[data-cp-idx='{f['optIdx'][f['options'].index(opt)]}']")
                # clic en la etiqueta (dispara los eventos del formulario); si no hay, marcar directo
                if not r.evaluate("e => { const l = e.closest('label') || (e.id && document.querySelector(`label[for=\"${e.id}\"]`));"
                                  " if (l) { l.click(); return e.checked; } return false; }"):
                    r.check(force=True)
            else:
                loc.fill(a)
            res.filled.append(label[:60])
        except Exception:  # noqa: BLE001  (campo raro: no bloquea el resto)
            if f.get("required"):
                res.unanswered.append(label)
    lugares_google(page)
    return res


def lugares_google(page: Page) -> None:
    """Direcciones con autocompletado de Google (input.pac-target-input): no basta escribir, hay que escoger
    una sugerencia para que el portal llene ciudad y país. Si Google no reconoce la dirección exacta, se
    escoge la ciudad (Bogotá), que es un dato cierto del perfil."""
    try:
        campos = page.locator("input.pac-target-input:visible")
        for i in range(campos.count()):
            c = campos.nth(i)
            valor = (c.input_value() or "").strip()
            if not valor:
                continue
            # ya escogida (el portal llenó sus campos ocultos de ciudad/país y no marca error): no se toca
            resuelta = c.evaluate("""e => /,/.test(e.value) && [...(e.closest('fieldset, .form-group, div') || e.parentElement).querySelectorAll('input[type=hidden]')]
                   .some(h => h.value)""")
            if resuelta:
                continue
            ciudad = (profile.load_profile().get("personal") or {}).get("ciudad") or "Bogotá"
            for texto in (f"{valor.replace('Cr ', 'Carrera ').replace('#', '')}, {ciudad}", f"{ciudad}, Colombia"):
                c.click()
                c.fill("")
                c.press_sequentially(texto, delay=80)
                sugerida = page.locator(".pac-container .pac-item:visible")
                for _ in range(12):
                    page.wait_for_timeout(400)
                    if sugerida.count():
                        break
                if sugerida.count():
                    sugerida.first.click()
                    page.wait_for_timeout(1000)
                    if (c.input_value() or "").strip():
                        break
    except Exception:  # noqa: BLE001
        pass


def _options(page: Page) -> list[str]:
    return page.evaluate("""() => [...document.querySelectorAll('[role=option]')]
        .filter(o => o.getBoundingClientRect().height > 0).map(o => o.innerText.trim()).filter(Boolean).slice(0, 300)""")


OPCION_SEL = "[role=option]:visible, [data-automation-id=promptOption]:visible, [data-automation-id=menuItem]:visible"


def _own_options(page: Page, loc) -> tuple[list[str], object]:
    """Opciones del propio combobox (su listbox por aria-controls); si no lo declara, las de la página.
    Workday: las opciones de sus buscadores son [data-automation-id=promptOption]."""
    lb = loc.get_attribute("aria-controls") or loc.get_attribute("aria-owns")
    scope = page.locator(f"[id='{lb}']") if lb else page
    if lb and not scope.locator(OPCION_SEL).count():
        scope = page
    opts = [t.strip().split("\n")[0] for t in scope.locator(OPCION_SEL).all_inner_texts() if t.strip()]
    return opts, scope


def _volcar_opciones(page: Page, loc, answer_text: str) -> None:
    """Si no se pudo escoger, guarda cómo está armado el menú (logs/capturas/combo-*.txt del usuario) para arreglarlo."""
    try:
        from datetime import datetime

        from app import usuario
        d = usuario.ruta("logs", "capturas")
        d.mkdir(parents=True, exist_ok=True)
        html = page.evaluate("""() => {
          const pops = [...document.querySelectorAll('[role=listbox], [data-automation-id=activeListContainer], [data-automation-id*=popup], [role=dialog]')]
            .filter(e => e.getBoundingClientRect().height > 0);
          return pops.map(e => e.outerHTML.replace(/<svg[\\s\\S]*?<\\/svg>/g, '').slice(0, 6000)).join('\\n---\\n'); }""")
        (d / f"combo-{datetime.now():%Y%m%d-%H%M%S}.txt").write_text(
            f"respuesta: {answer_text}\ncampo: {loc.evaluate('e => e.outerHTML.slice(0, 800)')}\n\n{html}", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _ya_escogido(loc, answer_text: str) -> bool:
    """¿El combobox (react-select) ya muestra una opción que corresponde a la respuesta?"""
    try:
        val = loc.evaluate("""e => { const c = e.closest('.select__control, [class*=control]');
            const v = c && c.querySelector('.select__single-value, [class*=singleValue]'); return v ? v.innerText : ''; }""")
    except Exception:  # noqa: BLE001
        return False
    sin = lambda t: unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return bool(val) and sin(answer_text).split(",")[0].strip() in sin(val)


def fill_combobox(page: Page, loc, answer_text: str) -> bool:
    """Lista desplegable con buscador: abre, elige la opción que corresponde; si son muchas, escribe para
    filtrar y espera los resultados (algunas, como la ciudad, se cargan desde internet)."""
    loc.click()
    page.wait_for_timeout(500)
    opts, scope = _own_options(page, loc)
    choice = pick_option(answer_text, opts) if opts else None
    if not choice:
        loc.fill("")
        loc.press_sequentially(answer_text[:40], delay=60)
        for k in range(16):
            page.wait_for_timeout(500)
            if k == 2:
                loc.press("Enter")            # Workday busca al dar Enter
            opts, scope = _own_options(page, loc)
            choice = pick_option(answer_text, opts) or (opts[0] if len(opts) == 1 else None)
            if choice:
                break
    if not choice:
        page.keyboard.press("Escape")
        if _ya_escogido(loc, answer_text):     # el Enter de búsqueda ya dejó escogida la opción (Greenhouse: ciudad)
            return True
        _volcar_opciones(page, loc, answer_text)
        return False
    scope.locator(OPCION_SEL).filter(has_text=choice).first.click()
    page.wait_for_timeout(700)
    # Workday a veces abre un segundo nivel (p. ej. «Redes sociales» > «LinkedIn»): se escoge ahí también
    opts2, scope2 = _own_options(page, loc)
    if opts2 and choice not in opts2:
        c2 = pick_option(answer_text, opts2)
        if c2:
            scope2.locator(OPCION_SEL).filter(has_text=c2).first.click()
            page.wait_for_timeout(500)
    page.keyboard.press("Escape")
    return True


NEXT_RE =r"^(siguiente|continuar|next|continue|guardar y (continuar|avanzar|seguir)|save and (continue|next)|revisar|review)\b"
SUBMIT_RE = r"^(?!enviar (candidatura|solicitud) ahora)(enviar( solicitud| postulación)?|guardar y enviar|save and submit|submit( application)?|postular(me)?|aplicar|apply|finalizar|send application)\b"


def click_any(page: Page, pattern: str) -> bool:
    """Como click_button, pero también enlaces y textos con apariencia de botón (p. ej. «Apply now» en Cornerstone)."""
    if click_button(page, pattern):
        return True
    rx = re.compile(pattern, re.I)
    for loc in (page.get_by_role("link", name=rx), page.get_by_text(rx)):
        for i in range(min(loc.count(), 6)):
            el = loc.nth(i)
            try:
                if el.is_visible():
                    el.click()
                    page.wait_for_timeout(2500)
                    return True
            except Exception:  # noqa: BLE001
                continue
    return False


_TOCABLE_JS = """e => { const r = e.getBoundingClientRect(); if (!r.width || !r.height) return false;
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  if (y < 0 || y > innerHeight) { e.scrollIntoView({block: 'center'}); return true; }
  const top = document.elementFromPoint(x, y); return !!top && (top === e || e.contains(top) || top.contains(e)); }"""


def click_button(page: Page, pattern: str) -> bool:
    """Toca el botón que coincide. Si hay varios (p. ej. «Siguiente» de un carrusel detrás de la ventana de
    LinkedIn y el «Siguiente» de la ventana), prefiere el que de verdad se puede tocar (no está tapado)."""
    btn = page.get_by_role("button", name=re.compile(pattern, re.I))
    candidatos = []
    for i in range(btn.count()):
        b = btn.nth(i)
        try:
            if b.is_visible() and b.is_enabled():
                candidatos.append(b)
        except Exception:  # noqa: BLE001
            continue
    if not candidatos:
        return False
    elegido = candidatos[0]
    for b in candidatos:
        try:
            if b.evaluate(_TOCABLE_JS):
                elegido = b
                break
        except Exception:  # noqa: BLE001
            continue
    elegido.click(timeout=8000)
    page.wait_for_timeout(1500)
    return True
