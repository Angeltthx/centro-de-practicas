"""Tareas del sistema y su programación diaria. Cada ejecución queda registrada en TaskRun."""
import json
import logging
import threading
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlmodel import Session, select

from app import usuario
from app.db import engine
from app.models import TaskRun

log = logging.getLogger(__name__)
_RUNNING: dict[int, set[str]] = {}     # usuario -> tareas corriendo
_guard = threading.Lock()


def _run_set() -> set[str]:
    return usuario.por_usuario(_RUNNING, set)


def uid_reloj() -> int | None:
    """Usuario por defecto de la consola y del paquete del VPS: el dueño de los datos previos, o el primer
    administrador si no los había. (El reloj trabaja para todos los usuarios activos.)"""
    uid = usuario.dueno_id()
    if uid is None:
        from app import auth
        admins = [u.id for u in auth.usuarios() if u.rol == "admin" and u.activo]
        uid = min(admins) if admins else None
    return uid




def t_correo(s: Session) -> str:
    from app.classify.pipeline import process_pending
    from app.mail.ingest import ingest_all
    r = ingest_all(s, days=3)
    n = process_pending(s)
    return f"{json.dumps(r, ensure_ascii=False)}, procesados {n}"


def t_clasificar(s: Session) -> str:
    from app.classify.pipeline import process_pending
    return f"procesados {process_pending(s)}"


def t_buscar(s: Session) -> str:
    from app import autopilot
    from app.jobs.run import search
    out = {"busqueda": search(s)}
    out["piloto"] = autopilot.run(s)      # aprueba solo las afines; 'postular' las envía
    return json.dumps(out, ensure_ascii=False)


def t_jornada(s: Session) -> str:
    from app import jornada
    return json.dumps(jornada.correr(s), ensure_ascii=False)


def t_piloto(s: Session) -> str:
    from app import autopilot
    return json.dumps(autopilot.run(s, forzar=True), ensure_ascii=False)


def t_rues(s: Session) -> str:
    from app.jobs.run import verify_companies
    return f"{verify_companies(s, limit=30)} empresas revisadas"


def t_postular(s: Session) -> str:
    from app.queue import process_approved
    if "jornada" in _run_set():
        return "la jornada ya está enviando"
    return json.dumps(process_approved(s), ensure_ascii=False)


def t_estados(s: Session) -> str:
    from app.status_check import check_linkedin, check_portals, mark_no_response
    out = {}
    try:
        out["linkedin"] = check_linkedin(s)
    except Exception as e:  # noqa: BLE001
        out["linkedin"] = f"error: {e}"
    out["portales"] = check_portals(s)
    try:
        from app.portals import magneto
        out["magneto"] = magneto.sincronizar(s)
    except Exception as e:  # noqa: BLE001
        out["magneto"] = f"error: {getattr(e, 'reason', e)}"
    out["sin_respuesta"] = mark_no_response(s)
    return json.dumps(out, ensure_ascii=False)


def t_recordatorios(s: Session) -> str:
    from app import pruebas
    pruebas.revisar_todas(s)
    env = pruebas.recordatorios(s)
    return f"{len(env)} avisos" + (": " + " | ".join(env) if env else "")


def t_linkedin(s: Session) -> str:
    from app import linkedin
    return linkedin.preparar(s)


def t_seguir(s: Session) -> str:
    from app import personas
    return personas.seguir_pendientes(s)


def t_personas(s: Session) -> str:
    from app import personas
    return personas.preparar(s)



def t_conexiones(s: Session) -> str:
    from app import connections
    return connections.resumen_texto(connections.check_all())


TASKS = {
    "correo": ("Leer y clasificar correos", t_correo),
    "clasificar": ("Reclasificar pendientes", t_clasificar),
    "buscar": ("Buscar vacantes", t_buscar),
    "rues": ("Verificar empresas en RUES", t_rues),
    "postular": ("Enviar postulaciones aprobadas", t_postular),
    "estados": ("Revisar estados en portales", t_estados),
    "conexiones": ("Revisar conexiones", t_conexiones),
    "recordatorios": ("Recordatorios de pruebas", t_recordatorios),
    "linkedin": ("Buscar temas y escribir los borradores de LinkedIn", t_linkedin),
    "seguir": ("Seguir en LinkedIn a quienes escogiste", t_seguir),
    "personas": ("Buscar personas para conectar en LinkedIn", t_personas),
    "piloto": ("Piloto automático: aprobar vacantes afines", t_piloto),
    "jornada": ("Jornada diaria: buscar y postularse hasta la meta", t_jornada),
}
POSTULAN = {"jornada", "postular", "piloto"}     # tareas que llenan formularios: exigen perfil completo
_sch: BackgroundScheduler | None = None


