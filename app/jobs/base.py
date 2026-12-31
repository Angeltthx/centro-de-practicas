import random
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0 Safari/537.36",
    "Accept-Language": "es-CO,es;q=0.9,en;q=0.7",
}


@dataclass
class JobPosting:
    source: str
    url: str
    title: str
    company_name: str
    location: str | None = None
    modality: str | None = None
    salary: str | None = None
    description: str | None = None
    posted_at: datetime | None = None
    closes_at: datetime | None = None
    ats_type: str | None = None
    empresa_url: str | None = None      # página de la empresa y su logo, si la fuente los trae
    empresa_logo: str | None = None


def http() -> httpx.Client:
    return httpx.Client(headers=UA, timeout=25, follow_redirects=True)


def polite_sleep(a: float = 2.0, b: float = 5.0) -> None:
    time.sleep(random.uniform(a, b))


def relative_date(text: str, now: datetime | None = None) -> datetime | None:
    """'Hace 4 horas', 'Hace 2 semanas', 'Ayer', '3 days ago' -> fecha aproximada."""
    now = now or datetime.now()
    t = (text or "").lower().strip()
    if not t:
        return None
    if "ayer" in t or "yesterday" in t:
        return now - timedelta(days=1)
    if "hoy" in t or "today" in t or "just" in t or "ahora" in t:
        return now
    m = re.search(r"(\d+)\s*(minuto|min|hora|hour|d[ií]a|day|semana|week|mes|month)", t)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    delta = {"min": timedelta(minutes=n), "hor": timedelta(hours=n), "hou": timedelta(hours=n),
             "d": timedelta(days=n), "sem": timedelta(weeks=n), "wee": timedelta(weeks=n),
             "mes": timedelta(days=30 * n), "mon": timedelta(days=30 * n)}
    for k, v in delta.items():
        if unit.startswith(k):
            return now - v
    return None
