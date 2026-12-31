"""Cliente del modelo de lenguaje. DeepSeek usa la API compatible con OpenAI,
así que cambiar de proveedor después es cambiar base_url, modelo y clave."""
import json
from typing import Any

from openai import OpenAI

from app.config import get_settings

_clients: dict[tuple, OpenAI] = {}     # (usuario, clave) -> cliente: cada usuario usa su propia clave


class LLMNotConfigured(RuntimeError):
    pass


def uid_compartida() -> int | None:
    """Cuenta cuya clave se comparte: el dueño de los datos previos o, si no hay (servidor nuevo), el primer admin."""
    from app import auth, usuario
    return usuario.dueno_id() or next((u.id for u in auth.usuarios() if u.rol == "admin"), None)


def _clave_compartida() -> str | None:
    """La clave del dueño (la paga él) sirve para todas las cuentas que no tienen la suya."""
    from app import usuario, vault
    uid = uid_compartida()
    if uid is None:
        return None
    with usuario.como(uid):
        return vault.get_secret("deepseek_api_key")


def origen() -> tuple[str | None, str]:
    """(clave, de dónde sale): propia | compartida | env | ninguna."""
    from app import usuario, vault
    propia = vault.get_secret("deepseek_api_key")
    if propia:
        return propia, "propia"
    if usuario.hay_actual() and usuario.actual_id() != uid_compartida():
        c = _clave_compartida()
        if c:
            return c, "compartida"
    env = get_settings().deepseek_api_key
    return (env, "env") if env else (None, "ninguna")


def disponible() -> bool:
    return origen()[0] is not None


def client(contar: bool = True) -> OpenAI:
    """Cliente con la clave del usuario; si no tiene, la compartida del dueño, con límite diario por usuario."""
    from app import cuotas, usuario
    key, de = origen()
    if not key:
        raise LLMNotConfigured("Falta la clave de DeepSeek: conéctala en Conexiones")
    if contar and de in ("compartida", "env") and usuario.hay_actual() and usuario.actual_id() != uid_compartida():
        if not cuotas.gastar_ia(usuario.actual_id()):
            raise LLMNotConfigured("Llegaste al límite diario de IA; mañana se renueva")
    k = (usuario.actual_id() if usuario.hay_actual() else 0, key)
    if k not in _clients:
        _clients[k] = OpenAI(api_key=key, base_url=get_settings().deepseek_base_url)
    return _clients[k]


def chat(system: str, user: str, temperature: float = 0.3) -> str:
    r = client().chat.completions.create(
        model=get_settings().deepseek_model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
    )
    return r.choices[0].message.content or ""


def chat_json(system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
    """Respuesta en JSON. El system debe mencionar la palabra 'json' (requisito de DeepSeek)."""
    r = client().chat.completions.create(
        model=get_settings().deepseek_model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
        response_format={"type": "json_object"},
    )
    return json.loads(r.choices[0].message.content or "{}")
