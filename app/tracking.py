"""Relaciona correos y portales con postulaciones, y mueve sus estados."""
import re
import unicodedata
from datetime import datetime

from sqlmodel import Session, select

from app.models import Application, ApplicationEvent, AppStatus

RANK = {
    AppStatus.encontrada: 0, AppStatus.en_cola: 1, AppStatus.enviada: 2, AppStatus.sin_respuesta: 2,
    AppStatus.vista: 3, AppStatus.prueba: 4, AppStatus.entrevista: 5, AppStatus.oferta: 6,
}
TERMINAL = {AppStatus.rechazada, AppStatus.retirada}
SUFFIXES = r"\b(s\.?a\.?s\.?|s\.?a\.?|ltda\.?|inc\.?|llc|group|grupo|colombia|de colombia|corp\.?|company|sas)\b"


def norm_company(name: str | None) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(SUFFIXES, " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def find_application(session: Session, company: str | None, title: str | None = None) -> Application | None:
    nc = norm_company(company)
    if len(nc) < 3:
        return None
    candidates = []
    for app in session.exec(select(Application)).all():
        na = norm_company(app.company_name)
        if na and (na == nc or (len(min(na, nc, key=len)) >= 4 and (na in nc or nc in na))):
            candidates.append(app)
    if not candidates:
        return None
    if title and len(candidates) > 1:
        t = title.lower()
        exact = [a for a in candidates if a.title.lower() in t or t in a.title.lower()]
        if exact:
            candidates = exact
    return max(candidates, key=lambda a: a.last_update_at)


PUBLIC_DOMAINS = {"gmail.com", "hotmail.com", "outlook.com", "outlook.es", "live.com", "yahoo.com", "yahoo.es",
                  "icloud.com"}


def _dom_uni() -> str:
    from app import usuario
    return usuario.dominio_universidad() if usuario.hay_actual() else ""


def _base_domain(dom: str) -> str:
    """empresa.com.co -> empresa ; mail.otra.com -> otra"""
    parts = [p for p in dom.lower().split(".") if p]
    while parts and parts[-1] in ("co", "com", "org", "net", "edu", "gov", "es", "io"):
        parts.pop()
    return parts[-1] if parts else ""


def find_application_by_sender(session: Session, sender: str | None) -> Application | None:
    """Empareja por el correo del remitente contra el contacto guardado (portal_url mailto:...).
    Primero dirección exacta, luego mismo dominio de empresa (no dominios públicos)."""
    if not sender or "@" not in sender:
        return None
    sender = sender.strip().lower()
    dom = sender.split("@")[-1]
    exact, same_dom = [], []
    for app in session.exec(select(Application)).all():
        url = (app.portal_url or "").lower()
        if not url.startswith("mailto:"):
            continue
        contact = url[7:].split("?")[0].strip()
        if contact == sender:
            exact.append(app)
        elif dom not in PUBLIC_DOMAINS and dom != _dom_uni() and "@" in contact:
            cdom = contact.split("@")[-1]
            if cdom == dom or (_base_domain(cdom) and _base_domain(cdom) == _base_domain(dom)):
                same_dom.append(app)
    pool = exact or same_dom
    return max(pool, key=lambda a: a.last_update_at) if pool else None


def set_status(session: Session, app: Application, status: AppStatus | str, source: str,
               detail: str | None = None, email_id: int | None = None, at: datetime | None = None) -> bool:
    status = AppStatus(status)
    cur = AppStatus(app.status)
    if cur in TERMINAL and status not in TERMINAL and status != AppStatus.oferta:
        return False
    if status not in TERMINAL and RANK.get(status, 0) <= RANK.get(cur, 0) and cur not in TERMINAL:
        return False
    app.status = status
    app.last_update_at = at or datetime.now()
    session.add(app)
    session.add(ApplicationEvent(application_id=app.id, status=status, source=source, detail=detail,
                                 email_id=email_id, at=at or datetime.now()))
    return True


def portal_from_sender(sender: str) -> str:
    dom = sender.split("@")[-1]
    for key in ["linkedin", "greenhouse", "lever", "workday", "myworkday", "successfactors", "pandape", "magneto",
                "computrabajo", "elempleo", "taleo", "oracle", "icims", "smartrecruiters", "universia"]:
        if key in dom:
            return key
    return dom.split(".")[-2] if "." in dom else dom
