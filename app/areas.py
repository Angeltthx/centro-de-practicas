"""Área de una vacante o correo (ciberseguridad, desarrollo, datos e IA, cloud, soporte TI) para etiquetarlos."""
import re
import unicodedata
from functools import lru_cache

AREAS = {
    "ciberseguridad": ["ciberseguridad", "seguridad informatica", "seguridad de la informacion", "seguridad digital",
                       "cybersecurity", "security", "soc", "siem", "pentest", "pentesting", "vulnerabilidad",
                       "vulnerabilidades", "ciso", "iam", "blue team", "red team", "hacking", "firewall", "iso 27001",
                       "ethical hacking", "forense", "ciberataque"],
    "desarrollo": ["desarrollo de software", "desarrollador", "developer", "software", "backend", "back end",
                   "frontend", "front end", "full stack", "fullstack", "programacion", "programador", "java", "spring",
                   "javascript", "typescript", "react", "node", ".net", "c#", "php", "qa", "testing", "pruebas de software",
                   "aplicaciones", "web", "mobile", "android", "ios"],
    "datos_ia": ["datos", "data", "analisis de datos", "analista de datos", "analytics", "business intelligence", "bi",
                 "power bi", "tableau", "ciencia de datos", "data science", "machine learning", "inteligencia artificial",
                 "ia", "ai", "llm", "estadistica", "etl", "big data", "product data"],
    "cloud": ["cloud", "nube", "aws", "azure", "gcp", "google cloud", "devops", "sre", "infraestructura", "kubernetes",
              "docker", "linux", "servidores"],
    "soporte": ["soporte", "mesa de ayuda", "help desk", "helpdesk", "service desk", "soporte tecnico",
                "redes", "telecomunicaciones", "hardware", "sistemas de informacion"],
}


def _n(s: str) -> str:
    return unicodedata.normalize("NFKD", (s or "").lower()).encode("ascii", "ignore").decode()


@lru_cache(maxsize=4096)
def _patrones(area: str) -> list[re.Pattern]:
    return [re.compile(r"(?<![a-z0-9])" + re.escape(_n(w)) + r"(?![a-z0-9])") for w in AREAS[area]]


def area_of(titulo: str, cuerpo: str = "") -> str | None:
    """El área con más coincidencias (el título pesa el triple). None si no hay ninguna clara."""
    t, c = _n(titulo), _n(cuerpo)[:6000]
    mejor, puntos = None, 0
    for a in AREAS:
        n = sum(3 * len(p.findall(t)) + len(p.findall(c)) for p in _patrones(a))
        if n > puntos:
            mejor, puntos = a, n
    return mejor if puntos >= 2 else None
