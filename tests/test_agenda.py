"""La agenda solo muestra lo de trabajo."""
from datetime import datetime, timedelta

import pytest
from sqlmodel import select

from app import agenda, schedule
from app.classify import pipeline, rules
from app.models import Application, AppStatus, CalendarEvent, Email

CUANDO = datetime(2099, 11, 24, 15, 0)
ICS = ("BEGIN:VCALENDAR\nMETHOD:{m}\nBEGIN:VEVENT\nDTSTART:20991124T200000Z\nDTEND:20991124T210000Z\n"
       "SUMMARY:{t}\nEND:VEVENT\nEND:VCALENDAR")


def correo(session, monkeypatch, n, cat, tipo, empresa=None, ics=None, meeting=True, **kw):
    c = rules.Classification(cat, 0.9, company=empresa, source="deepseek", meeting_type=tipo,
                             meeting={"start": CUANDO} if meeting else None)
    monkeypatch.setattr(pipeline, "llm_classify", lambda e: c)
    e = Email(account="gmail", message_id=f"a{n}", received_at=datetime.now(), sender=kw.pop("sender", "x@otra.com"),
              subject=kw.pop("subject", "Asunto"), body_text=kw.pop("body", "texto"), ics=ics, **kw)
    session.add(e)
    session.commit()
    pipeline.process_email(session, e, allow_send=False)
    return e


def eventos(session, *cond):
    return session.exec(select(CalendarEvent).where(*cond)).all()


@pytest.mark.parametrize("cat,tipo", [("otro", "publicidad"), ("alerta_empleo", "publicidad"), ("otro", None),
                                      ("alerta_empleo", "feria_empleo")])
def test_publicidad_no_entra(session, monkeypatch, cat, tipo):
    correo(session, monkeypatch, 1, cat, tipo, "MongoDB")
    assert not eventos(session)


@pytest.mark.parametrize("tipo", ["personal", None])
def test_cita_medica_no_se_ve_pero_ocupa_la_hora(session, monkeypatch, tipo):
    e = correo(session, monkeypatch, 1, "otro", tipo, ics=ICS.format(m="REQUEST", t="Cita"), subject="Su cita")
    assert e.category == "otro"
    assert not eventos(session, agenda.visibles())
    assert schedule.conflicts(session, CUANDO, CUANDO + timedelta(hours=1))


@pytest.mark.parametrize("cat,tipo,titulo", [("entrevista", "entrevista", "Entrevista Gama Red"),
                                             ("prueba_tecnica", "prueba", "Prueba Gama Red"),
                                             ("otro", "reunion_trabajo", "Reunión con Gama Red"),
                                             ("entrevista", None, "Entrevista Gama Red")])
def test_lo_de_trabajo_entra_con_su_nombre(session, monkeypatch, cat, tipo, titulo):
    correo(session, monkeypatch, 1, cat, tipo, "Gama Red")
    assert [e.title for e in eventos(session, agenda.visibles())] == [titulo]


def test_invitacion_de_entrevista_sin_ia_se_reconoce(session, monkeypatch):
    e = correo(session, monkeypatch, 1, "otro", None, "Gama Red", ics=ICS.format(m="REQUEST", t="Entrevista practicante"))
    assert e.category == "entrevista" and len(eventos(session, agenda.visibles())) == 1


def test_empresa_donde_me_postule_nunca_se_esconde(session, monkeypatch):
    session.add(Application(company_name="Banco Uno", title="Practicante", portal="correo",
                            portal_url="mailto:ana@bancouno.com.co", status=AppStatus.enviada))
    session.commit()
    correo(session, monkeypatch, 1, "otro", "publicidad", "Banco Uno", sender="ana@bancouno.com.co")
    assert len(eventos(session, agenda.visibles())) == 1


