"""Revisa de verdad cada conexión (no solo si hay una sesión guardada) y deja el resultado en
data/conexiones.json para el panel. Corre cada 3 horas y cuando se pide desde el panel.

Estados: ok | caida (hay que volver a iniciar sesión) | sin_respuesta (el sitio no contestó: se
reintenta en la próxima revisión) | sin_configurar | manual (no se puede revisar sola, p. ej. Magneto)."""
import imaplib
import json
import logging
import re
from datetime import datetime
from urllib.parse import urlparse

from app import vault
from app import usuario
from app.config import get_settings

log = logging.getLogger(__name__)

def _archivo():
    return usuario.ruta("conexiones.json")


def _sesiones():
    return usuario.ruta("sessions")


# Orden en que se muestran, nombre visible, para qué sirve y cómo se reconecta
INFO = {
    "gmail": ("Gmail", "Leer y responder tu correo personal",
              "Toca <b>Conectar</b> y pega una contraseña de aplicación de Google."),
    "outlook": ("Outlook de la U", "Leer el correo de la universidad",
                "Toca <b>Conectar</b>: se abre una ventana, entra con tu cuenta de la U y di <b>Sí</b> a mantener "
                "la sesión. La ventana se cierra sola."),
    "linkedin": ("LinkedIn", "Buscar vacantes, Solicitud sencilla y estado de tus postulaciones",
                 "Toca <b>Conectar</b>: se abre una ventana, inicia sesión y espera a que se cierre sola."),
    "computrabajo": ("Computrabajo", "Postular y mantener tu hoja de vida al día",
                     "Toca <b>Conectar</b>: se abre una ventana, inicia sesión y espera a que se cierre sola."),
    "elempleo": ("elempleo", "Postular y mantener tu hoja de vida al día",
                 "Toca <b>Conectar</b>: se abre una ventana, inicia sesión y espera a que se cierre sola."),
    "magneto": ("Magneto", "Buscar vacantes y postular en Magneto (entra con tu Google, en un Chrome normal)",
                "Toca <b>Conectar</b>: se abre Google Chrome. Entra a Magneto con tu cuenta de Google y espera; "
                "la conexión se detecta sola. No cierres ese Chrome mientras tanto."),
    "redes": ("Instagram y Facebook", "Leer una vez al día las cuentas y grupos que escojas, buscando convocatorias "
              "de prácticas (en un Chrome aparte, solo lectura)",
              "Toca <b>Conectar</b>: se abre Google Chrome con Instagram y Facebook. Inicia sesión en los dos (o en el "
              "que uses) y espera; la conexión se detecta sola. Luego escoge las cuentas en Vacantes → Agregar publicación."),
    "deepseek": ("DeepSeek", "Clasificar correos, el asesor y escribir respuestas",
                 "Toca <b>Conectar</b> y pega tu clave de API de DeepSeek."),
}

def _elempleo_listo(p) -> bool:
    """¿Ya entró? Vale la hoja de vida o «Mi home de usuario», que es donde elempleo deja a la persona cuando
    entra después de recuperar la contraseña."""
    u = urlparse(p.url)
    if u.netloc != "www.elempleo.com" or re.search(r"login|ingreso|registro|iniciar-sesion|contrasena", u.path, re.I):
        return False
    if re.match(r"/co/homeusuario\b", u.path, re.I):
        return True
    return "hoja-de-vida" in u.path and "Última modificación" in p.inner_text("body")


# Conexiones que se hacen abriendo una ventana para iniciar sesión: perfil del navegador, página, detector
VENTANA = {
    "outlook": ("outlook", "https://outlook.office.com/mail/",
                lambda p: ("outlook.office.com/mail" in p.url or "outlook.cloud.microsoft/mail" in p.url)
                and p.query_selector("[data-convid]") is not None),
    "linkedin": ("linkedin", "https://www.linkedin.com/login",
                 lambda p: any(c["name"] == "li_at" for c in p.context.cookies("https://www.linkedin.com"))
                 and any(x in p.url for x in ("/feed", "/jobs", "/mynetwork", "/in/", "/messaging"))),
    "computrabajo": ("computrabajo", "https://candidato.co.computrabajo.com/acceso/",
                     lambda p: urlparse(p.url).netloc == "candidato.co.computrabajo.com"
                     and "acceso" not in urlparse(p.url).path),
    "elempleo": ("portal-elempleo-www.elempleo.com", "https://www.elempleo.com/co/hoja-de-vida",
                 lambda p: _elempleo_listo(p)),
}
_CONECTANDO: dict[int, set[str]] = {}     # por usuario


