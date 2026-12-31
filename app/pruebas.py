"""Pruebas que mandan las empresas (psicotécnicas, técnicas, de conducta).

El programa NO las responde: son para medir al usuario. Lo que hace es que ninguna se pierda:
  - saca del correo la plataforma, el enlace, el usuario y la clave (la clave va al baúl de Windows, no a la base),
    la fecha límite (también cuando viene dentro de una imagen, como en Psigma) y requisitos (cámara, duración);
  - pone la fecha límite en la Agenda;
  - avisa con notificaciones de Windows 2 días antes, 1 día antes y el mismo día; si no tiene fecha, una vez al día.
"""
import json
import logging
import re
import subprocess
from datetime import datetime, timedelta
from typing import Optional

from sqlmodel import Field, Session, SQLModel, select

from app.models import Application, CalendarEvent, Email

log = logging.getLogger(__name__)


class Prueba(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    email_id: int = Field(foreign_key="email.id", index=True, unique=True)
    application_id: Optional[int] = Field(default=None, foreign_key="application.id")
    empresa: str = ""
    vacante: Optional[str] = None
    plataforma: Optional[str] = None
    enlace: Optional[str] = None
    usuario: Optional[str] = None
    tiene_clave: bool = False                  # la clave está en el baúl: prueba:<id>
    fecha_limite: Optional[datetime] = None
    duracion: Optional[str] = None
    requisitos: Optional[str] = None          # p. ej. «cámara encendida», «Google Chrome»
    estado: str = "pendiente"                  # pendiente | presentada
    presentada_at: Optional[datetime] = None
    avisos: str = "[]"                         # qué recordatorios ya salieron
    creada_at: datetime = Field(default_factory=datetime.now)


SISTEMA = """Lees correos de empresas que invitan a un candidato a presentar una prueba (psicotécnica, técnica,
de conducta). Extrae los datos para que no se le pase. Responde solo un json con estas claves:
empresa (la empresa que contrata, no la plataforma; texto), vacante (texto o null), plataforma (Psigma, Pandapé,
HackerRank, Mettl, etc.; texto o null), enlace (el número del enlace de la lista que lleva a presentar la prueba; entero o null),
usuario (texto o null, tal como aparece), clave (texto o null, tal como aparece), fecha_limite (ISO 8601 «AAAA-MM-DDTHH:MM»
o null; si hay un rango, la fecha FINAL; si no tiene hora usa 23:59), duracion (texto corto o null),
requisitos (texto corto: cámara, navegador, una sola sesión… o null). No inventes: si un dato no está, null."""

FECHA_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?")


def _fecha_en_imagenes(links: list[str]) -> Optional[datetime]:
    """Psigma y otros ponen la fecha dentro de una imagen; la dirección de la imagen trae la fecha (fin del rango)."""
    for l in links:
        if not l.startswith("IMG | "):
            continue
        fechas = FECHA_RE.findall(l)
        if fechas:
            d, m, y, hh, mm = fechas[-1]
            try:
                return datetime(int(y), int(m), int(d), int(hh or 23), int(mm or 59))
            except ValueError:
                continue
    return None


def _extraer(e: Email) -> dict:
    from app import llm
    links = json.loads(e.links_json or "[]")
    lista = "\n".join(f"{i}. {l[:300]}" for i, l in enumerate(links[:40]))
    user = f"Remitente: {e.sender_name} <{e.sender}>\nAsunto: {e.subject}\n\n{(e.body_text or '')[:6000]}\n\nEnlaces:\n{lista}"
    try:
        r = llm.chat_json(SISTEMA, user)
    except Exception as ex:  # noqa: BLE001
        log.warning("pruebas: no pude leer el correo %s: %s", e.id, ex)
        r = {}
    try:
        i = int(r.get("enlace")) if r.get("enlace") is not None else None
        r["enlace"] = links[i].split(" | ")[-1] if i is not None and 0 <= i < len(links) else None
    except (TypeError, ValueError):
        r["enlace"] = None
    if not r.get("enlace"):            # respaldo: el enlace cuyo texto invita a la prueba
        for l in links:
            if re.search(r"realizar test|iniciar prueba|presentar|aqu[ií]|login|ingresa|evaluaci", l, re.I) and \
                    not re.search(r"chrome|google\.com/intl|zendesk|soporte|app", l, re.I):
                r["enlace"] = l.split(" | ")[-1]
                break
    fi = _fecha_en_imagenes(links)
    try:
        f = datetime.fromisoformat(r["fecha_limite"]) if r.get("fecha_limite") else None
    except ValueError:
        f = None
    r["fecha_limite"] = fi or f
    return r


def detectar(session: Session, e: Email) -> Optional[Prueba]:
    """Crea (o actualiza) la prueba de un correo de categoría prueba_tecnica."""
    from app import vault
    if e.category != "prueba_tecnica":
        return None
    p = session.exec(select(Prueba).where(Prueba.email_id == e.id)).first()
    if p and p.estado == "presentada":
        return p
    r = _extraer(e)
    app = session.get(Application, e.application_id) if e.application_id else None
    p = p or Prueba(email_id=e.id)
    p.application_id = e.application_id
    # si está ligada a una postulación, manda esa (el correo puede venir de la plataforma: Magneto, Pandapé…)
    p.empresa = ((app.company_name if app else None) or r.get("empresa") or e.company or e.sender_name or "")[:120]
    vac = r.get("vacante")
    buena = lambda v: v if v and not re.search(r"por confirmar|^null$", str(v), re.I) else None  # noqa: E731
    p.vacante = buena(app.title if app else None) or buena(vac)
    p.plataforma, p.enlace = r.get("plataforma"), r.get("enlace")
    p.usuario, p.duracion, p.requisitos = r.get("usuario"), r.get("duracion"), r.get("requisitos")
    p.fecha_limite = r.get("fecha_limite")
    session.add(p)
    session.flush()
    if r.get("clave"):
        vault.set_secret(f"prueba:{p.id}", str(r["clave"]))
        p.tiene_clave = True
    if p.fecha_limite:
        e.deadline = p.fecha_limite
        session.add(e)
        _agenda(session, p)
    if e.done:                         # el correo ya estaba atendido: la prueba también
        p.estado = "presentada"
    session.add(p)
    session.commit()
    return p


def _agenda(session: Session, p: Prueba) -> None:
    from app import agenda
    if agenda.cubre_vencimiento(session, p.email_id, p.application_id, p.fecha_limite):
        return
    titulo = f"Vence la prueba de {p.empresa}"
    ev = session.exec(select(CalendarEvent).where(CalendarEvent.email_id == p.email_id,
                                                  CalendarEvent.title.like("Vence la prueba%"))).first()
    ev = ev or CalendarEvent(title=titulo, start=p.fecha_limite, email_id=p.email_id)
    ev.title, ev.start, ev.company, ev.link = titulo, p.fecha_limite, p.empresa, p.enlace
    ev.application_id, ev.confirmed, ev.tipo = p.application_id, True, "prueba"
    session.add(ev)


def pendientes(session: Session) -> list[Prueba]:
    ps = session.exec(select(Prueba).where(Prueba.estado == "pendiente")).all()
    return sorted(ps, key=lambda p: p.fecha_limite or datetime.max)


def _misma(a: Prueba, b: Prueba) -> bool:
    """La misma prueba avisada en dos correos: misma postulación y plataforma, sin fechas que se contradigan."""
    if not a.application_id or a.application_id != b.application_id:
        return False
    pa, pb = (a.plataforma or "").strip().lower(), (b.plataforma or "").strip().lower()
    if pa != pb:
        return False
    if a.fecha_limite and b.fecha_limite:
        return a.fecha_limite == b.fecha_limite
    return bool(pa)


def grupos(session: Session) -> list[list[Prueba]]:
    """Las pendientes, con los correos repetidos de una misma prueba juntos. Primero va la que trae el enlace."""
    out: list[list[Prueba]] = []
    for p in pendientes(session):
        g = next((g for g in out if all(_misma(p, x) for x in g)), None)
        if g:
            g.append(p)
        else:
            out.append([p])
    return [sorted(g, key=lambda p: (not p.enlace, -p.id)) for g in out]


def lista(session: Session) -> list[dict]:
    """Para el panel: una por prueba, completando los datos con lo que diga cada correo."""
    out = []
    for g in grupos(session):
        r = g[0].model_dump(exclude={"avisos"})
        for p in g[1:]:
            for k in ("vacante", "plataforma", "enlace", "usuario", "fecha_limite", "duracion", "requisitos"):
                r[k] = r[k] or getattr(p, k)
        clave = next((p for p in g if p.tiene_clave), None)
        r["tiene_clave"], r["clave_id"] = bool(clave), clave.id if clave else None
        r["email_ids"] = [p.email_id for p in g]
        out.append(r)
    return out


def marcar_presentada(session: Session, pid: int) -> Optional[Prueba]:
    p = session.get(Prueba, pid)
    if not p:
        return None
    for x in next((g for g in grupos(session) if p in g), [p]):       # también los otros correos de la misma prueba
        x.estado, x.presentada_at = "presentada", datetime.now()
        e = session.get(Email, x.email_id)
        if e:
            e.done, e.needs_attention = True, False
            session.add(e)
        session.add(x)
    session.commit()
    return p


def revisar_todas(session: Session) -> int:
    """Crea las pruebas que falten de los correos ya clasificados (y no atendidos)."""
    n = 0
    hechas = set(session.exec(select(Prueba.email_id)).all())
    for e in session.exec(select(Email).where(Email.category == "prueba_tecnica", Email.done.is_(False))).all():
        if e.id not in hechas and detectar(session, e):
            n += 1
    return n


# ---------- recordatorios (notificación de Windows) ----------
def _notificar(titulo: str, texto: str) -> None:
    """Notificación nativa de Windows (sin instalar nada). Solo para el dueño del PC: a los demás usuarios no les
    sirve un aviso en este computador (tienen los del celular: app/notificaciones.py)."""
    from app import usuario
    if not usuario.es_dueno():
        return
    t = titulo.replace("'", "''")[:80]
    x = texto.replace("'", "''")[:200]
    ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
          "$tpl = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
          f"$t = $tpl.GetElementsByTagName('text'); $t.Item(0).AppendChild($tpl.CreateTextNode('{t}')) > $null;"
          f"$t.Item(1).AppendChild($tpl.CreateTextNode('{x}')) > $null;"
          "$n = [Windows.UI.Notifications.ToastNotification]::new($tpl);"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Centro de prácticas').Show($n)")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=20, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as ex:  # noqa: BLE001
        log.warning("notificación: %s", ex)


def recordatorios(session: Session, ahora: Optional[datetime] = None) -> list[str]:
    """Cada hora: 2 días antes, 1 día antes y el mismo día (y si se venció sin marcarla). Sin fecha: una vez al día."""
    ahora = ahora or datetime.now()
    enviados = []
    from app import notificaciones
    al_celular = notificaciones.hay_aparatos(session)          # con avisos activados salen por ahí, no dos veces
    for g in grupos(session):
        p = next((x for x in g if x.fecha_limite), g[0])
        hechos = {a for x in g for a in json.loads(x.avisos or "[]")}
        aviso = None
        if p.fecha_limite:
            falta = p.fecha_limite - ahora
            if falta < timedelta(0):
                aviso = ("vencida", f"Se venció la prueba de {p.empresa}", "Si ya la hiciste, márcala como presentada en el Centro.")
            elif falta <= timedelta(hours=12):
                aviso = ("hoy", f"HOY vence la prueba de {p.empresa}", f"Cierra a las {p.fecha_limite:%I:%M %p}. Ábrela desde el Centro de prácticas.")
            elif falta <= timedelta(hours=24):
                aviso = ("1d", f"Mañana vence la prueba de {p.empresa}", f"Fecha límite: {p.fecha_limite:%d/%m %I:%M %p}.")
            elif falta <= timedelta(hours=48):
                aviso = ("2d", f"En 2 días vence la prueba de {p.empresa}", f"Fecha límite: {p.fecha_limite:%d/%m %I:%M %p}.")
        else:
            clave = f"dia:{ahora:%Y-%m-%d}"
            if ahora.hour >= 9:
                aviso = (clave, f"Prueba pendiente: {p.empresa}", "No tiene fecha límite, pero mejor hacerla pronto.")
        if aviso and aviso[0] not in hechos:
            if not al_celular:
                _notificar(aviso[1], aviso[2])
            hechos.add(aviso[0])
            p.avisos = json.dumps(sorted(hechos))
            session.add(p)
            enviados.append(aviso[1])
    session.commit()
    return enviados
