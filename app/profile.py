"""Carga el perfil estandarizado y responde preguntas solo con datos confirmados."""
import json
import threading
from pathlib import Path
from typing import Any

import yaml

from app import usuario


class PendingValue(Exception):
    """El dato existe en el perfil pero el usuario no lo ha confirmado."""


def ruta_perfil() -> Path:
    """data/usuarios/<id>/profile.yaml (si es una cuenta nueva, se crea desde la plantilla en blanco)."""
    p = usuario.ruta("profile.yaml")
    if not p.exists():
        usuario.preparar(usuario.actual_id())
    return p


def ruta_editado() -> Path:
    return usuario.ruta("perfil_editado.json")

# Datos pendientes que se resuelven subiendo un documento: pendiente -> documento
DOC_PENDIENTE = {"certificado_notas_pdf": "certificado_notas", "cv_pdf": "cv"}


def _cambios() -> dict[str, Any]:
    try:
        return json.loads(ruta_editado().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _set(root: Any, path: str, value: Any) -> None:
    parts = path.split(".")
    node = root
    for i, part in enumerate(parts[:-1]):
        nxt_is_idx = parts[i + 1].isdigit()
        if isinstance(node, list):
            while len(node) <= int(part):          # experiencia.0.empresa en una lista vacía: crea el elemento
                node.append({})
            node = node[int(part)]
            continue
        if part not in node or node[part] is None:
            node[part] = [] if nxt_is_idx else {}
        node = node[part]
    last = parts[-1]
    if isinstance(node, list):
        idx = int(last)
        while len(node) <= idx:
            node.append({})
        node[idx] = value
    else:
        node[last] = value


_cache: dict[int, dict[str, Any]] = {}
_cache_lock = threading.Lock()


def load_profile() -> dict[str, Any]:
    """Perfil del usuario actual (profile.yaml + lo editado desde el panel). Se guarda en memoria por usuario."""
    uid = usuario.actual_id()
    with _cache_lock:
        if uid in _cache:
            return _cache[uid]
    with open(ruta_perfil(), encoding="utf-8") as f:
        p = yaml.safe_load(f) or {}
    for path, value in _cambios().items():
        try:
            _set(p, path, value)
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    with _cache_lock:
        _cache[uid] = p
    return p


def _olvidar_cache(uid: int | None = None) -> None:
    with _cache_lock:
        if uid is None:
            _cache.clear()
        else:
            _cache.pop(uid, None)



def save_changes(cambios: dict[str, Any]) -> dict[str, Any]:
    """Guarda cambios hechos desde el panel ({'personal.telefono': '...'}) y quita de pendientes lo que se llenó."""
    actual = _cambios()
    actual.update(cambios)
    pend = list(load_profile().get("pendientes") or [])
    llenos = {k.split(".")[-1] for k, v in cambios.items() if v not in (None, "", [])}
    nuevo = [x for x in pend if x not in llenos and DOC_PENDIENTE.get(x) not in llenos]
    if nuevo != pend:
        actual["pendientes"] = nuevo
    ruta_editado().write_text(json.dumps(actual, ensure_ascii=False, indent=2), encoding="utf-8")
    return reload_profile()


def reload_profile() -> dict[str, Any]:
    _olvidar_cache(usuario.actual_id())
    return load_profile()


def get(path: str) -> Any:
    """get('personal.telefono'). Lanza PendingValue si el valor es null o está pendiente."""
    p = load_profile()
    node: Any = p
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(path)
        node = node[part]
    leaf = path.split(".")[-1]
    if node is None or leaf in (p.get("pendientes") or []):
        raise PendingValue(path)
    return node


def pending() -> list[str]:
    return list(load_profile().get("pendientes") or [])


# ---------- Quién es (para cartas, respuestas e instrucciones a la IA) ----------
def _nombre_cuenta() -> str:
    from app import auth
    u = auth.usuario_por_id(usuario.actual_id())
    return u.nombre if u else ""


def nombre_completo() -> str:
    per = load_profile().get("personal") or {}
    return (per.get("nombre_completo") or " ".join(x for x in (per.get("nombres"), per.get("apellidos")) if x)
            or _nombre_cuenta()).strip()


def nombre_pila() -> str:
    per = load_profile().get("personal") or {}
    base = per.get("nombres") or per.get("nombre_completo") or _nombre_cuenta() or "la persona"
    return base.split()[0]


def presentacion(clave: str, default: Any = None) -> Any:
    """Sección 'presentacion' del perfil: frase_valor, guia_carta, cartas_fuertes, motivos_area."""
    v = (load_profile().get("presentacion") or {}).get(clave)
    return v if v not in (None, "", [], {}) else default


def con_nombre(texto: str) -> str:
    """Las instrucciones para la IA dicen {N} donde va el nombre de pila del usuario."""
    return texto.replace("{N}", nombre_pila())
