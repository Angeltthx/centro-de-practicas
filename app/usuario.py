"""Usuario actual y su carpeta de datos (fase 2 de PLAN_SESIONES.md).

Cada usuario tiene data/usuarios/<id>/ con su base practicas.db, perfil, ajustes, hojas de vida, sesiones de
portales y registros. Todo el código que lee o escribe datos personales pide la ruta aquí, así nunca se mezclan.

El usuario se fija:
- en cada petición del panel (middleware de main.py, a partir de la cookie de sesión);
- en las tareas del reloj y en la consola, con como(dueno_id());
- en los hilos que se abren desde una petición, con hilo(), que copia el contexto (un hilo normal no lo hereda).
"""
import contextvars
import json
import logging
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from app.config import DATA, ROOT

log = logging.getLogger(__name__)

USUARIOS = DATA / "usuarios"
MARCA_DUENO = ".dueno_datos_previos"      # este usuario recibió los datos que había antes de las cuentas
PLANTILLA_PERFIL = ROOT / "app" / "perfil_plantilla.yaml"

_actual: contextvars.ContextVar[int | None] = contextvars.ContextVar("usuario", default=None)


class SinUsuario(RuntimeError):
    """Se intentó leer datos personales sin saber de quién."""


def actual_id() -> int:
    uid = _actual.get()
    if uid is None:
        raise SinUsuario("No hay usuario en este contexto: usa usuario.como(id) o usuario.hilo().")
    return uid


def hay_actual() -> bool:
    return _actual.get() is not None


def fijar(uid: int) -> contextvars.Token:
    return _actual.set(uid)


def soltar(token: contextvars.Token) -> None:
    _actual.reset(token)


@contextmanager
def como(uid: int):
    """with usuario.como(3): ... todo lo de adentro lee y escribe en la carpeta del usuario 3."""
    t = _actual.set(uid)
    try:
        yield uid
    finally:
        _actual.reset(t)


def hilo(target, *args, daemon: bool = True, name: str | None = None, **kwargs) -> threading.Thread:
    """Un hilo que sigue trabajando para el mismo usuario. No lo arranca."""
    ctx = contextvars.copy_context()
    return threading.Thread(target=lambda: ctx.run(target, *args, **kwargs), daemon=daemon, name=name)


def carpeta(uid: int | None = None) -> Path:
    p = USUARIOS / str(uid if uid is not None else actual_id())
    p.mkdir(parents=True, exist_ok=True)
    return p


def ruta(*partes: str) -> Path:
    """Ruta dentro de la carpeta del usuario actual: ruta('cv', 'x.pdf')."""
    return carpeta().joinpath(*partes)


def archivo(rel: str | None) -> Path | None:
    """Convierte la ruta guardada de un documento en una ruta real.
    Acepta las de antes ('data/cv/x.pdf') y las nuevas, relativas a la carpeta del usuario ('cv/x.pdf')."""
    if not rel:
        return None
    rel = str(rel).replace("\\", "/")
    if rel.startswith("data/"):
        rel = rel[len("data/"):]
    return carpeta() / rel


def relativa(p: Path) -> str:
    """Ruta para guardar en el perfil o en cvs.json: relativa a la carpeta del usuario."""
    return p.resolve().relative_to(carpeta().resolve()).as_posix()


def por_usuario(d: dict, crear=dict):
    """Para estados en memoria (ventanas abiertas, jornada en vivo...): la parte del usuario actual."""
    uid = actual_id()
    if uid not in d:
        d[uid] = crear()
    return d[uid]


class PorHilo(threading.local):
    """Diccionario que cada hilo ve por separado: lo que se está llenando en un formulario (vacante, pregunta)
    no se cruza si dos usuarios postulan al mismo tiempo."""

    def __init__(self, **inicial):
        self.d = dict(inicial)

    def get(self, k, default=None):
        return self.d.get(k, default)

    def __getitem__(self, k):
        return self.d[k]

    def __setitem__(self, k, v):
        self.d[k] = v

    def update(self, **kw):
        self.d.update(kw)


# ---------- Ajustes de la cuenta (correos que usa el programa) ----------
def _ajustes_archivo() -> Path:
    return ruta("ajustes.json")


