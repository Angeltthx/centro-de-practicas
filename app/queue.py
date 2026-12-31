"""Cola de postulación: prepara carta y respuestas, y envía lo que el usuario aprueba."""
import json
import logging
import re
from datetime import datetime

from sqlmodel import Session, select

from app import llm, profile, usuario
from app.browser import NeedsHuman
from app.models import Application, AppStatus, ApplicationEvent, Job
from app.portals import adapters
from app.portals.answers import RULES, Pending

log = logging.getLogger(__name__)

SEMESTRE_TXT = {1: "primer", 2: "segundo", 3: "tercer", 4: "cuarto", 5: "quinto", 6: "sexto", 7: "séptimo",
                8: "octavo", 9: "noveno", 10: "décimo"}


def _area(job: Job) -> str | None:
    """Primero por el título; si no dice nada, por la descripción."""
    prios = (profile.load_profile().get("busqueda") or {}).get("prioridades") or []
    for text in (job.title.lower(), (job.description or "").lower()):
        for pr in prios:
            if any(re.search(rf"\b{re.escape(w.lower())}\b", text) for w in pr["palabras"]):
                return pr["area"]
    return None


def clean_style(text: str) -> str:
    """Estilo de las cartas: sin dos puntos, guiones ni puntos intermedios, solo comas y un punto final."""
    t = re.sub(r"\s*[:;—–·•]\s*", ", ", text)
    t = re.sub(r"\s+-\s+", ", ", t)
    t = re.sub(r"(?<=\w)\.(?=\s+\w)", ",", t)        # puntos intermedios -> comas
    t = re.sub(r",\s*,", ",", t)
    t = re.sub(r"\s+", " ", t).strip(" ,.")
    return t + "."


def _quien_soy() -> str:
    """'soy <nombre>, estudiante de <semestre> semestre de <carrera> en la <universidad>' con lo que haya."""
    ed = profile.load_profile().get("educacion") or {}
    t = f"soy {profile.nombre_completo()}"
    if ed.get("carrera"):
        sem = SEMESTRE_TXT.get(int(ed["semestre"])) if str(ed.get("semestre") or "").isdigit() else None
        t += f", estudiante de {sem + ' semestre de ' if sem else ''}{ed['carrera']}"
        if ed.get("universidad"):
            t += f" en la {ed['universidad']}"
    return t


def _frase_valor() -> str:
    v = profile.presentacion("frase_valor")
    if v:
        return " ".join(str(v).split())
    actual = next((e for e in (profile.load_profile().get("experiencia") or []) if not e.get("fin")), None)
    return f"actualmente trabajo como {actual['cargo'].lower()} en {actual['empresa']}" if actual and actual.get("cargo") else ""


def template_letter(job: Job) -> str:
    motivos = profile.presentacion("motivos_area", {}) or {}
    motivo = motivos.get(_area(job) or "", "quiero aplicar lo que he aprendido en un equipo de tecnología real")
    valor = _frase_valor()
    return clean_style(
        f"Hola, {_quien_soy()}, me interesa mucho la práctica de {job.title.strip()} en {job.company_name} porque "
        f"{motivo}{', ' + valor if valor else ''}, me encantaría aportar y seguir aprendiendo con ustedes")


def cover_letter(job: Job) -> str:
    try:
        p = profile.load_profile()
        sys = ("Escribe un mensaje de presentación MUY breve (máximo 70 palabras) para postularse a una práctica. "
               "Español colombiano natural, primera persona, que no suene a IA, sin dos puntos, guiones ni viñetas. "
               f"Estructura exacta en 3 frases cortas. 1) {_quien_soy().capitalize()}, y me interesa la práctica en "
               "[empresa]. 2) Una frase de valor general sobre lo que hace hoy (su trabajo actual o, si no tiene, sus "
               "estudios y proyectos), con verbos de alto nivel, escogiendo lo que más encaje con el cargo. "
               f"{' '.join(str(profile.presentacion('guia_carta', '')).split())} "
               "3) Una frase de cierre, por ejemplo que le motiva aportar y seguir aprendiendo con el equipo. "
               "PROHIBIDO listar tecnologías, herramientas, promedio, nivel de inglés, cifras o tareas puntuales, "
               "eso ya está en la hoja de vida. Usa SOLO estos datos, no inventes nada.\n"
               f"{json.dumps({k: p.get(k) for k in ('personal', 'educacion', 'experiencia', 'proyecto_grado')}, ensure_ascii=False, default=str)}")
        user = f"Cargo {job.title}\nEmpresa {job.company_name}\nDescripción {(job.description or '')[:2500]}"
        t = llm.chat(sys, user, temperature=0.5)
        t = re.sub(r"\s*[:;—–•]\s*", ", ", t)          # sin dos puntos ni guiones, pero con frases separadas
        return re.sub(r"\s+", " ", t).strip()
    except Exception:  # noqa: BLE001  (sin clave: plantilla)
        return template_letter(job)


