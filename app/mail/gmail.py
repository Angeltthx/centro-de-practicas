"""Gmail personal por IMAP (leer) y SMTP (responder), con contraseña de aplicación del baúl.

Si el correo de la U se reenvía a Gmail, esos correos se marcan como cuenta 'outlook'
porque su destinatario original es la dirección institucional."""
import imaplib
import re
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid

from app import vault
from app.config import get_settings
from app.mail.base import RawEmail, parse_rfc822

IMAP_HOST, SMTP_HOST = "imap.gmail.com", "smtp.gmail.com"
SECRET = "gmail_app_password"


class GmailNotConfigured(RuntimeError):
    pass


def _password() -> str:
    pwd = vault.get_secret(SECRET)
    if not pwd:
        raise GmailNotConfigured(
            "Falta la contraseña de aplicación de Gmail: python -m app.cli secreto guardar gmail_app_password")
    return pwd.replace(" ", "")


def _folders(imap: imaplib.IMAP4_SSL) -> list[str]:
    """INBOX y la carpeta de spam (su nombre cambia con el idioma, se busca por la marca \\Junk)."""
    folders = ["INBOX"]
    typ, data = imap.list()
    for line in data or []:
        s = line.decode(errors="ignore")
        if "\\Junk" in s:
            m = re.search(r'"([^"]+)"\s*$', s) or re.search(r"(\S+)\s*$", s)
            if m:
                folders.append(m.group(1))
    return folders


def gmail_address() -> str:
    from app import vault
    from app import usuario
    return vault.get_secret("gmail_address") or usuario.gmail_address()


def fetch(days: int = 3) -> list[RawEmail]:
    from app import usuario
    outlook = usuario.outlook_address().lower()
    out: list[RawEmail] = []
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    try:
        imap.login(gmail_address(), _password())
        for folder in _folders(imap):
            if imap.select(f'"{folder}"', readonly=True)[0] != "OK":
                continue
            typ, data = imap.uid("search", None, "X-GM-RAW", f'"newer_than:{days}d"')
            uids = (data[0] or b"").split()
            for uid in uids[-500:]:
                typ, msg = imap.uid("fetch", uid, "(BODY.PEEK[])")
                if typ != "OK" or not msg or not isinstance(msg[0], tuple):
                    continue
                mail = parse_rfc822(msg[0][1], "gmail")
                if outlook and outlook in mail.to_address:
                    mail.account = "outlook"
                out.append(mail)
    finally:
        try:
            imap.logout()
        except Exception:
            pass
    return out


def send_reply(to: str, subject: str, body: str, in_reply_to: str | None = None, adjuntos: list | None = None) -> str:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = gmail_address()
    msg["To"] = to
    msg["Subject"] = subject if subject.lower().startswith(("re:", "rv:")) else f"Re: {subject}"
    msg["Message-ID"] = make_msgid()
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    for ruta in adjuntos or []:
        from pathlib import Path
        f = Path(ruta)
        tipo = "pdf" if f.suffix.lower() == ".pdf" else "octet-stream"
        msg.add_attachment(f.read_bytes(), maintype="application", subtype=tipo, filename=f.name)
    with smtplib.SMTP_SSL(SMTP_HOST, 465) as smtp:
        smtp.login(gmail_address(), _password())
        smtp.send_message(msg)
    return msg["Message-ID"]
