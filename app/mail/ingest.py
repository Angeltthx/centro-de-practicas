"""Trae correos nuevos de las dos cuentas y los guarda una sola vez en la base."""
import json
import logging

from sqlmodel import Session, select

from app.mail.base import RawEmail
from app.models import Email

log = logging.getLogger(__name__)


def store(session: Session, mails: list[RawEmail]) -> int:
    added = 0
    for m in mails:
        if session.exec(select(Email.id).where(Email.message_id == m.message_id)).first():
            continue
        session.add(Email(
            account=m.account, message_id=m.message_id, thread_id=m.thread_id, sender=m.sender,
            sender_name=m.sender_name, to_address=m.to_address, subject=m.subject,
            body_text=m.body_text, received_at=m.received_at, links_json=json.dumps(m.links),
            ics=m.ics, is_noreply=m.is_noreply,
        ))
        added += 1
    session.commit()
    return added


def ingest_all(session: Session, days: int = 3) -> dict[str, str]:
    """Devuelve un resumen por cuenta. Un fallo en una cuenta no detiene la otra."""
    result: dict[str, str] = {}
    from app.mail import gmail, outlook

    try:
        result["gmail"] = f"{store(session, gmail.fetch(days))} nuevos"
    except Exception as e:  # noqa: BLE001
        log.warning("gmail: %s", e)
        result["gmail"] = f"error: {e}"

    try:
        known = set(session.exec(select(Email.message_id).where(Email.account == "outlook")).all())
        result["outlook"] = f"{store(session, outlook.fetch(known_ids=known))} nuevos"
    except Exception as e:  # noqa: BLE001
        log.warning("outlook: %s", e)
        result["outlook"] = f"error: {e}"
    return result