def run_chain(names: list[str]) -> bool:
    """Corre varias tareas una tras otra en segundo plano (p. ej. buscar y luego enviar)."""
    if any(n in _run_set() for n in names):
        return False
    usuario.hilo(lambda: [run_task(n) for n in names]).start()
    return True


def apply_schedule() -> None:
    """Aplica al reloj la hora de jornada que el usuario puso en el panel (sin reiniciar el programa)."""
    if _sch:
        programar_usuario(usuario.actual_id())


def next_runs() -> dict:
    """Próximas ejecuciones del usuario actual: las tareas generales y su jornada."""
    if not _sch:
        return {}
    uid = usuario.actual_id()
    out = {}
    for j in _sch.get_jobs():
        nombre, _, dueno = j.id.partition(":")
        if dueno and dueno != str(uid):
            continue
        out[nombre] = j.next_run_time.isoformat() if j.next_run_time else None
    return out


# ---------- El reloj, para todos los usuarios ----------
def usuarios_activos() -> list[int]:
    from app import auth
    return [u.id for u in auth.usuarios() if u.activo]


def puede_correr(name: str) -> tuple[bool, str]:
    """¿Tiene sentido esta tarea para el usuario actual? Una cuenta nueva sin perfil, hoja de vida ni correo
    conectado no debe buscar, postular ni leer nada."""
    from app import autopilot, vault
    if name == "correo":
        if vault.get_secret("gmail_app_password") or usuario.ruta("sessions", "outlook").exists():
            return True, ""
        return False, "sin correo conectado"
    if name in ("linkedin", "personas"):                         # solo quien ya usa esa sección
        from app import linkedin
        return linkedin.activo(), "no usa la sección LinkedIn"
    if name in ("jornada", "buscar", "piloto"):
        return autopilot.listo()
    if name in ("postular", "estados"):            # lo aprobado a mano y el seguimiento no dependen del piloto
        return autopilot.listo(requiere_activo=False)
    return True, ""


def _para_todos(name: str) -> None:
    """Corre la tarea para cada usuario activo, uno tras otro."""
    for uid in usuarios_activos():
        with usuario.como(uid):
            ok, por_que = puede_correr(name)
            if not ok:
                log.debug("Tarea %s, usuario %s: no corre (%s)", name, uid, por_que)
                continue
            try:
                run_task(name)
            except Exception:  # noqa: BLE001  (un usuario con problemas no frena a los demás)
                log.exception("Tarea %s, usuario %s", name, uid)


def _publicar_linkedin(solo_revisar: bool = False) -> None:
    """Manda a LinkedIn lo aprobado que ya llegó a su hora. No queda en TaskRun: corre cada dos minutos."""
    from app import linkedin
    for uid in usuarios_activos():
        with usuario.como(uid):
            try:
                if linkedin.activo():
                    with Session(engine()) as s:
                        (linkedin.al_arrancar if solo_revisar else linkedin.publicar_pendientes)(s)
            except Exception:  # noqa: BLE001
                log.exception("Publicar en LinkedIn, usuario %s", uid)


def _notificar_todos() -> None:
    """Avisos al celular. No queda en TaskRun: corre cada tres minutos."""
    from app import notificaciones
    for uid in usuarios_activos():
        with usuario.como(uid):
            try:
                with Session(engine()) as s:
                    notificaciones.revisar(s)
            except Exception:  # noqa: BLE001
                log.exception("Notificaciones, usuario %s", uid)


def _jornada_de(uid: int) -> None:
    with usuario.como(uid):
        ok, por_que = puede_correr("jornada")
        if ok:
            run_task("jornada")
        else:
            log.info("Jornada del usuario %s no corre: %s", uid, por_que)


def programar_usuario(uid: int, arranque: bool = False) -> None:
    """Pone (o mueve) la jornada diaria de un usuario a la hora de su piloto.json. Si el PC estaba apagado a esa
    hora, al arrancar empieza a los 2 minutos (hasta las 10 p. m.)."""
    from app import autopilot, jornada
    if not _sch:
        return
    with usuario.como(uid):
        cfg = autopilot.config()
        hoy = jornada.estado()
    jid = f"jornada:{uid}"
    ahora = datetime.now()
    extra = {}
    if arranque and cfg["activo"] and not hoy and ahora.hour < 22 \
            and (ahora.hour, ahora.minute) >= (cfg["hora"], cfg["minuto"]):
        extra["next_run_time"] = ahora + timedelta(minutes=2 + len(_sch.get_jobs()) % 5)   # no todos a la vez
    _sch.add_job(_jornada_de, "cron", hour=cfg["hora"], minute=cfg["minuto"], args=[uid], id=jid,
                 replace_existing=True, **extra)


