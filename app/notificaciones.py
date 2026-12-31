"""Notificaciones al celular (y a cualquier navegador donde el usuario las active), con Web Push.

Cada pocos minutos se mira qué hay de nuevo o qué está por llegar y se avisa una sola vez por cosa (tabla Notificacion).
Nada se manda antes de que el usuario active un aparato, y lo viejo no se avisa al activarlo. Un aparato queda atado a la
sesión con la que se activó: si esa sesión se cierra (p. ej. se perdió el celular), deja de recibir.

El texto viaja cifrado de aquí al aparato; Google, Apple o Mozilla solo lo transportan."""
import base64
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlparse

from sqlmodel import Field, Session, SQLModel, col, select

from app import usuario
from app.models import Answer, Application, CalendarEvent, Email

log = logging.getLogger(__name__)
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
TIPOS = {"entrevistas": "Entrevistas", "pruebas": "Pruebas", "respuestas": "Empresas que te escriben",
         "posts": "Posts de LinkedIn por aprobar", "pendientes": "Cuentas caídas y preguntas", "resumen": "Resumen del día"}
POR_DEFECTO = {"tipos": {k: True for k in TIPOS}, "silencio": True, "desde_h": 22, "hasta_h": 7, "resumen_h": 19}
# los únicos sitios a los que se le puede mandar un aviso: el navegador da la dirección y no se confía en cualquiera
SERVICIOS = ("fcm.googleapis.com", ".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
MAX_APARATOS = 10


class Dispositivo(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    endpoint: str = Field(unique=True, index=True)
    p256dh: str
    auth: str
    nombre: str = ""
    sesion: str = ""                            # huella de la sesión con la que se activó
    creado_at: datetime = Field(default_factory=datetime.now)
    ultimo_ok: Optional[datetime] = None


class Notificacion(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    clave: str = Field(unique=True, index=True)     # qué se avisó: evita repetir
    tipo: str = ""
    titulo: str = ""
    texto: str = ""
    url: str = "/"
    creada_at: datetime = Field(default_factory=datetime.now, index=True)


@dataclass
class Aviso:
    clave: str
    tipo: str
    titulo: str
    texto: str
    url: str = "/#urgente"
    urgente: bool = False                       # suena aunque sea de noche
    correo: Optional[int] = None                # el correo de donde salió la cita


# ---------- ajustes y aparatos ----------
def _archivo():
    return usuario.ruta("notificaciones.json")


def _guardado() -> dict:
    try:
        return json.loads(_archivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ajustes() -> dict:
    g = _guardado()
    return {**POR_DEFECTO, **{k: g[k] for k in POR_DEFECTO if k in g}, "tipos": {**POR_DEFECTO["tipos"], **g.get("tipos", {})}}


def guardar_ajustes(cambios: dict) -> dict:
    a = ajustes()
    if "silencio" in cambios:
        a["silencio"] = bool(cambios["silencio"])
    for k in ("desde_h", "hasta_h", "resumen_h"):
        if k in cambios:
            h = int(cambios[k])
            if not 0 <= h <= 23:
                raise ValueError("La hora va de 0 a 23")
            a[k] = h
    a["tipos"].update({k: bool(v) for k, v in (cambios.get("tipos") or {}).items() if k in TIPOS})
    _archivo().write_text(json.dumps({**_guardado(), **a}, ensure_ascii=False), encoding="utf-8")
    return a


def _llave():
    """Llave de este usuario para firmar los avisos (en el baúl)."""
    from py_vapid import Vapid02
    from app import vault
    pem = vault.get_secret("push_llave")
    if pem:
        return Vapid02.from_pem(pem.encode())
    v = Vapid02()
    v.generate_keys()
    vault.set_secret("push_llave", v.private_pem().decode())
    return v


def llave_publica() -> str:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    crudo = _llave().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(crudo).decode().rstrip("=")


def _valido(endpoint: str) -> bool:
    u = urlparse(endpoint)
    host = (u.hostname or "").lower()
    return u.scheme == "https" and u.port in (None, 443) and len(endpoint) < 1500 and \
        any(host == x or (x[0] == "." and host.endswith(x)) for x in SERVICIOS)


def agregar(s: Session, suscripcion: dict, nombre: str, sesion: str) -> Dispositivo:
    ep, llaves = str(suscripcion.get("endpoint") or ""), suscripcion.get("keys") or {}
    if not _valido(ep) or not llaves.get("p256dh") or not llaves.get("auth"):
        raise ValueError("Este navegador no entregó una suscripción válida")
    todos = s.exec(select(Dispositivo)).all()
    d = next((x for x in todos if x.endpoint == ep), None)
    if not d and len(todos) >= MAX_APARATOS:
        raise ValueError(f"Ya tienes {MAX_APARATOS} aparatos. Quita uno antes de agregar otro")
    if not todos:                               # desde aquí se avisa: lo anterior ya lo vio en el panel
        _archivo().write_text(json.dumps({**_guardado(), "activadas_at": datetime.now().isoformat()}, ensure_ascii=False), encoding="utf-8")
    d = d or Dispositivo(endpoint=ep, p256dh="", auth="")
    d.p256dh, d.auth, d.sesion = llaves["p256dh"][:200], llaves["auth"][:100], sesion
    d.nombre = (nombre or d.nombre or "Navegador")[:60]
    s.add(d)
    s.commit()
    s.refresh(d)
    return d


def quitar(s: Session, *cond) -> int:
    l = s.exec(select(Dispositivo).where(*cond)).all()
    for d in l:
        s.delete(d)
    s.commit()
    return len(l)


def baja_sesiones(uid: int, huellas: set[str]) -> None:
    """Se cerraron estas sesiones: sus aparatos dejan de recibir."""
    from app.db import engine
    if huellas:
        with usuario.como(uid), Session(engine()) as s:
            quitar(s, col(Dispositivo.sesion).in_(huellas))


def baja_todos(uid: int) -> None:
    from app.db import engine
    with usuario.como(uid), Session(engine()) as s:
        quitar(s)


def hay_aparatos(s: Session) -> bool:
    return s.exec(select(Dispositivo.id)).first() is not None


# ---------- qué hay para avisar ----------
def _hora(f: datetime) -> str:
    return f"{f.hour % 12 or 12}:{f.minute:02d} {'a. m.' if f.hour < 12 else 'p. m.'}"


def cuando(f: datetime, ahora: datetime) -> str:
    dias = (f.date() - ahora.date()).days
    dia = "hoy" if dias == 0 else "mañana" if dias == 1 else f"el {DIAS[f.weekday()]} {f.day} de {MESES[f.month - 1]}"
    return f"{dia} a las {_hora(f)}"


def _mayus(t: str) -> str:
    return t[:1].upper() + t[1:]


def _corto(t: Optional[str], n: int = 150) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def _frases(*p: str) -> str:
    """Une frases con punto, sin duplicar el de «p. m.»."""
    return " ".join(x if x.endswith((".", "…")) or i == len(p) - 1 else x + "." for i, x in enumerate(p) if x)


def _lugar(e: CalendarEvent) -> str:
    return "Tienes el enlace en Inicio" if e.link else _corto(e.location, 80)


def _con_quien(e: CalendarEvent) -> str:
    if not e.company:
        return e.title
    que = "Entrevista" if e.tipo == "entrevista" or e.title.lower().startswith("entrevista") else \
        "Reunión" if e.tipo == "reunion_trabajo" else ""
    return f"{que} con {e.company}" if que else e.title


def _citas(s: Session, ahora: datetime, dichas: dict[str, datetime]) -> list[Aviso]:
    from app.agenda import visibles
    out, vistas = [], set()
    evs = s.exec(select(CalendarEvent).where(visibles(), CalendarEvent.start > ahora, CalendarEvent.start <= ahora + timedelta(hours=24))
                 .order_by(CalendarEvent.start)).all()
    for e in evs:
        if e.title.startswith("Vence la prueba"):
            continue
        # la misma cita puede venir en dos correos; si la mueven de hora, se avisa otra vez
        k = f"cita:{e.application_id or (e.company or e.title).lower()}:{e.start:%Y-%m-%dT%H:%M}"
        if k in vistas:
            continue
        vistas.add(k)
        falta = e.start - ahora
        if falta <= timedelta(minutes=65):
            out.append(Aviso(f"{k}:1h", "entrevistas", f"{_con_quien(e)} a las {_hora(e.start)}", _frases(f"Empieza en {max(1, round(falta.total_seconds() / 60))} minutos", _lugar(e)), urgente=True))
        elif falta > timedelta(hours=2):
            recien = dichas.get(f"correo:{e.email_id}")
            if not recien or ahora - recien > timedelta(hours=3):       # si acaba de llegar la citación, ya lo sabe
                out.append(Aviso(f"{k}:1d", "entrevistas", _con_quien(e), _frases(_mayus(cuando(e.start, ahora)), _lugar(e)), correo=e.email_id))
    return out


def _pruebas(s: Session, ahora: datetime, desde: datetime) -> list[Aviso]:
    from app import pruebas
    out = []
    for g in pruebas.grupos(s):
        p, k = g[0], f"prueba:{min(x.id for x in g)}"
        limite = next((x.fecha_limite for x in g if x.fecha_limite), None)
        if limite and limite <= ahora:
            continue
        plazo = f"Tienes hasta {cuando(limite, ahora)}" if limite else "No tiene fecha límite, hazla cuanto antes"
        nueva = min(x.creada_at for x in g) >= desde
        if nueva:
            dura = next((x.duracion for x in g if x.duracion), None)
            out.append(Aviso(k, "pruebas", f"{p.empresa} te mandó una prueba", _frases(plazo, f"Dura {dura}" if dura else "")))
        if limite:
            falta = limite - ahora
            tramo = "hoy" if falta <= timedelta(hours=8) else "1d" if falta <= timedelta(hours=24) else "2d" if falta <= timedelta(hours=48) else None
            if tramo and not (nueva and ahora - min(x.creada_at for x in g) < timedelta(hours=3)):
                out.append(Aviso(f"{k}:{limite:%Y-%m-%dT%H:%M}:{tramo}", "pruebas", f"Se vence la prueba de {p.empresa}", plazo, urgente=falta <= timedelta(hours=3)))
    return out


TITULOS = {"oferta": "Te hicieron una oferta: {}", "disponibilidad": "{} quiere agendar contigo", "documentos": "{} te pide documentos",
           "completar_postulacion": "Falta un paso en tu postulación a {}"}


def _correos(s: Session, ahora: datetime, desde: datetime) -> list[Aviso]:
    from app.classify.categories import JOB_RELATED
    out = []
    for e in s.exec(select(Email).where(Email.processed_at >= max(desde, ahora - timedelta(days=2)), Email.received_at >= ahora - timedelta(days=4),
                                        Email.done == False, col(Email.category).in_(JOB_RELATED))).all():  # noqa: E712
        if e.category in ("prueba_tecnica", "rechazo"):         # la prueba tiene su propio aviso
            continue
        quien, url = e.company or e.sender_name or e.sender, f"/#correo-{e.id}"
        if e.category == "entrevista":
            ev = s.exec(select(CalendarEvent).where(CalendarEvent.email_id == e.id, CalendarEvent.start > ahora)).first()
            if ev:
                out.append(Aviso(f"correo:{e.id}", "entrevistas", f"{quien} te citó a entrevista", _frases(_mayus(cuando(ev.start, ahora)), _lugar(ev)),
                                 url, urgente=ev.start - ahora <= timedelta(hours=12)))
                continue
        if e.needs_attention:
            out.append(Aviso(f"correo:{e.id}", "respuestas", TITULOS.get(e.category, "{} te escribió").format(quien), _corto(e.summary or e.subject), url))
    return out


def _posts(s: Session, ahora: datetime) -> list[Aviso]:
    from app.linkedin import Publicacion
    return [Aviso(f"post:{x.id}:{x.cuando:%Y-%m-%dT%H:%M}", "posts", "Un post espera tu aprobación",
                  _frases(f"Saldría {cuando(x.cuando, ahora)}", _corto(x.texto, 90)), "/#linkedin")
            for x in s.exec(select(Publicacion).where(Publicacion.estado == "borrador", Publicacion.cuando > ahora,
                                                      Publicacion.cuando <= ahora + timedelta(hours=12))).all()]


def _pendientes(s: Session, ahora: datetime, desde: datetime) -> list[Aviso]:
    from app import connections
    out = []
    for c in connections.for_panel():
        if c["estado"] == "caida" and (c["caida_desde"] or "") >= desde.isoformat():
            out.append(Aviso(f"caida:{c['k']}:{c['caida_desde']}", "pendientes", f"{c['n']} se desconectó",
                             "Las respuestas que lleguen ahí no se ven hasta que lo conectes" if c["correo"] else "No puedo buscar ni postularme por ahí hasta que lo conectes"))
    n = len(s.exec(select(Answer.id).where(Answer.answer.is_(None))).all())
    if n:
        out.append(Aviso(f"preguntas:{ahora:%Y-%m-%d}", "pendientes", f"{n} {'pregunta' if n == 1 else 'preguntas'} de formularios sin responder",
                         "Respóndelas una vez y las postulaciones siguen", "/#preguntas"))
    return out


def _resumen(s: Session, ahora: datetime) -> list[Aviso]:
    from app import pruebas
    if ahora.hour != ajustes()["resumen_h"]:
        return []
    hoy = datetime.combine(ahora.date(), datetime.min.time())
    env = len(s.exec(select(Application.id).where(Application.applied_at >= hoy)).all())
    pr = pruebas.grupos(s)
    de_prueba = {x.email_id for g in pr for x in g}
    co = sum(i not in de_prueba for i in s.exec(select(Email.id).where(Email.needs_attention, Email.done == False)).all())  # noqa: E712
    te_toca = [f"{n} {uno if n == 1 else varios}" for n, uno, varios in ((len(pr), "prueba", "pruebas"), (co, "correo", "correos")) if n]
    if not env and not te_toca:
        return []
    return [Aviso(f"resumen:{ahora:%Y-%m-%d}", "resumen", f"Hoy {'salió 1 postulación' if env == 1 else f'salieron {env} postulaciones'}" if env else "Tu resumen de hoy",
                  f"Te esperan {' y '.join(te_toca)}" if te_toca else "No tienes nada pendiente")]


def en_silencio(ahora: datetime, a: dict) -> bool:
    d, h = a["desde_h"], a["hasta_h"]
    if not a["silencio"] or d == h:
        return False
    return d <= ahora.hour < h if d < h else ahora.hour >= d or ahora.hour < h


def por_avisar(s: Session, ahora: datetime) -> list[Aviso]:
    """Lo que toca avisar ahora y no se ha avisado. De noche solo lo urgente; lo demás sale en la mañana."""
    try:
        desde = datetime.fromisoformat(_guardado()["activadas_at"])
    except (KeyError, ValueError):
        return []
    dichas = dict(s.exec(select(Notificacion.clave, Notificacion.creada_at)).all())
    todo: list[Aviso] = []
    for fn in (lambda: _correos(s, ahora, desde), lambda: _citas(s, ahora, dichas), lambda: _pruebas(s, ahora, desde), lambda: _posts(s, ahora),
               lambda: _pendientes(s, ahora, desde), lambda: _resumen(s, ahora)):
        try:
            todo += fn()
        except Exception:  # noqa: BLE001  (una parte con problemas no calla a las demás)
            log.exception("Notificaciones: no pude revisar una parte")
    a, out = ajustes(), []
    callado, claves = en_silencio(ahora, a), {x.clave for x in todo}
    for x in todo:
        if x.clave in dichas or not a["tipos"].get(x.tipo, True) or (callado and not x.urgente):
            continue
        if x.correo and f"correo:{x.correo}" in claves - dichas.keys():
            continue                            # la citación sale en esta misma ronda: no avisar dos veces
        out.append(x)
    return out


# ---------- envío ----------
def _sesion_http():
    import requests
    return requests.Session()


def _mandar(s: Session, d: Dispositivo, x: Aviso) -> bool:
    from pywebpush import WebPushException, webpush
    datos = json.dumps({"titulo": x.titulo, "texto": x.texto, "url": x.url, "clave": x.clave}, ensure_ascii=False)
    try:
        webpush({"endpoint": d.endpoint, "keys": {"p256dh": d.p256dh, "auth": d.auth}}, datos, vapid_private_key=_llave(),
                vapid_claims={"sub": "mailto:avisos@centro-de-practicas.invalid"}, ttl=3600 if x.clave.endswith(":1h") else 86400,
                headers={"Urgency": "high"}, timeout=15, requests_session=_sesion_http())
        d.ultimo_ok = datetime.now()
        s.add(d)
        return True
    except WebPushException as e:
        cod = getattr(e.response, "status_code", None)
        if cod in (404, 410):                   # desinstaló la app o quitó el permiso
            log.info("Notificaciones: %s ya no recibe, lo quito", d.nombre)
            s.delete(d)
        else:
            log.warning("Notificaciones: %s respondió %s", urlparse(d.endpoint).hostname, cod)
    except Exception as e:  # noqa: BLE001
        log.warning("Notificaciones: no pude mandar a %s (%s)", urlparse(d.endpoint).hostname, e.__class__.__name__)
    return False


def avisar(s: Session, x: Aviso) -> int:
    n = sum(_mandar(s, d, x) for d in s.exec(select(Dispositivo)).all())
    s.commit()
    return n


def revisar(s: Session, ahora: Optional[datetime] = None) -> int:
    """Manda lo que toca. Si no salió a ningún aparato (sin internet), queda para la próxima ronda."""
    ahora = ahora or datetime.now()
    if not hay_aparatos(s):
        return 0
    l = por_avisar(s, ahora)
    normales = [x for x in l if not x.urgente]
    lotes = [(x, [x]) for x in l if x.urgente]
    if len(normales) > 3:                       # p. ej. al terminar la noche: uno solo con todo
        lotes.append((Aviso(f"varias:{ahora:%Y-%m-%dT%H:%M}", "", f"Tienes {len(normales)} novedades",
                            _corto(". ".join(x.titulo for x in normales), 220)), normales))
    else:
        lotes += [(x, [x]) for x in normales]
    n = 0
    for x, cubre in lotes:
        if not avisar(s, x):
            continue
        for c in cubre:
            s.add(Notificacion(clave=c.clave, tipo=c.tipo, titulo=c.titulo, texto=c.texto, url=c.url, creada_at=ahora))
        s.commit()
        n += 1
    return n


def panel(s: Session) -> dict:
    return {"llave": llave_publica(), "ajustes": ajustes(), "tipos": TIPOS,
            "aparatos": [{"id": d.id, "nombre": d.nombre, "creado_at": d.creado_at, "endpoint": d.endpoint}
                         for d in s.exec(select(Dispositivo).order_by(Dispositivo.creado_at)).all()],
            "recientes": s.exec(select(Notificacion).order_by(col(Notificacion.creada_at).desc()).limit(10)).all()}