def test_recordatorio_no_duplica_y_conserva_enlace(session, monkeypatch):
    correo(session, monkeypatch, 1, "entrevista", "entrevista", "SISMEDICA S.A.S.")
    ev = eventos(session)[0]
    ev.link, ev.confirmed = "https://meet.google.com/abc", True
    session.commit()
    e2 = correo(session, monkeypatch, 2, "entrevista", "entrevista", "Sismedica")
    evs = eventos(session)
    assert len(evs) == 1 and evs[0].link and evs[0].confirmed and evs[0].email_id == e2.id
    correo(session, monkeypatch, 3, "entrevista", "entrevista", "Otra Empresa")
    assert len(eventos(session)) == 2


def test_cancelacion_en_otro_correo_quita_el_evento(session, monkeypatch):
    correo(session, monkeypatch, 1, "entrevista", "entrevista", "Gama Red")
    correo(session, monkeypatch, 2, "entrevista", "entrevista", "Gama Red", ics=ICS.format(m="CANCEL", t="Entrevista"))
    assert not eventos(session)


def test_prueba_con_hora_fija_no_repite_vencimiento(session, monkeypatch):
    e = correo(session, monkeypatch, 1, "prueba_tecnica", "prueba", "Delta")
    assert agenda.cubre_vencimiento(session, e.id, None, CUANDO + timedelta(hours=1))
    assert not agenda.cubre_vencimiento(session, e.id, None, CUANDO + timedelta(days=2))


def test_reunion_de_trabajo_marcada_otro_igual_avisa(session, monkeypatch):
    e = correo(session, monkeypatch, 1, "otro", "reunion_trabajo", "Gama Red")
    assert e.category == "mensaje_reclutador" and e.needs_attention


def test_una_prueba_avisada_en_dos_correos_sale_una_vez(session, monkeypatch):
    """Inicio muestra una sola tarjeta con los datos de los dos correos, y presentarla cierra los dos."""
    from app import pruebas
    monkeypatch.setattr(pruebas, "_notificar", lambda *a: None)
    apps = [Application(company_name=f"Empresa {i}", title="Practicante", portal="correo") for i in (1, 2)]
    session.add_all(apps)
    session.commit()

    def prueba(n, a, **kw):
        e = Email(account="gmail", message_id=f"p{n}", received_at=datetime.now(), sender="x@otra.com", subject="Prueba",
                  body_text="", needs_attention=True)
        session.add(e)
        session.commit()
        p = pruebas.Prueba(email_id=e.id, application_id=a.id, empresa=a.company_name, **kw)
        session.add(p)
        session.commit()
        return p

    una = prueba(1, apps[0], plataforma="Nawaiam", requisitos="Audífonos", tiene_clave=True)
    otra = prueba(2, apps[0], plataforma="nawaiam", enlace="https://ejemplo.com/p", fecha_limite=CUANDO)
    distinta = prueba(3, apps[0], plataforma="Nawaiam", fecha_limite=CUANDO + timedelta(days=2))
    ajena = prueba(4, apps[1], plataforma="Nawaiam")
    sin_plataforma = [prueba(n, apps[1]) for n in (5, 6)]                    # no hay cómo saber si son la misma

    l = {tuple(sorted(x["email_ids"])): x for x in pruebas.lista(session)}
    assert set(l) == {(una.email_id, otra.email_id), (distinta.email_id,), (ajena.email_id,),
                      *((p.email_id,) for p in sin_plataforma)}
    j = l[(una.email_id, otra.email_id)]
    assert (j["id"], j["enlace"], j["requisitos"], j["clave_id"]) == (otra.id, "https://ejemplo.com/p", "Audífonos", una.id)
    assert len(pruebas.recordatorios(session, datetime(2099, 11, 23, 16))) == 4 and \
        not pruebas.recordatorios(session, datetime(2099, 11, 23, 16))       # un aviso por prueba, no por correo

    pruebas.marcar_presentada(session, otra.id)
    for p in (una, otra, distinta, ajena):
        session.refresh(p)
    assert (una.estado, otra.estado, distinta.estado, ajena.estado) == ("presentada", "presentada", "pendiente", "pendiente")
    assert session.get(Email, una.email_id).done
