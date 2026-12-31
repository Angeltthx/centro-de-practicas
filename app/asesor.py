"""Asesor: DeepSeek explica un correo con el contexto del usuario y sugiere qué hacer con él."""
import json

from sqlmodel import Session

from app import llm, profile
from app.models import Application, Email

ACCIONES = {"abrir", "fijar", "no_relevante", "hecho"}


def _perfil() -> str:
    p = profile.load_profile()
    ed, bu = p.get("educacion", {}) or {}, p.get("busqueda", {}) or {}
    exp = ", ".join(f"{e.get('cargo')} en {e.get('empresa')}" for e in (p.get("experiencia") or [])[:4])
    areas = ", ".join(x.get("area", "").replace("_", " ") for x in (bu.get("prioridades") or []) if x.get("area"))
    ciudad = (p.get("personal") or {}).get("ciudad") or bu.get("ciudad") or ""
    t = f"{profile.nombre_completo() or 'La persona'} es estudiante"
    if ed.get("carrera"):
        t += f" de {ed.get('carrera')} en {ed.get('universidad')} (semestre {ed.get('semestre')})"
    t += f". Busca prácticas profesionales{' en ' + ciudad if ciudad else ''}{', ojalá en ' + areas if areas else ''}. "
    if exp:
        t += f"Experiencia: {exp}. "
    ing = (p.get("habilidades") or {}).get("ingles")
    if ing:
        t += f"Inglés {ing}. "
    sal = bu.get("salario_preferido_cop") or bu.get("aspiracion_salarial_cop")
    if sal:
        t += f"Aspiración salarial {sal} COP."
    return t.strip()


SYSTEM = """Eres el asesor personal de {N} en su búsqueda de prácticas. Le explicas sus correos en español
de Colombia, claro y breve (máximo 110 palabras, sin listas largas, sin markdown ni asteriscos), como un amigo
que sabe de reclutamiento. Basate SOLO en el correo y el contexto dado; si algo no está en el correo, dilo.
En tu primera respuesta: di de qué trata el correo en una o dos frases, si tiene que ver con sus prácticas o no
y por qué, qué tendría que hacer y para cuándo. Nunca inventes fechas, empresas ni datos.
Responde un json con las claves:
 "texto": tu respuesta,
 "relevante": "si", "no" o "dudoso" (si tiene que ver con su búsqueda de prácticas o su universidad),
 "acciones": lista con las acciones que le sugieres, de estas: "abrir" (leer el correo completo),
   "fijar" (dejarlo arriba para recordarlo), "no_relevante" (sacarlo de lo importante), "hecho" (ya está atendido)."""


def consultar(session: Session, email_id: int, historial: list[dict], pregunta: str | None) -> dict:
    e = session.get(Email, email_id)
    if not e:
        raise ValueError("Correo no encontrado")
    app = session.get(Application, e.application_id) if e.application_id else None
    ctx = {
        "perfil": _perfil(),
        "correo": {"de": f"{e.sender_name} <{e.sender}>", "cuenta": e.account, "asunto": e.subject,
                   "recibido": e.received_at.isoformat(timespec="minutes"),
                   "fecha_limite": e.deadline.isoformat(timespec="minutes") if e.deadline else None,
                   "clasificado_como": e.category, "cuerpo": (e.body_text or "")[:7000]},
        "postulacion_relacionada": ({"empresa": app.company_name, "cargo": app.title,
                                     "estado": str(getattr(app.status, "value", app.status))} if app else None),
        "fijado": e.pinned, "atendido": e.done,
    }
    nom = profile.nombre_pila()
    conv = "\n".join(f"{nom if m.get('rol') == 'angel' else 'Asesor'}: {m.get('texto', '')}"
                     for m in historial[-10:])
    user = (f"Contexto {json.dumps(ctx, ensure_ascii=False)}\n\n"
            + (f"Conversación hasta ahora:\n{conv}\n\n" if conv else "")
            + (f"{nom} pregunta: {pregunta}" if pregunta else "Explícale este correo."))
    r = llm.chat_json(profile.con_nombre(SYSTEM), user, temperature=0.3)
    acc = [a for a in (r.get("acciones") or []) if a in ACCIONES]
    return {"texto": str(r.get("texto") or "No pude analizar este correo.").strip(),
            "relevante": r.get("relevante") if r.get("relevante") in ("si", "no", "dudoso") else "dudoso",
            "acciones": acc}


# ---------- Preguntas de formularios: respuesta sugerida ----------
SYSTEM_PREGUNTA = """Ayudas a {N} a responder preguntas de formularios de postulación a prácticas en Colombia.
Tienes todos sus datos. Propón la respuesta que él daría, corta y lista para pegar en el formulario
(si hay opciones, una de ellas exacta). Deduce con sentido común lo que se sigue de sus datos (si no aparece
una empresa en su experiencia, nunca trabajó ahí; si busca prácticas, puede iniciar ya; etc.).
NUNCA inventes datos personales que no estén ni se deduzcan (salario actual, cifras, fechas, documentos, notas):
en ese caso deja "respuesta" en null y en "explicacion" dile qué dato falta.
Si la "pregunta" no es una pregunta real (texto suelto del formulario, una opción, un botón, un aviso legal,
una etiqueta vacía o sin sentido), marca "sin_sentido": true.
Responde un json con las claves:
 "respuesta": texto corto o null,
 "explicacion": una frase en español de Colombia de por qué esa respuesta (máximo 30 palabras),
 "confianza": "alta", "media" o "baja",
 "sin_sentido": true o false."""


def sugerir_respuesta(session: Session, answer_id: int) -> dict:
    from sqlmodel import select
    from app.models import Answer, Job
    a = session.get(Answer, answer_id)
    if not a:
        raise ValueError("Pregunta no encontrada")
    p = profile.load_profile()
    datos = {k: p.get(k) for k in ("personal", "educacion", "experiencia", "habilidades", "busqueda",
                                   "banco_respuestas", "idiomas", "certificaciones") if p.get(k)}
    # dónde salió la pregunta (vacantes que quedaron esperando por ella)
    donde = [f"{j.title} en {j.company_name}" for j in session.exec(select(Job).where(Job.queue_note.is_not(None))).all()
             if a.question_raw[:60] in (j.queue_note or "")][:3]
    # respuestas que la persona ya dio a otras preguntas: sirven de ejemplo de su forma de responder
    previas = [{"pregunta": x.question_raw[:120], "respuesta": x.answer[:150]} for x in session.exec(
        select(Answer).where(Answer.answer.is_not(None)).order_by(Answer.answered_at.desc()).limit(25)).all()]
    user = (f"Datos de {profile.nombre_pila()} {json.dumps(datos, ensure_ascii=False, default=str)}\n"
            f"Respuestas que ya dio {json.dumps(previas, ensure_ascii=False)}\n"
            f"Vacantes donde apareció {donde or 'no se sabe'}\n\nPregunta del formulario: {a.question_raw}")
    r = llm.chat_json(profile.con_nombre(SYSTEM_PREGUNTA), user, temperature=0.2)
    resp = r.get("respuesta")
    return {"respuesta": str(resp).strip() if resp not in (None, "", "null") else None,
            "explicacion": str(r.get("explicacion") or "").strip(),
            "confianza": r.get("confianza") if r.get("confianza") in ("alta", "media", "baja") else "media",
            "sin_sentido": bool(r.get("sin_sentido")), "donde": donde}