def _con() -> set[str]:
    return usuario.por_usuario(_CONECTANDO, set)


def conectando() -> list[str]:
    return sorted(_con())


def _magneto_listo(url: str) -> bool:
    u = urlparse(url)
    return (u.netloc == "web.magneto365.com" and u.path.strip("/") != ""
            and not re.search(r"sign|auth|callback|login|registro", u.path, re.I))


def conectar_magneto() -> bool:
    """Abre Google Chrome normal (sin automatización) para que la persona entre con Google; el programa solo
    mira qué página está abierta hasta ver el panel de Magneto."""
    from app import chrome_real
    _conectando = _con()
    if "magneto" in _conectando:
        return False
    chrome_real.cerrar("magneto")          # si quedó abierto fuera de la pantalla, se abre de nuevo visible
    chrome_real._preferencias("magneto")
    if not chrome_real.abrir("magneto", "https://web.magneto365.com/sign-in"):
        return False
    _conectando.add("magneto")

    def work():
        try:
            ok = chrome_real.esperar("magneto", _magneto_listo, timeout_s=900)
            if ok:      # guarda la página del panel a la que llegó, para revisar la sesión después
                url = next(t["url"] for t in chrome_real.pestanas("magneto") or [] if _magneto_listo(t.get("url", "")))
                (_sesiones() / "magneto_panel.txt").write_text(url.split("?")[0], encoding="utf-8")
        finally:
            _conectando.discard("magneto")
            check_all(["magneto"])
    usuario.hilo(work).start()
    return True


def _redes_cookies() -> dict:
    """¿Hay sesión de Instagram / Facebook en el Chrome de redes? (sin tocar las páginas)."""
    from app import chrome_real
    if not chrome_real.abierto("redes"):
        return {}
    try:
        with chrome_real.conectar("redes") as ctx:
            nombres = {c["name"] for c in ctx.cookies(["https://www.instagram.com", "https://www.facebook.com"])}
        return {"instagram": "sessionid" in nombres, "facebook": "c_user" in nombres}
    except Exception:  # noqa: BLE001
        return {}


def conectar_redes() -> bool:
    """Abre Google Chrome (perfil propio de redes) con Instagram y Facebook para que el usuario inicie sesión."""
    import time
    from app import chrome_real
    _conectando = _con()
    if "redes" in _conectando:
        return False
    chrome_real.cerrar("redes")
    chrome_real._preferencias("redes")
    if not chrome_real.abrir("redes", "https://www.instagram.com/accounts/login/"):
        return False
    chrome_real.abrir("redes", "https://www.facebook.com/login/")
    _conectando.add("redes")

    def work():
        try:
            fin = time.time() + 900
            while time.time() < fin and chrome_real.abierto("redes"):
                if any(_redes_cookies().values()):
                    time.sleep(8)          # deja terminar el inicio de sesión del otro sitio si lo está haciendo
                    break
                time.sleep(4)
        finally:
            _conectando.discard("redes")
            check_all(["redes"])
    usuario.hilo(work).start()
    return True


def conectar_ventana(key: str) -> bool:
    """Abre una ventana para que la persona inicie sesión; al detectarla, la guarda y revisa la conexión."""
    _conectando = _con()
    if key not in VENTANA or key in _conectando:
        return False
    _conectando.add(key)

    def work():
        from app.browser import interactive_login
        try:
            perfil, url, ok = VENTANA[key]
            interactive_login(perfil, url, ok)
        except Exception as e:  # noqa: BLE001
            log.warning("conectando %s: %s", key, e)
        finally:
            _conectando.discard(key)
            check_all([key])
    usuario.hilo(work).start()
    return True


def conectar_gmail(correo: str, clave: str) -> tuple[bool, str]:
    correo, clave = correo.strip(), clave.replace(" ", "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", correo, re.I) or len(clave) < 12:
        return False, "Revisa el correo y la contraseña de aplicación (son 16 letras)"
    imap = imaplib.IMAP4_SSL("imap.gmail.com")
    try:
        imap.login(correo, clave)
    except imaplib.IMAP4.error:
        return False, "Google no aceptó esa contraseña. Debe ser una contraseña de aplicación, no la de tu cuenta."
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass
    vault.set_secret("gmail_address", correo)
    vault.set_secret("gmail_app_password", clave)
    check_all(["gmail"])
    return True, "Gmail conectado"


