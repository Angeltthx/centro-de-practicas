"""Clasificación por reglas. Resuelve gratis lo obvio y sirve de respaldo si no hay IA."""
import re
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Classification:
    category: str
    confidence: float
    company: str | None = None
    job_title: str | None = None
    summary: str | None = None
    deadline: datetime | None = None
    meeting: dict | None = None          # {start, end, link, location}
    meeting_type: str | None = None      # ver app/agenda.py
    requires_human: bool = False
    reason: str | None = None
    is_human_sender: bool = False
    source: str = "reglas"
    extra: dict = field(default_factory=dict)


ALERT_SENDERS = re.compile(
    r"(jobalerts-noreply@linkedin|jobs-listings@linkedin|alertas?@.*computrabajo|computrabajo\.com|"
    r"@elempleo\.com|magneto365|indeed\.com|glassdoor|bumeran|talent\.com|universia\.net.*ofertas)", re.I)
LINKEDIN_APPLIED = re.compile(r"se ha enviado tu solicitud a (.+)$|your application was sent to (.+)$", re.I)
SOCIAL = re.compile(r"@([\w-]+\.)*(linkedin\.com|facebookmail\.com|instagram\.com|twitter\.com|x\.com|tiktok\.com)$", re.I)
def _es_universidad(sender: str) -> bool:
    """Correo de la universidad del usuario (el dominio de su correo institucional)."""
    from app import usuario
    dom = usuario.dominio_universidad() if usuario.hay_actual() else ""
    return bool(dom) and sender.lower().endswith("@" + dom)

KW = {
    "oferta": r"(carta oferta|oferta laboral formal|offer letter|job offer|propuesta econ[oó]mica|firmar contrato|"
              r"nos complace ofrecerte|we are pleased to offer)",
    "prueba_tecnica": r"(prueba t[eé]cnica|assessment|hackerrank|codility|wonderlic|prueba psicot[eé]cnica|"
                      r"evaluaci[oó]n en l[ií]nea|online test|coding challenge|technical test|test de|te invitamos a realizar las siguientes pruebas|"
                      r"pruebas?.{0,60}(conductas|competencias))",
    "rechazo": r"(lamentamos|no continuar[aá]s|no fuiste seleccionad|no has sido seleccionad|otros candidatos|"
               r"other candidates|position has been filled|regret to inform|not to move you forward|"
               r"decided to move forward with other|no seguir[aá]s en el proceso|unfortunately)",
    "entrevista": r"(entrevista|interview|reuni[oó]n|videollamada|teams\.microsoft\.com/meet|meet\.google\.com|zoom\.us/j)",
    "disponibilidad": r"(disponibilidad|horarios? disponibles|availability|when are you available|cu[aá]ndo puedes)",
    "documentos": r"(adjunta[r]?|env[ií]anos|documentos|certificado de notas|aval|copia de (la )?c[eé]dula|transcript)",
    "completar_postulacion": r"(a un paso|completa tu postulaci[oó]n|confirma tu identidad|finish your application|"
                             r"complete your application|confirma tu participaci[oó]n)",
    "confirmacion_postulacion": r"(hemos recibido tu (postulaci[oó]n|solicitud|hoja de vida)|thank you for applying|"
                                r"postulaci[oó]n (est[aá] )?confirmada|successfully submitted|application (was )?received|"
                                r"gracias por postularte|te has postulado)",
    "verificacion_cuenta": r"(verifica tu (correo|cuenta|email)|activa tu cuenta|verify your (email|account)|"
                           r"confirm your email|c[oó]digo de verificaci[oó]n|verification code)",
    "reset_password": r"(restablecer (tu )?contrase[nñ]a|reset your password|recuperar contrase[nñ]a|password reset|"
                      r"cambiar tu contrase[nñ]a)",
    "avance_proceso": r"(preseleccionad|avanza(s|ste) a la siguiente|siguiente etapa|next stage|en revisi[oó]n|shortlisted)",
}
PROCESO_RE = (r"(invitaci[oó]n (al |a(l)? )?proceso de selecci[oó]n|avanza(s|ste) a la siguiente|siguiente etapa|"
              r"te invitamos a realizar|realizar (las siguientes )?pruebas|prueba(s)? (t[eé]cnica|psicot[eé]cnica|de conocimiento)|"
              r"entrevista|interview|lamentamos|no fuiste seleccionad|carta oferta|offer letter)")
ORDER = ["oferta", "reset_password", "verificacion_cuenta", "completar_postulacion", "prueba_tecnica",
         "rechazo", "disponibilidad", "entrevista", "documentos", "avance_proceso", "confirmacion_postulacion"]


def quick(sender: str, subject: str, body: str, is_noreply: bool) -> Classification | None:
    """Casos seguros que no necesitan IA. None = que decida la IA."""
    # los portales también reenvían mensajes de las empresas (p. ej. empresa@emailmagneto365.com): si habla del
    # proceso (pruebas, etapa, entrevista, rechazo, oferta) no es una alerta, lo decide la clasificación normal
    proceso = re.search(PROCESO_RE, subject + " " + body[:3000], re.I)
    if ALERT_SENDERS.search(sender) and not LINKEDIN_APPLIED.search(subject) and not proceso:
        return Classification("alerta_empleo", 0.95, reason="remitente de alertas")
    m = LINKEDIN_APPLIED.search(subject.strip())
    if m and "linkedin" in sender:
        company = (m.group(1) or m.group(2) or "").strip()
        return Classification("confirmacion_postulacion", 0.97, company=company,
                              summary=f"LinkedIn confirmó tu solicitud a {company}")
    text = f"{subject}\n{body[:3000]}".lower()
    if re.search(KW["reset_password"], text, re.I):
        return Classification("reset_password", 0.9)
    if re.search(KW["verificacion_cuenta"], text, re.I) and is_noreply:
        return Classification("verificacion_cuenta", 0.9)
    if SOCIAL.search(sender) and not re.search(r"(postulaci|solicitud|application|empleo|job)", text):
        return Classification("otro", 0.85, reason="red social")
    return None


def keywords(sender: str, subject: str, body: str, is_noreply: bool) -> Classification:
    """Respaldo sin IA: confianza baja a propósito para que lo dudoso vaya a tu atención."""
    q = quick(sender, subject, body, is_noreply)
    if q:
        return q
    text = f"{subject}\n{body[:5000]}"
    for cat in ORDER:
        if re.search(KW[cat], text, re.I):
            if cat == "entrevista" and not re.search(r"\d{1,2}[:h.]\d{2}|\d{1,2}\s?(a\.?\s?m|p\.?\s?m)", text, re.I):
                continue
            return Classification(cat, 0.55, is_human_sender=not is_noreply,
                                  summary=subject[:140], source="palabras_clave")
    if _es_universidad(sender):
        return Classification("universidad", 0.6)
    return Classification("otro", 0.5, summary=subject[:140], source="palabras_clave")
