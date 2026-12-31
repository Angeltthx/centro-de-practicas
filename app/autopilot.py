"""Piloto automático: después de cada búsqueda aprueba solo las vacantes afines, con tope diario,
una por empresa y leyendo la descripción completa antes de aprobar. Las aprobadas las envía la
tarea 'postular' (cada 20 minutos).

Configuración en data/profile.yaml -> busqueda.piloto_automatico."""
import json
import logging
import re
from datetime import datetime, timedelta

from sqlmodel import Session, select

from app import profile
from app import usuario
from app.browser import browser, page_of
from app.jobs.base import JobPosting
from app.jobs.filter import hard_filter, score
from app.models import Application, Company, Job

log = logging.getLogger(__name__)

DEFAULTS = {
    "activo": True,
    "max_por_dia": 25,
    "max_por_empresa": 1,          # nunca dos postulaciones a la misma empresa
    "puntaje_minimo": 35,
    # Portales donde el envío automático ya está probado o es un formulario simple
    "portales": ["elempleo", "computrabajo", "magneto", "linkedin", "greenhouse", "lever", "ashby", "publicaciones"],
    "leer_descripcion_max": 30,    # descripciones que se leen por corrida (tardan unos segundos cada una)
    "hora": 9,                     # a qué hora empieza la jornada diaria (busca y se postula hasta la meta)
    "minuto": 0,
    "enviar_solo_empresas": True,  # Abrir y llenar: en formularios de empresas el programa da el clic final
    "linkedin_sencilla_solo": True,  # el usuario autorizó (2 dic 2026) que la Solicitud sencilla se envíe sola
    "chrome_real_empresas": True,  # Abrir y llenar: formularios de empresas en el Chrome normal (CAPTCHA sin bloqueo)
    "postular_cada_min": 20,       # cada cuánto se envían las aprobadas
}
# Portales que el panel deja escoger (LinkedIn no: allí el último clic siempre es del usuario)
PORTALES = {"elempleo": "elempleo", "computrabajo": "Computrabajo", "magneto": "Magneto",
            "linkedin": "LinkedIn (Solicitud sencilla y formularios de empresas)", 
            "publicaciones": "Publicaciones (buzón, noticias, Telegram y LinkedIn) con enlace a un formulario", "greenhouse": "Greenhouse (empresas extranjeras)",
            "lever": "Lever (empresas extranjeras)", "ashby": "Ashby (empresas extranjeras)"}
def _ajustes():
    """data/usuarios/<id>/piloto.json: lo que cada usuario cambia desde el panel."""
    return usuario.ruta("piloto.json")


