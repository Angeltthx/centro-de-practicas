import re
import unicodedata
"""Procesa cada correo nuevo: clasifica, agenda, actualiza postulaciones y responde si toca."""
import logging
from datetime import datetime, timedelta

from sqlmodel import Session, select

from app import agenda, llm, replies, tracking
from app.classify import ics as ics_mod
from app.classify import rules
from app.classify.categories import ATTENTION, JOB_RELATED, STATUS_FROM_CATEGORY
from app.models import Application, AppStatus, CalendarEvent, Email

log = logging.getLogger(__name__)


def classify_email(e: Email) -> rules.Classification:
    q = rules.quick(e.sender, e.subject, e.body_text, e.is_noreply)
    if q:
        return q
    try:
        return llm_classify(e)
    except llm.LLMNotConfigured:
        return rules.keywords(e.sender, e.subject, e.body_text, e.is_noreply)
    except Exception as ex:  # noqa: BLE001  (API caída, JSON roto...)
        log.warning("LLM falló en correo %s: %s", e.id, ex)
        c = rules.keywords(e.sender, e.subject, e.body_text, e.is_noreply)
        c.reason = f"IA no disponible ({ex.__class__.__name__}), clasificado por palabras clave"
        return c


def llm_classify(e: Email) -> rules.Classification:
    from app.classify.llm_classifier import classify
    cuerpo = e.body_text or ""
    ev = ics_mod.parse_ics(e.ics) if e.ics else None
    if ev:
        cuerpo = f"[Trae una invitación de calendario: {ev['title']}, {ev['start']:%Y-%m-%d %H:%M}]\n{cuerpo}"
    return classify(e.sender, e.sender_name, e.subject, cuerpo, e.received_at)


def _apply_ics(e: Email, c: rules.Classification) -> None:
    if not e.ics:
        return
    ev = ics_mod.parse_ics(e.ics)
    if not ev:
        return
    c.meeting = {"start": ev["start"], "end": ev["end"], "link": ev["link"], "location": ev["location"]}
    if ev["method"].upper() == "CANCEL":
        c.extra["cancel"] = True
    # Una invitación de calendario no siempre es una entrevista: también llegan citas médicas y webinars
    if c.meeting_type:
        es = c.meeting_type == "entrevista"
    else:
        es = c.category != "otro" or bool(agenda.ENTREVISTA_RE.search(f"{e.subject} {ev['title']} {e.body_text or ''}"))
    if es and c.category in ("otro", "avance_proceso", "mensaje_reclutador", "disponibilidad"):
        c.category = "entrevista"
        c.confidence = max(c.confidence, 0.8)


PORTAL_RE = re.compile(r"elempleo|computrabajo|linkedin|magneto|indeed|talkpush|pandap[eé]|hiring room|"
                       r"greenhouse|lever\.co|workday|successfactors|bumeran|trabajando\.com", re.I)


def _app_por_cargo(session: Session, portal: str | None, cargo: str | None) -> Application | None:
    if not cargo:
        return None
    norm = lambda t: re.sub(r"[^a-z0-9 ]", "", unicodedata.normalize("NFKD", (t or "").lower()).encode("ascii", "ignore").decode())
    words = set(norm(cargo).split()) - {"de", "en", "y", "la", "el", "a"}
    best, score = None, 0.0
    q = select(Application).order_by(Application.applied_at.desc())
    for a in session.exec(q).all():
        if portal and a.portal and portal not in (a.portal or ""):
            continue
        w = set(norm(a.title).split())
        sc = len(words & w) / max(1, len(words))
        if sc > score:
            best, score = a, sc
    return best if score >= 0.6 else None


def _link_application(session: Session, e: Email, c: rules.Classification) -> Application | None:
    by_sender = tracking.find_application_by_sender(session, e.sender)
    if by_sender and c.category not in JOB_RELATED and not e.is_noreply:
        # Responde una empresa a la que le escribimos: nunca se trata como "otro".
        c.category = "mensaje_reclutador"
        c.company = c.company or by_sender.company_name
        c.reason = f"Respondió {by_sender.company_name}, a quien le enviaste la hoja de vida"
    if c.category not in JOB_RELATED:
        return None
    # Si "la empresa" es en realidad el portal (correo de confirmación de elempleo, Computrabajo...),
    # se busca la postulación por cargo dentro de ese portal y nunca se crea una empresa "elempleo.com"
    es_portal = bool(c.company and PORTAL_RE.search(c.company))
    if es_portal:
        app = by_sender or _app_por_cargo(session, tracking.portal_from_sender(e.sender), c.job_title)
    else:
        app = by_sender or tracking.find_application(session, c.company, c.job_title)
    if not app and c.company and not es_portal and c.category in ("confirmacion_postulacion", "completar_postulacion",
                                                "entrevista", "prueba_tecnica", "avance_proceso", "rechazo"):
        app = Application(company_name=c.company, title=c.job_title or "Por confirmar",
                          portal=tracking.portal_from_sender(e.sender), status=AppStatus.enviada,
                          applied_at=e.received_at, last_update_at=e.received_at,
                          notes="Creada desde el correo")
        session.add(app)
        session.flush()
        tracking.set_status(session, app, AppStatus.enviada, "email", "Detectada en el correo", e.id, e.received_at)
    if app and c.category in STATUS_FROM_CATEGORY:
        tracking.set_status(session, app, STATUS_FROM_CATEGORY[c.category], "email",
                            c.summary or e.subject, e.id, e.received_at)
    return app


