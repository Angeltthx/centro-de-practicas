"""Respaldo diario de los datos de todas las cuentas (data/respaldos/AAAA-MM-DD/). Guarda los últimos 7.

Entra: central.db, admin.json y, por cada usuario, su base, su perfil, sus ajustes, sus hojas de vida y documentos
y la llave de su baúl. No entran los perfiles de navegador (sessions/: pesan GB y se recuperan iniciando sesión otra
vez), ni las capturas ni los ensayos."""
import logging
import shutil
import sqlite3
from datetime import date
from pathlib import Path

from app.config import DATA

log = logging.getLogger(__name__)
GUARDAR = 7
FUERA = {"sessions", "capturas", "ensayos", "logs", "__pycache__"}


def _copiar_sqlite(origen: Path, destino: Path) -> None:
    """Copia consistente aunque la base esté en uso (API de respaldo de SQLite, no copiar el archivo a pelo)."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{origen}?mode=ro", uri=True)
    dst = sqlite3.connect(destino)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _copiar_carpeta(origen: Path, destino: Path) -> None:
    for f in origen.iterdir():
        if f.name in FUERA or f.name.endswith(("-journal", "-wal", "-shm")):
            continue
        d = destino / f.name
        if f.is_dir():
            _copiar_carpeta(f, d)
        elif f.suffix == ".db":
            _copiar_sqlite(f, d)
        else:
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, d)


def crear(dia: date | None = None) -> Path:
    raiz = DATA / "respaldos"
    destino = raiz / (dia or date.today()).isoformat()
    tmp = destino.with_name(destino.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    if (DATA / "central.db").exists():
        _copiar_sqlite(DATA / "central.db", tmp / "central.db")
    if (DATA / "admin.json").exists():
        shutil.copy2(DATA / "admin.json", tmp / "admin.json")
    if (DATA / "usuarios").exists():
        for carpeta in sorted((DATA / "usuarios").iterdir()):
            if carpeta.is_dir():
                _copiar_carpeta(carpeta, tmp / "usuarios" / carpeta.name)
    shutil.rmtree(destino, ignore_errors=True)
    tmp.rename(destino)                       # el respaldo del día aparece completo o no aparece
    viejos = sorted(p for p in raiz.iterdir() if p.is_dir() and not p.name.endswith(".tmp"))[:-GUARDAR]
    for p in viejos:
        shutil.rmtree(p, ignore_errors=True)
    log.info("Respaldo listo en %s", destino)
    return destino


def tarea() -> None:
    try:
        crear()
    except Exception:  # noqa: BLE001
        log.exception("Falló el respaldo diario")
