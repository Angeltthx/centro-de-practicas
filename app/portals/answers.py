"""Respuesta a una pregunta de formulario usando SOLO el perfil, el banco guardado y, si hace falta, la IA
restringida al perfil. Devuelve None cuando no se sabe: esa pregunta va al usuario."""
import json
import re
import unicodedata
from datetime import datetime

from sqlmodel import Session, select

from app import usuario
from app import llm, profile
from app.models import Answer


def norm_q(q: str) -> str:
    s = unicodedata.normalize("NFKD", q or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[*:?¿!¡()\[\]]", " ", s)
    return re.sub(r"\s+", " ", s).strip()[:300]


class Pending(Exception):
    """Dato pendiente de confirmar por el usuario."""


def _p():
    return profile.load_profile()


def _preguntar():
    """Dato real que no está en el perfil: queda en Preguntas para que el usuario lo responda una vez."""
    raise Pending("dato que solo el usuario sabe")


def _mes_anio(ym) -> str:
    """«2027-06» → «June 2027» si la pregunta está en inglés, «Junio 2027» si está en español."""
    m = re.match(r"(\d{4})-(\d{2})", str(ym or ""))
    if not m:
        return str(ym or "")
    en = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
    es = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
          "Noviembre", "Diciembre"]
    i = int(m.group(2)) - 1
    q = _Q_ACTUAL.get("q", "")
    ingles = re.search(r"\b(month|year|your|what)\b", q)
    return f"{(en if ingles else es)[i]} {m.group(1)}"


def _get(path: str):
    try:
        return profile.get(path)
    except profile.PendingValue as e:
        raise Pending(str(e)) from e


# (regex sobre la pregunta normalizada, función que devuelve la respuesta). Orden importa.
def _vinculo_empresa():
    """¿Familiares tuyos (o tú) trabajan / trabajaron en la empresa? Siempre No, salvo que la
    pregunta nombre una empresa donde sí trabajó."""
    q = _Q_ACTUAL["q"]
    if not re.search(r"famili|parient|conyuge|esposa|herman|padre|madre|hijo", q):
        for e in (_p().get("experiencia") or []):
            n = norm_q(str(e.get("empresa", ""))).split(" ")[0]
            if len(n) >= 4 and n in q:
                return "Sí"
    return "No"


# familiares/parientes en la empresa, o "¿has trabajado en (esta empresa / la compañía / con nosotros)?"
_ORG = r"(esta|la|nuestra|el|este|nuestro) (empresa|compania|organizacion|grupo|banco|entidad|marca|cadena)"
VINCULO_RE = (r"(famili|parient|conyuge|allegad).*(trabaj|labor|vincul|empresa|compania|organizacion|grupo)|"
              r"(trabaj|labor|vincul).*(famili|parient)|relatives?.*(work|employ)|"
              r"(has|haz|ha|hayas) (trabajado|laborado|estado vinculad)[a-z]* (antes |anteriormente |previamente )?(en|para) " + _ORG + "|"
              r"(has|haz|ha|hayas) (trabajado|laborado) (antes|anteriormente|previamente) (en|para)|"
              r"(trabajado|laborado) (con nosotros|para nosotros)|(trabajaste|laboraste) (antes |anteriormente )?(en|para) " + _ORG + "|"
              r"(previously|ever) (worked|been employed) (for|at)|(have you|did you) (ever |previously )?work(ed)? (for|at) (us|this|our)|"
              r"(ex ?empleado|ex ?colaborador|former employee)|vinculo (laboral )?(con|previo)|"
              r"^si (has|ha|usted ha) (trabajado|laborado)|if you (have )?(previously )?worked (for|at)")

# ¿Ya te graduaste / terminaste todas las materias? Lo dice el perfil, nunca la IA. No aplica si la pregunta también
# vale para estudiantes («¿eres estudiante o recién graduado?») ni si es sobre una fecha futura.
YA_GRADUADO_RE = (r"^(?!.*(student|estudiante|estudiando|studying|bachiller|high school|secundaria|will you|expect|antes de|before))"
                  r"(have you|are you|did you|eres|estas|ya|te has|has)\b.{0,40}"
                  r"(graduated|a graduate\b|(finished|completed) (all )?(of )?(your |the )?(classes|courses|coursework|studies|degree)|"
                  r"graduad[oa]|graduaste|egresad[oa]|(terminaste|terminado|finalizaste|culminaste) (todas )?(tus |las |la )?(clases|materias|carrera|estudios))")