def config() -> dict:
    cfg = dict(DEFAULTS)
    cfg.update((profile.load_profile().get("busqueda", {}) or {}).get("piloto_automatico", {}) or {})
    try:
        cfg.update(json.loads(_ajustes().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cambios: dict) -> dict:
    """Valida y guarda los ajustes del panel. Devuelve la configuración resultante."""
    actual = {}
    try:
        actual = json.loads(_ajustes().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if "activo" in cambios:
        actual["activo"] = bool(cambios["activo"])
    if "max_por_dia" in cambios:
        actual["max_por_dia"] = max(0, min(100, int(cambios["max_por_dia"])))
    if "puntaje_minimo" in cambios:
        actual["puntaje_minimo"] = max(0, min(100, int(cambios["puntaje_minimo"])))
    if "hora" in cambios:
        actual["hora"] = max(0, min(23, int(cambios["hora"])))
        actual.pop("horas", None)
    if "minuto" in cambios:
        actual["minuto"] = max(0, min(59, int(cambios["minuto"])))
    if "portales" in cambios:
        actual["portales"] = [x for x in cambios["portales"] if x in PORTALES]
    actual.pop("postular_cada_min", None)
    _ajustes().write_text(json.dumps(actual, ensure_ascii=False, indent=2), encoding="utf-8")
    return config()


_LEGAL = re.compile(r"\b(s\.?\s?a\.?(\s?s\.?)?|sas|ltda|bic|inc|llc|corp|asociacion|fundacion|colombia|"
                    r"cia|compania|grupo|group|oficial|global services?|the)\b")


def _norm(s: str | None) -> str:
    """Nombre de empresa comparable: 'ASOCIACION ACME' == 'ACME', 'ACME S A' == 'ACME'."""
    import unicodedata
    t = unicodedata.normalize("NFKD", (s or "").lower()).encode("ascii", "ignore").decode()
    t = re.sub(r"\(.*?\)", " ", t)
    t = _LEGAL.sub(" ", t)
    return re.sub(r"[^a-z0-9]", "", t)


def _same_company(a: str, known: set[str]) -> bool:
    return bool(a) and any(a == k or (len(min(a, k, key=len)) >= 4 and (a in k or k in a)) for k in known)


# ---------------------------------------------------------------- descripciones
def _desc_elempleo(page) -> str:
    t = page.inner_text("body")
    i = t.find("Descripción del cargo")
    j = t.find("Habilidades clave", i)
    return t[i:j if j > i else i + 6000] if i >= 0 else ""


def _desc_computrabajo(page) -> str:
    t = page.inner_text("body")
    i = t.find("Descripción de la oferta")
    j = t.find("Acerca de", i)
    return t[i:j if j > i else i + 6000] if i >= 0 else ""


def fetch_descriptions(session: Session, jobs: list[Job]) -> int:
    """Lee la descripción de las vacantes que no la tienen (elempleo y Computrabajo la guardan vacía)."""
    by_src = {"elempleo": [], "computrabajo": []}
    done = 0
    # LinkedIn: la descripción se lee sin sesión (vista pública de la vacante). Sin esto las de LinkedIn nunca
    # entraban al piloto (no se aprueba a ciegas una vacante sin descripción).
    from app.jobs import sources
    for j in jobs:
        if (j.description or "").strip() or "linkedin.com/jobs/view" not in (j.url or ""):
            continue
        try:
            d = sources.linkedin_description(j.url)
        except Exception as e:  # noqa: BLE001
            log.warning("descripción de %s: %s", j.url, e)
            d = None
        if d and d.strip():
            j.description = d[:20000]
            session.add(j)
            done += 1
    session.commit()
    for j in jobs:
        if not (j.description or "").strip() and j.source in by_src:
            by_src[j.source].append(j)
    for src, lst in by_src.items():
        if not lst:
            continue
        prof, offscreen = ("portal-elempleo-www.elempleo.com", False) if src == "elempleo" else ("computrabajo", True)
        with browser(prof, offscreen=offscreen) as ctx:
            page = page_of(ctx)
            for j in lst:
                try:
                    page.goto(j.url, wait_until="domcontentloaded")
                    page.wait_for_timeout(3500)
                    d = (_desc_elempleo if src == "elempleo" else _desc_computrabajo)(page)
                    if d.strip():
                        j.description = d[:20000]
                        session.add(j)
                        done += 1
                except Exception as e:  # noqa: BLE001
                    log.warning("descripción de %s: %s", j.url, e)
        session.commit()
    return done


def _refilter(session: Session, j: Job) -> bool:
    """Vuelve a pasar el filtro duro con la descripción completa. True si sigue siendo apta."""
    p = JobPosting(j.source, j.url, j.title, j.company_name, j.location, modality=j.modality, salary=j.salary,
                   description=j.description, posted_at=j.posted_at, closes_at=j.closes_at, ats_type=j.ats_type)
    status, reason = hard_filter(p)
    if status == "descartada":
        j.filter_status, j.filter_reason, j.queue_state = "descartada", reason, "descartada"
        j.queue_note = f"Descartada por el piloto automático al leer la descripción: {reason}"
        session.add(j)
        return False
    comp = session.get(Company, j.company_id) if j.company_id else None
    j.score, why = score(p, bool(comp and comp.rues_status == "activa"))
    session.add(j)
    return True


# ---------------------------------------------------------------- aprobación
FUENTES_PUBLICACION = ("buzon", "buzon_correo", "noticias", "telegram", "linkedin_posts", "redes")


def _portal_piloto(j: Job) -> str:
    """Portal con el que el piloto decide si la toma. Una publicación (buzón, noticias, Telegram, LinkedIn) que
    trae enlace a un formulario cuenta como «publicaciones»; sin enlace no se puede enviar sola."""
    if j.source in FUENTES_PUBLICACION:
        return "publicaciones" if j.ats_type and j.ats_type != "publicacion" else "publicacion_sin_enlace"
    return j.ats_type or j.source


def listo(requiere_activo: bool = True) -> tuple[bool, str]:
    """¿Puede el programa postular por este usuario? Sin nombre, teléfono y hoja de vida en el perfil no se
    llena ningún formulario (quedarían en blanco o con datos equivocados)."""
    p = profile.load_profile()
    personal = p.get("personal") or {}
    falta = [n for k, n in (("nombre_completo", "nombre"), ("telefono", "teléfono")) if not personal.get(k)]
    if not (p.get("educacion") or {}).get("carrera"):
        falta.append("carrera")                  # sin carrera no se sabe qué prácticas buscar
    cv = usuario.archivo((p.get("documentos") or {}).get("cv"))
    if not (cv and cv.exists()):
        falta.append("hoja de vida")
    if falta:
        return False, "falta en el perfil: " + ", ".join(falta)
    if requiere_activo and not config()["activo"]:
        return False, "el piloto está apagado"
    return True, ""


def sent_today(session: Session) -> int:
    hoy = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return len(session.exec(select(Application).where(Application.applied_at >= hoy)).all())


def run(session: Session, forzar: bool = False) -> dict:
    """forzar=True: lo pidió el usuario con el botón, corre aunque el piloto esté pausado."""
    cfg = config()
    if not cfg["activo"] and not forzar:
        return {"activo": False}
    pendientes = session.exec(select(Job).where(Job.queue_state.in_(["aprobada", "enviando"]))).all()
    budget = cfg["max_por_dia"] - sent_today(session) - len(pendientes)
    out = {"cupo": max(budget, 0), "aprobadas": 0, "descartadas_al_leer": 0, "descripciones_leidas": 0}
    if budget <= 0:
        return out
    ya = {_norm(a.company_name) for a in session.exec(select(Application)).all()}
    ya |= {_norm(j.company_name) for j in pendientes}
    cands = session.exec(select(Job).where(Job.queue_state == "nuevo",
                                           Job.filter_status.in_(["apta", "por_verificar"]),
                                           Job.score >= cfg["puntaje_minimo"])
                         .order_by(Job.score.desc())).all()
    cands = [j for j in cands if (_portal_piloto(j) in cfg["portales"])
             and not _same_company(_norm(j.company_name), ya)]
    # leer descripciones solo de las que tienen opción de entrar hoy
    out["descripciones_leidas"] = fetch_descriptions(session, cands[: cfg["leer_descripcion_max"]])
    for j in cands:
        if budget <= 0:
            break
        if _same_company(_norm(j.company_name), ya):
            continue
        if not (j.description or "").strip():
            continue                               # sin descripción no se aprueba a ciegas
        if not _refilter(session, j):
            out["descartadas_al_leer"] += 1
            continue
        if j.score < cfg["puntaje_minimo"]:
            continue
        j.queue_state = "aprobada"
        j.queue_note = f"Aprobada por el piloto automático (puntaje {j.score:.0f})"
        session.add(j)
        ya.add(_norm(j.company_name))
        budget -= 1
        out["aprobadas"] += 1
    session.commit()
    return out


def resumen_dia(session: Session, dia: datetime | None = None) -> dict:
    dia = (dia or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    apps = session.exec(select(Application).where(Application.applied_at >= dia,
                                                  Application.applied_at < dia + timedelta(days=1))).all()
    return {"fecha": dia.date().isoformat(), "enviadas": [{"empresa": a.company_name, "cargo": a.title,
                                                             "portal": a.portal} for a in apps]}
