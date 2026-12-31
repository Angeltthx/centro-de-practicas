"""Adaptadores por familia de portal. Todos usan el motor genérico de formularios.

Resultado de apply(): 'enviada' | 'manual' (quedó lista para tu último clic) | lanza NeedsHuman."""
import logging
import re
from datetime import datetime
from urllib.parse import urlparse

from playwright.sync_api import Page
from sqlmodel import Session

from app import usuario
from app.browser import NeedsHuman, browser, has_captcha, page_of, wait_for_human
from app.portals import accounts, forms

# "Postulado" solo cuenta como línea suelta (el botón de elempleo); "te has postulado" no debe coincidir
# con avisos como "No te has postulado en 7 días"
log = logging.getLogger(__name__)

DONE_RE = re.compile(r"(^\s*postulado\s*$|ya te postulaste|thank you for applying|application (has been |was )?(successfully )?(submitted|received)|"
                     r"successfully (submitted|applied)|you have applied|you've applied|already applied|candidatura confirmada|solicitud presentada|gracias por tu solicitud|confirmamos la recepci[oó]n|gracias por postularte|"
                     r"(?<!no )te has postulado(?! en \d)|postulaci[oó]n (enviada|exitosa|recibida)|hemos recibido tu|"
                     r"te aplicaste correctamente|tu postulaci[oó]n fue enviada|your application was sent|se ha enviado tu solicitud|ya te postulaste|inscripci[oó]n exitosa|"
                     r"gracias por (aplicar|postular)|ya est[aá]s participando en el proceso|ya ha sido utilizado para postularte|thanks? (you )?for (applying|your application))", re.I | re.M)
APPLY_RE = r"^(postular(me)?|aplicar( ahora)?|apply( now)?|enviar (candidatura|solicitud) ahora|presentar (mi )?candidatura|inscribirme|quiero postularme|solicitar|apply for this job)\b"


def detect_ats(url: str) -> str:
    host = urlparse(url).netloc.lower()
    for key, pat in [("linkedin", "linkedin."), ("greenhouse", "greenhouse.io"), ("lever", "lever.co"),
                     ("ashby", "ashbyhq"), ("workday", "myworkdayjobs"), ("successfactors", "successfactors"),
                     ("oracle", "oraclecloud"), ("taleo", "taleo"), ("magneto", "magneto365"),
                     ("pandape", "pandape"), ("computrabajo", "computrabajo"), ("elempleo", "elempleo"),
                     ("smartrecruiters", "smartrecruiters"), ("icims", "icims")]:
        if pat in host:
            return key
    return "propio"


CERRADA_RE = re.compile(
    r"((vacante|oferta|empleo|puesto|convocatoria)\s+(ya\s+)?no\s+(est[áa]\s+|se encuentra\s+)?(disponible|vigente|activa)"
    r"|(ya )?no se aceptan? (m[áa]s )?(solicitudes|postulaciones|candidat)|ya no acepta (solicitudes|postulaciones)"
    r"|no longer accepting applications|not accepting applications"
    r"|(this )?job (is )?no longer available|(job|posting) (has )?expired|this job has been closed"
    r"|(la )?oferta (ha )?(caducado|finalizado|vencido|expirado)|la oferta (ya )?no existe"
    r"|(vacante|oferta|convocatoria) (cerrada|finalizada|vencida)|position (has been )?(filled|closed)"
    r"|proceso de selecci[oó]n (ha )?(finalizado|cerrado)"
    r"|(formulario|encuesta)[^\n]{0,80} (ya )?no (acepta|admite) (m[áa]s )?respuestas|no longer accepting responses"
    r"|(page|job) you are looking for (doesn.?t|does not|no longer) exist)", re.I)
# Formulario de Google cerrado: Google lo manda a /closedform
CERRADA_URL_RE = re.compile(r"docs\.google\.com/forms/.*/closedform", re.I)
# Si la oferta ya no existe, muchos portales redirigen a su buscador de empleos
LISTADO_URL_RE = re.compile(r"/(todas-las-ofertas|ofertas-(de-)?(trabajo|empleo)|job-?search|search(-jobs)?|empleos|vacantes)/?(\?|$)", re.I)


class VacanteCerrada(Exception):
    """La empresa ya cerró la vacante."""


def _cerrada(page: Page) -> bool:
    try:
        if CERRADA_URL_RE.search(page.url):
            return True
        texto = page.inner_text("body")
        return bool(CERRADA_RE.search(texto[:8000])) or _es_listado(page.url, texto, forms.VACANTE.get("cargo"))
    except Exception:
        return False


def _es_listado(url: str, texto: str, cargo: str | None) -> bool:
    """La página de la vacante mandó a un buscador de empleos y el cargo ya no aparece: la oferta no existe."""
    if not cargo or not LISTADO_URL_RE.search(url):
        return False
    from app.queue import _norm_txt
    sin = lambda t: " ".join(_norm_txt(t).split())  # noqa: E731
    return sin(cargo) not in sin(texto)


CORTOS_RE = re.compile(r"^https?://(lnkd\.in|bit\.ly|tinyurl\.com|forms\.gle|t\.co|cutt\.ly)/", re.I)


def destino_lnkd(html_text: str) -> str | None:
    """lnkd.in muestra «este enlace te lleva fuera de LinkedIn» en vez de redirigir: saca el enlace real."""
    from html import unescape
    m = (re.search(r'data-tracking-control-name="external_url_click"[^>]*href="([^"]+)"', html_text)
         or re.search(r'href="(https?://(?![^"/]*(?:linkedin\.com|licdn\.com|lnkd\.in))[^"]+)"', html_text))
    return unescape(m.group(1)) if m else None