def _ya_graduado() -> str:
    return "No" if re.search(r"curso|estudiante|activo", str(_get("educacion.estado")), re.I) else "Sí"


RULES: list[tuple[str, object]] = [
    (YA_GRADUADO_RE, lambda: _ya_graduado()),
    # «¿Qué carrera cursas y en qué semestre vas?»: las dos cosas, no solo la carrera
    (r"(carrera|programa).{0,50}semestre|semestre.{0,50}(carrera|programa)",
     lambda: f"{_get('educacion.carrera')}, semestre {_get('educacion.semestre')}"),
    (VINCULO_RE, lambda: _vinculo_empresa()),
    # ¿cómo te enteraste de la vacante? (Workday: «¿Cómo nos ha conocido?»)
    (r"como (nos )?(ha|has|haz) conocido|como te enteraste|como se entero|como supiste|how did you (hear|find|learn)|"
     r"^source$|fuente de (la )?(vacante|reclutamiento)", lambda: _get("banco_respuestas.como_se_entero")),
    # ¿NECESITAS patrocinio/visa/permiso? -> No (es colombiano y las vacantes son en Colombia o remotas desde aquí).
    # Va antes de la regla de "autorizado para trabajar" (que es Sí): antes se confundían y respondía "Yes".
    (r"(require|requires|need|needs|necesita[rs]?|requiere[sn]?|requerir[aá]s?).{0,40}(sponsor|visa|work (authori|permit)|"
     r"patrocinio|permiso de trabajo|autorizaci[oó]n (de|para) trabajar)|sponsorship (now or in the future|required)",
     lambda: "No"),
    # ¿autorización para trabajar FUERA de donde vives? Dato del perfil
    (r"(work authori|authori[sz]ed to work|permiso (de|para) trabajar?|permiso de trabajo|visa de trabajo|autoriza)"
     r".{0,60}(outside|other countr|otros? pa[ií]s|fuera de|extranjer)",
     lambda: _dato("personal.autorizado_trabajar_otros_paises")),
    (r"(certify|certifico|declaro|i confirm|confirmo).{0,80}(true|accurate|ver[ií]dic|correct|exact)|"
     r"(true and accurate|ver[ií]dica y exacta)", lambda: "Sí"),
    (r"(willing|dispuest[oa]|disponib\w*).{0,30}(relocat|reubic|traslad|cambiar de (ciudad|residencia)|mudar)|^relocat",
     lambda: "Sí" if _get("busqueda.disponible_cambiar_residencia") is True else "No"),
    # fecha de grado esperada: primer día del mes (lo piden así)
    # «If no, please type N/A»: se responde N/A (familiares, vínculos, etc.)
    (r"(relative|famil|pariente).{0,80}(type|escrib\w*) ?n/?a", lambda: "N/A"),
    # «month and year»: «June 2027» (o «Junio 2027»), no la fecha ISO
    (r"(anticipat|expect|estimad\w*).{0,30}(graduat|grado).{0,40}(month|mes)", lambda: _mes_anio(_get("educacion.grado_estimado"))),
    (r"(rate|nivel|level).{0,20}(english|ingles)( proficiency| level)?|english proficiency",
     lambda: _ingles_en() if EN_Q.search(_Q_ACTUAL["q"]) else _get("habilidades.ingles")),
    (r"(expect|esperas?|estimad\w*|cu[aá]ndo|anticipat\w*).{0,40}(graduat|gradu[aá]rte|grado|terminar (tus|la) (carrera|estudios))|"
     r"graduation (date|year)|fecha (estimada )?de grado",
     lambda: f"{_get('educacion.grado_estimado')}-01"),
    # «What university are you currently pursuing your bachelor's degree?» pregunta la universidad, no el título
    (r"(what|which|name of( the)?|qu[eé]|cu[aá]l|nombre de la) (university|universidad|school|college|institution|instituci[oó]n)",
     lambda: _get("educacion.universidad")),
    (r"(highest|m[aá]s alto).{0,40}(degree|education|t[ií]tulo|nivel)|degree (earned|pursuing)|currently pursuing|"
     r"nivel (educativo|de estudios|acad[eé]mico) (m[aá]s alto|actual)",
     lambda: "Bachelor's degree" if re.search(r"[a-z]", _Q_ACTUAL["q"]) and re.search(r"\b(degree|highest|pursuing)\b", _Q_ACTUAL["q"])
     else "Pregrado universitario (en curso)"),
    (r"nombres? y apellidos?|nombre completo|full name|your name|^name$", lambda: _get("personal.nombre_completo")),
    # Middle Name: vacío (los dos nombres ya van en «Given Name(s)» / «First Name»; antes salía «Ana María María»)
    (r"middle name|middle initial", lambda: None),
    # libreta militar / situación militar definida (dato del perfil)
    (r"(situacion|libreta|tarjeta) militar|militar(mente)? definid|servicio militar|military (status|service)",
     lambda: _dato("personal.situacion_militar_definida")),
    # «Completar mi perfil del portal de forma automática con mis datos»: No (comparte menos datos)
    (r"complet\w* (mi |tu )?perfil.{0,40}autom[aá]tic|(auto[- ]?complete|automatically complete) (my |your )?profile",
     lambda: "No"),
    # formularios en español que separan los nombres
    (r"^primer nombre", lambda: str(_get("personal.nombres")).split()[0]),
    (r"^segundo nombre|^otros nombres", lambda: " ".join(str(_get("personal.nombres")).split()[1:]) or None),
    (r"(primer )?nombres?$|^nombre$|first name|given name", lambda: _get("personal.nombres")),
    # Workday y otros: apellido paterno y materno por separado
    (r"father.?s (family|last) name|apellido paterno|primer apellido|first (last|family) name",
     lambda: str(_get("personal.apellidos")).split()[0]),
    (r"mother.?s (family|last) name|apellido materno|segundo apellido|second (last|family) name",
     lambda: " ".join(str(_get("personal.apellidos")).split()[1:]) or None),
    (r"apellidos?|last name|surname|family name", lambda: _get("personal.apellidos")),
    (r"confirm.*(correo|e-?mail)|(correo|e-?mail).*confirm", lambda: usuario.portal_email()),
    (r"correo|e-?mail", lambda: usuario.portal_email()),
    (r"extension|\bext\b", lambda: None),                 # extensión del teléfono: vacía
    (r"(phone|telefono) (device )?type|device type|tipo de (telefono|dispositivo|numero)",
     lambda: "Mobile" if re.search(r"[a-z]", _Q_ACTUAL["q"]) and re.search(r"\b(phone|device|type)\b", _Q_ACTUAL["q"]) else "Móvil"),
    (r"country phone code|(codigo|prefijo) (de )?(pais|telefon)|indicativo", lambda: "Colombia (+57)"),
    (r"telefono|celular|movil|phone|mobile|whatsapp", lambda: _get("personal.telefono")),
    (r"linkedin", lambda: _get("personal.linkedin")),
    (r"ciudad|city|municipio|localidad|location", lambda: _get("personal.ciudad")),
    (r"codigo postal|postal code|zip( code)?\b|postcode", lambda: _dato("personal.codigo_postal")),
    # «Estado» a secas en una dirección (Avature/DHL) es el departamento; «estado civil» tiene su propia regla antes
    (r"departamento|state|region|provincia|^estado( o provincia| / provincia)?$", lambda: _get("personal.departamento")),
    (r"pais|country|nacionalidad|nationality", lambda: "Colombia"),
    (r"autoriza.*trabajar|work authori|legally authorized|permiso de trabajo|sponsorship|visa",
     lambda: _get("personal.autorizado_trabajar_colombia")),
    (r"^(are you|estas|vives|resides|te encuentras).*(located|based|living|ubicad|bogota|reside)", lambda: _vive_en_ciudad()),
    # antes de las reglas de "estudias...": "¿nombre de la institución donde estás estudiando?" es la universidad
    (r"nivel (de tu |del )?(programa|formacion|estudios)|nivel academico|nivel educativo", lambda: "Profesional"),
    # "¿has tenido / firmado contrato de aprendizaje?" (pasado) es distinto de "¿puedes firmarlo?"
    (r"(has|ha|haya|hayas|habia|habias) (tenido|firmado|manejado|tuvo|estado|trabajado)( antes| alguna vez| previamente)?"
     r".*(contrato|aprendiz)|contrato.*(anteriormente|previamente|antes)|(firmado|tenido|manejado) contrato|"
     r"(antes|alguna vez|previamente|anteriormente).{0,20}contrato de aprendizaje|"
     r"(tuviste|tuvo|has sido|ha sido|fuiste|fue) (un |una )?(aprendiz|contrato)|etapa (productiva|practica) (ya )?(realizada|terminada)",
     lambda: _get("personal.ha_tenido_contrato_aprendizaje")),
    (r"contrato de aprendizaje", lambda: _get("personal.puede_contrato_aprendizaje")),
    (r"\baval\b", lambda: _aval()),
    (r"presencial", lambda: _get("personal.disponible_presencial")),
    (r"\bexcel\b", lambda: _get("habilidades.excel")),
    (r"(iniciar|empezar|comenzar|incorporar).*(inmediat|ya\b|de una)|disponibilidad inmediata",
     lambda: _get("personal.inicio_inmediato")),
    (r"(practica|trabajar|laborar).*bogota|bogota.*(practica|trabajar)", lambda: _vive_en_ciudad("bogota")),
    (r"fecha.*inici|cuando (puedes|podrias) (iniciar|empezar|comenzar)", lambda: _get("busqueda.inicio_preferido")),
    # "¿qué carrera estudias y en qué universidad?": las dos cosas en una respuesta
    (r"(carrera|programa|estudias).*(universidad|institucion)|(universidad|institucion).*(carrera|programa)",
     lambda: f"{_get('educacion.carrera')}, {_get('educacion.universidad')}, {_get('educacion.semestre')}.º semestre"),
    (r"universidad|institucion|school|university|college", lambda: _get("educacion.universidad")),
    (r"(nombre|cual).*(programa|carrera)|programa academico", lambda: _get("educacion.carrera")),
    (r"^(are you|estas|eres|actualmente)\b.*(pursuing|enrolled|studying|estudiando|cursando|student|estudiante)",
     lambda: "Sí"),
    # salario actual o último: es un dato real, no la aspiración. Si no está en el perfil, se le pregunta al usuario.
    (r"salario (actual|anterior)|(ultimo|last|current|previous) (salario|salary)|salario.*(tienes|tuviste|devengas|ganas)",
     lambda: _get("personal.salario_actual") or _preguntar()),
    (r"salari|aspiracion|expectativa|compensation|pretension|remuneracion|pay expectation|expected pay|desired pay",
     lambda: _get("banco_respuestas.expectativa_salarial")),

    (r"carrera|programa academico|degree|major|field of study|profesion|estudios", lambda: _get("educacion.carrera")),
    (r"semestre|semester|year of study", lambda: str(_get("educacion.semestre"))),
    (r"promedio|gpa|calificacion|grade point", lambda: _get("banco_respuestas.promedio")),
    (r"salari|aspiracion|expectativa|compensation|pretension|remuneracion",
     lambda: _get("banco_respuestas.expectativa_salarial")),
    (r"ingles|english", lambda: _get("habilidades.ingles")),
    (r"como (se )?(entero|conocio|supo)|how did you (hear|find)|fuente|referido por|source",
     lambda: (_p().get("banco_respuestas") or {}).get("como_se_entero") or "LinkedIn"),
    (r"\bsql\b", lambda: _get("habilidades.sql")),
    (r"python", lambda: _get("banco_respuestas.experiencia_python")),
    (r"\b(ia|ai|llm|inteligencia artificial|claude|chatgpt|gpt|artificial intelligence)\b",
     lambda: _get("banco_respuestas.experiencia_ia_llm")),
    (r"fecha.*inicio|start date|disponibilidad para iniciar|when can you start|cuando puedes iniciar",
     lambda: _get("busqueda.inicio_preferido")),
    (r"experiencia (laboral|previa|profesional)|previous experience|work experience",
     lambda: _get("banco_respuestas.experiencia_previa")),
    (r"estudia|estudiante|currently (enrolled|studying)|are you a student", lambda: "Sí"),
    (r"titulo|graduad|degree completed",
     lambda: "Sí" if _get("educacion.titulo_obtenido") else f"No, estoy en {_get('educacion.semestre')}.º semestre"),
    (r"tarjeta profesional", lambda: "No"),
    (r"jornada|tiempo completo|full.?time",
     lambda: "Sí, tiempo completo" if "complet" in str(_get("busqueda.jornada")).lower() else _get("busqueda.jornada")),
    (r"duracion|6 meses|six months|duration", lambda: f"{_get('busqueda.duracion_meses')} meses"),
    (r"proyecto de grado|tesis|thesis|capstone", lambda: _get("proyecto_grado.descripcion_publica")),
    (r"genero|gender|sexo", lambda: None),            # opcional: dejar en blanco / prefiero no decir
    (r"discapacidad|disability|veteran|etnia|ethnic|race", lambda: None),
]