def ajustes() -> dict:
    try:
        return json.loads(_ajustes_archivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guardar_ajustes(cambios: dict) -> dict:
    a = ajustes()
    a.update(cambios)
    _ajustes_archivo().write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
    return a


def _correo_cuenta() -> str:
    from app import auth
    u = auth.usuario_por_id(actual_id())
    return u.correo if u else ""


def gmail_address() -> str:
    return ajustes().get("gmail_address") or _correo_cuenta()


def outlook_address() -> str:
    return ajustes().get("outlook_address") or ""


def portal_email() -> str:
    """Correo con el que se postula en LinkedIn y portales."""
    return ajustes().get("portal_email") or _correo_cuenta()


# ---------- Dueño de los datos previos ----------
def dueno_id() -> int | None:
    """Usuario que recibió los datos de antes de las cuentas (hasta la fase 3, el reloj trabaja para él)."""
    if not USUARIOS.exists():
        return None
    for p in sorted(USUARIOS.iterdir(), key=lambda x: int(x.name) if x.name.isdigit() else 1 << 30):
        if p.is_dir() and p.name.isdigit() and (p / MARCA_DUENO).exists():
            return int(p.name)
    return None


def es_dueno(uid: int | None = None) -> bool:
    return (carpeta(uid) / MARCA_DUENO).exists()


# ---------- Carpeta nueva y migración ----------
# Lo que es de cada persona y antes estaba suelto en data/
PERSONALES = ["practicas.db", "profile.yaml", "perfil_editado.json", "piloto.json", "jornada.json", "conexiones.json",
              "redes.json", "cvs.json", "publicaciones_vistas.json", "secretos.json", "cv", "sessions", "docs"]
LOGS_PERSONALES = ["capturas", "ensayos", "respuestas_ia.jsonl"]


def preparar(uid: int) -> Path:
    """Deja lista la carpeta de un usuario nuevo: perfil en blanco desde la plantilla."""
    c = carpeta(uid)
    perfil = c / "profile.yaml"
    if not perfil.exists():
        shutil.copyfile(PLANTILLA_PERFIL, perfil)
    (c / "cv").mkdir(exist_ok=True)
    piloto = c / "piloto.json"
    if not piloto.exists():          # que no postule solo hasta que la persona revise su perfil y lo encienda
        piloto.write_text(json.dumps({"activo": False}), encoding="utf-8")
    return c


def hay_datos_previos() -> bool:
    return any((DATA / n).exists() for n in PERSONALES) or any((DATA / "logs" / n).exists() for n in LOGS_PERSONALES)


def _respaldar() -> Path:
    """Copia de seguridad de lo importante antes de mover nada (sin los perfiles de Chrome, que pesan GB)."""
    dest = DATA / f"respaldo-{datetime.now():%Y%m%d-%H%M%S}"
    dest.mkdir(parents=True)
    db = DATA / "practicas.db"
    if db.exists():
        src, dst = sqlite3.connect(db), sqlite3.connect(dest / "practicas.db")
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
    for nombre in PERSONALES:
        p = DATA / nombre
        if nombre in ("practicas.db", "sessions") or not p.exists():
            continue
        (shutil.copytree if p.is_dir() else shutil.copy2)(p, dest / nombre)
    return dest


def _mover(src: Path, dst: Path, fallos: list[str]) -> None:
    if not src.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        if src.is_dir() and dst.exists():
            for hijo in list(src.iterdir()):
                _mover(hijo, dst / hijo.name, fallos)
            try:
                src.rmdir()
            except OSError:
                pass
            return
        shutil.move(str(src), str(dst))
    except (OSError, shutil.Error) as e:
        fallos.append(f"{src.relative_to(DATA)}: {e}")


def migrar_datos_previos(uid: int) -> dict:
    """Mueve los datos que había en data/ a data/usuarios/<uid>/ (una sola vez, con respaldo antes).
    Lo que no se pueda mover (p. ej. un Chrome abierto que bloquea su carpeta) queda anotado y se reintenta
    en el próximo arranque."""
    c = carpeta(uid)
    respaldo = None
    if (DATA / "practicas.db").exists() and not (c / "practicas.db").exists():
        respaldo = _respaldar()
    fallos: list[str] = []
    for nombre in PERSONALES:
        _mover(DATA / nombre, c / nombre, fallos)
    for nombre in LOGS_PERSONALES:
        _mover(DATA / "logs" / nombre, c / "logs" / nombre, fallos)
    _ajustes_previos(c)
    (c / MARCA_DUENO).write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    (c / "cv").mkdir(exist_ok=True)
    r = {"usuario": uid, "respaldo": str(respaldo) if respaldo else None, "pendientes": fallos}
    (log.warning if fallos else log.info)("Migración de datos previos: %s", r)
    return r


def _ajustes_previos(c: Path) -> None:
    """Los correos que antes estaban escritos en config.py pasan a los ajustes del dueño."""
    f = c / "ajustes.json"
    if f.exists():
        return
    from app.config import get_settings
    s = get_settings()
    f.write_text(json.dumps({"gmail_address": s.gmail_address, "outlook_address": s.outlook_address,
                             "portal_email": s.portal_email}, ensure_ascii=False, indent=2), encoding="utf-8")


def al_arrancar() -> None:
    """Al iniciar el servidor: si ya hay dueño y quedó algo suelto en data/, terminar de moverlo."""
    uid = dueno_id()
    if uid is None:
        from app import auth
        if hay_datos_previos() and auth.hay_usuarios():
            uid = min(u.id for u in auth.usuarios() if u.rol == "admin")
    if uid is not None and hay_datos_previos():
        migrar_datos_previos(uid)


def dominio_universidad() -> str:
    """Dominio del correo de la universidad del usuario ('universidad.edu.co'), del perfil o de su Outlook."""
    try:
        from app import profile
        per = profile.load_profile().get("personal") or {}
        correo = per.get("correo_institucional") or outlook_address()
    except Exception:  # noqa: BLE001
        correo = outlook_address()
    return correo.split("@")[-1].lower() if correo and "@" in correo else ""


def llave_baul(uid: int | None = None) -> str:
    """Llave al azar de la carpeta del usuario (se crea la primera vez). La usa el baúl en el nombre de cada secreto."""
    import secrets as _s
    f = carpeta(uid if uid is not None else actual_id()) / ".llave_baul"
    try:
        v = f.read_text(encoding="utf-8").strip()
        if v:
            return v
    except FileNotFoundError:
        pass
    f.parent.mkdir(parents=True, exist_ok=True)
    v = _s.token_hex(6)
    try:
        with open(f, "x", encoding="utf-8") as h:     # si otro hilo la creó primero, se usa la suya
            h.write(v)
    except FileExistsError:
        return f.read_text(encoding="utf-8").strip()
    return v
