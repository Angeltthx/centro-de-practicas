"""Búsqueda diaria: trae vacantes de todas las fuentes, filtra, puntúa y las deja en la cola."""
import json
import re
import logging

import yaml
from sqlmodel import Session, select

from app.config import DATA
from app.jobs import sources
from app.jobs.base import JobPosting
from app.jobs.filter import hard_filter, score
from app.models import Company, Email, Job
from app.tracking import find_application, norm_company

log = logging.getLogger(__name__)


def title_key(t: str) -> str:
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)

# Pocas búsquedas bien elegidas: LinkedIn limita si se abusa
LI_KEYWORDS = ["practicante ingeniería de sistemas", "practicante ciberseguridad", "practicante seguridad de la información",
               "security intern", "practicante desarrollo", "practicante backend", "practicante infraestructura cloud",
               "pasante ingeniería de sistemas"]
PORTAL_KEYWORDS = ["practicante ingenieria de sistemas", "practicante ciberseguridad", "practicante desarrollo de software",
                   "practicante seguridad de la informacion", "practicante sistemas"]


def _urls_conocidas(fuente: str) -> set[str]:
    """Vacantes de esa fuente que ya están en la base: no se vuelven a leer una por una."""
    from app.db import engine
    with Session(engine()) as s:
        return set(s.exec(select(Job.url).where(Job.source == fuente)).all())


def palabras() -> tuple[list[str], list[str], bool]:
    """(búsquedas de LinkedIn, búsquedas de portales, buscar también prácticas remotas en inglés) de este usuario.
    Manda lo que tenga en su perfil (busqueda.palabras_linkedin / palabras_portales); si no, se arma con su carrera."""
    from app import profile
    from app.jobs.filter import es_sistemas
    p = profile.load_profile()
    bus, carrera = p.get("busqueda") or {}, ((p.get("educacion") or {}).get("carrera") or "").strip()
    li, por = bus.get("palabras_linkedin") or [], bus.get("palabras_portales") or []
    if es_sistemas():
        return li or LI_KEYWORDS, por or PORTAL_KEYWORDS, True
    base = [f"practicante {carrera.lower()}", f"práctica profesional {carrera.lower()}", f"pasante {carrera.lower()}"] if carrera else []
    return li or base, por or base, False


def collect(avance=None) -> tuple[list[JobPosting], dict[str, str]]:
    found: list[JobPosting] = []
    report: dict[str, str] = {}

    def run(name, fn):
        if avance:
            try:
                avance(name.split(":")[0])
            except Exception:  # noqa: BLE001
                pass
        try:
            r = fn()
            found.extend(r)
            report[name] = f"{len(r)} vacantes"
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s", name, e)
            report[name] = f"error: {e}"

    li_kw, portal_kw, remoto = palabras()
    run("linkedin", lambda: sources.linkedin(li_kw, pages=1))
    if remoto:
        run("linkedin_remoto", lambda: sources.linkedin(["security intern", "software engineering intern"],
                                                        location="Colombia", pages=1))
    run("computrabajo", lambda: sources.computrabajo(portal_kw))
    run("elempleo", lambda: sources.elempleo(portal_kw))
    run("magneto", lambda: sources.magneto(portal_kw, conocidas=_urls_conocidas("magneto")))
    with open(DATA / "targets.yaml", encoding="utf-8") as f:
        t = yaml.safe_load(f) or {}
    for b in t.get("greenhouse", []) or []:
        run(f"greenhouse:{b}", lambda b=b: sources.greenhouse(b))
    for b in t.get("lever", []) or []:
        run(f"lever:{b}", lambda b=b: sources.lever(b))
    for b in t.get("ashby", []) or []:
        run(f"ashby:{b}", lambda b=b: sources.ashby(b))
    # publicaciones: noticias de convocatorias, canales de Telegram y publicaciones de LinkedIn
    from app.jobs import publicaciones
    run("noticias", publicaciones.noticias)
    if t.get("telegram"):
        run("telegram", lambda: publicaciones.telegram(t["telegram"]))
    run("linkedin_posts", publicaciones.linkedin_posts)
    run("redes", publicaciones.redes)               # Instagram y Facebook: cuentas que el usuario escogió
    return found, report


def separar_alerta(label: str, cuerpo: str) -> tuple[str, str | None, str | None]:
    """El enlace del correo trae «Cargo Empresa · Ciudad ...» todo junto; el cuerpo los trae en líneas
    separadas (cargo / empresa / ciudad). Devuelve (cargo, empresa, ciudad)."""
    sp = lambda t: " ".join((t or "").split())
    lineas = [sp(x) for x in (cuerpo or "").splitlines() if sp(x)]
    antes, _, despues = sp(label).partition(" · ")
    for i in range(len(lineas) - 1):
        a, b = lineas[i], lineas[i + 1]
        ciudad = lineas[i + 2] if i + 2 < len(lineas) else None
        ok_emp = len(b) <= 80 and not re.search(r"https?:|www\.|@|personas|solicitud|ver anuncio|empleo", b, re.I)
        if ok_emp and (f"{a} {b}" == antes or (a == antes and not despues)):
            return a, b, ciudad
    return antes or sp(label), None, (despues.split(" (")[0] or None) if despues else None


def from_alert_emails(session: Session) -> list[JobPosting]:
    """Vacantes de LinkedIn que llegan en los correos de alertas (ya marcados como alerta_empleo)."""
    out = []
    for e in session.exec(select(Email).where(Email.category == "alerta_empleo")).all():
        links = json.loads(e.links_json or "[]")
        for l in links:
            label, _, url = l.rpartition(" | ")
            for job_url in sources.from_alert_links([url]):
                cargo, empresa, ciudad = separar_alerta(label, e.body_text or "")
                title = cargo or "Vacante de alerta de LinkedIn"
                out.append(JobPosting("alerta_linkedin", job_url, title[:200], empresa or "Por verificar",
                                      location=ciudad, ats_type="linkedin"))
    return out


