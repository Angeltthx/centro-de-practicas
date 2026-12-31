"""Cuentas en portales de empleo.

Flujo acordado con el usuario:
1. Si hay credenciales en el baúl, inicia sesión.
2. Si no, intenta registrarse con el correo institucional y una contraseña generada.
3. Si el portal dice que la cuenta ya existe, usa "olvidé mi contraseña": lee el correo de
   restablecimiento, pone una contraseña nueva y la guarda en el baúl.
4. Si algo falla (CAPTCHA, flujo raro), deja la ventana abierta y avisa al usuario."""
import json
import logging
import re
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

from playwright.sync_api import Page
from sqlmodel import Session, select

from app import usuario
from app import vault
from app.browser import NeedsHuman, has_captcha, wait_for_human
from app.models import Email, PortalAccount
from app.portals import forms

log = logging.getLogger(__name__)

SIGNUP_RE = re.compile(r"(crear (una )?cuenta|reg[ií]str(ate|arse|o)|create (an )?account|sign ?up|nuevo usuario|"
                       r"new user|join now|crear perfil)", re.I)
FORGOT_RE = re.compile(r"(olvid[eé]|olvidaste|forgot|recuperar|reset|restablecer)", re.I)
EXISTS_RE = re.compile(r"(ya existe|already exists|ya est[aá] registrad|already registered|en uso|already in use|"
                       r"ya tiene una cuenta|account with this email)", re.I)
LOGIN_BTN = r"^(iniciar sesi[oó]n|ingresar|entrar|sign in|log ?in|continuar|continue|acceder|conectar)\b"


def account(session: Session, key: str, ats: str, login_url: str | None = None) -> PortalAccount:
    acc = session.exec(select(PortalAccount).where(PortalAccount.portal_key == key)).first()
    if not acc:
        acc = PortalAccount(portal_key=key, ats_type=ats, login_url=login_url,
                            username=usuario.portal_email(), vault_key=f"portal:{key}")
        session.add(acc)
        session.commit()
    return acc


def _password_visible(page: Page) -> bool:
    try:
        return page.locator("input[type=password]:visible").count() > 0
    except Exception:
        return False


def _fill_credentials(page: Page, email: str, password: str) -> None:
    # Workday y otros: el campo de correo es type=text sin «mail» en su nombre; se busca también por su etiqueta
    opciones = [
        page.locator("input[type=email]:visible, input[data-automation-id=email]:visible, "
                     "input[autocomplete=email]:visible, input[autocomplete=username]:visible").first,
        page.locator("input[name*=user i]:visible, input[name*=mail i]:visible, "
                     "input[id*=user i]:visible, input[id*=mail i]:visible").first,
        page.get_by_label(re.compile(r"^\s*(email( address)?|e-?mail|correo( electr[oó]nico)?|usuario|user ?name)\s*\*?\s*$",
                                     re.I)).first,
    ]
    for user in opciones:
        try:
            if user.count() and user.is_visible():
                if user.input_value().strip().lower() != email.lower():
                    user.fill(email)
                    user.press("Tab")            # que el portal valide el campo
                break
        except Exception:  # noqa: BLE001
            continue
    pwds = page.locator("input[type=password]:visible")
    for i in range(pwds.count()):
        pwds.nth(i).fill(password)


def _captcha_gate(page: Page, acc: PortalAccount) -> None:
    if has_captcha(page):
        acc.status, acc.last_error = "requiere_angel", "CAPTCHA"
        if not wait_for_human(page, lambda p: not has_captcha(p), timeout_s=300):
            raise NeedsHuman("Hay un CAPTCHA que no resolviste a tiempo", page.url)


def login(page: Page, session: Session, acc: PortalAccount) -> bool:
    pwd = vault.get_secret(acc.vault_key) if acc.vault_key else None
    if not pwd:
        return False
    if not _password_visible(page):
        forms.click_any(page, LOGIN_BTN) or _click_link(page, re.compile(r"iniciar sesi|sign in|log ?in|ingresar", re.I))
        page.wait_for_timeout(1500)
    if not _password_visible(page):
        user = page.locator("input[type=email]:visible").first
        if user.count():                        # login en dos pasos (correo -> contraseña)
            user.fill(acc.username)
            forms.click_any(page, LOGIN_BTN + r"|^(siguiente|next)\b")
            page.wait_for_timeout(2000)
    _captcha_gate(page, acc)
    _fill_credentials(page, acc.username, pwd)
    forms.click_any(page, LOGIN_BTN)
    page.wait_for_timeout(3500)
    ok = not _password_visible(page)
    if not ok:
        page.wait_for_timeout(4000)          # algunos portales (Workday) tardan en entrar
        ok = not _password_visible(page)
    if not ok:
        _captura(page, acc, "no entró con la contraseña guardada")
    acc.status = "ok" if ok else "requiere_angel"
    acc.last_login_at = datetime.now() if ok else acc.last_login_at
    acc.last_error = None if ok else "No pude iniciar sesión con la contraseña guardada"
    session.add(acc)
    session.commit()
    return ok


