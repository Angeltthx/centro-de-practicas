"""Qué entra en la agenda: solo lo de trabajo (entrevistas, pruebas, reuniones de trabajo, ferias de empleo).

Lo personal (citas médicas, clases) se guarda oculto: no se muestra, pero su hora cuenta como ocupada al confirmar
entrevistas. La publicidad (webinars, cursos, charlas) no se guarda."""
import re
import unicodedata
from datetime import timedelta

from sqlmodel import Session, or_, select

from app.classify.categories import JOB_RELATED
from app.models import CalendarEvent

TRABAJO = ("entrevista", "prueba", "reunion_trabajo", "feria_empleo")
TIPOS = TRABAJO + ("personal", "publicidad")
NOMBRE = {"entrevista": "Entrevista", "prueba": "Prueba", "reunion_trabajo": "Reunión", "feria_empleo": "Feria de empleo"}
ENTREVISTA_RE = re.compile(r"\bentrevista|proceso de selecci[oó]n|\binterview\b|vacante|\breclutamiento", re.I)
VENCE = "Vence la prueba%"


def visibles():
    """Condición para mostrar un evento (los que no tienen tipo los agregó el usuario)."""
    return or_(CalendarEvent.tipo.is_(None), CalendarEvent.tipo != "personal")


def tipo_de(categoria: str, meeting_type: str | None, con_ics: bool, de_empresa: bool) -> str:
    """Tipo del evento de un correo. de_empresa: lo escribió una persona de una empresa donde hay postulación, y
    entonces nunca se esconde."""
    if meeting_type in TIPOS:
        t = meeting_type
        if t == "feria_empleo" and categoria not in JOB_RELATED:
            t = "publicidad"
    elif categoria in JOB_RELATED:                 # sin IA: manda la categoría
        t = "prueba" if categoria == "prueba_tecnica" else "entrevista"
    else:
        t = "personal" if con_ics else "publicidad"
    return "reunion_trabajo" if de_empresa and t not in TRABAJO else t


def categoria_segura(categoria: str, meeting_type: str | None) -> str:
    """Una reunión de trabajo nunca queda en «otro», que no avisa: pasa a una categoría que pide atención."""
    if categoria != "otro":
        return categoria
    return {"entrevista": "entrevista", "prueba": "prueba_tecnica", "reunion_trabajo": "mensaje_reclutador"}.get(
        meeting_type, categoria)


def titulo(tipo: str, empresa: str | None, asunto: str) -> str:
    if tipo in NOMBRE and empresa:
        return f"{NOMBRE[tipo]}{' con' if tipo == 'reunion_trabajo' else ''} {empresa}"
    return asunto[:120] or NOMBRE.get(tipo, "Reunión")


def _norm(t: str | None) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", t)


def repetido(session: Session, start, empresa: str | None, app_id: int | None, link: str | None) -> CalendarEvent | None:
    """El mismo compromiso ya agendado por otro correo (recordatorios): misma hora y misma empresa, proceso o enlace."""
    n = _norm(empresa)
    for ev in session.exec(select(CalendarEvent).where(CalendarEvent.start == start, CalendarEvent.email_id.is_not(None),
                                                       ~CalendarEvent.title.like(VENCE))).all():
        m = _norm(ev.company)
        if (app_id and ev.application_id == app_id) or (link and ev.link == link) \
                or (len(n) > 3 and len(m) > 3 and (n in m or m in n)):
            return ev
    return None


def cubre_vencimiento(session: Session, email_id: int | None, app_id: int | None, limite) -> bool:
    """La prueba con hora fija ya está en la agenda: no hace falta otro evento que diga cuándo vence."""
    cond = [CalendarEvent.email_id == email_id]
    if app_id:
        cond.append(CalendarEvent.application_id == app_id)
    evs = session.exec(select(CalendarEvent).where(or_(*cond), ~CalendarEvent.title.like(VENCE))).all()
    return any(e.start <= limite <= (e.end or e.start + timedelta(hours=1)) for e in evs)
