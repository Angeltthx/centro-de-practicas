"""Correos del sistema (recuperar contraseña, aviso de ingreso nuevo). Salen del Gmail del dueño del programa,
el mismo que ya está conectado con su contraseña de aplicación. Sin Gmail conectado, no se envía nada."""
import logging
import smtplib
import threading
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from app import usuario

log = logging.getLogger(__name__)
REMITENTE = "Centro de prácticas"


def _remitente() -> tuple[str, str] | None:
    from app import auth, vault
    uid = usuario.dueno_id() or next((u.id for u in auth.usuarios() if u.rol == "admin"), None)
    if uid is None:
        return None
    with usuario.como(uid):
        from app.mail.gmail import gmail_address
        clave = vault.get_secret("gmail_app_password")
        return (gmail_address(), clave.replace(" ", "")) if clave else None


def puede_enviar() -> bool:
    try:
        return _remitente() is not None
    except Exception:  # noqa: BLE001
        return False


def enviar(para: str, asunto: str, cuerpo: str) -> bool:
    try:
        r = _remitente()
        if not r:
            log.warning("Sin Gmail del dueño: no se envió «%s»", asunto)
            return False
        desde, clave = r
        msg = EmailMessage()
        msg["From"] = formataddr((REMITENTE, desde))
        msg["To"] = para
        msg["Subject"] = asunto
        msg["Message-ID"] = make_msgid()
        msg.set_content(cuerpo)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
            smtp.login(desde, clave)
            smtp.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("No pude enviar «%s»: %s", asunto, e)
        return False


def enviar_luego(para: str, asunto: str, cuerpo: str) -> None:
    """Sin hacer esperar la respuesta de la página (el SMTP tarda unos segundos)."""
    threading.Thread(target=enviar, args=(para, asunto, cuerpo), daemon=True).start()