_Q_ACTUAL = usuario.PorHilo(q="")       # pregunta que se está respondiendo en este hilo

INGLES_EN = {"A1": "A1 (Beginner)", "A2": "A2 (Elementary)", "B1": "B1 (Intermediate)", "B2": "B2 (Upper intermediate)",
             "C1": "C1 (Advanced)", "C2": "C2 (Proficient)"}


def _ingles_en():
    n = str(_get("habilidades.ingles")).strip()
    return INGLES_EN.get(n.upper()[:2], n)


def _vive_en_ciudad(ciudad: str | None = None):
    """¿Vive (está ubicado) en la ciudad que nombra la pregunta? Sí/No con la ciudad del perfil."""
    suya = norm_q(str(_get("personal.ciudad")))
    if ciudad is None and "bogota" in _Q_ACTUAL["q"]:
        ciudad = "bogota"
    if ciudad is None or ciudad in suya:
        return "Sí"                        # «¿estás ubicado en ...?» sin otra ciudad: donde vive
    return "No"


def _dato(path: str):
    """Dato del perfil; si no está, queda en Preguntas para que el usuario lo responda una vez (nunca se inventa)."""
    try:
        v = _get(path)
    except KeyError:
        v = None
    return v if v not in (None, "") else _preguntar()


def _aval():
    q = _Q_ACTUAL["q"]
    if re.search(r"cuanto tiempo|por cuanto|duracion|vigencia", q):
        return "6 meses"
    if re.search(r"segundo", q):
        return "No aplica, no he tenido contrato de aprendizaje"
    return _get("personal.aval_universidad")


