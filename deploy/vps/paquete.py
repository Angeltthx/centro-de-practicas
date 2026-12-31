"""Arma centro.tgz para subir al VPS de prueba (se corre en el PC del usuario).

Lleva el código y lo justo de data/ para postular: perfil, hojas de vida, respuestas y vacantes (copia de la base).
NO lleva las sesiones de los portales (en el servidor se inicia sesión de nuevo: eso es lo que se prueba) ni los
registros. De los secretos solo va la clave de DeepSeek, en data/secretos.json con permisos 600 en el servidor.

    .venv\\Scripts\\python -m deploy.vps.paquete <carpeta_salida>
"""
import json
import shutil
import sqlite3
import sys
import tarfile
from pathlib import Path

from app import usuario, vault
from app.config import DATA, ROOT

DATOS = ["profile.yaml", "perfil_editado.json", "cvs.json", "piloto.json", "ajustes.json", "cv"]   # del dueño
# En el paquete van sueltos en data/, como antes de las cuentas: en el servidor, la primera cuenta que se cree
# (o deploy.vps.prueba) los recibe con usuario.migrar_datos_previos.


def armar(salida: Path) -> Path:
    from app.tasks import uid_reloj
    uid = uid_reloj()
    if uid is None:
        raise SystemExit("Primero crea tu cuenta en el panel (los datos pasan a tu carpeta).")
    with usuario.como(uid):
        return _armar(salida, usuario.carpeta(uid))


def _armar(salida: Path, mios: Path) -> Path:
    stage = salida / "centro"
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "data" / "logs").mkdir(parents=True)
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    for d in ("app", "web", "deploy"):
        shutil.copytree(ROOT / d, stage / d, ignore=ign)
    shutil.copy2(ROOT / "requirements.txt", stage)
    shutil.copy2(DATA / "targets.yaml", stage / "data" / "targets.yaml")
    for n in DATOS:
        src = mios / n
        if src.is_dir():
            shutil.copytree(src, stage / "data" / n)
        elif src.exists():
            shutil.copy2(src, stage / "data" / n)
    a, b = sqlite3.connect(mios / "practicas.db"), sqlite3.connect(stage / "data" / "practicas.db")
    try:
        a.backup(b)                                    # copia consistente aunque el servidor local esté corriendo
    finally:
        a.close()
        b.close()
    clave = vault.get_secret("deepseek_api_key")
    if clave:
        (stage / "data" / "secretos.json").write_text(json.dumps({"deepseek_api_key": clave}), encoding="utf-8")
    tgz = salida / "centro.tgz"
    with tarfile.open(tgz, "w:gz") as t:
        for p in stage.iterdir():
            t.add(p, arcname=p.name)
    shutil.rmtree(stage)                               # no deja copias sueltas de los datos privados
    return tgz


if __name__ == "__main__":
    print(armar(Path(sys.argv[1] if len(sys.argv) > 1 else ".")))