def conectar_deepseek(clave: str) -> tuple[bool, str]:
    from openai import OpenAI
    clave = clave.strip()
    if len(clave) < 20:
        return False, "Esa clave parece incompleta"
    try:
        OpenAI(api_key=clave, base_url=get_settings().deepseek_base_url).chat.completions.create(
            model=get_settings().deepseek_model, messages=[{"role": "user", "content": "ping"}], max_tokens=1)
    except Exception as e:  # noqa: BLE001
        return False, f"DeepSeek no aceptó la clave ({e.__class__.__name__})"
    vault.set_secret("deepseek_api_key", clave)
    from app import llm
    check_all(["deepseek"])
    return True, "DeepSeek conectado"


def load() -> dict:
    try:
        return json.loads(_archivo().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(data: dict) -> None:
    _archivo().write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- revisiones
def _gmail() -> tuple[str, str]:
    pwd = vault.get_secret("gmail_app_password")
    if not pwd:
        return "sin_configurar", "Falta la contraseña de aplicación"
    imap = imaplib.IMAP4_SSL("imap.gmail.com")
    try:
        from app.mail.gmail import gmail_address
        imap.login(gmail_address(), pwd.replace(" ", ""))
        return "ok", "Entró al buzón"
    except imaplib.IMAP4.error as e:
        return "caida", f"Google rechazó la contraseña de aplicación ({e})"[:200]
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass


def _deepseek() -> tuple[str, str]:
    from app import cuotas, llm
    key, de = llm.origen()
    if not key:
        return "sin_configurar", "Sin clave: clasifica por palabras clave"
    if de == "compartida":           # no gasta cupo en revisarla: la revisa el dueño en su cuenta
        uid = usuario.actual_id()
        return "ok", f"Compartida por el administrador · hoy {cuotas.uso_ia(uid)} de {cuotas.limite_ia(uid)} consultas"
    llm.client(contar=False).chat.completions.create(
        model=get_settings().deepseek_model, messages=[{"role": "user", "content": "Responde solo OK."}], max_tokens=1)
    return "ok", "Responde"


def _browser_check(profile: str, url: str, logged_in, offscreen: bool = False, headless: bool = True,
                   wait_ms: int = 5000) -> tuple[str, str]:
    from app.browser import browser, page_of
    if not (_sesiones() / profile).exists():
        return "sin_configurar", "Nunca has iniciado sesión"
    with browser(profile, headless=headless, offscreen=offscreen) as ctx:
        page = page_of(ctx)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(wait_ms)
        ok, detail = logged_in(page)
        return ("ok" if ok else "caida"), detail


def _outlook() -> tuple[str, str]:
    from app.mail.outlook import INBOX_URL, ROW_SEL

    def chk(p):
        if "login.microsoftonline.com" in p.url or "login.live.com" in p.url:
            return False, "La sesión venció: Microsoft pide iniciar sesión"
        try:
            p.wait_for_selector(ROW_SEL, timeout=25000)
            return True, "Bandeja de entrada visible"
        except Exception:  # noqa: BLE001
            return False, f"No cargó la bandeja ({urlparse(p.url).netloc})"
    return _browser_check("outlook", INBOX_URL, chk)


def _linkedin() -> tuple[str, str]:
    def chk(p):
        has = any(c["name"] == "li_at" for c in p.context.cookies("https://www.linkedin.com"))
        if not has or re.search(r"login|authwall|checkpoint", p.url):
            return False, "La sesión venció: LinkedIn pide iniciar sesión"
        return True, "Sesión activa"
    return _browser_check("linkedin", "https://www.linkedin.com/feed/", chk)


def _computrabajo() -> tuple[str, str]:
    def chk(p):
        host = urlparse(p.url).netloc
        if host != "candidato.co.computrabajo.com" or "acceso" in p.url:
            return False, "La sesión venció: Computrabajo pide iniciar sesión"
        m = re.search(r"(\d{1,3})\s*%", p.inner_text("body")[:6000])
        return True, f"Sesión activa{f', hoja de vida al {m.group(1)} %' if m else ''}"
    # Computrabajo bloquea el navegador invisible (403): ventana real fuera de la pantalla
    return _browser_check("computrabajo", "https://candidato.co.computrabajo.com/candidate/home", chk, offscreen=True)


def _elempleo() -> tuple[str, str]:
    def chk(p):
        t = p.inner_text("body")
        if re.search(r"login|ingreso|iniciar-sesion", p.url, re.I) or "Iniciar sesión" in t[:3000] and "Cuenta" not in t[:3000]:
            return False, "La sesión venció: elempleo pide iniciar sesión"
        m = re.search(r"(\d{1,3})\s*%\s*\n?\s*Última modificación", t)
        return True, f"Sesión activa{f', hoja de vida al {m.group(1)} %' if m else ''}"
    return _browser_check("portal-elempleo-www.elempleo.com", "https://www.elempleo.com/co/hoja-de-vida", chk,
                          wait_ms=6000)


def _magneto() -> tuple[str, str]:
    """Revisa en el Chrome de Magneto (si no está abierto, lo abre fuera de la pantalla) si la sesión sigue viva."""
    from app import chrome_real
    if not chrome_real.carpeta("magneto").exists():
        return "sin_configurar", "Aún no lo has conectado"
    if not chrome_real.abierto("magneto") and not chrome_real.abrir("magneto", "about:blank", fuera_de_pantalla=True):
        return "caida", "No pude abrir Google Chrome"
    with chrome_real.conectar("magneto") as ctx:
        page = ctx.new_page()
        try:
            panel = _sesiones() / "magneto_panel.txt"
            destino = (panel.read_text(encoding="utf-8").strip().split("?")[0] if panel.exists()
                       else "https://web.magneto365.com/profile/resume")
            page.goto(destino, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(6000)
            url = page.url
        finally:
            page.close()
    if _magneto_listo(url):
        return "ok", "Sesión activa en Magneto"
    return "caida", "La sesión de Magneto se cerró: toca Conectar y entra con Google"


def _redes() -> tuple[str, str]:
    from app import chrome_real
    if not chrome_real.carpeta("redes").exists():
        return "sin_configurar", "Aún no has iniciado sesión en Instagram o Facebook"
    if not chrome_real.abierto("redes") and not chrome_real.abrir("redes", "about:blank", fuera_de_pantalla=True):
        return "sin_respuesta", "No pude abrir el Chrome de redes"
    c = _redes_cookies()
    activas = [k.capitalize() for k, v in c.items() if v]
    if activas:
        return "ok", "Sesión iniciada en " + " y ".join(activas)
    return "caida", "No hay sesión en Instagram ni en Facebook"


CHECKS = {"gmail": _gmail, "outlook": _outlook, "linkedin": _linkedin, "computrabajo": _computrabajo,
          "elempleo": _elempleo, "magneto": _magneto, "redes": _redes, "deepseek": _deepseek}


def check_all(only: list[str] | None = None) -> dict:
    data = load()
    now = datetime.now().isoformat(timespec="seconds")
    for key, fn in CHECKS.items():
        if only and key not in only:
            continue
        prev = data.get(key, {})
        estado, detalle = None, ""
        for intento in range(2):          # un reintento: los portales a veces tardan
            try:
                estado, detalle = fn()
                break
            except Exception as e:  # noqa: BLE001
                log.warning("revisando %s (intento %d): %s", key, intento + 1, e)
                estado = "sin_respuesta"
                detalle = ("El sitio no respondió a tiempo" if "Timeout" in e.__class__.__name__
                           else f"Error al revisar: {str(e).splitlines()[0][:150]}")
        entry = {"estado": estado, "detalle": detalle, "revisado": now,
                 "ultimo_ok": now if estado == "ok" else prev.get("ultimo_ok"),
                 "caida_desde": (prev.get("caida_desde") or now) if estado == "caida" else None,
                 "fallos_seguidos": (prev.get("fallos_seguidos", 0) + 1) if estado == "sin_respuesta" else 0}
        data[key] = entry
        _save(data)          # guarda después de cada una: el panel ve el avance
    return data


def resumen_texto(data: dict) -> str:
    return ", ".join(f"{k}: {v['estado']}" for k, v in data.items())


def for_panel() -> list[dict]:
    data = load()
    out = []
    for key, (nombre, para, como) in INFO.items():
        d = data.get(key, {})
        out.append({"k": key, "n": nombre, "para": para, "como": como, "estado": d.get("estado", "sin_revisar"),
                    "detalle": d.get("detalle", "Aún no se ha revisado"), "revisado": d.get("revisado"),
                    "ultimo_ok": d.get("ultimo_ok"), "caida_desde": d.get("caida_desde"),
                    "fallos_seguidos": d.get("fallos_seguidos", 0),
                    "correo": key in ("gmail", "outlook")})
    return out
