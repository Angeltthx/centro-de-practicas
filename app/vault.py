"""Baúl de credenciales: Administrador de credenciales de Windows vía keyring.
Nada de contraseñas en archivos ni en la base de datos.

Cada secreto queda a nombre de su usuario y de la llave de su carpeta ("u3.9f2c41ab07d3:gmail_app_password"),
así dos cuentas nunca comparten claves, ni siquiera si un id se repite.
Los secretos de antes de las cuentas (sin prefijo) pasan solos al dueño de los datos previos la primera vez
que se leen.

En un servidor Linux sin llavero (VPS) se usa data/usuarios/<id>/secretos.json con permisos solo del dueño (600).
"""
import json
import os
import secrets
import string
import sys

import keyring

from app import usuario

SERVICE = "centro-practicas"


def _usar_archivo() -> bool:
    if sys.platform == "win32":
        return False
    try:
        from keyring.backends import fail
        return isinstance(keyring.get_keyring(), fail.Keyring)
    except Exception:  # noqa: BLE001
        return True


def _archivo():
    return usuario.ruta("secretos.json")


def _leer() -> dict:
    try:
        return json.loads(_archivo().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _escribir(d: dict) -> None:
    f = _archivo()
    f.write_text(json.dumps(d), encoding="utf-8")
    os.chmod(f, 0o600)


def _clave(name: str) -> str:
    # la llave al azar de la carpeta del usuario va en el nombre: si central.db se rehace y un id se repite,
    # la cuenta nueva no hereda los secretos de la vieja
    return f"u{usuario.actual_id()}.{usuario.llave_baul()}:{name}"


def set_secret(name: str, value: str) -> None:
    if _usar_archivo():
        d = _leer()
        d[name] = value
        _escribir(d)
        return
    keyring.set_password(SERVICE, _clave(name), value)


def get_secret(name: str) -> str | None:
    if _usar_archivo():
        return _leer().get(name)
    v = keyring.get_password(SERVICE, _clave(name))
    if v is None and usuario.es_dueno():
        v = keyring.get_password(SERVICE, name)        # secreto de antes de las cuentas: pasarlo a su dueño
        if v is not None:
            keyring.set_password(SERVICE, _clave(name), v)
    return v


def delete_secret(name: str) -> None:
    if _usar_archivo():
        d = _leer()
        d.pop(name, None)
        _escribir(d)
        return
    nombres = [_clave(name)] + ([name] if usuario.es_dueno() else [])
    for n in nombres:
        try:
            keyring.delete_password(SERVICE, n)
        except keyring.errors.PasswordDeleteError:
            pass


def generate_password(length: int = 18) -> str:
    """Cumple las políticas típicas de los ATS: mayúscula, minúscula, número y símbolo."""
    alphabet = string.ascii_letters + string.digits + "!@#$%*?"
    while True:
        pwd = "".join(secrets.choice(alphabet) for _ in range(length))
        if (any(c.islower() for c in pwd) and any(c.isupper() for c in pwd)
                and any(c.isdigit() for c in pwd) and any(c in "!@#$%*?" for c in pwd)):
            return pwd