def prepare(session: Session, job: Job) -> Job:
    """Respuestas estándar ya resueltas para que el dashboard las muestre listas para copiar."""
    prepared = {}
    for label, q in [("Nombre", "nombre completo"), ("Correo", "correo"), ("Teléfono", "telefono"),
                     ("Ciudad", "ciudad"), ("LinkedIn", "linkedin"), ("Universidad", "universidad"),
                     ("Carrera", "carrera"), ("Semestre", "semestre"), ("Promedio", "promedio"),
                     ("Aspiración salarial", "aspiracion salarial"), ("Inglés", "ingles"),
                     ("Experiencia", "experiencia laboral"), ("IA/LLM", "experiencia con ia"),
                     ("Cómo se enteró", "como se entero"), ("SQL", "sql"),
                     ("Autorizado para trabajar", "autorizado para trabajar"), ("Fecha de inicio", "fecha de inicio")]:
        val = None
        for pattern, fn in RULES:
            if re.search(pattern, q):
                try:
                    val = fn()
                except Pending:
                    val = "PENDIENTE, responde tú"
                break
        prepared[label] = val
    job.prepared_json = json.dumps(prepared, ensure_ascii=False, default=str)
    job.cover_letter = job.cover_letter or cover_letter(job)
    session.add(job)
    session.commit()
    return job


def _register(session: Session, job: Job, status: AppStatus, note: str | None = None) -> Application:
    app = session.exec(select(Application).where(Application.job_id == job.id)).first()
    if not app:
        app = Application(job_id=job.id, company_name=job.company_name, title=job.title,
                          portal=adapters.detect_ats(job.url), portal_url=job.url, status=status,
                          applied_at=datetime.now() if status == AppStatus.enviada else None)
        session.add(app)
        session.flush()
    app.status, app.last_update_at, app.notes = status, datetime.now(), note or app.notes
    session.add(ApplicationEvent(application_id=app.id, status=status, source="portal", detail=note))
    session.commit()
    return app


# Ventanas de "Abrir y llenar": job_id -> {estado, msg, at}. estado: abriendo, abierta, tu_turno, enviada,
# sin_terminar, fallo
# (en memoria, por usuario: los job_id de dos usuarios pueden coincidir)
_VENTANAS: dict[int, dict] = {}
_VENT_HILOS: dict[int, dict] = {}     # usuario -> job_id -> hilo que maneja la ventana


def ventanas() -> dict:
    return usuario.por_usuario(_VENTANAS)


def _hilos() -> dict:
    return usuario.por_usuario(_VENT_HILOS)
VIVAS = ("abriendo", "abierta", "tu_turno")


def revisar_ventanas() -> None:
    """Una ventana no puede quedar «abierta» para siempre: si el hilo ya terminó, o lleva más de 40 minutos
    sin ninguna novedad (p. ej. el PC se suspendió), se marca como sin terminar y la vacante vuelve a «Necesita tu clic»."""
    from datetime import datetime, timedelta
    from app.db import engine
    for jid, v in list(ventanas().items()):
        if v.get("estado") not in VIVAS:
            continue
        hilo = _hilos().get(jid)
        muerto = hilo is not None and not hilo.is_alive()
        viejo = datetime.now() - datetime.fromisoformat(v["at"]) > timedelta(minutes=40)
        if not (muerto or viejo):
            continue
        _ventana(jid, "sin_terminar", "La ventana dejó de responder (¿se cerró o se suspendió el PC?). Dale Abrir y llenar de nuevo")
        with Session(engine()) as s:
            j = s.get(Job, jid)
            if j and j.queue_state == "enviando":
                j.queue_state, j.queue_note = "manual", "La ventana se cerró sin terminar: dale Abrir y llenar de nuevo"
                s.add(j)
                s.commit()


def _ventana(jid: int, estado: str, msg: str) -> None:
    from datetime import datetime
    ventanas()[jid] = {"estado": estado, "msg": msg, "at": datetime.now().isoformat(timespec="seconds")}