def reparar_alertas(session: Session) -> int:
    """Arregla las vacantes de alertas que quedaron con la empresa pegada al cargo."""
    n = 0
    por_url = {p.url: p for p in from_alert_emails(session)}
    for j in session.exec(select(Job).where(Job.source == "alerta_linkedin", Job.company_name == "Por verificar")).all():
        p = por_url.get(j.url)
        if p and p.company_name != "Por verificar":
            j.title, j.company_name, j.location = p.title, p.company_name, j.location or p.location
            comp = company_for(session, p.company_name)
            j.company_id = comp.id
            session.add(j)
            n += 1
    session.commit()
    return n


def company_for(session: Session, name: str) -> Company:
    key = norm_company(name) or name.lower()
    for c in session.exec(select(Company)).all():
        if norm_company(c.name) == key:
            return c
    c = Company(name=name.strip()[:200])
    session.add(c)
    session.flush()
    return c


def _portal_de(fuente: str | None) -> str:
    f = (fuente or "").lower()
    return "linkedin" if f.startswith("alerta_linkedin") else f


def upsert(session: Session, postings: list[JobPosting]) -> dict[str, int]:
    stats = {"nuevas": 0, "aptas": 0, "descartadas": 0, "por_verificar": 0, "confidencial": 0}
    seen: set[tuple[str, str]] = set()
    for p in postings:
        # La misma vacante en otro portal sí entra: postularse por varios portales aumenta las opciones.
        # Solo se salta si es repetida dentro del mismo portal.
        portal = _portal_de(p.source)
        key = (portal, norm_company(p.company_name), title_key(p.title))
        if key in seen:
            continue
        seen.add(key)
        if session.exec(select(Job.id).where(Job.url == p.url)).first():
            continue
        if p.company_name != "Por verificar" and any(
                title_key(j.title) == key[2] and _portal_de(j.source) == portal
                for j in session.exec(select(Job).where(Job.company_name == p.company_name)).all()):
            continue
        comp = company_for(session, p.company_name) if p.company_name not in ("Por verificar",) else None
        status, reason = hard_filter(p)
        verified = bool(comp and comp.rues_status == "activa")
        if status == "apta" and not verified:
            status, reason = "por_verificar", "Empresa sin verificar en RUES"
        sc, why = score(p, verified)
        job = Job(source=p.source, url=p.url, title=p.title, company_name=p.company_name,
                  company_id=comp.id if comp else None, location=p.location, modality=p.modality,
                  salary=p.salary, description=p.description, posted_at=p.posted_at, closes_at=p.closes_at,
                  score=sc, filter_status=status, filter_reason=reason or ", ".join(why), ats_type=p.ats_type)
        already = find_application(session, p.company_name, p.title)
        if already and title_key(already.title) == title_key(p.title) and _portal_de(already.portal) == portal:
            job.queue_state, job.queue_note = "enviada", "Ya te postulaste a esta vacante"
        session.add(job)
        stats["nuevas"] += 1
        stats[{"apta": "aptas", "descartada": "descartadas"}.get(status, status)] += 1
    session.commit()
    return stats


def verify_companies(session: Session, limit: int = 10) -> int:
    """Verifica en RUES las empresas de vacantes no descartadas que aún no se han revisado.
    RUES bloquea si se consulta seguido: pausa entre consultas y se detiene al primer bloqueo."""
    from app.jobs.base import polite_sleep
    from app.portals.rues import verify
    pending = session.exec(
        select(Company).join(Job, Job.company_id == Company.id)
        .where(Company.rues_status.is_(None), Job.filter_status == "por_verificar")
        .order_by(Job.score.desc()).distinct().limit(limit)
    ).all()
    done = 0
    for c in pending:
        verify(session, c)
        if c.rues_status is None:          # bloqueo temporal de RUES: seguir en la próxima corrida
            break
        done += 1
        polite_sleep(8, 15)
        if c.rues_status == "activa":
            for j in session.exec(select(Job).where(Job.company_id == c.id, Job.filter_status == "por_verificar",
                                                    Job.filter_reason == "Empresa sin verificar en RUES")).all():
                p = JobPosting(j.source, j.url, j.title, j.company_name, j.location, salary=j.salary,
                               description=j.description, posted_at=j.posted_at, ats_type=j.ats_type)
                j.filter_status = "apta"
                j.score, why = score(p, True)
                j.filter_reason = f"RUES {c.nit} activa, " + ", ".join(why)
                session.add(j)
        session.commit()
    return done


def search(session: Session, verify_rues: bool = True, avance=None) -> dict:
    postings, report = collect(avance)
    if avance:
        avance("correos")
    postings += from_alert_emails(session)
    try:
        from app.jobs import publicaciones
        postings += publicaciones.desde_correos(session)      # reenviados a tu-correo+practicas@gmail.com
    except Exception as e:  # noqa: BLE001
        report["buzon_correo"] = f"error: {e}"
    stats = upsert(session, postings)
    if verify_rues:
        if avance:
            avance("rues")
        try:
            stats["rues_verificadas"] = verify_companies(session)
        except Exception as e:  # noqa: BLE001
            report["rues"] = f"error: {e}"
    try:                                                         # sugerencias de empresas en la sección LinkedIn
        from app import personas
        personas.guardar_empresas(session, postings)
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("Empresas para seguir")
    return {"fuentes": report, **stats}
