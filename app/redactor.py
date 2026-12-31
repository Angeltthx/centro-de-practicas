"""Redactor de respuestas: DeepSeek escribe, como el usuario, la respuesta a un correo que la pide. el usuario la lee, la
edita o le pide cambios («agrégale que puedo el jueves», «más corta», «en inglés») y, si quiere, la envía desde
la misma cuenta que recibió el correo. Nada se envía sin que el usuario le dé Enviar.

Reglas: solo hechos del perfil, del correo y de la agenda; lo que no se sabe queda como [COMPLETAR: …] y no se
deja enviar hasta que el usuario lo llene."""
from __future__ import annotations

import json
import re
from datetime import datetime

from sqlmodel import Session

from app import llm, profile
from app.models import Application, Email

PENDIENTE_RE = re.compile(r"\[COMPLETAR[^\]]*\]", re.I)


def _contexto(session: Session, e: Email) -> dict:
    p = profile.load_profile()
    per, ed, bu = p.get("personal") or {}, p.get("educacion") or {}, p.get("busqueda") or {}
    app = session.get(Application, e.application_id) if e.application_id else None
    try:
        from app.schedule import fecha_en, fecha_es, free_slots
        slots = free_slots(session, 4)
        libres = {"es": [fecha_es(s) for s in slots], "en": [fecha_en(s) for s in slots]}
    except Exception:  # noqa: BLE001
        libres = {}
    return {
        "hoy": datetime.now().strftime("%Y-%m-%d (%A)"),
        "candidato": {
            "nombre": per.get("nombre_completo"), "telefono": per.get("telefono"), "correo": per.get("correo_postulaciones"),
            "linkedin": per.get("linkedin"), "ciudad": per.get("ciudad"),
            "estudios": f"{ed.get('carrera')} en {ed.get('universidad')}, semestre {ed.get('semestre')}, grado estimado {ed.get('grado_estimado')}",
            "experiencia": [f"{x.get('cargo')} en {x.get('empresa')} ({x.get('inicio')} a {x.get('fin') or 'hoy'})"
                            for x in (p.get("experiencia") or [])],
            "ingles": (p.get("habilidades") or {}).get("ingles"),
            "practica": f"busca práctica de {bu.get('duracion_meses')} meses, {bu.get('jornada')}, inicio {bu.get('inicio_preferido')}, "
                        f"tiene aval de la universidad, aspiración {bu.get('aspiracion_salarial_cop')} COP",
            "proyecto": (p.get("proyecto_grado") or {}).get("descripcion_publica"),
        },
        "horarios_libres_para_entrevista": libres,
        "postulacion": {"empresa": app.company_name, "cargo": app.title, "estado": app.status.value} if app else None,
    }


SISTEMA = """Escribes, en nombre de {N}, la respuesta a un correo de reclutamiento (o de su universidad). La
respuesta la va a leer {N} antes de enviarla.
Reglas:
1) Primera persona, tono cordial y profesional, natural (no suenes a plantilla ni a IA), breve: lo justo para
   responder lo que preguntan. Saludo con el nombre de quien escribe si se sabe, cierre y firma con el nombre de
   {N} (y su teléfono si sirve para coordinar).
2) Responde en el MISMO idioma del correo.
3) Usa solo hechos del contexto (perfil, correo, agenda). Si piden disponibilidad, ofrece 2 o 3 de los horarios
   libres dados. Si preguntan algo que no está en el contexto (un documento, un dato, una preferencia), NO lo
   inventes: escribe [COMPLETAR: qué falta] en ese lugar.
4) Nunca aceptes ni rechaces una oferta, ni negocies salario, salvo que {N} lo pida en sus instrucciones.
5) Si {N} da instrucciones, aplícalas sobre el borrador actual sin perder lo que ya estaba bien.
6) Texto plano, sin markdown, sin asteriscos.
Responde un json {"cuerpo": "texto completo del correo", "faltan": ["lo que quedó por completar"],
"nota": "una frase para {N} si hay algo que deba revisar, o null"}."""


def redactar(session: Session, email_id: int, borrador: str | None = None, instruccion: str | None = None) -> dict:
    e = session.get(Email, email_id)
    if not e:
        raise ValueError("Correo no encontrado")
    ctx = _contexto(session, e)
    user = (f"Contexto {json.dumps(ctx, ensure_ascii=False, default=str)}\n\n"
            f"Correo recibido\nDe {e.sender_name} <{e.sender}>\nAsunto {e.subject}\nFecha {e.received_at}\n\n"
            f"{(e.body_text or '')[:7000]}")
    if borrador:
        user += f"\n\nBorrador actual (pudo haberlo editado; respeta sus cambios)\n{borrador}"
    if instruccion:
        user += f"\n\nInstrucciones de {profile.nombre_pila()} para esta versión\n{instruccion}"
    d = llm.chat_json(profile.con_nombre(SISTEMA), user, temperature=0.4)
    cuerpo = (d.get("cuerpo") or "").strip()
    return {"cuerpo": cuerpo, "faltan": [str(x) for x in (d.get("faltan") or []) if x] or PENDIENTE_RE.findall(cuerpo),
            "nota": d.get("nota"), "para": e.sender, "asunto": e.subject,
            "puede_adjuntar": not e.message_id.startswith("owa:")}


def enviar(session: Session, email_id: int, cuerpo: str, adjuntar_cv: bool = False) -> str:
    """Envía la respuesta desde la cuenta que recibió el correo, en el mismo hilo."""
    e = session.get(Email, email_id)
    if not e:
        raise ValueError("Correo no encontrado")
    cuerpo = (cuerpo or "").strip()
    if not cuerpo:
        raise ValueError("La respuesta está vacía")
    if PENDIENTE_RE.search(cuerpo):
        raise ValueError("Todavía hay partes por completar ([COMPLETAR …]): llénalas antes de enviar")
    if e.is_noreply:
        raise ValueError("Ese correo viene de una dirección que no recibe respuestas (noreply)")
    adjuntos = []
    if adjuntar_cv:
        if e.message_id.startswith("owa:"):
            raise ValueError("Desde el correo de la U todavía no puedo adjuntar archivos")
        from app.portals.forms import cv_path
        cv = cv_path()
        if not cv:
            raise ValueError("No encontré tu hoja de vida para adjuntarla")
        adjuntos.append(cv)
    if e.message_id.startswith("owa:"):
        from app.mail import outlook
        mid = outlook.send_reply(e.thread_id or e.message_id[4:], cuerpo)
    else:
        from app.mail import gmail
        mid = gmail.send_reply(e.sender, e.subject, cuerpo, in_reply_to=e.message_id, adjuntos=adjuntos)
    e.reply_sent = cuerpo
    e.action_taken = "respondido desde el Centro (redactado con DeepSeek)"
    e.needs_attention = False
    e.done = True
    session.add(e)
    session.commit()
    return mid