YESNO_RE = re.compile(r"^(are you|do you|have you|will you|can you|would you|is your|estas|tienes|eres|cuentas con|"
                      r"puedes|has |te encuentras|vives|resides|actualmente)")
EN_Q = re.compile(r"\b(you|your|what|are|do|have|which|please|how)\b", re.I)


def localize(value: str, question: str) -> str:
    """Si el formulario está en inglés, 'Sí' se vuelve 'Yes'."""
    if EN_Q.search(question) and re.match(r"s[ií]\b", value, re.I):
        return "Yes" + value[2:]
    return value


COVER_RE =re.compile(r"(carta|cover letter|motivacion|por que (te interesa|quieres)|why (do you want|are you)|"
                      r"cuentanos (sobre ti|por que)|tell us about yourself|presentacion)")


def answer(session: Session, question: str, field_type: str = "text", options: list[str] | None = None,
           cover_letter: str | None = None, use_llm: bool = True) -> str | None:
    q = norm_q(question)
    if not q:
        return None
    # primero lo que el usuario respondió o aprobó (manda sobre la carta y las reglas)
    saved = session.exec(select(Answer).where(Answer.question_norm == q)).first()
    if saved and saved.answer:
        return saved.answer
    # preguntas abiertas de motivación (¿por qué nosotros?, ¿qué aportarías?, tu mayor logro…): respuesta
    # escrita para ESTA vacante con DeepSeek, solo con hechos del perfil
    if field_type in ("textarea", "text") and ABIERTA_RE.search(q) and not re.search(r"carta|cover letter", q) and use_llm:
        v = _llm_abierta(question, larga=field_type == "textarea")
        if v:
            return v
    if field_type in ("textarea", "text") and COVER_RE.search(q) and cover_letter:
        return cover_letter

    yesno = bool(YESNO_RE.search(q))
    _Q_ACTUAL["q"] = q
    for pattern, fn in RULES:
        if re.search(pattern, q):
            try:
                v = fn()
            except Pending:
                _remember(session, question, q)
                return None
            if v is None:
                return None
            v = str(v)
            # «If no, please type N/A»: el formulario pide N/A en vez de «No»
            if re.fullmatch(r"no", v.strip(), re.I) and re.search(r"(type|write|escrib\w*|pon\w*) n ?/? ?a\b", q):
                return "N/A"
            if yesno and not re.match(r"(s[ií]|yes|no)\b", v, re.I):
                continue          # pregunta de sí o no con respuesta descriptiva: seguir buscando
            return localize(v, question)

    if use_llm:
        v = _llm_answer(question, field_type, options)
        if v:
            return v
    _remember(session, question, q)
    return None