def _enlace_real(url: str) -> str:
    """Enlaces cortos (lnkd.in, bit.ly, forms.gle…) -> la página de verdad, para reconocer el portal."""
    if not CORTOS_RE.match(url):
        return url
    import httpx
    try:
        r = httpx.get(url, follow_redirects=True, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        final = str(r.url)
        if "lnkd.in" in final or "linkedin.com" in final:
            final = destino_lnkd(r.text) or url
        return final
    except Exception as e:  # noqa: BLE001
        log.info("enlace corto %s: %s", url, e.__class__.__name__)
        return url


LOGIN_URL_RE = re.compile(r"//(login|signin|auth|sso|accounts?|id|secure)\.|/(login|signin|sign-in|iniciar-sesion|accessmanagement|authsvc)", re.I)


def _motivo_trabado(url: str) -> str:
    """Por qué se detuvo, en palabras que sirvan: si quedó en un inicio de sesión se dice, no «paso que no reconozco»."""
    host = urlparse(url).netloc
    if LOGIN_URL_RE.search(url):
        return (f"{host} pide iniciar sesión o crear una cuenta propia de esa empresa: dale Abrir y llenar, entra en la "
                "ventana y el programa sigue con el formulario")
    return f"El formulario de {host} quedó en un paso que no reconozco"


def _envia_solo() -> bool:
    """El usuario da abrir y el programa llena todo y envía. Aplica a formularios de
    empresas abiertos con «Abrir y llenar»; la Solicitud sencilla de LinkedIn sigue esperando su clic."""
    from app import autopilot
    return bool(autopilot.config().get("enviar_solo_empresas", True))


DONE_URL_RE = re.compile(r"[?&](applied=true|status=alreadyApplied)|/(application-?success|applied|success)(/|\?|$)|"
                         r"/ResumeSent|/jobs/Success", re.I)


def _done(page: Page) -> bool:
    try:
        if DONE_URL_RE.search(page.url or ""):
            return True
        return bool(DONE_RE.search(page.inner_text("body")[:20000]))
    except Exception:
        return False




def _ensayo(page: Page) -> str:
    """Modo ensayo: foto del formulario listo para enviar, sin enviar."""
    ENSAYOS = usuario.ruta("logs", "ensayos")
    ENSAYOS.mkdir(parents=True, exist_ok=True)
    shot = ENSAYOS / f"{datetime.now():%Y%m%d-%H%M%S}-{urlparse(page.url).netloc}.png"
    page.screenshot(path=str(shot), full_page=True)
    return f"ensayo:{shot}"


# Quien abre una ventana con "Abrir y llenar" puede escuchar en qué va (abierta, tu turno...)
AVISO: dict = {}          # id del hilo -> función
AUTO: set = set()         # hilos en modo automático (sin persona mirando): nunca esperan, avisan por qué paran


def _modo_auto() -> bool:
    import threading
    return threading.get_ident() in AUTO


def _avisar(estado: str, msg: str) -> None:
    import threading
    fn = AVISO.get(threading.get_ident())
    if fn:
        try:
            fn(estado, msg)
        except Exception:  # noqa: BLE001
            pass


def _a_mano(page: Page, paso) -> str:
    """Modo ventana: corre `paso()`; si se traba, la ventana queda abierta para que la persona termine."""
    try:
        return paso()
    except NeedsHuman as e:
        if _modo_auto():
            raise                       # automático: la tarjeta queda en «Abrir y llenar» con el motivo
        _avisar("tu_turno", f"{e.reason.rstrip('.')}. Termínalo tú en la ventana que está abierta; "
                            "cuando la envíes se detecta sola.")
        if wait_for_human(page, _done, timeout_s=900):
            return "enviada"
        raise


CUENTA_EXISTE_RE = re.compile(
    r"already exists in the platform|access your profile to apply|ya (existe|est[aá] registrad)[oa]? en (la|nuestra) plataforma"
    r"|ya tienes una cuenta|ya existe una cuenta|account (already )?exists|inicia sesi[oó]n para (postular|aplicar)", re.I)


def _cuenta_existente(page: Page) -> bool:
    try:
        return bool(CUENTA_EXISTE_RE.search(page.inner_text("body")[:30000]))
    except Exception:  # noqa: BLE001
        return False


SIGN_IN_RE = r"^\s*(sign in|log ?in|iniciar sesi[oó]n|ingresar|inicia sesi[oó]n|conectar|acceder|entrar)\s*$"


CREAR_BTN = (r"^\s*(create( an)? account|crear (una |mi )?cuenta|registrar(me|se)?|reg[ií]strate|registro|sign up|register|"
             r"crear)\s*$")
CLAVE_MALA_RE = re.compile(r"wrong (email address or )?password|incorrect (email or )?password|invalid (email or )?password|"
                           r"account might be locked|contrase(ñ|n)a (incorrecta|no v[aá]lida)|usuario o contrase(ñ|n)a", re.I)
VERIFICA_RE = re.compile(r"verify your (email|account)|verifica(r)? tu (correo|cuenta)|check your (email|inbox)|"
                         r"te enviamos un (correo|enlace)|we('ve| have) sent", re.I)


SIN_VERIFICAR_RE = re.compile(r"verify your account before you sign in|account may need verification|"
                              r"verifica(r)? tu cuenta antes de iniciar", re.I)


def _claves_visibles(page: Page) -> int:
    try:
        return page.locator("input[type=password]:visible").count()
    except Exception:  # noqa: BLE001
        return 0


def _cuenta_en_pagina(page: Page, session: Session) -> bool:
    """La página de la empresa pide crear cuenta (o entrar) para postular: el programa crea una contraseña única,
    la guarda en el baúl de Windows ANTES de enviarla y sigue. Si ya hay una guardada para ese sitio, entra con ella."""
    from app import vault
    host = urlparse(page.url).netloc
    acc = accounts.account(session, f"empresa:{host}", "empresa", page.url)
    correo = ((forms.profile.load_profile().get("personal") or {}).get("correo_postulaciones")
              or usuario.portal_email())
    if acc.username != correo:
        acc.username = correo
    n = _claves_visibles(page)
    guardada = vault.get_secret(acc.vault_key)
    crear = n >= 2
    if not crear and not guardada:
        return False
    # nunca reemplazar una contraseña guardada: si ya hay una para este sitio, se usa esa también al crear
    pwd = guardada or vault.generate_password(20)
    if crear and not guardada:
        vault.set_secret(acc.vault_key, pwd)      # primero al baúl: si algo falla, no se pierde
        _avisar("abierta", f"{host} pide crear cuenta: la creo con una contraseña única guardada en tu baúl de Windows")
    # correo: solo campos de correo (no tocar campos trampa para robots)
    for loc in (page.locator("input[type=email]:visible"),
                page.locator("input[autocomplete=email]:visible, input[data-automation-id=email]:visible"),
                page.get_by_label(re.compile(r"^\s*(email|correo)( address| electr[oó]nico)?\s*\*?\s*$", re.I))):
        try:
            if loc.count() and not loc.first.input_value():
                loc.first.fill(correo)
                break
        except Exception:  # noqa: BLE001
            pass
    claves = page.locator("input[type=password]:visible")
    for i in range(claves.count()):
        claves.nth(i).fill(pwd)
    if crear:
        # casilla de consentimiento de datos para el proceso de selección
        cajas = page.locator("input[type=checkbox]:visible")
        for i in range(cajas.count()):
            c = cajas.nth(i)
            try:
                if not c.is_checked():
                    c.check(timeout=3000)
            except Exception:  # noqa: BLE001
                try:
                    c.click(force=True, timeout=3000)
                except Exception:  # noqa: BLE001
                    pass
    inicio = datetime.now()
    page.wait_for_timeout(500)
    if not forms.click_any(page, CREAR_BTN if crear else SIGN_IN_RE):
        forms.click_any(page, r"^\s*(continuar|continue|submit|enviar|next|siguiente)\s*$")
    page.wait_for_timeout(6000)
    if crear and _cuenta_existente(page):
        return False                               # ya existía: lo resuelve _entrar_con_cuenta
    if not crear and CLAVE_MALA_RE.search(page.inner_text("body")[:6000]):
        # la guardada no sirve: restablecerla con el correo de recuperación (autorizado por el usuario)
        _avisar("abierta", f"La contraseña guardada de {host} no sirvió: la estoy restableciendo con el correo "
                           "de recuperación (tarda 1 a 5 minutos)")
        login_url = page.url
        if not accounts.reset_password(page, session, acc, login_url):
            raise NeedsHuman(f"No pude restablecer la contraseña de {host}: toca «Forgot your password?» en la "
                             "ventana; el correo llega a tu Gmail", page.url)
        page.goto(login_url, wait_until="domcontentloaded")
        for _ in range(15):
            page.wait_for_timeout(1000)
            if _claves_visibles(page):
                break
        if not accounts.login(page, session, acc):
            return False
        page.wait_for_timeout(5000)
        if getattr(page, "_cp_inicio", None) and _claves_visibles(page) == 0 and not _hay_campos(page):
            page.goto(page._cp_inicio, wait_until="domcontentloaded")
            _entrar_al_formulario(page)
    falta_verificar = not crear and SIN_VERIFICAR_RE.search(page.inner_text("body")[:8000])
    if falta_verificar:                            # la cuenta existe pero nunca se confirmó: se pide otro correo
        inicio = datetime.now()
        forms.click_any(page, r"^\s*(resend (account )?verification|reenviar (correo de )?verificaci[oó]n)")
    acc.status = "creada" if crear else "ok"
    acc.login_url = acc.login_url or page.url
    session.add(acc)
    session.commit()
    if falta_verificar or crear and VERIFICA_RE.search(page.inner_text("body")[:8000]):
        _avisar("abierta", f"{host} mandó un correo para verificar la cuenta: lo estoy esperando (1 a 4 minutos)")
        link = accounts.wait_for_mail_link(session, inicio, "verificacion_cuenta", page.url, timeout_s=240, page=page)
        if not link:
            raise NeedsHuman(f"{host} pide verificar la cuenta con un correo que no llegó: búscalo en tu Gmail, "
                             "ábrelo y vuelve a darle Abrir y llenar", page.url)
        page.goto(link, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
        if getattr(page, "_cp_inicio", None):
            page.goto(page._cp_inicio, wait_until="domcontentloaded")
            _entrar_al_formulario(page)
    return _claves_visibles(page) == 0


def _entrar_con_cuenta(page: Page, session: Session, vacante_url: str) -> bool:
    """La página de la empresa dice que ya tienes cuenta: entra con la contraseña guardada o, si no hay,
    la restablece con el correo de recuperación (lo lee el programa) y guarda la nueva en el baúl de Windows."""
    from app import vault
    host = urlparse(page.url).netloc
    acc = accounts.account(session, f"empresa:{host}", "empresa", None)
    correo = ((forms.profile.load_profile().get("personal") or {}).get("correo_postulaciones")
              or usuario.portal_email())
    if acc.username != correo:
        acc.username = correo
        session.add(acc)
        session.commit()
    page.goto(vacante_url, wait_until="domcontentloaded")
    for _ in range(30):                       # la página carga lento: espera el enlace «Sign in»
        page.wait_for_timeout(500)
        if forms.click_any(page, SIGN_IN_RE):
            break
    page.wait_for_timeout(4000)
    login_url = page.url
    acc.login_url = login_url
    session.add(acc)
    session.commit()
    if vault.get_secret(acc.vault_key) and accounts.login(page, session, acc):
        ok = True
    else:
        _avisar("abierta", f"Ya tenías cuenta en {host}: estoy restableciendo la contraseña con el correo de "
                           "recuperación (tarda 1 a 5 minutos)")
        ok = accounts.reset_password(page, session, acc, login_url)
        if ok:
            page.goto(login_url)
            page.wait_for_timeout(3000)
            ok = accounts.login(page, session, acc)
    if not ok:
        return False
    _avisar("abierta", f"Sesión iniciada en {host}: volviendo a la vacante para llenarla")
    page.goto(vacante_url, wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    return True


def _hay_campos(page: Page) -> bool:
    try:
        # campos de postulación de verdad (no el selector de idioma ni casillas sueltas de la página)
        return any(f["type"] in ("text", "email", "tel", "file", "textarea", "number", "radio", "combobox", "date")
                   for f in forms.collect(page))
    except Exception:  # noqa: BLE001
        return False


RECHAZAR_COOKIES_RE = re.compile(r"^\s*(rechazar( todas?)?|declinar|decline( all)?|reject( all)?|solo (las )?(necesarias|esenciales)|"
                                  r"only (necessary|essential)|usar solo cookies necesarias)\s*$", re.I)


CONSENT_MODAL_RE = re.compile(r"pol[ií]tica de privacidad|condiciones de uso|consentimiento|tratamiento de (tus |sus )?datos|"
                              r"privacy policy|terms of use|al inscribirte|al postularte", re.I)


AUTOFILL_MODAL_RE = re.compile(r"complet\w* (tu |mi )?perfil|autom[aá]tic|autofill|auto-?complet", re.I)


def _modal_consentimiento(page: Page) -> bool:
    """Ventanas que aparecen al marcar «Acepto las condiciones» o al enviar (ticjob y otros).
    Permiso para compartir los datos con la empresa de ESTA vacante (lo que hace la postulación): Aceptar.
    Ofertas de «completar tu perfil automáticamente» del portal: Cancelar (comparte menos datos).
    Se atiende primero la de encima (la última en la página) y una que falle no detiene las demás."""
    hizo = False
    page.wait_for_timeout(600)              # las ventanas aparecen con una pequeña animación
    for _ in range(4):
        try:
            modales = page.locator(".ui-dialog, [role=dialog], [role=alertdialog], .modal")
            visibles = [modales.nth(i) for i in range(min(modales.count(), 80)) if modales.nth(i).is_visible()]
        except Exception:  # noqa: BLE001
            return hizo
        tocado = False
        for m in reversed(visibles):
            try:
                texto = m.inner_text()[:2500]
                if "cookie" in texto.lower():
                    continue
                if AUTOFILL_MODAL_RE.search(texto):
                    rx = r"^\s*(cancelar|no|ahora no|cancel|no thanks|no, gracias)\s*$"
                elif CONSENT_MODAL_RE.search(texto):
                    rx = r"^\s*(aceptar|acepto|de acuerdo|continuar|accept|agree|i agree|ok)\s*$"
                else:
                    continue
                boton = None
                b = m.get_by_role("button", name=re.compile(rx, re.I))
                for k in range(b.count()):
                    if b.nth(k).is_visible():
                        boton = b.nth(k)
                        break
                if boton is None:
                    b = m.locator("input[type=button][value], input[type=submit][value]")
                    for k in range(b.count()):
                        if re.match(rx, b.nth(k).get_attribute("value") or "", re.I) and b.nth(k).is_visible():
                            boton = b.nth(k)
                            break
                if boton is None:
                    continue
                boton.click(timeout=4000)
                page.wait_for_timeout(1000)
                hizo = tocado = True
                break                        # la lista de ventanas cambió: se vuelve a mirar
            except Exception as e:  # noqa: BLE001
                log.info("modal consentimiento: %s", e)
                continue
        if not tocado:
            break
    return hizo


def _quitar_cookies(page: Page) -> None:
    """Aviso de cookies que tapa la página: si deja rechazarlas, se rechazan; si solo dice «Aceptar», se quita
    el aviso de la pantalla SIN aceptarlo (la página funciona con las cookies necesarias)."""
    try:
        for rol in ("button", "link"):
            b = page.get_by_role(rol, name=RECHAZAR_COOKIES_RE)
            if b.count() and b.first.is_visible():
                b.first.click(timeout=3000)
                page.wait_for_timeout(500)
                return
        page.evaluate("""() => {
          let quitado = false;
          for (const e of document.querySelectorAll('[id*=cookie i], [class*=cookie i], [id*=consent i], [class*=consent i], [id*=gdpr i]')) {
            const s = getComputedStyle(e);
            if ((s.position === 'fixed' || e.getAttribute('role') === 'dialog' || e.classList.contains('modal'))
                && e.getBoundingClientRect().height > 0 && /cookie/i.test(e.innerText || '')) { e.remove(); quitado = true; }
          }
          if (quitado) { document.querySelectorAll('.modal-backdrop').forEach(e => e.remove());
            document.body.classList.remove('modal-open'); document.body.style.overflow = 'auto'; }
        }""")
    except Exception:  # noqa: BLE001
        pass


# Botón «Aplicar» que abre un menú (Pandapé: WhatsApp / Computrabajo / Redactar currículum / Chat)
MENU_BUENO_RE = re.compile(r"computrabajo|con (mi )?(cv|hoja de vida|curr[ií]culum|correo|email)|aplicar con|apply with|"
                           r"formulario|postularme|redactar curr", re.I)
MENU_SOLO_CHAT_RE = re.compile(r"whats ?app|chat|telegram|sms|mensaje", re.I)


def _elegir_en_menu(page: Page) -> bool:
    """Si al tocar «Aplicar» se abrió un menú, escoge la opción que lleva a un formulario. Si solo hay WhatsApp o
    chat, avisa que esa vacante no se puede llenar sola."""
    menu = page.locator(".dropdown-menu.show a:visible, .dropdown-menu.show button:visible, [role=menu] [role=menuitem]:visible")
    if not menu.count():
        return False
    textos = [menu.nth(i).inner_text().strip() for i in range(menu.count())]
    buena = next((i for i, t in enumerate(textos) if MENU_BUENO_RE.search(t)), None)
    if buena is None:
        if textos and all(MENU_SOLO_CHAT_RE.search(t) for t in textos):
            raise NeedsHuman("Esta vacante solo recibe postulaciones por WhatsApp o chat: no se puede llenar sola. "
                             "Ábrela con «Ver vacante» si quieres escribirles", page.url)
        return False
    menu.nth(buena).click()
    page.wait_for_timeout(3000)
    return True


INVITA_RE = re.compile(r"invitarte a oportunidades|invite you to (job )?opportunities|invitation-preferences", re.I)
METODO_RE = re.compile(r"sin cv\b[\s\S]{0,60}cargar curr[ií]culum|cargar curr[ií]culum[\s\S]{0,60}sin cv\b|"
                       r"no (cv|resume)\b[\s\S]{0,60}upload (cv|resume)", re.I)
CARGAR_CV_RE = re.compile(r"^\s*(cargar (el )?(curr[ií]culum|cv|hoja de vida)|upload (your )?(cv|resume)|"
                          r"subir (curr[ií]culum|cv|hoja de vida))\s*$", re.I)


def _pantalla_intermedia(page: Page) -> bool:
    """Pantallas que aparecen después de crear la cuenta y antes del formulario (Aira/Falabella: «¿Quién puede
    invitarte a oportunidades?»). Escoge la opción que menos datos comparte, guarda y vuelve a la vacante."""
    try:
        texto = page.inner_text("body")[:6000]
    except Exception:  # noqa: BLE001
        return False
    # Avature (DHL y otras): primero pregunta cómo postular, «Sin CV» o «Cargar currículum»
    if (METODO_RE.search(texto) or "ApplicationMethods" in page.url) and getattr(page, "_cp_metodo", 0) < 2:
        page._cp_metodo = getattr(page, "_cp_metodo", 0) + 1
        _avisar("paso", "El portal pregunta cómo postular: escojo «Cargar currículum»")
        for loc in (page.get_by_role("link", name=CARGAR_CV_RE), page.get_by_role("button", name=CARGAR_CV_RE),
                    page.get_by_text(CARGAR_CV_RE)):
            try:
                if loc.count() and loc.first.is_visible():
                    loc.first.click(timeout=5000)
                    page.wait_for_timeout(4000)
                    return True
            except Exception:  # noqa: BLE001
                continue
    if not (INVITA_RE.search(texto) or INVITA_RE.search(page.url)):
        return False
    n = getattr(page, "_cp_intermedia", 0)
    if n >= 2:
        return False
    page._cp_intermedia = n + 1
    _avisar("paso", "El portal pregunta qué empresas pueden invitarte: escojo «las que sigo o a las que postulé»")
    opcion = page.get_by_text(re.compile(r"(empresas que sigo|companies (i|you) follow)", re.I)).first
    try:
        if opcion.count():
            opcion.click(timeout=4000)
            page.wait_for_timeout(500)
    except Exception:  # noqa: BLE001
        pass
    forms.click_any(page, r"^\s*(guardar|save|continuar|continue)\s*$")
    page.wait_for_timeout(3000)
    inicio = getattr(page, "_cp_inicio", None)
    if inicio and (INVITA_RE.search(page.url) or not _hay_campos(page)):
        page.goto(inicio, wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        _entrar_al_formulario(page)
    return True


def _entrar_al_formulario(page: Page, espera_s: int = 25) -> bool:
    """Páginas de empresa que cargan lento (Cornerstone, Workday...): espera a que aparezca «Apply now»
    o el formulario; si aparece el botón, lo toca y espera a que carguen los campos."""
    for _ in range(espera_s * 2):
        _quitar_cookies(page)
        if _hay_campos(page):
            return True
        try:
            tocado = forms.click_any(page, APPLY_RE)
        except Exception as e:  # noqa: BLE001  (algo tapa el botón: se quita y se reintenta)
            log.info("botón aplicar: %s", e.__class__.__name__)
            _quitar_cookies(page)
            tocado = False
        if tocado:
            page.wait_for_timeout(800)
            if _elegir_en_menu(page):
                for _ in range(12):
                    page.wait_for_timeout(500)
                    if _hay_campos(page):
                        return True
            # recién pintado, el botón a veces aún no responde: si no aparece el formulario, se vuelve a tocar
            for _ in range(12):
                page.wait_for_timeout(500)
                if _hay_campos(page):
                    return True
            continue
        page.wait_for_timeout(500)
    return _hay_campos(page)


def _wizard(page: Page, session: Session, cover: str | None, max_steps: int = 12, confirm: bool = False,
            dry_run: bool = False) -> str:
    """Llena paso a paso hasta enviar. Se detiene si queda una pregunta obligatoria sin respuesta.
    confirm=True: no da el clic final, deja la ventana para que el usuario revise y envíe (hasta 10 min).
    dry_run=True: llena todo y toma una foto en vez de enviar."""
    esperas = 0
    enviados = 0
    for paso in range(max_steps):
        _quitar_cookies(page)
        if page.get_by_role("button", name=re.compile(MANUAL_RE, re.I)).count():
            forms.click_any(page, MANUAL_RE)       # Workday: «Apply Manually» antes del formulario
            page.wait_for_timeout(3000)
        _avisar("paso", f"Llenando el formulario{f' (página {paso + 1})' if paso else ''} en {urlparse(page.url).netloc}…")
        if has_captcha(page) and _modo_auto() and not _captcha_resuelto(page):
            raise NeedsHuman("La página pide CAPTCHA («No soy un robot»): dale Abrir y llenar y márcalo tú", page.url)
        if has_captcha(page):
            if not wait_for_human(page, lambda p: not has_captcha(p) or _captcha_resuelto(p), 600):
                raise NeedsHuman("CAPTCHA sin resolver", page.url)
        if _pantalla_intermedia(page):
            continue
        from app.portals import aira
        if aira.es_aira(page.url) and "/test/step/" in page.url:
            _avisar("paso", "Portal Aira: el programa llena sus pasos")
            if dry_run:
                return _ensayo(page)
            return aira.llenar(page, session, cover, enviar=not confirm)
        if not _hay_campos(page) and not _done(page):
            if _entrar_al_formulario(page, espera_s=8):
                continue
        if _claves_visibles(page) and getattr(page, "_cp_claves", 0) < 2:
            page._cp_claves = getattr(page, "_cp_claves", 0) + 1     # máximo dos intentos por ventana
            try:
                if _cuenta_en_pagina(page, session):
                    continue
            except NeedsHuman:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("crear cuenta en %s: %s", page.url, e)
        res = forms.fill_page(page, session, cover)
        _modal_consentimiento(page)
        from app.portals import avature
        if avature.es_avature(page.url):
            try:
                avature.corregir(page)      # Avature lee mal la hoja de vida: se corrige con el perfil
            except Exception as e:  # noqa: BLE001
                log.warning("avature corregir: %s", e)
        page.wait_for_timeout(1500)        # validaciones del portal al salir de cada campo
        # el portal a veces falla al recibir el archivo (o se cae la conexión un momento): un reintento
        for _ in range(2):
            try:
                fallo = re.search(r"error occurred while uploading|error al (subir|cargar) el archivo|upload failed",
                                  page.inner_text("body")[:40000], re.I)
            except Exception:  # noqa: BLE001
                fallo = None
            if not fallo:
                break
            page.wait_for_timeout(3000)
            res = forms.fill_page(page, session, cover)
            page.wait_for_timeout(2500)
        if _cuenta_existente(page) and getattr(page, "_cp_inicio", None) and not getattr(page, "_cp_cuenta", False):
            page._cp_cuenta = True          # un solo intento por ventana
            try:
                entro = _entrar_con_cuenta(page, session, page._cp_inicio)
            except NeedsHuman:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("entrar con cuenta en %s: %s", page.url, e)
                entro = False
            if entro and _entrar_al_formulario(page):
                continue
        if _cuenta_existente(page):
            raise NeedsHuman(f"Ya tienes una cuenta en {urlparse(page.url).netloc} con tus datos: inicia sesión "
                             "(«Sign in» o recuperar contraseña) en la ventana y vuelve a darle postular", page.url)
        if res.unanswered:
            _captura_form(page, "preguntas sin respuesta: " + " | ".join(res.unanswered[:6]))
            raise NeedsHuman("Preguntas nuevas sin respuesta: " + " | ".join(res.unanswered[:6]), page.url)
        submit_visible = (page.get_by_role("button", name=re.compile(forms.SUBMIT_RE, re.I)).count() > 0
                          or page.get_by_role("link", name=re.compile(forms.SUBMIT_RE, re.I)).count() > 0)
        if dry_run and submit_visible:
            return _ensayo(page)
        if confirm and submit_visible:
            _avisar("tu_turno", "Formulario lleno: revísalo en la ventana y dale tú el clic final de Enviar")
            return "enviada" if wait_for_human(page, _done, timeout_s=900) else "manual"
        # después del primer Enviar, solo se vuelve a enviar si sigue habiendo un formulario: en la página de
        # confirmación los botones «Aplicar» son de OTRAS vacantes
        if enviados and not _hay_campos(page):
            _captura_form(page, f"después de enviar ({enviados})")
            if _done(page):
                return "enviada"
            raise NeedsHuman("Le di Enviar pero la empresa no mostró una confirmación clara: revisa la ventana "
                             "(si dice que recibieron tu postulación, dale «Ya la envié»)", page.url)
        if enviados < 3 and submit_visible:
            # el «No soy un robot» a veces aparece un instante después de cargar la página: se mira de nuevo
            # justo antes de enviar. El CAPTCHA lo marca el usuario; el programa espera y luego envía.
            page.wait_for_timeout(1500)
            if has_captcha(page) and not _captcha_resuelto(page) and _modo_auto():
                raise NeedsHuman("Al final pide CAPTCHA («No soy un robot»): dale Abrir y llenar, el programa llena "
                                 "todo y tú solo marcas la casilla", page.url)
            if has_captcha(page) and not _captcha_resuelto(page):
                _avisar("tu_turno", "Marca «No soy un robot» en la ventana: apenas lo marques, el programa envía solo")
                if not wait_for_human(page, _captcha_resuelto, timeout_s=600):
                    raise NeedsHuman("Falta marcar «No soy un robot» para enviar", page.url)
                _avisar("abierta", "CAPTCHA listo: enviando…")
        _modal_consentimiento(page)
        try:
            clic_enviar = enviados < 3 and forms.click_button(page, forms.SUBMIT_RE)
        except Exception:  # noqa: BLE001  (algo tapa el botón: ventana de consentimiento)
            clic_enviar = _modal_consentimiento(page) and forms.click_button(page, forms.SUBMIT_RE)
            _modal_consentimiento(page)
        if clic_enviar:
            enviados += 1
            _avisar("paso", "Le di Enviar: esperando la confirmación de la empresa…")
            for _ in range(15):
                page.wait_for_timeout(1000)
                if _done(page):
                    _avisar("paso", "¡Enviada! La empresa confirmó la postulación")
                    return "enviada"
            _captura_form(page, f"después de enviar ({enviados})")
            continue          # a veces "Enviar" lleva a otra página del formulario
        if not forms.click_button(page, forms.NEXT_RE):
            # sin botón de seguir: puede que la página aún esté cargando (Workday tarda en mostrar el inicio
            # de sesión o el siguiente paso). Espera y vuelve a mirar antes de rendirse.
            if esperas < 3 and _espera_cambio(page):
                esperas += 1
                continue
            break
    if _done(page):
        return "enviada"
    _captura_form(page, "paso que no reconozco")
    raise NeedsHuman(_motivo_trabado(page.url), page.url)


def _captcha_resuelto(page: Page) -> bool:
    """reCAPTCHA / hCaptcha marcado por la persona: su respuesta queda en un textarea oculto."""
    try:
        return bool(page.evaluate("""() => [...document.querySelectorAll(
            'textarea[name="g-recaptcha-response"], textarea[name="h-captcha-response"], input[name="cf-turnstile-response"]')]
            .some(e => (e.value || '').length > 20)"""))
    except Exception:  # noqa: BLE001
        return False


def _captura_form(page: Page, motivo: str) -> None:
    """Foto y texto de la página donde se detuvo el formulario (logs/capturas del usuario) para revisar qué faltó."""
    try:
        d = usuario.ruta("logs", "capturas")
        d.mkdir(parents=True, exist_ok=True)
        base = d / f"form-{urlparse(page.url).netloc}-{datetime.now():%Y%m%d-%H%M%S}"
        page.screenshot(path=str(base) + ".png", full_page=True)
        # estructura de los campos (para ver dónde pone el portal los enunciados)
        campos = page.evaluate("""() => [...document.querySelectorAll('input, select, textarea, button[aria-haspopup]')]
          .filter(e => e.getBoundingClientRect().width > 0).slice(0, 40).map(e => {
            let p = e; for (let i = 0; i < 6 && p.parentElement; i++) p = p.parentElement;
            return p.outerHTML.replace(/<svg[\\s\\S]*?<\\/svg>/g, '').slice(0, 1500); })""")
        (base.parent / (base.name + ".txt")).write_text(
            f"{motivo}\n{page.url}\n\n{page.inner_text('body')[:12000]}\n\n==== CAMPOS ====\n" + "\n---\n".join(campos),
            encoding="utf-8")
        fechas = page.evaluate("() => [...document.querySelectorAll('[data-automation-id=dateInputWrapper]')].map(e => e.outerHTML.slice(0, 6000))")
        if fechas:
            with open(str(base) + ".txt", "a", encoding="utf-8") as fh:
                fh.write("\n\n==== FECHAS ====\n" + "\n---\n".join(fechas))
    except Exception:  # noqa: BLE001
        pass


MANUAL_RE = r"^\s*(apply manually|aplicar manualmente|postular(me)? manualmente|llenar manualmente)\s*$"


def _espera_cambio(page: Page, segundos: int = 10) -> bool:
    """True si en unos segundos aparece algo que el programa sabe manejar (contraseña, campos, botón de seguir)."""
    for _ in range(segundos):
        page.wait_for_timeout(1000)
        try:
            if (_claves_visibles(page) or _done(page)
                    or page.get_by_role("button", name=re.compile(forms.NEXT_RE, re.I)).count()
                    or page.get_by_role("button", name=re.compile(MANUAL_RE, re.I)).count()):
                return True
        except Exception:  # noqa: BLE001
            pass
    return False


def apply_simple(session: Session, url: str, cover: str | None, profile_name: str, headless: bool = True,
                 dry_run: bool = False) -> str:
    """Greenhouse, Lever, Ashby: sin cuenta, formulario en una página."""
    if not headless and not dry_run and _usar_chrome_real():
        target = url.rstrip("/") + "/apply" if "lever.co" in url and not url.endswith("/apply") else url
        from app import chrome_real
        _avisar("abierta", "Ventana de Chrome abierta: el programa está llenando el formulario")
        with chrome_real.pagina("empresas", target) as page:
            page.wait_for_timeout(2500)
            if _cerrada(page):
                raise VacanteCerrada()
            forms.click_any(page, APPLY_RE)
            return _a_mano(page, lambda: _wizard(page, session, cover, confirm=not _envia_solo()))
    with browser(profile_name, headless=headless) as ctx:
        page = page_of(ctx)
        target = url.rstrip("/") + "/apply" if "lever.co" in url and not url.endswith("/apply") else url
        page.goto(target)
        page.wait_for_timeout(2500)
        if _cerrada(page):
            raise VacanteCerrada()
        if not headless:
            _avisar("abierta", "Ventana abierta: el programa está llenando el formulario")
            forms.click_any(page, APPLY_RE)
            return _a_mano(page, lambda: _wizard(page, session, cover, confirm=not _envia_solo()))
        forms.click_any(page, APPLY_RE)
        return _wizard(page, session, cover, dry_run=dry_run)


# Portales donde el usuario ya inició sesión: se usa ESE perfil del navegador (no uno nuevo por host,
# que llevaría a crear cuentas o restablecer contraseñas). Computrabajo exige ventana real.
SESSION_PROFILES = {"computrabajo": ("computrabajo", True), "elempleo": ("portal-elempleo-www.elempleo.com", False)}


def _elempleo_rapida(page: Page, cover: str | None) -> bool:
    """Postulación rápida de elempleo: 'Postularme a oferta' abre una ventanita (hoja de vida opcional),
    otro 'Postularme a oferta' y a veces una 'Nota de presentación' con 'Enviar'. True si quedó enviada."""
    for _ in range(5):
        note = page.locator(".js-apply-with-note:visible").first
        if note.count():
            box = page.locator(".modal textarea:visible").first
            if box.count() and cover:
                box.fill(cover[:1900])
            note.click()
        else:
            btn = page.locator(".js-apply-quick-offer:visible:not([disabled]), "
                               ".js-apply-modal-quick-offer:visible:not([disabled])").first
            if not btn.count():
                break
            btn.click()
        page.wait_for_timeout(3500)
        if _done(page):
            return True
    return _done(page)


def apply_with_account(session: Session, url: str, cover: str | None, ats: str, headless: bool = False,
                       confirm: bool = False, dry_run: bool = False) -> str:
    """Workday, SuccessFactors, Oracle, Magneto, Computrabajo, Pandapé y portales propios.
    Se ejecuta con ventana visible porque puede pedir CAPTCHA o login."""
    host = urlparse(url).netloc
    key = f"{ats}:{host}"
    prof, needs_window = SESSION_PROFILES.get(ats, (f"portal-{ats}-{host}".replace(":", "_"), False))
    offscreen = headless and needs_window          # sin ventana visible, pero real (Computrabajo bloquea headless)
    # Con ventana (Abrir y llenar) y sin sesión guardada en un perfil propio: Chrome normal. La cuenta del
    # portal la maneja el programa con la contraseña del baúl.
    if not headless and not dry_run and ats not in SESSION_PROFILES and _usar_chrome_real():
        from app import chrome_real
        with chrome_real.pagina("empresas", url) as page:
            page.wait_for_timeout(3000)
            if _done(page):
                return "enviada"
            if _cerrada(page):
                raise VacanteCerrada()
            page._cp_inicio = url
            _avisar("abierta", "Ventana de Chrome abierta: el programa está llenando el formulario")
            return _a_mano(page, lambda: _cuenta_pasos(page, session, url, host, key, ats, cover, True, confirm, False))
    with browser(prof, headless=headless, offscreen=offscreen) as ctx:
        page = page_of(ctx)
        # Sin sesión previa en el portal, "Postularme" solo lleva al login. Con sesión, en portales de un
        # clic (elempleo, Computrabajo) ESE clic ya envía: en modo confirm no se da, lo da el usuario.
        fresh = not ctx.cookies(f"https://{host}")
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        if _done(page):
            return "enviada"
        if _cerrada(page):
            raise VacanteCerrada()
        if confirm:
            _avisar("abierta", "Ventana abierta: el programa está llenando el formulario")
            return _a_mano(page, lambda: _cuenta_pasos(page, session, url, host, key, ats, cover, fresh, True, False))
        return _cuenta_pasos(page, session, url, host, key, ats, cover, fresh, confirm, dry_run)


def _cuenta_pasos(page, session, url, host, key, ats, cover, fresh, confirm, dry_run) -> str:
    if True:
        if not (confirm or dry_run) or fresh:
            # botón propio de cada portal primero (elempleo repite 'Postularme a oferta' oculto varias veces)
            # botón propio: elempleo (.js-apply-offer) y Computrabajo (<a data-href-offer-apply> sin href)
            own = page.locator(".js-apply-offer:visible, a[data-href-offer-apply]:visible").first
            if not (confirm or dry_run) and page.locator(".js-apply-modal-quick-offer:visible").count():
                if _elempleo_rapida(page, cover):
                    return "enviada"
            elif own.count():
                own.click()
            elif not forms.click_any(page, APPLY_RE):
                # Computrabajo y otros usan un enlace <a> con estilo de botón ("Aplicar")
                link = page.get_by_role("link", name=re.compile(APPLY_RE, re.I))
                for i in range(link.count()):
                    if link.nth(i).is_visible():
                        link.nth(i).click()
                        break
            page.wait_for_timeout(3500)
            if _done(page):
                return "enviada"
        if page.locator("input[type=password]:visible").count():
            if not accounts.ensure_session(page, session, key, ats, page.url):
                raise NeedsHuman(f"Necesito que inicies sesión en {host}", page.url)
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            if not (confirm or dry_run):
                forms.click_any(page, APPLY_RE)
        return _wizard(page, session, cover, confirm=confirm, dry_run=dry_run)


def _linkedin_externa(page: Page, session: Session, cover: str | None, url: str) -> str:
    """Vacante de LinkedIn que se postula en la página de la empresa: sigue el botón «Solicitar» y llena ahí."""
    ext = page.locator("button.jobs-apply-button:visible, a.jobs-apply-button:visible, "
                       "a[aria-label*='sitio web de la empresa' i]:visible, a[aria-label*='company website' i]:visible, "
                       "a[href*='/safety/go/']:visible").first
    if not ext.count():
        rx = re.compile(r"^(solicitar|apply)(\s+en el sitio web de la empresa|\s+on company website)?$", re.I)
        ext = page.get_by_role("button", name=rx).first
        if not ext.count():
            ext = page.get_by_role("link", name=rx).first
    if not ext.count():
        raise NeedsHuman("No encontré cómo postularse a esta vacante en LinkedIn", url)
    try:
        with page.context.expect_page(timeout=15000) as nueva:
            ext.click()
        p2 = nueva.value
    except Exception:  # noqa: BLE001  (abrió en la misma pestaña)
        p2 = page
    try:
        p2.wait_for_load_state("domcontentloaded", timeout=30000)
    except Exception:  # noqa: BLE001
        pass
    return _llenar_en_empresa(p2, session, cover, url)


def _boton_externo(page: Page):
    ext = page.locator("button.jobs-apply-button:visible, a.jobs-apply-button:visible, "
                       "a[aria-label*='sitio web de la empresa' i]:visible, a[aria-label*='company website' i]:visible, "
                       "a[href*='/safety/go/']:visible").first
    if not ext.count():
        rx = re.compile(r"^(solicitar|apply)(\s+en el sitio web de la empresa|\s+on company website)?$", re.I)
        ext = page.get_by_role("button", name=rx).first
        if not ext.count():
            ext = page.get_by_role("link", name=rx).first
    return ext if ext.count() else None


def _url_externa(page: Page) -> str | None:
    """Dirección del formulario de la empresa a la que lleva el botón «Solicitar» de LinkedIn."""
    from urllib.parse import parse_qs
    ext = _boton_externo(page)
    if ext is None:
        return None
    href = ext.get_attribute("href") or ""
    if "/safety/go" in href:
        dest = (parse_qs(urlparse(href).query).get("url") or [""])[0]
        if dest.startswith("http"):
            return dest
    if href.startswith("http") and "linkedin.com" not in href:
        return href
    # botón sin enlace: se toca, se mira a dónde llegó y se cierra esa pestaña
    try:
        with page.context.expect_page(timeout=15000) as nueva:
            ext.click()
        p2 = nueva.value
        for _ in range(20):
            p2.wait_for_timeout(500)
            if p2.url.startswith("http") and "linkedin.com" not in p2.url:
                break
        dest = p2.url
        p2.close()
        return dest if dest.startswith("http") and "linkedin.com" not in dest else None
    except Exception:  # noqa: BLE001
        return None


def _usar_chrome_real() -> bool:
    """Formularios de empresas en el Chrome normal (perfil propio): ahí los CAPTCHA de Google no bloquean."""
    from app import autopilot, chrome_real
    try:
        activo = autopilot.config().get("chrome_real_empresas", True)
    except Exception:  # noqa: BLE001
        activo = True
    return bool(activo and chrome_real.chrome_exe())


def _empresa_en_chrome_real(session: Session, destino: str, cover: str | None, url: str) -> str:
    from app import chrome_real
    _avisar("abierta", f"Abriendo el formulario de la empresa en Chrome ({urlparse(destino).netloc})")
    with chrome_real.pagina("empresas", destino) as p2:
        return _llenar_en_empresa(p2, session, cover, url)


def _llenar_en_empresa(p2: Page, session: Session, cover: str | None, url: str) -> str:
    """Ya en la página de la empresa (venga de LinkedIn o directo): cookies, cerrada, Pandapé o formulario."""
    p2.wait_for_timeout(3000)
    _quitar_cookies(p2)
    if _cerrada(p2):
        raise VacanteCerrada()
    if _done(p2):
        return "enviada"
    from app.portals import pandape
    if pandape.es_pandape(p2.url):
        _avisar("abierta", "La empresa recibe por Pandapé (Computrabajo): el programa llena su formulario")
        return _a_mano(p2, lambda: _pandape_pasos(p2, session, cover))
    _avisar("abierta", f"Te llevé a la página de la empresa ({urlparse(p2.url).netloc}): el programa intenta llenarla")
    p2._cp_inicio = p2.url          # para volver a la vacante si hay que iniciar sesión

    def pasos():
        # si pide crear cuenta o iniciar sesión, lo resuelve el formulario (contraseña del baúl)
        if not p2.locator("input[type=password]:visible").count() and not _entrar_al_formulario(p2):
            raise NeedsHuman("No encontré el formulario en la página de la empresa")
        return _wizard(p2, session, cover, confirm=not _envia_solo())
    return _a_mano(p2, pasos)


def _pandape_pasos(page: Page, session: Session, cover: str | None) -> str:
    from app.portals import pandape
    texto = forms.VACANTE.get("texto") or ""
    if _envia_solo():
        return pandape.llenar(page, session, cover, texto, enviar=True)
    pandape.llenar(page, session, cover, texto, enviar=False)
    _avisar("tu_turno", "Formulario lleno: dale tú «Concluir la Aplicación» en la ventana")
    return "enviada" if wait_for_human(page, _done, timeout_s=900) else "manual"


def apply_pandape(session: Session, url: str, cover: str | None, interactive: bool = False) -> str:
    """Vacante publicada directo en Pandapé. Necesita ventana real (sin ventana responde 403)."""
    with browser("computrabajo", headless=False, offscreen=not interactive) as ctx:
        page = page_of(ctx)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        if _cerrada(page):
            raise VacanteCerrada()
        if interactive:
            _avisar("abierta", "Ventana abierta: el programa está llenando el formulario de Pandapé")
            return _a_mano(page, lambda: _pandape_pasos(page, session, cover))
        from app.portals import pandape
        return pandape.llenar(page, session, cover, forms.VACANTE.get("texto") or "", enviar=True)


EA_ENVIAR_RE = re.compile(r"^(enviar solicitud|submit application|enviar)$", re.I)
EA_HECHO_RE = re.compile(r"(se envi[oó] tu solicitud|tu solicitud (se ha enviado|fue enviada)|solicitud enviada|"
                         r"your application was sent|application sent|aplicaste|solicitado)", re.I)


def _sencilla_envia_sola() -> bool:
    """El usuario autorizó (2 dic 2026) que el programa envíe solo las Solicitudes sencillas de LinkedIn."""
    from app import autopilot
    try:
        return bool(autopilot.config().get("linkedin_sencilla_solo", True))
    except Exception:  # noqa: BLE001
        return True


def _ea_boton(page: Page, patron: str):
    """Botón de la ventana de Solicitud sencilla por el texto que se ve (LinkedIn les pone etiquetas internas
    como «Continuar al siguiente paso»). Solo dentro de la ventana, nunca los de la página de atrás."""
    rx = re.compile(patron, re.I)
    ventana = page.locator("dialog[open], [role=dialog]:visible, .jobs-easy-apply-modal:visible")
    for k in range(ventana.count()):
        botones = ventana.nth(k).locator("button:visible")
        for i in range(botones.count()):
            b = botones.nth(i)
            try:
                texto = (b.inner_text() or "").strip() or (b.get_attribute("aria-label") or "")
                if rx.search(texto) and b.is_enabled():
                    return b
            except Exception:  # noqa: BLE001
                continue
    return None


def _easy_apply(page: Page, session: Session, cover: str | None, url: str) -> str:
    """Llena la Solicitud sencilla página por página y la envía. Si algo falta, NeedsHuman con el motivo."""
    import random
    page.get_by_role("button", name=re.compile(r"(solicitud sencilla|easy apply)", re.I)).first.click()
    page.wait_for_timeout(2500)
    # el motor de formularios presiona Escape para cerrar listas desplegables; en LinkedIn Escape cierra TODA la
    # ventana de la solicitud. Mientras esté abierta, Escape no la cierra.
    page.evaluate("""() => { if (window.__cpEsc) return; window.__cpEsc = true;
      window.addEventListener('keydown', e => { if (e.key === 'Escape' && document.querySelector('dialog[open], [role=dialog]')) {
        e.stopImmediatePropagation(); e.preventDefault(); } }, true);
      document.addEventListener('cancel', e => { if (e.target && e.target.tagName === 'DIALOG') e.preventDefault(); }, true); }""")
    for paso in range(12):
        if not page.locator("dialog[open], [role=dialog]:visible").count():
            _captura_form(page, "solicitud sencilla: la ventana se cerró")
            raise NeedsHuman("La ventana de la Solicitud sencilla se cerró mientras se llenaba", url)
        _avisar("paso", f"Solicitud sencilla de LinkedIn: llenando la página {paso + 1}…")
        res = forms.fill_page(page, session, cover)
        if res.unanswered:
            raise NeedsHuman("Preguntas nuevas sin respuesta en LinkedIn: " + " | ".join(res.unanswered[:5]), url)
        page.wait_for_timeout(random.randint(900, 2200))          # ritmo humano
        enviar = _ea_boton(page, r"^\s*(enviar solicitud|submit application|enviar)\s*$")
        if enviar is not None:
            if not _sencilla_envia_sola():
                _avisar("tu_turno", "Revisa la solicitud en la ventana y dale tú el clic final de Enviar")
                return "enviada" if wait_for_human(page, _done, timeout_s=900) else "manual"
            # «Seguir a la empresa» viene marcado: se desmarca (no hace falta para postular)
            try:
                seguir = page.get_by_label(re.compile(r"seguir a|follow ", re.I))
                if seguir.count() and seguir.first.is_checked():
                    seguir.first.uncheck(force=True)
            except Exception:  # noqa: BLE001
                pass
            _avisar("paso", "Enviando la Solicitud sencilla…")
            enviar.click(timeout=8000)
            for _ in range(12):
                page.wait_for_timeout(1000)
                try:
                    texto = page.inner_text("body")[:30000]
                except Exception:  # noqa: BLE001
                    texto = ""
                if EA_HECHO_RE.search(texto) or _done(page):
                    cerrar = _ea_boton(page, r"^\s*(listo|hecho|done|cerrar)\s*$")
                    if cerrar is not None:
                        cerrar.click()
                    return "enviada"
            raise NeedsHuman("Le di Enviar en LinkedIn pero no vi la confirmación: revisa en «Mis empleos»", url)
        siguiente = _ea_boton(page, r"^\s*(siguiente|next|revisar|review|continuar|continue)\b")
        if siguiente is None:
            _captura_form(page, "solicitud sencilla: paso sin botón conocido")
            raise NeedsHuman("La Solicitud sencilla quedó en un paso que el programa no reconoce", url)
        siguiente.click(timeout=8000)
        page.wait_for_timeout(1500)
    raise NeedsHuman("La Solicitud sencilla tiene demasiadas páginas: termínala tú", url)


def linkedin_prepare(session: Session, url: str, cover: str | None) -> str:
    """Easy Apply: llena hasta Revisión y deja la ventana para tu clic final (hasta 10 minutos).
    Si envías, queda como 'enviada'; si no, 'manual'."""
    destino = None
    with browser("linkedin", headless=False) as ctx:
        page = page_of(ctx)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        _avisar("abierta", "Ventana de LinkedIn abierta: el programa está llenando la solicitud")
        if "login" in page.url or "authwall" in page.url:
            _avisar("tu_turno", "LinkedIn pide iniciar sesión: entra en la ventana")
            if not wait_for_human(page, lambda p: "/jobs" in p.url and "login" not in p.url, 300):
                raise NeedsHuman("LinkedIn no tiene la sesión iniciada (Conexiones → LinkedIn → Conectar)", url)
        if _cerrada(page):
            raise VacanteCerrada()
        btn = page.get_by_role("button", name=re.compile(r"(solicitud sencilla|easy apply)", re.I)).first
        if not btn.count():
            # formulario de la empresa: se saca su dirección y se llena en el Chrome normal (sin el aviso de
            # «software automatizado», que hace que Google bloquee los CAPTCHA)
            destino = _url_externa(page) if _usar_chrome_real() else None
            if not destino:
                return _linkedin_externa(page, session, cover, url)
        else:
            return _a_mano(page, lambda: _easy_apply(page, session, cover, url))
    # fuera de la ventana de LinkedIn (ya cerrada): el formulario de la empresa en el Chrome normal
    return _empresa_en_chrome_real(session, destino, cover, url)


def linkedin_auto(session: Session, url: str, cover: str | None) -> str:
    """Piloto (sin persona): mira cómo se postula la vacante de LinkedIn. Si es en la página de la empresa, la
    llena y la envía en el Chrome normal fuera de la pantalla. Si es Solicitud sencilla o algo se traba, la deja
    en «Abrir y llenar» diciendo por qué (NeedsHuman)."""
    import threading
    destino = None
    with browser("linkedin", headless=False, offscreen=True) as ctx:
        page = page_of(ctx)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(3500)
        if "login" in page.url or "authwall" in page.url:
            raise NeedsHuman("LinkedIn no tiene la sesión iniciada (Conexiones → LinkedIn → Conectar)", url)
        if _cerrada(page):
            raise VacanteCerrada()
        if page.get_by_role("button", name=re.compile(r"(solicitud sencilla|easy apply)", re.I)).count():
            if not _sencilla_envia_sola():
                raise NeedsHuman("Es Solicitud sencilla de LinkedIn: dale Abrir y llenar, el programa la llena y el "
                                 "último clic es tuyo", url)
            import threading
            hilo = threading.get_ident()
            AUTO.add(hilo)
            try:
                return _easy_apply(page, session, cover, url)
            finally:
                AUTO.discard(hilo)
        destino = _url_externa(page)
    if not destino:
        raise NeedsHuman("No encontré a dónde lleva el botón «Solicitar» de LinkedIn: dale Abrir y llenar", url)
    from app import chrome_real
    if not chrome_real.chrome_exe():
        raise NeedsHuman("No encontré Google Chrome para llenar el formulario de la empresa", url)
    if not chrome_real.abierto("empresas"):
        chrome_real.abrir("empresas", "about:blank", fuera_de_pantalla=True)
    hilo = threading.get_ident()
    AUTO.add(hilo)
    try:
        with chrome_real.pagina("empresas", destino) as p2:
            try:
                return _llenar_en_empresa(p2, session, cover, url)
            finally:
                try:
                    p2.close()            # sin pestañas viejas que confundan la siguiente postulación
                except Exception:  # noqa: BLE001
                    pass
    finally:
        AUTO.discard(hilo)


def apply(session: Session, url: str, cover: str | None, interactive: bool = False, dry_run: bool = False) -> str:
    if not url.startswith("http"):           # publicación sin enlace (se postula por correo o en la red social)
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]*\w", forms.VACANTE.get("texto") or "")
        raise NeedsHuman(f"No tiene formulario: se postula enviando la hoja de vida a {m.group(0)}" if m else
                         "La publicación no trae enlace para postularse: ábrela con «Ver vacante»")
    url = _enlace_real(url)
    ats = detect_ats(url)
    if ats == "linkedin":
        if interactive:
            return linkedin_prepare(session, url, cover)
        return linkedin_auto(session, url, cover) if not dry_run and _usar_chrome_real() else "manual"
    if ats == "magneto":
        from app.portals import magneto
        return magneto.postular(session, url, cover)
    if ats == "pandape":
        return apply_pandape(session, url, cover, interactive=interactive)
    if ats in ("greenhouse", "lever", "ashby", "smartrecruiters"):
        return apply_simple(session, url, cover, f"ats-{ats}", headless=not interactive, dry_run=dry_run)
    # Envío automático (no interactivo): sin ventana visible
    return apply_with_account(session, url, cover, ats, headless=not interactive, confirm=interactive and not _envia_solo(),
                              dry_run=dry_run)


# ---------- Lectura de estados ----------
LINKEDIN_APPLIED = "https://www.linkedin.com/jobs-tracker/?stage=applied"

_LI_CARDS_JS = """() => { const seen = new Set(); const out = [];
  for (const a of document.querySelectorAll("a[href*='/jobs/view/']")) {
    const u = a.href.split('?')[0]; if (seen.has(u)) continue; seen.add(u);
    let el = a;
    for (let i = 0; i < 8 && el.parentElement; i++) { el = el.parentElement; if (el.innerText.length > 120) break; }
    const leaves = [...el.querySelectorAll('*')].filter(e => e.children.length === 0 && e.textContent.trim())
      .map(e => e.textContent.trim());
    out.push({url: u, text: [...new Set(leaves)].join(String.fromCharCode(10)).slice(0, 600)}); }
  return out; }"""


def parse_linkedin_card(url: str, text: str) -> dict:
    """Tarjeta del 'Registro de empleos > Solicitados' de LinkedIn."""
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    title = re.sub(r"\s*\(empleo verificado\)\s*$", "", lines[0]) if lines else ""
    company = location = ""
    for l in lines:
        if " · " in l:
            company, _, location = l.partition(" · ")
            break
    t = text.lower()
    # Ojo: "Ya no se aceptan solicitudes" solo significa que la vacante cerró, no que te rechazaron
    if re.search(r"no seleccion|not selected|no continúa|no avanz|no longer being considered", t):
        status = "rechazada"
    elif re.search(r"visto|viewed|currículum descargado|resume downloaded", t):
        status = "vista"
    else:
        status = "enviada"
    applied = re.search(r"solicitado hace ([^(\n]+)", text, re.I)
    return {"url": url, "title": title, "company": company.strip(), "location": location.strip(),
            "status": status, "closed": "ya no se aceptan solicitudes" in t,
            "applied_ago": applied.group(1).strip() if applied else "", "raw": text[:300]}


def linkedin_statuses(max_pages: int = 6) -> list[dict]:
    """Lee 'Registro de empleos > Solicitados' (todas las páginas). Solo lectura."""
    items: dict[str, str] = {}
    with browser("linkedin") as ctx:
        page = page_of(ctx)
        page.goto(LINKEDIN_APPLIED)
        page.wait_for_timeout(4000)
        if "login" in page.url or "authwall" in page.url:
            raise NeedsHuman("Inicia sesión en LinkedIn: python -m app.cli login linkedin", LINKEDIN_APPLIED)
        for _ in range(max_pages):
            for _ in range(4):
                page.mouse.wheel(0, 3000)
                page.wait_for_timeout(800)
            before = len(items)
            for it in page.evaluate(_LI_CARDS_JS):
                items.setdefault(it["url"], it["text"])
            nxt = page.get_by_role("button", name=re.compile(r"^(Siguiente|Next)$"))
            if not nxt.count() or not nxt.first.is_enabled() or len(items) == before:
                break
            nxt.first.click()
            page.wait_for_timeout(3000)
    return [parse_linkedin_card(u, t) for u, t in items.items()]


def portal_status_text(url: str, ats: str) -> str:
    """Abre la sección de postulaciones de un portal con sesión y devuelve el texto (lo interpreta la IA)."""
    host = urlparse(url).netloc
    with browser(f"portal-{ats}-{host}".replace(":", "_")) as ctx:
        page = page_of(ctx)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        for pat in (r"mis postulaciones|mis aplicaciones|my applications|candidate home|mis procesos|mis ofertas",):
            loc = page.get_by_role("link", name=re.compile(pat, re.I))
            if loc.count():
                loc.first.click()
                page.wait_for_timeout(3000)
                break
        if page.locator("input[type=password]:visible").count():
            raise NeedsHuman(f"Sesión vencida en {host}", url)
        return page.inner_text("body")[:15000]
