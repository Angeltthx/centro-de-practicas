"""Lee invitaciones de calendario (.ics) adjuntas a los correos."""
import re
from datetime import date, datetime, timedelta

from dateutil import tz
from icalendar import Calendar

BOGOTA = tz.gettz("America/Bogota")
LINK_RE = re.compile(r"https://(teams\.microsoft\.com/[^\s<>\"]+|meet\.google\.com/[^\s<>\"]+|[\w.-]*zoom\.us/[^\s<>\"]+)")


def _local(dt) -> datetime:
    if isinstance(dt, datetime):
        if dt.tzinfo:
            dt = dt.astimezone(BOGOTA)
        return dt.replace(tzinfo=None)
    if isinstance(dt, date):
        return datetime(dt.year, dt.month, dt.day, 9)
    raise ValueError(dt)


def parse_ics(text: str) -> dict | None:
    try:
        cal = Calendar.from_ical(text)
    except Exception:
        return None
    for ev in cal.walk("VEVENT"):
        start = _local(ev.decoded("dtstart"))
        try:
            end = _local(ev.decoded("dtend"))
        except Exception:
            end = start + timedelta(hours=1)
        blob = " ".join(str(ev.get(k, "")) for k in ("location", "description", "url"))
        m = LINK_RE.search(blob)
        return {"start": start, "end": end, "title": str(ev.get("summary", "")),
                "location": str(ev.get("location", "")) or None, "link": m.group(0) if m else None,
                "method": str(cal.get("method", ""))}
    return None