# Textos que no son preguntas (opciones sueltas que el lector del formulario tomó como pregunta)
NO_ES_PREGUNTA = re.compile(r"^(si|no|yes|basico|intermedio|avanzado|tecnico|tecnologo|profesional|ninguno|otro|"
                            r"\d+ (ano|anos|mes|meses)|\d+)$")


def guardada(session: Session, question: str) -> str | None:
    """Respuesta que el usuario escribió o aprobó para esta pregunta (o None)."""
    row = session.exec(select(Answer).where(Answer.question_norm == norm_q(question))).first()
    return row.answer if row and row.answer else None


# Textos de la propia página (menús, trampas para robots) que se colaban como preguntas para responder
RUIDO_RE = re.compile(r"robots only|^(change language|search jobs?|contact information|address line \d|link \d+|requisition|"
                      r"type to add skills|verify new password|descripcion de rol|palabra clave|visible en mi hoja|"
                      r"para completar la aplicacion)\b")


def es_pregunta(q: str) -> bool:
    return bool(q) and not RUIDO_RE.search(q) and not NO_ES_PREGUNTA.match(q) and len(q.split()) >= 2


def _remember(session: Session, raw: str, q: str) -> None:
    if not es_pregunta(q):
        return
    if not session.exec(select(Answer).where(Answer.question_norm == q)).first():
        session.add(Answer(question_norm=q, question_raw=raw[:500], answer=None, source="angel"))
        session.commit()


