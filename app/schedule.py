"""Disponibilidad del usuario: horario base del perfil y eventos ya agendados."""
from datetime import datetime, time, timedelta

from sqlmodel import Session, select

from app import profile
from app.models import CalendarEvent

DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
DIAS_TXT = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]


def _windows(day: datetime) -> list[tuple[datetime, datetime]]:
    h = profile.load_profile().get("horario", {})
    out = []
    for w in (h.get("disponible", {}) or {}).get(DIAS[day.weekday()], []) or []:
        a, b = [int(x) for x in w.split("-")]
        base = datetime.combine(day.date(), time(0))
        out.append((base + timedelta(hours=a), base + timedelta(hours=b)))
    return out


def _margin() -> timedelta:
    return timedelta(minutes=int(profile.load_profile().get("horario", {}).get("margen_minutos", 30)))


def conflicts(session: Session, start: datetime, end: datetime, ignore_email_id: int | None = None) -> list[CalendarEvent]:
    m = _margin()
    evs = session.exec(select(CalendarEvent).where(CalendarEvent.start < end + m)).all()
    return [e for e in evs if (e.end or e.start + timedelta(hours=1)) > start - m
            and e.email_id != ignore_email_id]


def is_available(session: Session, start: datetime, end: datetime | None = None,
                 ignore_email_id: int | None = None) -> tuple[bool, str]:
    end = end or start + timedelta(hours=1)
    if start < datetime.now():
        return False, "la hora ya pasó"
    if not any(a <= start and end <= b for a, b in _windows(start)):
        return False, "fuera de tu horario disponible"
    c = conflicts(session, start, end, ignore_email_id)
    if c:
        return False, f"choca con {c[0].title}"
    return True, "libre"


def free_slots(session: Session, n: int = 3, duration_h: int = 1, from_dt: datetime | None = None) -> list[datetime]:
    """Primeras n franjas libres desde mañana, máximo una por día para dar opciones variadas."""
    start_day = (from_dt or datetime.now()) + timedelta(days=1)
    slots: list[datetime] = []
    for d in range(14):
        day = start_day + timedelta(days=d)
        for a, b in _windows(day):
            t = max(a, a.replace(hour=9) if a.hour < 9 else a)
            while t + timedelta(hours=duration_h) <= b:
                ok, _ = is_available(session, t, t + timedelta(hours=duration_h))
                if ok:
                    slots.append(t)
                    break
                t += timedelta(hours=1)
            if slots and slots[-1].date() == day.date():
                break
        if len(slots) >= n:
            break
    return slots


def hora_es(dt: datetime) -> str:
    """Hora sin dos puntos, como pide el estilo. 15:30 -> '3 y 30 p. m.'"""
    h, m = dt.hour, dt.minute
    if h == 12 and m == 0:
        return "12 m."
    suf = "a. m." if h < 12 else "p. m."
    h12 = h % 12 or 12
    return f"{h12} y {m} {suf}" if m else f"{h12} {suf}"


def fecha_es(dt: datetime) -> str:
    return f"{DIAS_TXT[dt.weekday()]} {dt.day} de {MESES[dt.month - 1]} a las {hora_es(dt)}"


def fecha_en(dt: datetime) -> str:
    h12 = dt.hour % 12 or 12
    mm = f".{dt.minute:02d}" if dt.minute else ""
    return f"{dt.strftime('%A, %B')} {dt.day} at {h12}{mm} {'AM' if dt.hour < 12 else 'PM'}"