def _calendar(session: Session, e: Email, c: rules.Classification, app: Application | None) -> CalendarEvent | None:
    if not c.meeting or not c.meeting.get("start"):
        return None
    start, link = c.meeting["start"], c.meeting.get("link")
    existing = session.exec(select(CalendarEvent).where(CalendarEvent.email_id == e.id,
                                                        ~CalendarEvent.title.like(agenda.VENCE))).first()
    existing = existing or agenda.repetido(session, start, c.company, app.id if app else None, link)
    if c.extra.get("cancel"):
        if existing:
            session.delete(existing)
        return None
    tipo = agenda.tipo_de(c.category, c.meeting_type, bool(e.ics), bool(app) and not e.is_noreply)
    if tipo == "publicidad":
        return None
    ev = existing or CalendarEvent(title="", start=start)
    ev.email_id = e.id                            # el correo más reciente manda; lo que no traiga se conserva
    ev.tipo = tipo
    ev.title = agenda.titulo(tipo, c.company or ev.company, e.subject)
    ev.company = c.company or ev.company
    ev.start = start
    ev.end = c.meeting.get("end") or ev.end or start + timedelta(hours=1)
    ev.link = link or ev.link
    ev.location = c.meeting.get("location") or ev.location
    ev.application_id = app.id if app else ev.application_id
    session.add(ev)
    session.flush()
    return ev


def process_email(session: Session, e: Email, allow_send: bool = True) -> None:
    c = classify_email(e)
    _apply_ics(e, c)
    c.category = agenda.categoria_segura(c.category, c.meeting_type)

    e.category, e.confidence, e.summary = c.category, c.confidence, c.summary
    e.company, e.deadline = c.company, c.deadline

    app = _link_application(session, e, c)
    e.application_id = app.id if app else None
    ev = _calendar(session, e, c, app)

    attention: list[str] = []
    if c.category in ATTENTION:
        attention.append(c.reason or c.summary or c.category.replace("_", " "))
    elif c.requires_human and c.category in JOB_RELATED:
        attention.append(c.reason or "Requiere tu decisión")
    elif c.category in JOB_RELATED and c.confidence < 0.6:
        attention.append("No estoy seguro de qué es, revísalo")
    if c.deadline and c.category in JOB_RELATED and c.deadline > datetime.now():
        attention.append(f"Fecha límite {c.deadline:%d/%m %H.%M}")

    decision, why = replies.decide(session, e, c)
    if why:
        attention.append(why)
    if decision and allow_send:
        try:
            replies.send(e, decision.body)
            e.reply_sent = decision.body
            e.action_taken = f"respondido_auto:{decision.template}"
            if decision.confirm_meeting and ev:
                ev.confirmed = True
                session.add(ev)
        except Exception as ex:  # noqa: BLE001
            attention.append(f"No pude enviar la respuesta automática ({ex}), revisa")
            e.action_taken = "respuesta_fallida"
    elif ev:
        e.action_taken = "agendado"
    elif c.category in ("alerta_empleo", "otro"):
        e.action_taken = "ignorado"

    e.needs_attention = bool(attention)
    e.attention_reason = " · ".join(dict.fromkeys(attention)) or None
    e.processed_at = datetime.now()
    session.add(e)
    session.commit()
    if e.category == "prueba_tecnica":
        try:
            from app import pruebas
            pruebas.detectar(session, e)
        except Exception:  # noqa: BLE001
            log.exception("pruebas: correo %s", e.id)


def process_pending(session: Session, allow_send: bool = True, limit: int = 200) -> int:
    rows = session.exec(select(Email).where(Email.processed_at.is_(None))
                        .order_by(Email.received_at).limit(limit)).all()
    for e in rows:
        try:
            process_email(session, e, allow_send)
        except Exception:  # noqa: BLE001
            log.exception("Error procesando correo %s", e.id)
            session.rollback()
    return len(rows)