def save_answer(session: Session, question: str, value: str) -> None:
    q = norm_q(question)
    row = session.exec(select(Answer).where(Answer.question_norm == q)).first() or Answer(
        question_norm=q, question_raw=question[:500])
    row.answer, row.answered_at = value, datetime.now()
    session.add(row)
    session.commit()


ABIERTA_RE = re.compile(
    r"por que (te |le )?(gustaria|interesa|quieres|deseas|quisieras|elegiste|escogiste|aplicas|postulas)|"
    r"why (do you|would you|are you|this|us|our)|que te (motiva|atrae|llama la atencion|interesa)|"
    r"que (aportarias|puedes aportar|valor)|what (can you|would you) (bring|contribute)|"
    r"cuentanos (sobre ti|de ti|por que|algo|lo mas|tu|un)|tell us (about|why|something)|describe(te| yourself| a time)|"
    r"(mayor|principal) (logro|fortaleza)|(proudest|biggest) (achievement|accomplishment)|"
    r"lo mas (extraordinario|importante|significativo)|motivacion|motivation|interes en (el cargo|la vacante|nosotros|la empresa)|"
    r"por que deberiamos|why should we|que sabes (de|sobre) (nosotros|la empresa)|"
    r"como te ves en|where do you see yourself|expectativas (de|frente a) (la practica|el cargo)")


def _ejemplos_aprobados() -> str:
    """Respuestas largas que el usuario aprobó (tono y contenido de referencia)."""
    try:
        from app.db import engine
        with Session(engine()) as s:
            filas = [a for a in s.exec(select(Answer).where(Answer.source == "angel")).all()
                     if a.answer and len(a.answer) > 300][:3]
        return "\n\n".join(f"Pregunta {a.question_raw}\nRespuesta {a.answer}" for a in filas)
    except Exception:  # noqa: BLE001
        return ""


