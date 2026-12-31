"""Postular en Magneto con la sesión de Google que el usuario inició en el Chrome normal (app/chrome_real.py).

Flujo de Magneto: en la página pública de la vacante (www.magneto365.com/co/empleos/...) el botón «Aplicar»
abre un cuestionario tipo chat, una pregunta a la vez (opciones con casillas, o texto), cada una con «Guardar»,
y al final «Enviar respuestas». Si la vacante no tiene preguntas, «Aplicar» envía directo.
La prueba de que quedó enviada es que aparezca en web.magneto365.com/profile/processes.

Ojo: no entrar a profile.magneto365.com: inicia otro flujo de sesión y cierra la de Google."""
import logging
import re
import unicodedata

from sqlmodel import Session

from app import chrome_real
from app.portals import answers
from app.portals.adapters import NeedsHuman, VacanteCerrada, _avisar, _cerrada

log = logging.getLogger(__name__)
PROCESOS = "https://web.magneto365.com/profile/processes"
ENVIADA_RE = re.compile(r"(ya )?aplicaste|aplicaci[oó]n (fue )?enviada|postulaci[oó]n (fue )?(enviada|exitosa)|"
                        r"te has postulado|ya te postulaste|hemos recibido tu (aplicaci|postulaci)", re.I)

# Lee la pregunta que está esperando respuesta en el cuestionario (la última sin responder)
_PREGUNTA_JS = """() => {
  const r = document.querySelector('[class*=QuestionnaireChat_container]');
  if (!r || !r.getBoundingClientRect().width) return null;
  const qs = [...r.querySelectorAll('[class*=questionnaire_question_question]')];
  const q = qs[qs.length - 1];
  const texto = q ? q.innerText.trim() : '';
  const vis = (e) => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
  const libres = [...r.querySelectorAll('input:not([type=hidden]), textarea, select')]
      .filter((f) => !f.disabled && (f.type === 'checkbox' || f.type === 'radio' || vis(f)));
  // opciones: casillas del último grupo que aún se puede tocar
  const grupos = {};
  for (const f of libres) if (f.type === 'checkbox' || f.type === 'radio') {
    const l = f.closest('label'); (grupos[f.name] = grupos[f.name] || []).push({ name: f.name, texto: (l ? l.innerText : f.value).trim(), checked: f.checked });
  }
  const nombres = Object.keys(grupos);
  const opciones = nombres.length ? grupos[nombres[nombres.length - 1]] : [];
  const campo = libres.find((f) => f.type !== 'checkbox' && f.type !== 'radio');
  const botones = [...r.querySelectorAll('button')].filter(vis).map((b) => ({ t: b.innerText.trim(), dis: b.disabled }));
  return { texto, opciones, multiple: /una o varias/i.test(texto + r.innerText.slice(-400)),
           campo: campo ? { tag: campo.tagName, type: campo.type, name: campo.name, ph: campo.placeholder } : null, botones };
}"""


