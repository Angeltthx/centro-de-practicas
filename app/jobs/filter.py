"""Filtro duro y puntaje. Es tu contexto convertido en reglas.

filter_status: apta | descartada | por_verificar | confidencial"""
import re
import unicodedata
from datetime import datetime
from functools import lru_cache

import yaml

from app import profile
from app.config import DATA
from app.jobs.base import JobPosting


def _n(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s)


@lru_cache
def targets() -> dict:
    with open(DATA / "targets.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


INTERN_RE = re.compile(r"(practicante|practica|intern|internship|trainee|semillero|aprendiz|estudiante|"
                       r"pasante|pasantia|student|becario)")
EXP_RE = re.compile(r"(?:minimo|al menos|mas de|at least|minimum)?\s*(\d{1,2})\s*\+?\s*(?:anos|years?)\s*(?:de\s*)?(?:experiencia|experience)")
TITULO_RE = re.compile(r"(profesional graduado|titulo profesional|tarjeta profesional|ingeniero graduado|"
                       r"recien graduado obligatorio|bachelor'?s degree required|graduado en)")
# «técnico» solo cuenta como nivel de estudios («técnico o tecnólogo», «estudiante técnico»), no «soporte técnico»
SENA_RE = re.compile(r"(\bsena\b|tecnicos? (o|y|/) ?tecnologo|tecnologos?\b|(estudiante|nivel|formacion|titulo) (de |en )?tecnic|tecnico (en|profesional en) |etapa productiva)")
UNIV_RE = re.compile(r"(universitari|universidad|pregrado|ingenieria|university|undergraduate|carrera profesional|ultimos semestres|semestre|convenio tripart)")
SOLO_TECNICOS_RE = re.compile(r"(carrera profesional.{0,60}no sera considerad|no aplica(n)? (para )?(estudiantes )?universitari|"
                              r"(solo|unicamente|exclusivamente) (para )?(estudiantes )?(tecnic|tecnolog))")
NORTE_RE = re.compile(r"\b(norte|usaquen|chapinero|cedritos|chico|santa barbara|calle 1[0-9]{2}|calle 9[0-9]|"
                      r"calle 8[0-9]|calle 7[2-9]|unicentro|andino|zona t|santa bibiana|country|toberin|suba|colina|"
                      r"mazuren|niza|pepe sierra|autopista norte)\b")
HIBRIDO_RE = re.compile(r"\b(hibrid[oa]|hybrid)\b")
PAGO_RE = re.compile(r"(pago por postular|costo de inscripcion|valor de la inscripcion|(?<!no )debes pagar|(?<!no debes )consignar)")
LOC_OK = re.compile(r"(bogota|remoto|remote|cundinamarca)")      # «Colombia» o «híbrido» solos no salvan a otra ciudad
LOC_OTHER = re.compile(r"(medellin|cali|barranquilla|bucaramanga|cartagena|pereira|manizales|cucuta|ibague|"
                       r"mosquera|funza|madrid|facatativa|sabaneta|itagui|envigado|bello|rionegro|tocancipa|cajica|tunja)")
# Departamentos: así cae cualquier municipio («Floridablanca, Santander») sin listarlos todos. Solo se miran en la
# ubicación, nunca en el cargo («Practicante Banco Santander»).
DEPTO_RE = re.compile(r"\b(antioquia|atlantico|bolivar|boyaca|caldas|caqueta|casanare|cauca|cesar|choco|cordoba|huila|"
                      r"la guajira|magdalena|meta|narino|norte de santander|putumayo|quindio|risaralda|san andres|santander|"
                      r"sucre|tolima|valle del cauca|arauca|amazonas)\b")
SENIOR_RE = re.compile(r"\b(senior|sr\.?|lead|lider|gerente|manager|director|jefe|coordinador|especialista)\b")
IT_RE = re.compile(r"(sistemas|software|informatica|computacion|tecnologia|\bti\b|\bit\b|desarroll|developer|engineer|"
                   r"programacion|programador|programming|seguridad de la informacion|ciberseguridad|cyber|security|\bsoc\b|cloud|devops|infraestructura|"
                   r"redes|datacenter|datos|data|\bia\b|\bai\b|inteligencia artificial|backend|frontend|qa\b|soporte ti)")
NON_IT_RE = re.compile(r"(marketing|mercadeo|legal|derecho|abogad|contab|financ|comercial|ventas|sales|diseno|design|"
                       r"social|recursos humanos|talento humano|human resources|administrativ|(?<!tele)comunicaci|periodis|"
                       r"psicolog|logistic|compras|ambiental|mecanic|civil|quimic|arquitect|nutric|enfermer|"
                       r"product management|multimedia|multi media|rewards|chargeback|operations intern|"
                       r"gestion humana|formacion y desarrollo|desarrollo (humano|organizacional)|seguridad y salud|\bsst\b|"
                       r"salud ocupacional|prevencion de riesgos|pedagog|veterinari|odontolog)")
# Frases con palabras que parecen de sistemas y no lo son («formación y desarrollo», «redes sociales»): se quitan antes de mirar
FALSO_TI_RE = re.compile(
    r"((formacion|capacitacion|entrenamiento|talento|cultura|bienestar|aprendizaje|gestion humana|seleccion) ?(humano )?(y|e|&|/) ?(el )?desarrollo( humano| organizacional)?"
    r"|desarrollo (humano|organizacional|profesional|personal|comercial|sostenible|social|economico|"
    r"de (negocios?|talento|personal|proveedores|mercados?|clientes|marcas?|empaques?|carrera|habilidades|competencias)|y (formacion|capacitacion|bienestar))"
    r"|(business|sales|organizational|talent|people|market) develop(ment|er)"
    r"|sistemas? integrad[oa]s?( de gestion)?|sistemas? de (gestion|calidad)"
    r"|redes sociales|infraestructura (vial|civil|fisica)|seguridad (y salud|industrial|fisica|alimentaria|social|vial)"
    r"|(proteccion|tratamiento|politica|autoriz\w+)( \w+){0,3} datos( personales)?|datos personales)")
# Palabras que por sí solas dejan claro que el cargo es de sistemas, aunque el título nombre también otra área
TI_CLARO_RE = re.compile(r"(sistemas|software|informatic|computacion|telematica|tecnologia|\bti\b|\bit\b|developer|ciberseg|cyber|"
                         r"seguridad de la informacion|\bsoc\b|cloud|devops|backend|frontend|programacion|programador|datos|data|"
                         r"\bia\b|\bai\b|inteligencia artificial|\bqa\b)")
# «estudiantes de últimos semestres de Psicología»: la carrera que pide la descripción
OTRA_CARRERA_RE = re.compile(r"\b(estudiantes?|semestres?|carreras?|pregrado|practicantes?|profesion)\b:?( \w+){0,5}? (de |en )?"
                             r"(psicologia|derecho|contaduria|contabilidad|administracion|mercadeo|marketing|comunicacion|periodismo|"
                             r"publicidad|diseno|economia|finanzas|negocios|trabajo social|enfermeria|medicina|nutricion|arquitectura|"
                             r"logistica|ingenieria (industrial|mecanica|civil|ambiental|quimica|electrica|agricola|biomedica))\b")
ABIERTA_RE = re.compile(r"(todas las (carreras|areas)|cualquier (carrera|programa)|(diferentes|distintas|diversas|varias) (areas|carreras|disciplinas))")
SISTEMAS_RE = re.compile(r"(sistemas|software|informatica|computacion|telematica|telecomunicacion|datos|data|ciberseguridad)")


def es_sistemas() -> bool:
    """¿La carrera del usuario es de sistemas o afín? Las reglas de «es de sistemas» solo aplican entonces."""
    carrera = _n(str((profile.load_profile().get("educacion") or {}).get("carrera") or ""))
    return bool(SISTEMAS_RE.search(carrera)) if carrera else True


def ciudad() -> str:
    """Ciudad del usuario, normalizada ('bogota')."""
    c = _n(str((profile.load_profile().get("personal") or {}).get("ciudad") or "bogota"))
    return c.split(",")[0].replace(" d.c.", "").replace(" dc", "").strip() or "bogota"


def _loc_ok(loc: str) -> bool:
    c = ciudad()
    return bool(re.search(r"(remoto|remote)", loc) or c in loc or (c == "bogota" and "cundinamarca" in loc))


def _loc_otra(loc: str) -> bool:
    c = ciudad()
    otras = [x for x in LOC_OTHER.pattern.strip("()").split("|") + (["bogota"] if c != "bogota" else []) if x != c]
    return bool(re.search("(" + "|".join(otras) + ")", loc))


GENERIC_RE = re.compile(r"^(practicante|practicantes|practicas profesionales|practica profesional|estudiante en practica|"
                        r"intern|trainee|pasante)( universitari[oa]s?)?$")


# Convocatoria general de una empresa: «Programa de Prácticas 2027», «Prácticas de Verano - Programa Talento Joven»
CONVOCATORIA_RE = re.compile(r"\bprogramas? (de )?(practicas|pasantias|trainees?|talento|semillero|profesionales)")


def otra_carrera(titulo: str, descripcion: str) -> str:
    """Motivo si el cargo es claramente de otra carrera («» si no). Solo para usuarios de sistemas; texto ya normalizado."""
    limpio, desc = FALSO_TI_RE.sub(" ", titulo), FALSO_TI_RE.sub(" ", descripcion)
    if TI_CLARO_RE.search(limpio):
        return ""
    if NON_IT_RE.search(titulo) or limpio != titulo and not IT_RE.search(limpio):
        return "No es de sistemas"
    m = OTRA_CARRERA_RE.search(desc)
    if m and not SISTEMAS_RE.search(desc) and not ABIERTA_RE.search(desc):
        return f"Piden otra carrera ({m.group(4)})"
    return ""


def hard_filter(j: JobPosting) -> tuple[str, str]:
    title, desc, comp = _n(j.title), _n(j.description), _n(j.company_name)
    text = f"{title} {desc}"

    confidencial = bool(not comp or re.search(r"(confidencial|importante empresa|reconocida empresa|empresa del sector|"
                             r"empresa lider|compania lider|multinacional del sector)", comp))
    if confidencial and not INTERN_RE.search(title):
        return "descartada", "Empresa confidencial sin cargo de práctica"
    if any(a in comp for a in targets().get("agencias", [])):
        return "descartada", "Agencia o intermediario"
    if SENIOR_RE.search(title):
        return "descartada", "Cargo senior"
    if not INTERN_RE.search(title) and not (re.search(r"junior|jr", title) and re.search(r"estudiante", text)):
        return "descartada", "No es práctica"
    # Otras ingenierías en el título y ninguna mención a sistemas: no es para alguien de sistemas
    sistemas = es_sistemas()
    if sistemas and re.search(r"(ingenieria|ing\.?) (industrial|mecanica|civil|ambiental|quimica|electrica|agricola|biomedica)", title)             and not re.search(r"sistemas|software|informatica|computacion|telematica|tecnologia|\bti\b|\bit\b|datos|data", title):
        return "descartada", "No es de sistemas (otra ingeniería)"
    if sistemas:
        motivo = otra_carrera(title, desc)
        if motivo:
            return "descartada", motivo
        # sin empresa y sin pista de la carrera no se bota: queda como confidencial para que decida el usuario
        if not confidencial and not IT_RE.search(FALSO_TI_RE.sub(" ", title)):
            generic = GENERIC_RE.match(re.sub(r"[^a-z ]", "", title).strip()) or CONVOCATORIA_RE.search(title)
            limpia = FALSO_TI_RE.sub(" ", desc)
            if not (generic and (IT_RE.search(limpia) or ABIERTA_RE.search(limpia))):
                return "descartada", "No es de sistemas"
    for m in EXP_RE.finditer(text):
        if int(m.group(1)) > 1:
            return "descartada", f"Pide {m.group(1)} años de experiencia"
    if TITULO_RE.search(text):
        return "descartada", "Pide título o tarjeta profesional"
    if not confidencial and (SOLO_TECNICOS_RE.search(text) or (SENA_RE.search(text) and not UNIV_RE.search(text))):
        return "descartada", "Solo SENA o técnico"
    if PAGO_RE.search(text):
        return "descartada", "Cobran por postularse"
    loc = _n(j.location)
    if loc and (_loc_otra(loc) or DEPTO_RE.search(loc)) and not _loc_ok(loc):
        return "descartada", f"Ubicación {j.location}"
    # «Practicante … - Mosquera»: el cargo dice la ciudad aunque la lista de ubicaciones incluya Bogotá
    m = re.search(r"[-–(]\s*([a-z ]+?)\s*\)?$", _n(j.title))
    if m and _loc_otra(m.group(1)) and ciudad() not in m.group(1):
        return "descartada", f"Ubicación {m.group(1).strip().title()}"
    final = title.split()[-1] if title.split() else ""      # «Aprendiz de redes medellin»: la ciudad va al final, sin guion
    if ciudad() not in title and final != ciudad() and re.fullmatch(LOC_OTHER.pattern, final):
        return "descartada", f"Ubicación {final.title()}"
    if confidencial:
        return "confidencial", "Empresa confidencial, decides tú"
    return "apta", ""


def parse_salary(s: str | None) -> int | None:
    """'$ 1.750.900,00 (Mensual)' -> 1750900 ; '$1,5 a $2 millones' -> 2000000 (el máximo)."""
    if not s:
        return None
    t = s.lower()
    if "millon" in t:
        nums = [float(x.replace(",", ".")) for x in re.findall(r"(\d+(?:[.,]\d+)?)", t)]
        return int(max(nums) * 1_000_000) if nums else None
    nums = re.findall(r"\d[\d.]*", t.split(",")[0])
    if not nums:
        return None
    v = int(nums[0].replace(".", ""))
    return v if v > 100000 else None


def score(j: JobPosting, company_verified: bool = False) -> tuple[float, list[str]]:
    p = profile.load_profile()
    title, text = _n(j.title), _n(f"{j.title} {j.description}")
    pts, why = 0.0, []

    def has(w: str, t: str) -> bool:
        return re.search(rf"\b{re.escape(_n(w))}\b", t) is not None

    best = 0.0
    bus = p.get("busqueda") or {}
    for pr in bus.get("prioridades") or []:
        hit_title = any(has(w, title) for w in pr["palabras"])
        hit_desc = any(has(w, text) for w in pr["palabras"])
        val = pr["peso"] * (40 if hit_title else 20 if hit_desc else 0)
        if val > best:
            best, area = val, pr["area"]
    if best:
        pts += best
        why.append(f"área {area}")

    if es_sistemas() and re.search(r"(sistemas|software|informatica|computacion|tecnologia|\bti\b|\bit\b|desarroll|developer|engineer|"
                                   r"seguridad|ciber|cyber|security|soc\b|cloud|datos|data)", text):
        pts += 15
        why.append("perfil de sistemas")
    if INTERN_RE.search(title):
        pts += 10

    loc = _n(j.location)
    if ciudad() in loc or "remot" in loc or "remote" in loc:
        pts += 10
    if ciudad() == "bogota" and NORTE_RE.search(_n(f"{j.location} {j.description}")):
        pts += 8
        why.append("norte de Bogotá")
    if HIBRIDO_RE.search(_n(f"{j.location} {j.modality} {j.title} {j.description}")):
        pts += 8
        why.append("híbrido")
    sal = parse_salary(j.salary)
    pref = bus.get("salario_preferido_cop") or bus.get("aspiracion_salarial_cop")
    if sal:
        if pref and sal >= pref:
            pts += 15
            why.append(f"paga {pref / 1e6:.1f} M o más".replace(".0 M", " M").replace(".", ","))
        else:   # acepta salario mínimo: no se castiga, solo no suma
            why.append(f"paga {sal:,}".replace(",", "."))
    if j.posted_at:
        days = (datetime.now() - j.posted_at).days
        pts += 10 if days <= 3 else 5 if days <= 10 else 0
    if j.closes_at and 0 <= (j.closes_at - datetime.now()).days <= 5:
        pts += 5
        why.append("cierra pronto")
    if company_verified:
        pts += 5
        why.append("empresa verificada")
    if j.ats_type in ("greenhouse", "lever", "ashby"):
        pts += 3      # postulación automática más confiable
    return max(0.0, min(100.0, round(pts, 1))), why