def _llm_abierta(question: str, larga: bool = True) -> str | None:
    """Respuesta convincente y VERDADERA a una pregunta abierta, pensada para esta empresa y esta vacante."""
    try:
        from app.portals import forms
        vac = forms.VACANTE
        p = _p()
        facts = {k: p.get(k) for k in ("personal", "educacion", "experiencia", "proyecto_grado", "habilidades", "busqueda")}
        for k in ("numero_documento", "fecha_nacimiento", "direccion", "telefono", "correo_personal",
                  "correo_institucional", "correo_postulaciones", "salario_actual"):
            (facts.get("personal") or {}).pop(k, None)          # nada privado en la consulta
        tope = 900 if larga else 350
        sys = (
            f"Escribes, en nombre de {profile.nombre_completo()}, la respuesta a una pregunta abierta de un formulario de postulación a "
            "prácticas. El objetivo es que la empresa quiera entrevistarlo. "
            "Reglas: 1) Solo hechos que estén en sus datos; nunca inventes cifras, años, cargos, clientes, "
            f"certificaciones, premios ni niveles (inglés {(p.get('habilidades') or {}).get('ingles') or 'el que diga el perfil'}, nunca más alto), y no digas que hizo tableros, reportes, "
            "análisis, proyectos o tareas que no estén escritos en sus datos (puedes decir que QUIERE aprenderlos o "
            "aplicarlos). Antes de responder revisa cada afirmación contra los datos y quita la que no esté. 2) Conecta lo que él ya hace con lo que "
            "pide ESTA vacante y con lo que hace ESTA empresa (usa la descripción; si no hay, lo que se sabe en general "
            "de la empresa, sin datos dudosos). 3) Primera persona, español colombiano natural, cálido y seguro, sin "
            "frases de relleno ni clichés de IA (nada de 'apasionado', 'sinergia', 'en el dinámico mundo'). "
            "4) Sin dos puntos, sin guiones ni viñetas, sin comillas; párrafos cortos. "
            f"5) Máximo {tope} caracteres. 6) Si la pregunta está en inglés, responde en inglés. "
            + (f"Sus cartas fuertes, cuando vengan al caso: {' '.join(str(profile.presentacion('cartas_fuertes')).split())}\n"
               if profile.presentacion("cartas_fuertes") else "\n") +
            "Responde un json con la clave answer.\n"
            f"Datos del candidato {json.dumps(facts, ensure_ascii=False, default=str)}\n"
            f"Ejemplos que la persona aprobó (tono de referencia, no copiar literal):\n{_ejemplos_aprobados()}")
        user = (f"Empresa {vac.get('empresa') or 'no indicada'}\nVacante {vac.get('cargo') or ''}\n"
                f"Descripción de la vacante {(vac.get('texto') or '')[:3000]}\n\nPregunta {question}")
        a = llm.chat_json(sys, user).get("answer")
        a = str(a).strip() if a not in (None, "", "null") else None
        if a and len(a) > tope:
            corte = a[:tope]
            fin = max(corte.rfind(". "), corte.rfind(".\n"))
            a = corte[:fin + 1] if fin > tope // 2 else corte.rsplit(" ", 1)[0] + "."
        if a:
            _bitacora_ia(question, a, vac)
        return a
    except Exception:  # noqa: BLE001  (sin clave o API caída: queda para el usuario)
        return None


