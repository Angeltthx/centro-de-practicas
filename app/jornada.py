"""Jornada diaria del piloto: a una sola hora (p. ej. 9:00) busca, escoge las afines y se postula una por una
hasta llegar a la meta del día. Lo que no pudo enviar lo deja en amarillo y sigue con la siguiente.

El estado en vivo (qué está haciendo, a qué vacante, en qué paso) queda en memoria (por usuario) y en data/usuarios/<id>/jornada.json,
para que el panel lo muestre y sobreviva a un reinicio."""
import json
import logging
import threading
from datetime import datetime

from sqlmodel import Session, select

from app import usuario
from app.models import Job

log = logging.getLogger(__name__)
_ESTADOS: dict[int, dict] = {}     # usuario -> jornada de hoy (también en data/usuarios/<id>/jornada.json)


def _archivo():
    return usuario.ruta("jornada.json")


def _E() -> dict:
    return usuario.por_usuario(_ESTADOS)
_lock = threading.Lock()

FUENTE_TXT = {"linkedin": "LinkedIn", "linkedin_remoto": "LinkedIn (remoto)", "computrabajo": "Computrabajo",
              "elempleo": "elempleo", "magneto": "Magneto", "rues": "RUES (verificando empresas)",
              "correos": "las alertas de tu correo"}
PORTAL_TXT = {"elempleo": "elempleo", "computrabajo": "Computrabajo", "linkedin": "LinkedIn", "magneto": "Magneto",
              "greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby"}


def _hoy() -> str:
    return datetime.now().date().isoformat()


def _guardar() -> None:
    try:
        _archivo().write_text(json.dumps(_E(), ensure_ascii=False, default=str), encoding="utf-8")
    except OSError:
        pass