def abrir(job_id: int) -> bool:
    """Abre la vacante en una ventana visible, la llena y deja que la persona termine."""
    import threading
    from app.db import engine
    from app.portals import adapters
    if ventanas().get(job_id, {}).get("estado") in ("abriendo", "abierta", "tu_turno"):
        return False
    _ventana(job_id, "abriendo", "Abriendo el navegador…")

    def work():
        adapters.AVISO[threading.get_ident()] = lambda e, m: _ventana(
            job_id, ventanas().get(job_id, {}).get("estado", "abierta") if e == "paso" else e, m)
        try:
            with Session(engine()) as s2:
                job = s2.get(Job, job_id)
                r = submit(s2, job, interactive=True)
                llego_a_ti = ventanas().get(job_id, {}).get("estado") == "tu_turno"
                if r == "enviada":
                    _ventana(job_id, "enviada", "¡Enviada! Quedó registrada en Postulaciones")
                elif r == "cerrada":
                    _ventana(job_id, "cerrada", "La empresa ya cerró esta vacante. La quité de la lista.")
                elif r == "manual" and "Cerraste la ventana" in (job.queue_note or ""):
                    _ventana(job_id, "sin_terminar", "Cerraste la ventana antes de terminar")
                elif r == "manual" and llego_a_ti:
                    _ventana(job_id, "sin_terminar", "Cerraste la ventana (o pasaron 15 minutos) sin enviarla")
                elif r == "manual":
                    _ventana(job_id, "no_pudo", job.queue_note or "El programa no pudo seguir")
                elif "has been closed" in (job.queue_note or "") or "TargetClosed" in (job.queue_note or ""):
                    job.queue_state, job.queue_note = "manual", "Cerraste la ventana antes de enviarla"
                    s2.add(job)
                    s2.commit()
                    _ventana(job_id, "sin_terminar", "Cerraste la ventana antes de enviarla")
                else:
                    _ventana(job_id, "fallo", job.queue_note or "Algo falló al abrirla")
        except Exception as e:  # noqa: BLE001
            if "TargetClosed" in e.__class__.__name__ or "has been closed" in str(e):
                _ventana(job_id, "sin_terminar", "Cerraste la ventana antes de enviarla")
                with Session(engine()) as s3:
                    j3 = s3.get(Job, job_id)
                    if j3 and j3.queue_state == "enviando":
                        j3.queue_state = "manual"
                        s3.add(j3)
                        s3.commit()
            else:
                log.exception("Abrir y llenar %s", job_id)
                _ventana(job_id, "fallo", f"{e.__class__.__name__}: {e}"[:300])
        finally:
            adapters.AVISO.pop(threading.get_ident(), None)
    h = usuario.hilo(work)
    _hilos()[job_id] = h
    h.start()
    return True


def _norm_txt(t: str | None) -> str:
    import unicodedata
    return re.sub(r"[^a-z0-9 ]", " ", unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower())


_VACIAS = {"intern", "internship", "practicante", "practica", "aprendiz", "de", "en", "the", "y", "and", "colombia",
           "bogota", "remote", "remoto"}


def ya_postulado(session: Session, job: Job) -> Application | None:
    """¿Ya hay una postulación enviada a esta misma vacante (misma empresa y casi el mismo cargo), aunque haya
    llegado por otro portal (LinkedIn y Greenhouse, Computrabajo y Pandapé…)?"""
    empresa = _norm_txt(job.company_name).split()
    cargo = set(_norm_txt(job.title).split()) - _VACIAS
    if not cargo:
        return None
    for a in session.exec(select(Application).where(Application.job_id != job.id)).all():
        if a.status != AppStatus.enviada and a.status.value not in ("vista", "en_proceso", "entrevista", "prueba"):
            continue
        ae = _norm_txt(a.company_name)
        if not (empresa and empresa[0] in ae.split() or (ae.split() and ae.split()[0] in _norm_txt(job.title + " " + job.company_name).split())):
            continue
        at = set(_norm_txt(a.title).split()) - _VACIAS
        if at and len(cargo & at) / max(len(cargo), len(at)) >= 0.7:
            return a
    return None


def submit(session: Session, job: Job, interactive: bool = False) -> str:
    """Intenta enviar una vacante aprobada. Devuelve el nuevo queue_state."""
    previa = ya_postulado(session, job)
    if previa:
        job.queue_state = "enviada"
        job.queue_note = f"Repetida: ya te postulaste a «{previa.title}» de {previa.company_name}"
        session.add(job)
        session.commit()
        return "enviada"
    if not job.cover_letter:
        prepare(session, job)
    job.queue_state = "enviando"
    session.add(job)
    session.commit()
    from app.portals import forms
    forms.VACANTE.update(texto=f"{job.title}\n{job.description or ''}", cv=None, empresa=job.company_name,
                         cargo=job.title, job_id=job.id)
    try:
        result = adapters.apply(session, job.url, job.cover_letter, interactive=interactive)
    except adapters.VacanteCerrada:
        job.queue_state, job.queue_note = "cerrada", "La empresa ya cerró esta vacante"
        result = "cerrada"
    except NeedsHuman as e:
        job.queue_state, job.queue_note = "manual", e.reason
        result = "manual"
    except Exception as e:  # noqa: BLE001
        log.exception("Error postulando %s", job.url)
        job.queue_state, job.queue_note = "error", f"{e.__class__.__name__}: {e}"[:500]
        result = "error"
    else:
        job.queue_state = result
        job.queue_note = None if result == "enviada" else (
            "Postúlate con el botón Abrir y llenar, las respuestas están listas" if result == "manual" else job.queue_note)
    if result == "enviada":
        cv = forms.VACANTE.get("cv")
        _register(session, job, AppStatus.enviada, "Enviada por el programa" + (f" · hoja de vida: {cv}" if cv else ""))
    session.add(job)
    session.commit()
    return job.queue_state


