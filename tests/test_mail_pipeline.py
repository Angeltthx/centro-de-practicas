from datetime import datetime, timedelta

from sqlmodel import select

from app import replies
from app.classify import pipeline, rules
from app.classify.ics import parse_ics
from app.mail.base import parse_rfc822
from app.mail.ingest import store
from app.models import Application, AppStatus, CalendarEvent, Email
from app.seed import seed

ICS = """BEGIN:VCALENDAR
METHOD:REQUEST
BEGIN:VEVENT
DTSTART:20991124T200000Z
DTEND:20991124T210000Z
SUMMARY:Entrevista Practicante Seguridad
LOCATION:Microsoft Teams
DESCRIPTION:Unirse https://teams.microsoft.com/l/meetup-join/abc123
END:VEVENT
END:VCALENDAR"""

RAW = ("From: Laura Pérez <laura@gamared.com>\r\nTo: ana@universidad.edu.co\r\n"
       "Subject: Entrevista Practicante\r\nMessage-ID: <abc@gamared>\r\nDate: Fri, 20 Nov 2026 10:00:00 -0500\r\n"
       "MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=XX\r\n\r\n--XX\r\n"
       "Content-Type: text/html; charset=utf-8\r\n\r\n<p>Hola Ana, te invitamos a entrevista.</p>"
       "<a href='https://teams.microsoft.com/l/meetup-join/abc123'>Unirse</a>\r\n--XX\r\n"
       "Content-Type: text/calendar; method=REQUEST\r\n\r\n" + ICS.replace("\n", "\r\n") + "\r\n--XX--\r\n").encode()


def mk(session, **kw):
    e = Email(account=kw.pop("account", "gmail"), message_id=kw.pop("message_id", f"m{datetime.now().timestamp()}"),
              received_at=kw.pop("received_at", datetime.now()), **kw)
    session.add(e)
    session.commit()
    return e


def test_parse_rfc822_con_ics_y_enlaces():
    m = parse_rfc822(RAW, "gmail")
    assert m.sender == "laura@gamared.com" and m.sender_name == "Laura Pérez"
    assert "te invitamos" in m.body_text and m.ics and "VEVENT" in m.ics
    assert any("teams.microsoft.com" in l for l in m.links)
    assert not m.is_noreply


def test_ics_hora_bogota_y_enlace():
    ev = parse_ics(ICS)
    assert ev["start"] == datetime(2099, 11, 24, 15, 0)
    assert ev["link"].startswith("https://teams.microsoft.com/")


def test_reglas_linkedin_y_alertas():
    c = rules.quick("jobs-noreply@linkedin.com", "Ana, se ha enviado tu solicitud a Alfa Tech", "", True)
    assert c.category == "confirmacion_postulacion" and c.company == "Alfa Tech"
    c = rules.quick("jobalerts-noreply@linkedin.com", "Nuevas vacantes para practicante", "", True)
    assert c.category == "alerta_empleo"


def test_palabras_clave_sin_ia_mandan_lo_dudoso_a_atencion(session):
    e = mk(session, sender="talento@empresa.com", sender_name="Talento", subject="Prueba técnica",
           body_text="Te enviamos la prueba técnica de HackerRank, tienes hasta el viernes")
    pipeline.process_email(session, e, allow_send=False)
    assert e.category == "prueba_tecnica" and e.needs_attention


def test_confirmacion_linkedin_actualiza_postulacion(session):
    seed(session)
    e = mk(session, sender="jobs-noreply@linkedin.com", subject="Ana, se ha enviado tu solicitud a Alfa Tech",
           body_text="", is_noreply=True)
    pipeline.process_email(session, e, allow_send=False)
    app = session.get(Application, e.application_id)
    assert app.company_name == "Alfa Tech"


def test_rechazo_humano_responde_solo_y_actualiza_estado(session, monkeypatch):
    seed(session)
    sent = {}
    monkeypatch.setattr(pipeline, "llm_classify", lambda e: rules.Classification(
        "rechazo", 0.95, company="Beta Pagos", is_human_sender=True, source="deepseek"))
    monkeypatch.setattr(replies, "send", lambda email, body: sent.setdefault("body", body))
    e = mk(session, sender="paula.diaz@betapagos.com", sender_name="Paula Díaz",
           subject="Thank you for your interest in Beta Pagos!",
           body_text="Dear Ana, thank you for your application. We regret to inform you that the position has been filled.")
    pipeline.process_email(session, e)
    assert e.reply_sent and "Hi Paula" in sent["body"]
    assert session.get(Application, e.application_id).status == AppStatus.rechazada


