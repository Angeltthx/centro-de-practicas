"""Ajustes del administrador (data/admin.json) y uso diario de la IA por usuario.

La clave de DeepSeek del dueño se comparte con todos (decisión del usuario, 20 dic 2026); cada cuenta que la usa tiene un
límite de consultas por día. El dueño, y quien ponga su propia clave, no tienen límite."""
import json
import threading
from datetime import date

from app import usuario
from app.config import DATA

LIMITE_IA = 60                 # consultas a DeepSeek por día y por usuario, si el admin no pone otro
_lock = threading.Lock()


def _archivo():
    return DATA / "admin.json"


def ajustes() -> dict:
    try:
        return json.loads(_archivo().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def guardar(cambios: dict) -> dict:
    with _lock:
        d = ajustes()
        d.update(cambios)
        _archivo().parent.mkdir(parents=True, exist_ok=True)
        _archivo().write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        return d


def limite_ia(uid: int) -> int:
    d = ajustes()
    por = d.get("ia_por_usuario") or {}
    v = por.get(str(uid), d.get("ia_limite_diario", LIMITE_IA))
    return max(0, int(v))


def poner_limite_ia(uid: int, n: int | None) -> None:
    d = ajustes()
    por = dict(d.get("ia_por_usuario") or {})
    if n is None:
        por.pop(str(uid), None)
    else:
        por[str(uid)] = max(0, int(n))
    guardar({"ia_por_usuario": por})


def _uso_archivo(uid: int):
    return usuario.carpeta(uid) / "uso_ia.json"


def uso_ia(uid: int) -> int:
    try:
        d = json.loads(_uso_archivo(uid).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return 0
    return int(d.get("n", 0)) if d.get("fecha") == date.today().isoformat() else 0


def gastar_ia(uid: int) -> bool:
    """Suma una consulta si queda cupo hoy. False = llegó al límite."""
    with _lock:
        n = uso_ia(uid)
        if n >= limite_ia(uid):
            return False
        f = _uso_archivo(uid)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"fecha": date.today().isoformat(), "n": n + 1}), encoding="utf-8")
        return True
