"""Revisa el estado de las postulaciones directamente en los portales (1 o 2 veces al día)."""
import logging
from datetime import datetime

from sqlmodel import Session, select

from app import llm, tracking
from app.models import Application, AppStatus, PortalAccount
from app.portals import adapters

log = logging.getLogger(__name__)
NO_RESPONSE_DAYS = 10


def check_linkedin(session: Session) -> str:
    items = adapters.linkedin_statuses()
    updated = created = 0
    for it in items:
        app = session.exec(select(Application).where(Application.portal_url == it["url"])).first() \
            or tracking.find_application(session, it["company"], it["title"])
        if not app:
            app = Application(company_name=it["company"] or "Por confirmar", title=it["title"] or "Por confirmar",
                              portal="linkedin", portal_url=it["url"], status=AppStatus.enviada,
                              applied_at=None, notes="Encontrada en LinkedIn > Solicitados")
            session.add(app)
            session.flush()
            created += 1
        if not app.portal_url:
            app.portal_url = it["url"]
        if tracking.set_status(session, app, it["status"], "portal", it["raw"][:200]):
            updated += 1
        app.last_checked_at = datetime.now()
        session.add(app)
    session.commit()
    return f"{len(items)} leídas, {created} nuevas, {updated} con cambio"


def _interpret(text: str) -> list[dict]:
    sys = ("Del texto de la página 'Mis postulaciones' de un portal de empleo, extrae cada postulación. "
           "Responde json con la clave items, lista de objetos con title, company y status, donde status es "
           "uno de enviada, vista, prueba, entrevista, oferta, rechazada.")
    return llm.chat_json(sys, text[:12000]).get("items", [])


def check_portals(session: Session) -> dict[str, str]:
    out = {}
    for acc in session.exec(select(PortalAccount).where(PortalAccount.status.in_(["ok", "creada", "reset_hecho"]))).all():
        if not acc.login_url or acc.ats_type in ("linkedin",):
            continue
        try:
            text = adapters.portal_status_text(acc.login_url, acc.ats_type)
            items = _interpret(text)
            n = 0
            for it in items:
                app = tracking.find_application(session, it.get("company") or acc.portal_key.split(":")[-1], it.get("title"))
                if app and it.get("status") and tracking.set_status(session, app, it["status"], "portal", acc.portal_key):
                    app.last_checked_at = datetime.now()
                    n += 1
            session.commit()
            out[acc.portal_key] = f"{len(items)} leídas, {n} con cambio"
        except llm.LLMNotConfigured:
            out[acc.portal_key] = "sin IA configurada, no se puede interpretar la página"
        except Exception as e:  # noqa: BLE001
            out[acc.portal_key] = f"error: {e}"
    return out


def mark_no_response(session: Session) -> int:
    n = 0
    for app in session.exec(select(Application).where(Application.status == AppStatus.enviada)).all():
        ref = app.applied_at or app.last_update_at
        if ref and (datetime.now() - ref).days >= NO_RESPONSE_DAYS:
            app.status = AppStatus.sin_respuesta
            session.add(app)
            n += 1
    session.commit()
    return n