def _n(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().strip()


def _pregunta_limpia(texto: str) -> str:
    """Quita la ayuda «Puedes seleccionar…» y recorta los textos legales larguísimos a su primera frase."""
    t = re.sub(r"(Puedes seleccionar|Selecciona una opci[oó]n|Escribe una respuesta de m[aá]ximo).*$", "", texto,
               flags=re.I | re.S).strip()
    return t


def _es_autorizacion(t: str) -> bool:
    return bool(re.search(r"tratamiento de (sus |mis |los )?datos|habeas data|ley 1581|aviso de privacidad", t, re.I))


def _responder(page, session: Session, cover: str | None, q: dict) -> tuple[bool, str]:
    """Responde la pregunta actual y le da Guardar. Devuelve (ok, pregunta)."""
    cont = page.locator("[class*=QuestionnaireChat_container]")
    pregunta = _pregunta_limpia(q["texto"])
    if q["opciones"]:
        textos = [o["texto"] for o in q["opciones"]]
        if _es_autorizacion(pregunta):
            # autorización de datos para el proceso de selección: sin ella no se puede postular
            elegida = next((o for o in textos if re.match(r"(si,? )?autorizo|acepto|s[ií]\b", _n(o))), None)
        else:
            corta = pregunta if len(pregunta) < 400 else pregunta[:400]
            v = answers.answer(session, corta, "radio", textos, cover)
            elegida = answers.pick_option(v, textos) if v else None
        if not elegida:
            return False, pregunta[:200]
        cont.locator("label").filter(has_text=re.compile(r"^\s*" + re.escape(elegida) + r"\s*$")).first.click()
    elif q["campo"]:
        v = answers.answer(session, pregunta[:400], "textarea" if q["campo"]["tag"] == "TEXTAREA" else "text", None, cover)
        if not v:
            return False, pregunta[:200]
        m = re.search(r"m[aá]ximo (\d+) caracteres", q["texto"], re.I)
        v = str(v)[: int(m.group(1)) if m else 1000]
        f = cont.locator("textarea:visible, input:visible:not([type=checkbox]):not([type=radio])").last
        f.fill(v)
        page.wait_for_timeout(500)
        # las preguntas de texto se envían con el botón de flecha que está junto a la caja
        flecha = cont.locator("[class*=open_short_button], [class*=open_long_button], [class*=open_][class*=_button]")
        if flecha.count():
            flecha.last.click()
            page.wait_for_timeout(1800)
            return True, pregunta[:200]
        f.press("Enter")
    else:
        return True, pregunta[:200]
    page.wait_for_timeout(600)
    for nombre in ("Guardar", "Continuar", "Siguiente"):
        b = cont.get_by_role("button", name=nombre, exact=True)
        if b.count() and b.first.is_enabled():
            b.first.click()
            break
    page.wait_for_timeout(1800)
    return True, pregunta[:200]


def en_procesos(ctx, titulo: str, empresa: str) -> bool:
    p = ctx.new_page()
    try:
        p.goto(PROCESOS, wait_until="domcontentloaded", timeout=45000)
        p.wait_for_timeout(7000)
        t = _n(p.inner_text("body"))
        return _n(titulo)[:30] in t or bool(empresa and _n(empresa)[:15] in t and _n(titulo)[:12] in t)
    finally:
        p.close()


def _sin_sesion_www(page) -> bool:
    """La página de empleos (www) muestra «Iniciar sesión» en el encabezado: su sesión se cayó."""
    try:
        b = page.get_by_text(re.compile(r"^\s*Iniciar sesi[oó]n\s*$"))
        return bool(b.count() and b.first.is_visible())
    except Exception:  # noqa: BLE001
        return False


def sesion_viva(ctx) -> bool:
    p = ctx.new_page()
    try:
        p.goto(PROCESOS, wait_until="domcontentloaded", timeout=45000)
        p.wait_for_timeout(5000)
        return p.url.startswith("https://web.magneto365.com/profile")
    finally:
        p.close()


def postular(session: Session, url: str, cover: str | None) -> str:
    """'enviada' si Magneto confirma «Ya aplicaste». NeedsHuman si falta un dato o la sesión se cerró.
    No hay modo ensayo: si la vacante no tiene preguntas, «Aplicar» envía de una vez."""
    if not chrome_real.carpeta("magneto").exists():
        raise NeedsHuman("Magneto no está conectado: ve a Conexiones → Magneto → Conectar", url)
    if not chrome_real.abierto("magneto") and not chrome_real.abrir("magneto", "about:blank", fuera_de_pantalla=True):
        raise NeedsHuman("No pude abrir el Chrome de Magneto", url)
    vistas: list[str] = []
    with chrome_real.conectar("magneto") as ctx:
        if not sesion_viva(ctx):
            raise NeedsHuman("La sesión de Magneto se cerró: ve a Conexiones → Magneto → Conectar y entra con Google", url)
        page = ctx.new_page()
        try:
            _avisar("paso", "Abriendo la vacante en Magneto…")
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(7000)
            if _cerrada(page):
                raise VacanteCerrada(url)
            # la página de empleos (www) lleva su propia sesión, aparte de la del perfil (web): si en el
            # encabezado sale «Iniciar sesión», no hay con qué postular
            if _sin_sesion_www(page):
                # con la sesión del perfil viva, «Iniciar sesión» entra solo (login.magneto365.com → callback)
                _avisar("paso", "Magneto: recuperando la sesión de la página de empleos…")
                page.get_by_text(re.compile(r"^\s*Iniciar sesi[oó]n\s*$")).first.click()
                for _ in range(20):
                    page.wait_for_timeout(1500)
                    if "www.magneto365.com" in page.url and not _sin_sesion_www(page):
                        break
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(6000)
                if _sin_sesion_www(page):
                    raise NeedsHuman("La sesión de Magneto se cerró: ve a Conexiones → Magneto → Conectar, entra con "
                                     "Google y vuelve a darle Abrir y llenar", url)
            body = page.inner_text("body")[:6000]
            if ENVIADA_RE.search(body):
                return "enviada"
            btn = page.locator("button:has-text('Aplicar'):visible").first
            if not btn.count():
                raise NeedsHuman("No encontré el botón Aplicar en Magneto", url)
            btn.click()
            # espera a que salga el cuestionario (los avisos legales largos tardan) o la confirmación
            for _ in range(12):
                page.wait_for_timeout(2000)
                if _ya_aplicaste(page):
                    return "enviada"              # vacante sin preguntas: quedó enviada con el clic
                if page.get_by_role("button", name=re.compile(r"enviar respuestas", re.I)).count():
                    break
            # el campo de confirmar correo solo significa «sin sesión» si NO se abrió el cuestionario (que trae
            # «Enviar respuestas»); dentro del cuestionario es una pregunta más
            cuestionario = page.get_by_role("button", name=re.compile(r"enviar respuestas", re.I)).count() > 0
            if page.locator("input[name=emailConfirmation]:visible").count() and not cuestionario:
                from app.portals.adapters import _captura_form
                _captura_form(page, "magneto pidió correo (¿sin sesión?)")
                raise NeedsHuman("Magneto pidió crear cuenta (la sesión no se reconoció): Conexiones → Magneto → Conectar", url)
            repetida = 0
            for n in range(30):
                q = page.evaluate(_PREGUNTA_JS)
                # la primera pregunta puede tardar (textos legales largos): hasta 25 s; las siguientes, 2,5 s
                for _ in range(10 if n == 0 else 1):
                    if q and (q["opciones"] or q["campo"]):
                        break
                    page.wait_for_timeout(2500)
                    q = page.evaluate(_PREGUNTA_JS)
                if not q or not (q["opciones"] or q["campo"]):
                    break                                   # no queda pregunta por responder
                if vistas and _pregunta_limpia(q["texto"])[:200] == vistas[-1]:
                    repetida += 1
                    if repetida >= 2:
                        raise NeedsHuman(f"Magneto no aceptó la respuesta a «{vistas[-1][:100]}»", url)
                _avisar("paso", f"Respondiendo las preguntas de Magneto ({n + 1})…")
                ok, preg = _responder(page, session, cover, q)
                vistas.append(preg)
                if not ok:
                    raise NeedsHuman(f"Pregunta nueva sin respuesta en Magneto: «{preg[:120]}». "
                                     "Respóndela en Preguntas y vuelvo a intentarlo", url)
            enviar = page.get_by_role("button", name=re.compile(r"Enviar respuestas", re.I))
            if enviar.count() and enviar.first.is_visible() and enviar.first.is_enabled():
                _avisar("paso", "Enviando las respuestas…")
                enviar.first.click()
                page.wait_for_timeout(6000)
            if not _ya_aplicaste(page):
                from app.portals.adapters import _captura_form
                _captura_form(page, f"magneto tras el cuestionario (enviar visible={enviar.count()}): {vistas[-3:]}")
            for _ in range(3):
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(5000)
                if _ya_aplicaste(page):
                    return "enviada"
        finally:
            page.close()
        # respaldo: ¿quedó en «Mis procesos»?
        from app.portals import forms
        titulo = (forms.VACANTE.get("texto") or "").splitlines()[0] if forms.VACANTE.get("texto") else ""
        if titulo and en_procesos(ctx, titulo, ""):
            return "enviada"
    raise NeedsHuman("Magneto no confirmó la postulación (no salió «Ya aplicaste» ni aparece en tus procesos)", url)


def _ya_aplicaste(page) -> bool:
    try:
        return bool(re.search(r"ya aplicaste a este empleo|tu postulaci[oó]n ha sido enviada|ya presentaste el cuestionario",
                              page.inner_text("body")[:12000], re.I))
    except Exception:  # noqa: BLE001
        return False


# ---------- Seguimiento: «Mis procesos» de Magneto -> Postulaciones ----------
ESTADOS = [(r"contratad|seleccionad[oa] para|oferta", "oferta"),
           (r"no contin|descartad|no seleccionad|finalizad|rechazad|no fuiste", "rechazada"),
           (r"entrevista", "entrevista"),
           (r"prueba|evaluaci|assessment", "prueba"),
           (r"vista|revisad|en revisi|revisando|preseleccionad|perfil se ajusta|perfil encaja", "vista"),
           (r"enviada|aplicaci", "enviada")]


def leer_procesos() -> list[dict]:
    """[{fecha, titulo, empresa, estado_txt}] de web.magneto365.com/profile/processes."""
    with chrome_real.conectar("magneto") as ctx:
        p = ctx.new_page()
        try:
            p.goto(PROCESOS, wait_until="domcontentloaded", timeout=45000)
            p.wait_for_timeout(8000)
            if not p.url.startswith("https://web.magneto365.com/profile"):
                raise NeedsHuman("La sesión de Magneto se cerró", PROCESOS)
            t = p.inner_text("body")
        finally:
            p.close()
    i = t.find("Procesos activos")
    lineas = [l.strip() for l in t[i:].split("\n") if l.strip()]
    out, vistos = [], set()
    for k, l in enumerate(lineas):
        m = re.match(r"Postulaste el:\s*(\d{4}/\d{2}/\d{2})$", l)
        if m and k + 3 < len(lineas) and lineas[k + 1] not in vistos:
            vistos.add(lineas[k + 1])
            out.append({"fecha": m.group(1), "titulo": lineas[k + 1], "empresa": lineas[k + 2], "estado_txt": lineas[k + 3]})
    return out


def sincronizar(session: Session) -> str:
    """Crea en Postulaciones las de Magneto que falten y actualiza su estado."""
    from datetime import datetime

    from sqlmodel import select

    from app import tracking
    from app.models import Application, ApplicationEvent, AppStatus, Job
    if not chrome_real.carpeta("magneto").exists():
        return "Magneto no está conectado"
    if not chrome_real.abierto("magneto"):
        chrome_real.abrir("magneto", "about:blank", fuera_de_pantalla=True)
    procs = leer_procesos()
    nuevas = cambios = 0
    for pr in procs:
        estado = next((e for pat, e in ESTADOS if re.search(pat, pr["estado_txt"], re.I)), "enviada")
        clave = _n(pr["titulo"])[:25]
        app = next((a for a in session.exec(select(Application).where(Application.portal == "magneto")).all()
                    if _n(a.title)[:25] == clave and _n(a.company_name)[:8] == _n(pr["empresa"])[:8]), None)
        if not app:
            job = next((j for j in session.exec(select(Job).where(Job.source == "magneto")).all()
                        if _n(j.title)[:25] == clave), None)
            fecha = datetime.strptime(pr["fecha"], "%Y/%m/%d")
            if fecha.date() > datetime.now().date():
                fecha = datetime.now()         # Magneto muestra la fecha en hora UTC
            app = Application(job_id=job.id if job else None, company_name=pr["empresa"], title=pr["titulo"],
                              portal="magneto", portal_url=job.url if job else PROCESOS,
                              status=AppStatus.enviada, applied_at=fecha, last_update_at=datetime.now(),
                              notes="Leída de tus procesos en Magneto")
            session.add(app)
            session.flush()
            session.add(ApplicationEvent(application_id=app.id, status=AppStatus.enviada, source="portal",
                                         detail="Postulación en Magneto"))
            if job and job.queue_state != "enviada":
                job.queue_state, job.queue_note = "enviada", None
                session.add(job)
            nuevas += 1
        if estado != "enviada" and tracking.set_status(session, app, estado, "portal", f"Magneto: {pr['estado_txt']}"):
            cambios += 1
        app.last_checked_at = datetime.now()
        session.add(app)
    session.commit()
    return f"{len(procs)} procesos leídos, {nuevas} nuevas en Postulaciones, {cambios} con cambio de estado"