def process_approved(session: Session, limit: int = 15) -> dict:
    jobs = session.exec(select(Job).where(Job.queue_state == "aprobada").order_by(Job.score.desc()).limit(limit)).all()
    out: dict[str, int] = {}
    for j in jobs:
        st = submit(session, j)
        out[st] = out.get(st, 0) + 1
    return out


# ---------------------------------------------------------------- repaso de las trabadas
# Fallas del momento (página lenta, sesión caída, ventana cerrada por el sistema): vale la pena otro intento.
# Nunca se reintenta si ya se le dio Enviar: podría quedar duplicada.
REINTENTABLE_RE = re.compile(r"timeout|TargetClosed|paso que no reconozco|sesi[oó]n[^.]{0,40}(cerr|venci|iniciada)|net::ERR|"
                             r"no lleg[oó]|no pude abrir|invalid url|transcript", re.I)
NO_REINTENTAR_RE = re.compile(r"le di enviar|captcha|cerraste la ventana|se interrumpi[oó]|certificado de notas|no confirm[oó]", re.I)
MAX_REINTENTOS = 2


def _cerradas_en_linkedin(jobs: list[Job]) -> set[int]:
    """De estas vacantes de LinkedIn, cuáles ya no aceptan solicitudes (solo mira la página)."""
    from app.browser import browser, page_of
    out: set[int] = set()
    with browser("linkedin", headless=False, offscreen=True) as ctx:
        page = page_of(ctx)
        for j in jobs:
            try:
                page.goto(j.url, wait_until="domcontentloaded")
                page.wait_for_timeout(2500)
                if "login" not in page.url and "authwall" not in page.url and adapters._cerrada(page):
                    out.add(j.id)
            except Exception as e:  # noqa: BLE001
                log.info("repaso %s: %s", j.id, e.__class__.__name__)
    return out


def repasar(session: Session, mirar=_cerradas_en_linkedin) -> dict:
    """Antes de cada jornada: quita de «Abrir y llenar» las que la empresa ya cerró y vuelve a intentar (máximo dos
    veces) las que fallaron por algo del momento. Así solo queda para la persona lo que de verdad la necesita."""
    import json
    from datetime import datetime
    out = {"cerradas": 0, "reintentos": 0}
    for j in session.exec(select(Job).where(Job.queue_state == "enviando")).all():
        if ventanas().get(j.id, {}).get("estado") not in VIVAS:      # se apagó el PC a mitad de camino
            j.queue_state, j.queue_note = "manual", "Se interrumpió mientras se llenaba: dale Abrir y llenar de nuevo"
            session.add(j)
    session.commit()
    trabadas = [j for j in session.exec(select(Job).where(Job.queue_state.in_(["manual", "error"]))).all()
                if ventanas().get(j.id, {}).get("estado") not in VIVAS]
    en_li = [j for j in trabadas if "linkedin.com/jobs" in j.url]
    cerradas = mirar(en_li) if en_li else set()
    f = usuario.ruta("reintentos.json")
    try:
        veces = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        veces = {}
    for j in trabadas:
        nota = j.queue_note or ""
        if j.id in cerradas or (j.closes_at and j.closes_at < datetime.now()):
            j.queue_state, j.queue_note = "cerrada", "La empresa ya cerró esta vacante"
            out["cerradas"] += 1
        elif REINTENTABLE_RE.search(nota) and not NO_REINTENTAR_RE.search(nota) and veces.get(str(j.id), 0) < MAX_REINTENTOS:
            from app.autopilot import _refilter
            if not _refilter(session, j):            # otra ciudad o carrera: el filtro pudo cambiar desde que entró
                out["descartadas"] = out.get("descartadas", 0) + 1
                continue
            veces[str(j.id)] = veces.get(str(j.id), 0) + 1
            j.queue_state, j.queue_note = "aprobada", f"Reintento automático {veces[str(j.id)]} de {MAX_REINTENTOS}"
            out["reintentos"] += 1
        session.add(j)
    session.commit()
    f.write_text(json.dumps(veces), encoding="utf-8")
    return out
