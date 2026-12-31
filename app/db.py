"""Base de datos de cada usuario: data/usuarios/<id>/practicas.db (una por persona, ver app/usuario.py).
Las cuentas y sesiones van aparte, en data/central.db (app/auth.py)."""
import threading
from collections.abc import Iterator

from sqlmodel import Session, SQLModel, create_engine

from app import models  # noqa: F401  (registra las tablas)
from app import usuario

_engines: dict[int, object] = {}
_lock = threading.Lock()


def engine():
    """Motor de la base del usuario actual (se crea y se prepara la primera vez)."""
    uid = usuario.actual_id()
    with _lock:
        eng = _engines.get(uid)
        if eng is None:
            ruta = usuario.carpeta(uid) / "practicas.db"
            eng = create_engine(f"sqlite:///{ruta.as_posix()}",
                                connect_args={"check_same_thread": False, "timeout": 30})
            _preparar(eng)
            _engines[uid] = eng
    return eng


def usar_engine(uid: int, eng) -> None:
    """Para pruebas: base en memoria para un usuario."""
    _preparar(eng)
    with _lock:
        _engines[uid] = eng


def olvidar(uid: int | None = None) -> None:
    with _lock:
        if uid is None:
            _engines.clear()
        else:
            _engines.pop(uid, None)


def _preparar(eng) -> None:
    from app import linkedin, notificaciones, personas, pruebas  # noqa: F401  (registran sus tablas)
    SQLModel.metadata.create_all(eng)
    _add_missing_columns(eng)


def init_db() -> None:
    """Deja lista la base del usuario actual."""
    engine()


def _add_missing_columns(eng) -> None:
    """Columnas nuevas en tablas que ya existían (SQLite no las agrega solo)."""
    from sqlalchemy import text
    nuevas = {"email": {"pinned": "BOOLEAN NOT NULL DEFAULT 0"}, "calendarevent": {"tipo": "VARCHAR"},
              "persona": {"grupo": "VARCHAR NOT NULL DEFAULT 'area'", "aviso": "VARCHAR"},
              "publicacion": {"fondo": "BOOLEAN NOT NULL DEFAULT 0", "idioma": "VARCHAR NOT NULL DEFAULT 'es'",
                              "articulo": "BOOLEAN NOT NULL DEFAULT 0", "imagen": "BOOLEAN NOT NULL DEFAULT 0", "otro": "VARCHAR"}}
    with eng.begin() as c:
        for tabla, cols in nuevas.items():
            tiene = {r[1] for r in c.execute(text(f"PRAGMA table_info({tabla})"))}
            for col, tipo in cols.items():
                if col not in tiene:
                    c.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {col} {tipo}"))


def get_session() -> Iterator[Session]:
    with Session(engine()) as s:
        yield s
