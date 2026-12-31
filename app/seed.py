"""Postulaciones hechas antes de usar el programa. Salen de inicial.json, en los datos de cada usuario:
{"postulaciones": [[empresa, cargo, portal, url, estado, fecha, nota]], "empresas": [[nombre, razón social, NIT, nota]]}."""
import json
from datetime import datetime

from sqlmodel import Session, select

from app import usuario
from app.models import Application, ApplicationEvent, AppStatus


def _inicial(que: str) -> list:
    try:
        return json.loads(usuario.ruta("inicial.json").read_text(encoding="utf-8")).get(que) or []
    except (OSError, ValueError):
        return []


def seed_companies(session: Session) -> int:
    from app.models import Company
    added = 0
    for name, legal, nit, note in _inicial("empresas"):
        if session.exec(select(Company).where(Company.name == name)).first():
            continue
        session.add(Company(name=name, legal_name=legal, nit=nit, rues_status="activa",
                            verified_at=datetime.now(), notes=note))
        added += 1
    session.commit()
    return added


def seed(session: Session) -> int:
    seed_companies(session)
    added = 0
    for company, title, portal, url, status, when, note in _inicial("postulaciones"):
        status, when = AppStatus(status), datetime.fromisoformat(when)
        exists = session.exec(
            select(Application).where(Application.company_name == company, Application.title == title)
        ).first()
        if exists:
            continue
        app = Application(company_name=company, title=title, portal=portal, portal_url=url,
                          status=status, applied_at=when, last_update_at=when, notes=note)
        session.add(app)
        session.flush()
        session.add(ApplicationEvent(application_id=app.id, at=when, status=status,
                                     source="seed", detail=note))
        added += 1
    session.commit()
    return added