def test_noreply_nunca_se_responde(session, monkeypatch):
    monkeypatch.setattr(pipeline, "llm_classify", lambda e: rules.Classification(
        "rechazo", 0.95, company="X", is_human_sender=True, source="deepseek"))
    monkeypatch.setattr(replies, "send", lambda *a: (_ for _ in ()).throw(AssertionError("no debía enviar")))
    e = mk(session, sender="no-reply@x.com", subject="Update", body_text="We regret", is_noreply=True)
    pipeline.process_email(session, e)
    assert e.reply_sent is None


def test_entrevista_con_ics_se_agenda_y_confirma(session, monkeypatch):
    sent = {}
    monkeypatch.setattr(pipeline, "llm_classify", lambda e: rules.Classification(
        "entrevista", 0.9, company="Gama Red", is_human_sender=True, source="deepseek"))
    monkeypatch.setattr(replies, "send", lambda email, body: sent.setdefault("body", body))
    m = parse_rfc822(RAW, "gmail")
    store(session, [m])
    e = session.exec(select(Email)).first()
    pipeline.process_email(session, e)
    ev = session.exec(select(CalendarEvent)).first()
    assert ev and ev.start == datetime(2099, 11, 24, 15, 0) and ev.confirmed
    assert ":" not in sent["body"].split("\n")[0]          # estilo sin dos puntos
    assert "3 p. m." in sent["body"]


def test_oferta_nunca_responde_y_va_a_atencion(session, monkeypatch):
    monkeypatch.setattr(pipeline, "llm_classify", lambda e: rules.Classification(
        "oferta", 0.95, company="X", is_human_sender=True, source="deepseek"))
    monkeypatch.setattr(replies, "send", lambda *a: (_ for _ in ()).throw(AssertionError("no debía enviar")))
    e = mk(session, sender="rrhh@empresa.co", subject="Oferta", body_text="Te ofrecemos la práctica, salario 2.000.000")
    pipeline.process_email(session, e)
    assert e.needs_attention and e.reply_sent is None


def test_disponibilidad_propone_tres_franjas(session, monkeypatch):
    sent = {}
    monkeypatch.setattr(pipeline, "llm_classify", lambda e: rules.Classification(
        "disponibilidad", 0.9, company="EY", is_human_sender=True, source="deepseek"))
    monkeypatch.setattr(replies, "send", lambda email, body: sent.setdefault("body", body))
    e = mk(session, sender="ana@ey.com", sender_name="Ana Gómez", subject="Agendemos",
           body_text="Hola Ana, ¿cuál es tu disponibilidad esta semana para una entrevista?")
    pipeline.process_email(session, e)
    body = sent["body"].split("\n")[0]
    assert body.startswith("Hola Ana") and body.count(" el ") >= 3 and ":" not in body


def test_respuesta_de_empresa_por_correo_se_reconoce_por_remitente(session):
    app = Application(company_name="Banco Uno", title="Practicante", portal="correo",
                      portal_url="mailto:talento@bancouno.com.co", status=AppStatus.enviada)
    otra = Application(company_name="Empresa Dos", title="Practicante", portal="correo",
                       portal_url="mailto:talento@empresados.com", status=AppStatus.enviada)
    session.add_all([app, otra])
    session.commit()
    # Escribe otra persona del mismo dominio, con un texto que las reglas no reconocen
    e = mk(session, sender="otra.persona@bancouno.com.co", sender_name="Selección",
           subject="Hola", body_text="Buen día, ¿nos confirmas tu número de celular?")
    pipeline.process_email(session, e, allow_send=False)
    assert e.application_id == app.id and e.needs_attention
    # Un gmail cualquiera no se empareja por dominio
    e2 = mk(session, sender="alguien@gmail.com", subject="Hola", body_text="Promoción")
    pipeline.process_email(session, e2, allow_send=False)
    assert e2.application_id is None
