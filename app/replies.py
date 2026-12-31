"""Respuestas automáticas por plantilla y la política que decide cuándo enviarlas.

Estilo en español: sin dos puntos, sin guiones, solo comas y un punto final."""
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlmodel import Session, select

from app import profile
from app.classify.rules import Classification
from app.models import Email
from app.schedule import fecha_en, fecha_es, free_slots, is_available

MIN_CONFIDENCE = 0.7
EN_WORDS = re.compile(r"\b(the|and|your|we|thank|you|our|position|application|interview)\b", re.I)


def is_english(text: str) -> bool:
    return len(EN_WORDS.findall(text[:1500])) >= 8


def first_name(sender_name: str) -> str | None:
    n = re.sub(r"[^A-Za-zÁÉÍÓÚÑáéíóúñ ]", " ", sender_name or "").split()
    if not n or n[0].lower() in {"equipo", "team", "talento", "recursos", "careers", "hiring", "seleccion", "selección"}:
        return None
    return n[0].capitalize()


def signature() -> str:
    return profile.load_profile()["personal"]["nombre_completo"]


TEMPLATES = {
    "rechazo": {
        "es": "{hola}, muchas gracias por avisarme y por el tiempo dedicado al proceso, me encantaría que me tuvieran en cuenta para futuras oportunidades de práctica en {empresa}.",
        "en": "{hello}, thank you for letting me know and for your time during the process, I would love to be considered for future internship opportunities at {company}.",
    },
    "entrevista": {
        "es": "{hola}, muchas gracias por la invitación, confirmo mi asistencia a la entrevista el {fecha}, quedo muy atento.",
        "en": "{hello}, thank you for the invitation, I confirm my attendance to the interview on {date}, looking forward to it.",
    },
    "disponibilidad": {
        "es": "{hola}, muchas gracias por el interés, tengo disponibilidad el {s1}, el {s2} o el {s3}, quedo atento a la hora que mejor les funcione.",
        "en": "{hello}, thank you for your interest, I am available on {d1}, {d2} or {d3}, happy to adapt to whatever works best for you.",
    },
}


@dataclass
class ReplyDecision:
    template: str
    body: str
    confirm_meeting: bool = False


def render(key: str, email: Email, cls: Classification, **kw) -> str:
    en = is_english(email.body_text)
    name = first_name(email.sender_name)
    t = TEMPLATES[key]["en" if en else "es"]
    hola = f"Hola {name}" if name else "Hola"
    hello = f"Hi {name}" if name else "Hello"
    empresa = cls.company or "la compañía"
    body = t.format(hola=hola, hello=hello, empresa=empresa, company=cls.company or "the company", **kw)
    return f"{body}\n\n{signature()}"


def already_replied(session: Session, email: Email) -> bool:
    if not email.thread_id:
        return False
    return session.exec(select(Email.id).where(Email.thread_id == email.thread_id,
                                                Email.reply_sent.is_not(None))).first() is not None


def decide(session: Session, email: Email, cls: Classification) -> tuple[ReplyDecision | None, str | None]:
    """(decisión, motivo_para_atención). Si no responde y hace falta que el usuario mire, devuelve el motivo."""
    if email.is_noreply or not cls.is_human_sender:
        return None, None
    if cls.confidence < MIN_CONFIDENCE:
        return None, None
    if already_replied(session, email):
        return None, None

    if cls.category == "rechazo":
        return ReplyDecision("rechazo", render("rechazo", email, cls)), None

    if cls.category == "entrevista" and cls.meeting and cls.meeting.get("start"):
        start = cls.meeting["start"]
        end = cls.meeting.get("end") or start + timedelta(hours=1)
        ok, why = is_available(session, start, end, ignore_email_id=email.id)
        if not ok:
            return None, f"Entrevista {fecha_es(start)} {why}, decide tú"
        fecha = fecha_en(start) if is_english(email.body_text) else fecha_es(start)
        return ReplyDecision("entrevista", render("entrevista", email, cls, fecha=fecha, date=fecha),
                             confirm_meeting=True), None

    if cls.category == "disponibilidad":
        slots = free_slots(session, 3)
        if len(slots) < 3:
            return None, "Piden disponibilidad y no encontré 3 franjas libres en tu horario"
        es = [fecha_es(s) for s in slots]
        en = [fecha_en(s) for s in slots]
        return ReplyDecision("disponibilidad", render("disponibilidad", email, cls, s1=es[0], s2=es[1], s3=es[2],
                                                      d1=en[0], d2=en[1], d3=en[2])), None
    return None, None


def send(email: Email, body: str) -> str:
    """Envía por la cuenta que recibió el correo."""
    if email.message_id.startswith("owa:"):
        from app.mail import outlook
        return outlook.send_reply(email.thread_id or email.message_id[4:], body)
    from app.mail import gmail
    return gmail.send_reply(email.sender, email.subject, body, in_reply_to=email.message_id)