def quitar_usuario(uid: int) -> None:
    if _sch and _sch.get_job(f"jornada:{uid}"):
        _sch.remove_job(f"jornada:{uid}")


def run_task(name: str) -> TaskRun | None:
    _running = _run_set()
    with _guard:
        if name in _running:
            return None
        _running.add(name)
    try:
        with Session(engine()) as s:
            tr = TaskRun(name=name)
            s.add(tr)
            s.commit()
            s.refresh(tr)
            try:
                listo, motivo = (True, "")
                if name in POSTULAN:
                    from app import autopilot
                    listo, motivo = autopilot.listo(requiere_activo=False)
                if not listo:                # nunca llenar formularios con un perfil a medias
                    raise RuntimeError(f"No me postulo todavía: {motivo}")
                tr.message = str(TASKS[name][1](s))[:4000]
                tr.ok = True
            except Exception as e:  # noqa: BLE001
                log.exception("Tarea %s falló", name)
                s.rollback()
                tr.ok, tr.message = False, f"{e.__class__.__name__}: {e}"[:4000]
            tr.finished_at = datetime.now()
            s.add(tr)
            s.commit()
            s.refresh(tr)
            return tr
    finally:
        with _guard:
            _running.discard(name)


def run_async(name: str) -> bool:
    if name not in TASKS or name in _run_set():
        return False
    usuario.hilo(run_task, name).start()
    return True


def running() -> list[str]:
    return sorted(_run_set())


def last_runs(s: Session, n: int = 30) -> list[TaskRun]:
    return s.exec(select(TaskRun).order_by(TaskRun.started_at.desc()).limit(n)).all()


def start_scheduler() -> BackgroundScheduler:
    global _sch
    sch = BackgroundScheduler(timezone="America/Bogota", job_defaults={"coalesce": True, "max_instances": 1,
                                       # si el PC estaba suspendido a la hora, corre al despertar (hasta 8 h tarde)
                                       "misfire_grace_time": 8 * 3600})
    ahora = datetime.now()
    sch.add_job(_para_todos, "interval", minutes=15, args=["correo"], id="correo", next_run_time=ahora)
    sch.add_job(_para_todos, "cron", hour="9,17", minute=30, args=["estados"], id="estados")
    # lo que apruebes tú a mano se envía en la siguiente media hora
    sch.add_job(_para_todos, "interval", minutes=30, args=["postular"], id="postular")
    sch.add_job(_para_todos, "interval", hours=1, args=["recordatorios"], id="recordatorios",
                next_run_time=ahora + timedelta(minutes=2))
    # LinkedIn: cada mañana mira qué hay nuevo y completa los borradores; lo aprobado sale a su hora
    sch.add_job(_para_todos, "cron", hour=7, args=["linkedin"], id="linkedin")
    sch.add_job(_para_todos, "cron", hour=7, minute=10, args=["personas"], id="personas")
    _publicar_linkedin(solo_revisar=True)
    sch.add_job(_publicar_linkedin, "interval", minutes=2, id="linkedin_publicar",
                next_run_time=ahora + timedelta(seconds=40))
    sch.add_job(_notificar_todos, "interval", minutes=3, id="notificaciones", next_run_time=ahora + timedelta(seconds=90),
                misfire_grace_time=120)
    # Revisa que cada sesión siga viva; la primera, un minuto después de arrancar
    sch.add_job(_para_todos, "interval", hours=3, args=["conexiones"], id="conexiones",
                next_run_time=ahora + timedelta(minutes=1))
    from app import respaldo
    sch.add_job(respaldo.tarea, "cron", hour=3, minute=10, id="respaldo")     # copia de los datos de todos
    sch.start()
    _sch = sch
    # Una jornada al día por usuario, a la hora que cada uno escogió
    for uid in usuarios_activos():
        try:
            programar_usuario(uid, arranque=True)
        except Exception:  # noqa: BLE001
            log.exception("No pude programar la jornada del usuario %s", uid)
    return sch
