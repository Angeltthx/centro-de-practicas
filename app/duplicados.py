"""Reconoce la misma vacante publicada en varios portales (misma empresa + cargo parecido).

No bloquea nada: postularse a la misma oferta por varios portales está bien. Solo sirve para mostrar
en qué portales ya te postulaste a cada una.
"""
import re
import time
import unicodedata

from sqlmodel import Session, select

from app.models import Application, Job

PORTAL_TXT = {
    "linkedin": "LinkedIn", "alerta_linkedin": "LinkedIn", "computrabajo": "Computrabajo", "elempleo": "elempleo",
    "magneto": "Magneto", "pandape": "Pandapé", "greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby",
    "correo": "Por correo", "manual": "A mano", "universia": "Universia", "workday": "Workday",
}
_LEGAL = {"s", "a", "sa", "sas", "ltda", "s.a", "s.a.s", "colombia", "co", "inc", "llc", "group", "grupo", "bic",
          "the", "de", "del", "y", "cia", "compania", "sucursal", "secure", "solutions", "services", "servicios"}
_TITULO_STOP = {"de", "la", "el", "en", "y", "o", "a", "para", "del", "los", "las", "con", "un", "una", "e",
                "practicante", "practicantes", "practica", "practicas", "pasante", "pasantia", "aprendiz", "estudiante",
                "estudiantes", "universitario", "universitaria", "universitarios", "etapa", "productiva", "lectiva",
                "carreras", "afines", "carrera", "ultimo", "semestre", "bogota", "intern", "internship", "trainee",
                "junior", "jr", "area", "profesional", "practico", "sena", "2026", "2027", "i", "ii"}


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def empresa_clave(nombre: str) -> set[str]:
    return {w for w in _norm(nombre).split() if w not in _LEGAL and len(w) > 1}


def titulo_clave(titulo: str) -> set[str]:
    # raíz corta para que "seguridad"/"seguridades" o "informacion"/"informatica" no separen
    return {w[:7] for w in _norm(titulo).split() if w not in _TITULO_STOP and len(w) > 2}


_GENERICAS = {"banco", "universidad", "fundacion", "corporacion", "asociacion", "empresa", "compania", "institucion",
              "clinica", "hospital", "seguros", "consultores", "consulting", "tecnologia", "tecnologias", "colombiana",
              "nacional", "internacional", "industrias", "inversiones", "bank", "technologies", "technology", "digital"}


def misma_empresa(a: set[str], b: set[str]) -> bool:
    if not a or not b or "confidencial" in a | b:
        return False
    a, b = (a - _GENERICAS) or a, (b - _GENERICAS) or b
    return len(a & b) / min(len(a), len(b)) >= 0.5


def mismo_cargo(a: set[str], b: set[str]) -> bool:
    if not a or not b:
        return False
    inter = len(a & b)
    return inter / len(a | b) >= 0.6 or (inter >= 2 and inter == min(len(a), len(b)))


def portal_txt(p: str | None) -> str:
    return PORTAL_TXT.get((p or "").lower(), (p or "").capitalize() or "Otro")


_CACHES: dict[int, dict] = {}     # por usuario


def _c() -> dict:
    from app import usuario
    return usuario.por_usuario(_CACHES, lambda: {"t": 0.0, "v": []})


def huellas(session: Session | None = None) -> list[dict]:
    """Todas tus postulaciones (registradas o vacantes que el portal ya marcaba como postuladas)."""
    _cache = _c()
    if time.time() - _cache["t"] < 20:
        return _cache["v"]
    from app.db import engine
    own = session is None
    s = session or Session(engine())
    try:
        apps = s.exec(select(Application)).all()
        con_app = {a.job_id for a in apps if a.job_id}
        out = [{"app_id": a.id, "job_id": a.job_id, "portal": portal_txt(a.portal), "status": a.status.value
                if hasattr(a.status, "value") else a.status, "fecha": (a.applied_at or a.last_update_at).isoformat()
                if (a.applied_at or a.last_update_at) else None, "url": a.portal_url,
                "emp": empresa_clave(a.company_name), "car": titulo_clave(a.title)} for a in apps]
        for j in s.exec(select(Job).where(Job.queue_state == "enviada")).all():
            if j.id not in con_app:
                out.append({"app_id": None, "job_id": j.id, "portal": portal_txt(j.source), "status": "enviada",
                            "fecha": j.found_at.isoformat() if j.found_at else None, "url": j.url,
                            "emp": empresa_clave(j.company_name or ""), "car": titulo_clave(j.title or "")})
    finally:
        if own:
            s.close()
    _cache.update(t=time.time(), v=out)
    return out


def olvidar() -> None:
    _c()["t"] = 0.0


def mismas(empresa: str, titulo: str, excluir_app: int | None = None, excluir_job: int | None = None,
           session: Session | None = None) -> list[dict]:
    """Postulaciones tuyas a la misma vacante (en cualquier portal)."""
    e, c = empresa_clave(empresa), titulo_clave(titulo)
    res, vistos = [], set()
    for h in huellas(session):
        if (excluir_app and h["app_id"] == excluir_app) or (excluir_job and h["job_id"] == excluir_job):
            continue
        if misma_empresa(e, h["emp"]) and mismo_cargo(c, h["car"]):
            k = (h["portal"], h["app_id"] or f"j{h['job_id']}")
            if k not in vistos:
                vistos.add(k)
                res.append({k2: h[k2] for k2 in ("app_id", "job_id", "portal", "status", "fecha", "url")})
    return sorted(res, key=lambda x: x["fecha"] or "")