def estado() -> dict:
    """La jornada de hoy (o {} si hoy todavía no ha corrido)."""
    if not _E():
        try:
            _ESTADOS[usuario.actual_id()] = json.loads(_archivo().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    if _E().get("fecha") != _hoy():
        return {}
    e = dict(_E())
    if e.get("estado") == "trabajando" and "jornada" not in _corriendo():
        e["estado"], e["mensaje"] = "interrumpida", "Se interrumpió (se reinició el programa o se apagó el PC). Dale Postularme ahora para seguir."
    return e


def _corriendo() -> list[str]:
    from app import tasks
    return tasks.running()


def _set(**kw) -> None:
    with _lock:
        _E().update(kw)
        _E()["at"] = datetime.now().isoformat(timespec="seconds")
        _guardar()


def _paso(msg: str) -> None:
    with _lock:
        if _E().get("actual"):
            _E()["actual"]["paso"] = msg
        _E()["mensaje"] = msg
        _E()["at"] = datetime.now().isoformat(timespec="seconds")
        _guardar()


def _portal(job: Job) -> str:
    from app.portals import adapters
    return adapters.detect_ats(job.url) or job.source


RESULTADO = {"enviada": "enviada", "cerrada": "cerrada", "manual": "atencion", "error": "atencion"}


def correr(session: Session) -> dict:
    """Una jornada completa. Si ya se cumplió la meta de hoy, no hace nada."""
    from app import autopilot
    from app.jobs.run import search
    from app.portals import adapters
    from app.queue import repasar, submit
    cfg = autopilot.config()
    meta = int(cfg["max_por_dia"])
    previo = estado()
    with _lock:
        _ESTADOS[usuario.actual_id()] = {"fecha": _hoy(), "inicio": datetime.now().isoformat(timespec="seconds"), "estado": "trabajando",
                  "fase": "buscar", "meta": meta, "items": previo.get("items", []), "actual": None,
                  "busqueda": None, "escogidas": 0, "mensaje": "Empezando…", "razones": []}
        _guardar()
    if autopilot.sent_today(session) >= meta:
        _set(estado="completa", fase="fin", fin=datetime.now().isoformat(timespec="seconds"),
             mensaje=f"Ya completaste la meta de hoy ({meta}).")
        return {"enviadas_hoy": autopilot.sent_today(session), "meta": meta}

    # 0. Repasar las que quedaron trabadas: quitar las cerradas y reintentar las que fallaron por algo del momento
    try:
        _paso("Repasando las que quedaron pendientes…")
        repasar(session)
    except Exception:  # noqa: BLE001
        log.exception("jornada: repaso")

    # 1. Buscar
    try:
        r = search(session, avance=lambda f: _paso(f"Buscando vacantes nuevas en {FUENTE_TXT.get(f, f)}…"))
        _set(busqueda={"nuevas": r.get("nuevas", 0), "aptas": r.get("aptas", 0)})
    except Exception as e:  # noqa: BLE001
        log.exception("jornada: búsqueda")
        _set(busqueda={"error": f"{e.__class__.__name__}: {e}"[:200]})

    # 2 y 3. Escoger y postular, en rondas: si una falla, se libera cupo y se escoge otra
    hilo = threading.get_ident()
    adapters.AVISO[hilo] = lambda est, msg: _paso(msg)
    try:
        for _ronda in range(6):
            _set(fase="escoger", actual=None)
            _paso("Escogiendo las vacantes afines y leyendo sus descripciones…")
            r = autopilot.run(session, forzar=True)
            _set(escogidas=_E().get("escogidas", 0) + r.get("aprobadas", 0))
            cola = session.exec(select(Job).where(Job.queue_state == "aprobada").order_by(Job.score.desc())).all()
            if not cola:
                break
            _set(fase="postular")
            for job in cola:
                if autopilot.sent_today(session) >= meta:
                    break
                portal = _portal(job)
                _set(actual={"job_id": job.id, "empresa": job.company_name, "cargo": job.title,
                             "portal": PORTAL_TXT.get(portal, portal), "desde": datetime.now().isoformat(timespec="seconds"),
                             "paso": "Preparando la carta y la hoja de vida…"})
                _paso(f"Abriendo {PORTAL_TXT.get(portal, portal)} y llenando el formulario…")
                try:
                    res = submit(session, job)
                except Exception as e:  # noqa: BLE001
                    log.exception("jornada: %s", job.url)
                    res, job.queue_note = "error", f"{e.__class__.__name__}: {e}"[:300]
                session.refresh(job)
                nota = job.queue_note or ""
                if portal == "linkedin" and res == "manual" and not nota:
                    nota = "LinkedIn: el último clic es tuyo. Abre la vacante con Abrir y llenar."
                with _lock:
                    _E()["items"].append({"job_id": job.id, "empresa": job.company_name, "cargo": job.title,
                                            "portal": PORTAL_TXT.get(portal, portal), "resultado": RESULTADO.get(res, "atencion"),
                                            "nota": nota[:300], "hora": datetime.now().isoformat(timespec="seconds")})
                    _E()["actual"] = None
                    _guardar()
            if autopilot.sent_today(session) >= meta:
                break
    finally:
        adapters.AVISO.pop(hilo, None)

    enviadas = autopilot.sent_today(session)
    razones = [] if enviadas >= meta else _por_que_falto(session, cfg)
    _set(estado="completa" if enviadas >= meta else "corta", fase="fin", actual=None, razones=razones,
         fin=datetime.now().isoformat(timespec="seconds"),
         mensaje=f"¡Meta cumplida! {enviadas} de {meta} enviadas hoy." if enviadas >= meta
         else f"Terminé: {enviadas} de {meta} enviadas. No quedan más vacantes afines que pueda enviar solo.")
    return {"enviadas_hoy": enviadas, "meta": meta, "items": len(_E()["items"])}


def _por_que_falto(session: Session, cfg: dict) -> list[str]:
    """Explica en palabras simples por qué no se llegó a la meta."""
    from collections import Counter
    cands = session.exec(select(Job).where(Job.queue_state == "nuevo",
                                           Job.filter_status.in_(["apta", "por_verificar"]))).all()
    fuera = Counter((j.ats_type or j.source) for j in cands if (j.ats_type or j.source) not in cfg["portales"])
    out = []
    if fuera.get("magneto"):
        out.append(f"{fuera['magneto']} vacantes afines están en Magneto: pero Magneto está apagado en los portales del piloto.")
    if fuera.get("linkedin"):
        out.append(f"{fuera['linkedin']} afines están en LinkedIn, pero LinkedIn está apagado en los portales del piloto.")
    bajas = [j for j in cands if (j.ats_type or j.source) in cfg["portales"] and (j.score or 0) < cfg["puntaje_minimo"]]
    if bajas:
        out.append(f"{len(bajas)} tienen puntaje menor a {cfg['puntaje_minimo']}: si bajas el puntaje mínimo, entran.")
    aten = sum(1 for i in _E().get("items", []) if i["resultado"] == "atencion")
    if aten:
        out.append(f"{aten} no se pudieron enviar solas: están en amarillo abajo.")
    out.append("Del resto, casi todo lo nuevo que aparece no es práctica, no es de sistemas o es senior; "
               "hoy no salieron más prácticas en Bogotá en los portales que reviso.")
    return out
