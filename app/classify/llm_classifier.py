"""Clasificación con DeepSeek. Devuelve JSON estricto."""
import json
from datetime import datetime

from dateutil import parser as dtparser

from app import llm
from app.classify.categories import CATEGORIES
from app.classify.rules import Classification

SYSTEM = """Eres el asistente de correo de un estudiante colombiano de Ingeniería de Sistemas que busca práctica profesional.
Clasifica el correo y extrae datos. Responde SOLO un objeto json con estas claves
category (una de la lista), confidence (0 a 1), company (empresa que contrata o null), job_title (cargo o null),
summary (una frase corta en español de lo que piden), deadline (fecha límite ISO 8601 en hora de Bogotá o null),
meeting (objeto con start, end ISO 8601 hora de Bogotá, link y location, o null si no hay reunión con hora concreta),
requires_human (true si exige decisión o respuesta que solo el estudiante puede dar),
reason (por qué requires_human, corto), is_human_sender (true si lo escribió una persona y no un sistema automático).

Categorías
{cats}

Reglas
La fecha de hoy es {today}. Resuelve fechas relativas como "el martes" o "mañana" con base en hoy.
Si hay una prueba o formulario con plazo, deadline es ese plazo.
Si la reunión no tiene hora concreta, meeting es null y la categoría es disponibilidad si piden horarios.
No inventes datos. Si no estás seguro baja confidence."""


def _dt(v) -> datetime | None:
    if not v:
        return None
    try:
        d = dtparser.isoparse(v) if isinstance(v, str) else None
        if d and d.tzinfo:
            from app.classify.ics import BOGOTA
            d = d.astimezone(BOGOTA).replace(tzinfo=None)
        return d
    except Exception:
        return None


def classify(sender: str, sender_name: str, subject: str, body: str, received_at: datetime) -> Classification:
    cats = "\n".join(f"{k} {v}" for k, v in CATEGORIES.items())
    system = SYSTEM.format(cats=cats, today=received_at.strftime("%A %Y-%m-%d %H:%M"))
    user = f"De {sender_name} <{sender}>\nAsunto {subject}\nRecibido {received_at.isoformat()}\n\n{body[:6000]}"
    data = llm.chat_json(system, user)
    cat = data.get("category") if data.get("category") in CATEGORIES else "otro"
    meeting = data.get("meeting") if isinstance(data.get("meeting"), dict) else None
    if meeting:
        meeting = {"start": _dt(meeting.get("start")), "end": _dt(meeting.get("end")),
                   "link": meeting.get("link"), "location": meeting.get("location")}
        if not meeting["start"]:
            meeting = None
    return Classification(
        category=cat,
        confidence=float(data.get("confidence") or 0.5),
        company=data.get("company") or None,
        job_title=data.get("job_title") or None,
        summary=data.get("summary") or None,
        deadline=_dt(data.get("deadline")),
        meeting=meeting,
        requires_human=bool(data.get("requires_human")),
        reason=data.get("reason") or None,
        is_human_sender=bool(data.get("is_human_sender")),
        source="deepseek",
        extra={"raw": json.dumps(data, ensure_ascii=False)[:2000]},
    )