def _click_link(page: Page, pattern: re.Pattern) -> bool:
    for role in ("link", "button"):
        loc = page.get_by_role(role, name=pattern)
        for i in range(loc.count()):
            if loc.nth(i).is_visible():
                loc.nth(i).click()
                page.wait_for_timeout(2000)
                return True
    return False


def signup(page: Page, session: Session, acc: PortalAccount) -> str:
    """'creada' | 'existia' | 'fallo'"""
    if not _click_link(page, SIGNUP_RE):
        return "fallo"
    _captcha_gate(page, acc)
    pwd = vault.generate_password()
    forms.fill_page(page, session, use_llm=False)
    _fill_credentials(page, acc.username, pwd)
    started = datetime.now()
    if not (forms.click_any(page, r"^(crear|registr|create|sign up|continuar|continue|enviar|submit)")):
        return "fallo"
    page.wait_for_timeout(3000)
    if EXISTS_RE.search(page.inner_text("body")):
        return "existia"
    vault.set_secret(acc.vault_key, pwd)
    acc.status = "creada"
    session.add(acc)
    session.commit()
    link = wait_for_mail_link(session, started, "verificacion_cuenta", page.url, timeout_s=240, page=page)
    if link:
        page.goto(link)
        page.wait_for_timeout(3000)
    return "creada"


def reset_password(page: Page, session: Session, acc: PortalAccount, login_url: str) -> bool:
    page.goto(login_url)
    page.wait_for_timeout(3000)
    if not _click_link(page, FORGOT_RE):
        return False
    _captcha_gate(page, acc)
    started = datetime.now()
    email_in = page.locator("input[type=email]:visible, input[type=text]:visible").first
    if not email_in.count():
        return False
    email_in.fill(acc.username)
    forms.click_any(page, r"^(enviar|send|restablecer|reset|recuperar|continuar|continue|submit)")
    link = wait_for_mail_link(session, started, "reset_password", login_url, timeout_s=300, page=page)
    if not link:
        acc.status, acc.last_error = "requiere_angel", "No llegó el correo de restablecimiento"
        session.add(acc)
        session.commit()
        return False
    page.goto(link)
    pwds = page.locator("input[type=password]:visible")
    for _ in range(25):                      # la página del enlace tarda en mostrar los campos
        page.wait_for_timeout(1000)
        if pwds.count():
            break
    if not pwds.count():
        _captura(page, acc, "sin campos de contraseña nueva")
        return False
    pwd = vault.generate_password(20)
    for i in range(pwds.count()):
        pwds.nth(i).fill(pwd)
    page.wait_for_timeout(800)
    forms.click_any(page, r"^(guardar|cambiar|restablecer|save|reset|change|enviar|submit|continuar|update)")
    # no irse de la página hasta que el portal confirme: antes se iba a los 3 s y el cambio no alcanzaba a guardarse
    estado = "dudoso"
    for _ in range(25):
        page.wait_for_timeout(1000)
        txt = page.inner_text("body")[:6000]
        if CAMBIO_MAL_RE.search(txt) and page.locator("input[type=password]:visible").count():
            estado = "error"
            break
        if not page.locator("input[type=password]:visible").count() or CAMBIO_OK_RE.search(txt):
            estado = "ok"
            break
    if estado == "error":
        _captura(page, acc, "el portal no aceptó la contraseña nueva")
        return False
    vault.set_secret(acc.vault_key, pwd)     # solo cuando el portal la aceptó (o no dijo que no)
    acc.status, acc.last_error = "reset_hecho", None if estado == "ok" else "Restablecida sin confirmación clara"
    session.add(acc)
    session.commit()
    return True


CAMBIO_OK_RE = re.compile(r"(password|contrase(ñ|n)a) (has been |was |fue )?(changed|reset|updated|actualizada|restablecida|cambiada)|"
                          r"successfully|con [eé]xito|exitosamente", re.I)
