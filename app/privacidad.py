"""Candado de privacidad: el repositorio es público, así que ningún dato de ningún usuario puede llegar a GitHub.

Compara lo que se va a subir con los datos reales de todas las cuentas de data/ (nombre, celular, documento, correos, dirección,
empresas, personas y contactos). Dice en qué archivo y qué clase de dato, nunca el dato. Corre solo antes de cada commit
(.githooks/pre-commit) y a mano:
    python -m app.privacidad            lo que está listo para el commit
    python -m app.privacidad historial  todos los commits de la rama, con el correo de sus autores
Se activa una vez por copia del repositorio: git config core.hooksPath .githooks"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
import unicodedata
from pathlib import Path

import yaml

from app.config import DATA, ROOT

# campos del perfil que identifican a alguien; los demás (ciudad, carrera, nivel de inglés…) son comunes
PERSONALES = ("nombre_completo", "nombres", "apellidos", "segundo_apellido", "telefono", "correo_personal", "correo_institucional", "correo_postulaciones",
              "linkedin", "codigo_postal", "numero_documento", "fecha_nacimiento", "direccion")
CORREO = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _plano(t) -> str:
    return re.sub(r"[\u0300-\u036f]", "", unicodedata.normalize("NFD", str(t).lower()))


def _filas(db: Path, sql: str) -> list:
    if not db.exists():
        return []
    c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        return c.execute(sql).fetchall()
    except sqlite3.Error:
        return []                                  # base de otra versión, sin esa tabla
    finally:
        c.close()


def datos(base: Path = DATA) -> dict[str, str]:
    """dato -> de qué clase es, de todas las cuentas."""
    out: dict[str, str] = {}

    def poner(v, clase: str, largo: int = 6) -> None:
        v = _plano(v or "").strip()
        if len(v) >= largo:
            out.setdefault(v, clase)

    for u in sorted((base / "usuarios").glob("*/")):
        perfiles = []
        for f, leer in (("profile.yaml", yaml.safe_load), ("perfil_editado.json", json.loads)):
            try:
                perfiles.append(leer((u / f).read_text("utf8")) or {})
            except (OSError, ValueError, yaml.YAMLError):
                pass
        for p in perfiles:
            per = p.get("personal") if isinstance(p.get("personal"), dict) else {}
            for k in PERSONALES:
                poner(per.get(k), k, 5)
            for e in p.get("experiencia") or []:
                poner(e.get("empresa") if isinstance(e, dict) else None, "empresa donde trabajó")
            pg = p.get("proyecto_grado") if isinstance(p.get("proyecto_grado"), dict) else {}
            for k in ("companero", "director"):
                poner(pg.get(k), "persona de su proyecto")
        try:
            for v in json.loads((u / "ajustes.json").read_text("utf8")).values():
                if CORREO.fullmatch(str(v)):
                    poner(v, "correo")
        except (OSError, ValueError, AttributeError):
            pass
        db = u / "practicas.db"
        for (url,) in _filas(db, "select portal_url from application where portal_url like 'mailto:%'"):
            for c in CORREO.findall(url):
                poner(c, "correo de un contacto")
        for (rem,) in _filas(db, "select distinct sender from email where coalesce(is_noreply, 0) = 0"):
            if not re.match(r"(no|info|jobs?|news|talent|selecc|contac|soporte|support|notif|alert|hello|hola)", _plano(rem or "")):
                poner(rem, "correo de un contacto")
        for (nombre,) in _filas(db, "select nombre from persona where grupo != 'empresa'"):
            if len(str(nombre).split()) > 1:
                poner(nombre, "persona sugerida")
    for nombre, correo in _filas(base / "central.db", "select nombre, correo from usuario"):
        poner(correo, "correo de una cuenta")
        if len(str(nombre).split()) > 1:
            poner(nombre, "nombre de una cuenta")
    if base == DATA:
        poner(Path.home().name, "carpeta de este computador", 4)
    return out


def _patron(v: str) -> str:
    """Un número se reconoce aunque cambien los espacios, puntos o el indicativo."""
    n = re.sub(r"\D", "", v)
    if len(n) >= 7 and not re.search(r"[a-z]", v):
        return r"(?<!\d)(?:57[ .-]*)?" + r"[ .()-]*".join(n[-10:]) + r"(?!\d)"
    return r"(?<!\w)" + re.escape(v) + r"(?!\w)"


def buscar(texto: str, privados: dict[str, str]) -> set[str]:
    """Clases de dato privado que aparecen en el texto."""
    t = _plano(texto)
    return {c for v, c in privados.items() if (v in t or not re.search(r"[a-z]", v)) and re.search(_patron(v), t)}


def _git(*a) -> bytes:
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, check=True).stdout


def revisar(historial: str = "") -> list[str]:
    priv = datos()
    if historial:
        objetos = {}
        for x in _git("rev-list", "--objects", historial).decode("utf8").splitlines():
            h, _, ruta = x.partition(" ")
            if ruta:
                objetos[h] = ruta
        textos = [(f"{r} ({h[:7]})", _git("cat-file", "blob", h)) for h, r in objetos.items()
                  if _git("cat-file", "-t", h).strip() == b"blob"]
        textos.append(("mensajes y autores de los commits", _git("log", historial, "--format=%an <%ae> %cn <%ce>%n%B")))
    else:
        rutas = [r for r in _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode("utf8").split("\0") if r]
        textos = [(r, _git("show", f":{r}")) for r in rutas]
        textos.append(("el autor del commit", _git("var", "GIT_AUTHOR_IDENT")))
    out = []
    for donde, b in textos:
        clases = buscar(donde + "\n" + b.decode("utf8", "ignore"), priv) if b"\0" not in b[:4000] else buscar(donde, priv)
        if clases:
            out.append(f"{donde}: {', '.join(sorted(clases))}")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    malos = revisar((sys.argv[2:] or ["HEAD"])[0] if "historial" in sys.argv else "")
    if malos:
        print("No se puede subir: hay datos personales.\n  " + "\n  ".join(malos))
        sys.exit(1)
    print("Sin datos personales")