def _bitacora_ia(question: str, respuesta: str, vac: dict) -> None:
    """Guarda lo que DeepSeek respondió (logs/respuestas_ia.jsonl del usuario) para que lo pueda revisar."""
    try:
        from app import usuario
        d = usuario.ruta("logs")
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "respuestas_ia.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"fecha": datetime.now().isoformat(timespec="seconds"), "job_id": vac.get("job_id"),
                                 "empresa": vac.get("empresa"), "cargo": vac.get("cargo"), "pregunta": question,
                                 "respuesta": respuesta}, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _llm_answer(question: str, field_type: str, options: list[str] | None) -> str | None:
    try:
        p = _p()
        facts = {k: p[k] for k in ("personal", "educacion", "experiencia", "habilidades", "busqueda", "banco_respuestas")}
        sys = ("Llenas formularios de postulación a prácticas en nombre de un estudiante colombiano. "
               "Usa estos datos del candidato y DEDUCE con sentido común lo que se sigue de ellos: "
               "si preguntan si trabajó en una empresa que no está en su experiencia, es No; "
               "si busca prácticas, tiene aval de la universidad y puede iniciar de inmediato; "
               "si preguntan por un conocimiento afín a los que tiene, responde con su nivel real; "
               "si su educación está en curso NO se ha graduado ni ha terminado materias, y si tiene experiencia NO sería "
               "su primer empleo. En una pregunta de sí o no con varias partes, responde Sí solo si es cierta para él. "
               "Nunca inventes experiencia, años, cargos, certificaciones ni niveles que no se deduzcan de los datos. "
               "Si de verdad no se puede saber (una opinión personal, un dato que no aparece ni se deduce), responde null. "
               "Responde un json con la clave answer (texto corto; si hay opciones, una de las opciones exactas; o null).\n"
               f"Datos {json.dumps(facts, ensure_ascii=False, default=str)}\nPendientes {p.get('pendientes')}")
        user = f"Pregunta {question}\nTipo {field_type}\nOpciones {options or 'ninguna'}"
        a = llm.chat_json(sys, user).get("answer")
        return str(a).strip() if a not in (None, "", "null") else None
    except Exception:  # noqa: BLE001  (sin clave o API caída: no responde)
        return None


def pick_option(answer_text: str, options: list[str]) -> str | None:
    """Elige la opción de un select/radio que mejor corresponde a la respuesta."""
    if not options:
        return None
    a = norm_q(answer_text)
    yes = a.startswith(("si", "yes"))
    no = a.startswith("no")
    normed = [(o, norm_q(o)) for o in options if o.strip()]
    for o, n in normed:
        if n == a:
            return o
    if yes or no:
        for o, n in normed:
            if (yes and n.startswith(("si", "yes"))) or (no and n.startswith("no")):
                return o
    for o, n in normed:
        if n and (n in a or a in n):
            return o
    # nivel de idioma con código europeo (B2) y opciones en palabras: el más cercano SIN exagerar
    mcefr = re.match(r"^([abc][12])\b", a)
    if mcefr:
        nivel = mcefr.group(1)
        orden = {"a1": ["a1", "basic", "basico", "principiante"], "a2": ["a2", "basic", "basico", "elemental"],
                 "b1": ["b1", "intermedi", "conversa"], "b2": ["b2", "upper", "intermedio alto", "intermedio avanzado", "intermedio-avanzado", "intermedi", "conversa"],
                 "c1": ["c1", "avanzad", "advanced", "professional", "profesional"], "c2": ["c2", "nativ", "native", "bilingue", "avanzad", "advanced"]}[nivel]
        for clave in orden:
            for o, n in normed:
                if clave in n:
                    return o
    # sinónimos (formularios en un idioma con opciones en otro)
    for grupo in (("movil", "celular", "mobile", "cell", "cellular"), ("hombre", "masculino", "male", "man"),
                  ("soltero", "soltera", "soltero a", "single"), ("colombia", "colombiano", "colombian")):
        if any(a == g or a.startswith(g + " ") for g in grupo):
            for o, n in normed:
                if any(n == g or n.startswith(g) for g in grupo):
                    return o
    # sin puntos ni comas: «Bogotá D.C.» == «Bogotá, D.C.»
    solo = lambda t: re.sub(r"[^a-z0-9]", "", t)  # noqa: E731
    sa = solo(a)
    for o, n in normed:
        sn = solo(n)
        if sn and sa and (sn == sa or (len(sa) >= 4 and (sa in sn or sn in sa))):
            return o
    # palabra importante en común: «Bogotá D.C.» -> «Distrito Capital de Bogotá»
    comunes = {"de", "del", "la", "el", "los", "las", "con", "para", "por", "and", "the", "otro", "otra"}
    toks = {t for t in re.findall(r"[a-z0-9]+", a) if len(t) >= 5 and t not in comunes}
    if toks:
        hits = [o for o, n in normed if toks & set(re.findall(r"[a-z0-9]+", n))]
        if len(hits) == 1:
            return hits[0]
    # números: rango de promedio, salario
    num = re.search(r"\d[\d.,]*", a)
    if num:
        for o, n in normed:
            if num.group(0).replace(",", ".")[:3] in n:
                return o
    return None