CAMBIO_MAL_RE = re.compile(r"\berror\b|invalid|inv[aá]lid|must (contain|be|not)|debe (contener|tener)|no cumple|"
                           r"requirement|expired|caducad|venci[oó]|do not match|no coinciden", re.I)


def _captura(page: Page, acc: PortalAccount, motivo: str) -> None:
    """Deja una foto y el texto de la página para revisar qué pasó (logs/capturas del usuario)."""
    from app import usuario
    try:
        d = usuario.ruta("logs", "capturas")
        d.mkdir(parents=True, exist_ok=True)
        base = d / f"{acc.portal_key.replace(':', '_')}-{datetime.now():%Y%m%d-%H%M%S}"
        page.screenshot(path=str(base) + ".png", full_page=True)
        (base.parent / (base.name + ".txt")).write_text(f"{motivo}\n{page.url}\n\n{page.inner_text('body')[:8000]}",
                                                        encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    log.warning("%s: %s", acc.portal_key, motivo)
    acc.last_error = motivo[:300]


def wait_for_mail_link(session: Session, since: datetime, category: str, portal_url: str,
                       timeout_s: int = 300, page: Page | None = None) -> str | None:
    """Revisa el correo cada 20 s buscando el enlace de verificación o restablecimiento del portal."""
    from app.mail import gmail
    from app.mail.ingest import store as ingest_store

    domain = urlparse(portal_url).netloc.split(".")[-2] if portal_url else ""
    end = time.time() + timeout_s
    while True:
        if page is not None:
            # espera con la ventana «viva»: si la persona la cierra, se nota al instante
            if page.is_closed() or not [p for p in page.context.pages if not p.is_closed()]:
                raise NeedsHuman("Cerraste la ventana mientras esperaba el correo", portal_url)
            try:
                page.wait_for_timeout(20000)
            except Exception as e:  # noqa: BLE001
                raise NeedsHuman("Cerraste la ventana mientras esperaba el correo", portal_url) from e
        else:
            time.sleep(20)
        # Solo Gmail (ahí llegan estos correos y no usa navegador). Outlook abre un navegador y esta ventana ya
        # tiene el turno del navegador: pedirlo aquí dejaba al programa esperándose a sí mismo para siempre.
        try:
            ingest_store(session, gmail.fetch(1))
        except Exception as e:  # noqa: BLE001
            log.warning("gmail mientras espero el enlace: %s", e)
        # no depende de la clasificación (puede tardar): cualquier correo reciente del portal con el enlace sirve
        # consulta con una conexión nueva: la sesión de la ventana tiene una lectura abierta y no vería
        # los correos que guardó la tarea de correo que corre aparte
        from app.db import engine
        with Session(engine()) as fresca:
            rows = fresca.exec(select(Email).where(Email.received_at >= since - timedelta(minutes=2))
                               .order_by(Email.received_at.desc())).all()
        for e in rows:
            if e.category not in (None, category) and not TEMA_RE.search(f"{e.subject} {(e.body_text or '')[:500]}"):
                continue
            urls = [item.split(" | ")[-1] for item in json.loads(e.links_json or "[]")]
            urls += re.findall(r"https?://[^\s<>\"')]+", e.body_text or "")
            for url in urls:
                if re.search(r"(verif|confirm|activ|reset|password|contrase|token|recuper)", url, re.I) and \
                        (not domain or domain in url or domain in e.sender):
                    return url
        if time.time() >= end:      # se revisa al menos una vez después del plazo (p. ej. si el PC se suspendió)
            return None


TEMA_RE = re.compile(r"reset|restablec|recupera|password|contrase|verif|confirm|activa", re.I)


def ensure_session(page: Page, session: Session, key: str, ats: str, login_url: str) -> bool:
    """Deja la página con sesión iniciada. Devuelve False si necesita al usuario."""
    acc = account(session, key, ats, login_url)
    page.goto(login_url)
    page.wait_for_timeout(2500)
    if not _password_visible(page) and not SIGNUP_RE.search(page.inner_text("body")[:5000]):
        return True                                   # ya había sesión
    if login(page, session, acc):
        return True
    result = signup(page, session, acc)
    if result == "creada":
        return login(page, session, acc) or True
    if result == "existia" or acc.status == "requiere_angel":
        acc.status = "existia"
        session.add(acc)
        session.commit()
        if reset_password(page, session, acc, login_url):
            page.goto(login_url)
            return login(page, session, acc)
    acc.status = "requiere_angel"
    acc.last_error = acc.last_error or "No pude crear la cuenta ni restablecer la contraseña"
    session.add(acc)
    session.commit()
    return False
