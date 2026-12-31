"""Notificaciones al celular: qué se avisa, cuándo, una sola vez, y a qué aparatos."""
import base64
import json
import os
from datetime import datetime, timedelta

import http_ece
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlmodel import select

from app import notificaciones as N
from app import pruebas
from app.linkedin import Publicacion
from app.models import Answer, Application, CalendarEvent, Email

T = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=1)       # mañana, 10 a. m.
b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")  # noqa: E731


class Celular:
    """Un navegador de mentira: recibe por la red y descifra con su propia llave, como lo haría el celular."""

    def __init__(self, n=1, host="fcm.googleapis.com"):
        self.k, self.auth, self.codigo, self.recibidos, self.cabeceras = ec.generate_private_key(ec.SECP256R1()), os.urandom(16), 201, [], None
        self.url = f"https://{host}/fcm/send/aparato{n}"

    @property
    def suscripcion(self):
        return {"endpoint": self.url, "keys": {"auth": b64(self.auth), "p256dh": b64(
            self.k.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))}}


@pytest.fixture
def red(monkeypatch):
    celulares = {}

    class Http:
        def post(self, url, data=None, headers=None, **k):
            c = celulares[url]
            if c.codigo == 201:
                c.cabeceras = headers
                c.recibidos.append(json.loads(http_ece.decrypt(data, private_key=c.k, auth_secret=c.auth, version="aes128gcm")))
            return type("R", (), {"status_code": c.codigo, "reason": "", "text": "", "content": b"", "headers": {}})()

    monkeypatch.setattr(N, "_sesion_http", Http)
    return celulares


@pytest.fixture
def cel(session, red):
    c = Celular()
    red[c.url] = c
    N.agregar(session, c.suscripcion, "Celular", "sesion-1")
    return c


def correo(session, n, cat, **kw):
    e = Email(account="gmail", message_id=f"n{n}", received_at=T, sender="x@otra.com", category=cat, processed_at=kw.pop("procesado", T),
              needs_attention=kw.pop("atencion", True), **kw)
    session.add(e)
    session.commit()
    return e


def titulos(c):
    return [x["titulo"] for x in c.recibidos]


def test_llega_cifrado_y_una_sola_vez(session, cel):
    e = correo(session, 1, "oferta", company="Empresa Uno", summary="Te ofrecen el cargo")
    assert N.revisar(session, T) == 1 and N.revisar(session, T + timedelta(minutes=3)) == 0
    assert cel.recibidos == [{"titulo": "Te hicieron una oferta: Empresa Uno", "texto": "Te ofrecen el cargo", "url": f"/#correo-{e.id}", "clave": f"correo:{e.id}"}]
    assert cel.cabeceras["Authorization"].startswith("vapid ") and cel.cabeceras["Urgency"] == "high"


def test_no_avisa_lo_viejo_ni_lo_que_no_importa(session, cel):
    correo(session, 1, "oferta", company="Vieja", procesado=datetime.now() - timedelta(hours=1))     # antes de activar
    correo(session, 2, "rechazo", company="No")
    correo(session, 3, "alerta_empleo", company="Portal")
    correo(session, 4, "oferta", company="Atendida", done=True)
    correo(session, 5, "avance_proceso", company="Sin nada que hacer", atencion=False)
    assert N.revisar(session, T) == 0


def test_entrevista_al_llegar_un_dia_y_una_hora_antes(session, cel):
    e = correo(session, 1, "entrevista", company="Empresa Uno")
    inicio = T + timedelta(hours=26)
    for i in (e.id, None):                                                  # la misma cita agendada dos veces
        session.add(CalendarEvent(title="Entrevista", company="Empresa Uno", start=inicio, link="https://meet.google.com/x", tipo="entrevista", email_id=i))
    session.commit()
    N.revisar(session, T)
    N.revisar(session, inicio - timedelta(hours=24))
    N.revisar(session, inicio - timedelta(hours=5))
    N.revisar(session, inicio - timedelta(minutes=60))
    N.revisar(session, inicio - timedelta(minutes=30))
    assert titulos(cel) == ["Empresa Uno te citó a entrevista", "Entrevista con Empresa Uno", "Entrevista con Empresa Uno a las 12:00 p. m."]
    assert cel.recibidos[0]["texto"] == "Mañana a las 12:00 p. m. Tienes el enlace en Inicio"
    assert cel.recibidos[2]["texto"].startswith("Empieza en 60 minutos")


def test_cita_de_hoy_avisada_al_llegar_no_se_repite_enseguida(session, cel):
    e = correo(session, 1, "entrevista", company="Empresa Uno")
    session.add(CalendarEvent(title="Entrevista", company="Empresa Uno", start=T + timedelta(hours=8), tipo="entrevista", email_id=e.id))
    session.commit()
    N.revisar(session, T)
    N.revisar(session, T + timedelta(minutes=3))
    assert titulos(cel) == ["Empresa Uno te citó a entrevista"]


def test_prueba_en_dos_correos_un_aviso_y_sus_plazos(session, cel):
    a = Application(company_name="Empresa Uno", title="Practicante", portal="correo")
    session.add(a)
    session.commit()
    vence = T + timedelta(hours=54)                                         # a las 4 p. m.
    for i in (1, 2):
        e = correo(session, i, "prueba_tecnica", company="Empresa Uno")
        session.add(pruebas.Prueba(email_id=e.id, application_id=a.id, empresa="Empresa Uno", plataforma="Psigma", fecha_limite=vence, duracion="15 minutos", creada_at=T))
    session.commit()
    for falta in (54, 47, 23, 7, 6):
        N.revisar(session, vence - timedelta(hours=falta))
    assert titulos(cel) == ["Empresa Uno te mandó una prueba"] + ["Se vence la prueba de Empresa Uno"] * 3
    N.revisar(session, vence + timedelta(hours=1))
    assert len(cel.recibidos) == 4


def test_de_noche_solo_lo_urgente_y_en_la_manana_todo_junto(session, cel):
    noche = T.replace(hour=23)
    for i in range(5):
        correo(session, i, "documentos", company=f"Empresa {i}", procesado=noche)
    session.add(CalendarEvent(title="Entrevista", company="Turno Noche", start=noche + timedelta(minutes=50), tipo="entrevista"))
    session.commit()
    N.revisar(session, noche)
    assert titulos(cel) == ["Entrevista con Turno Noche a las 11:50 p. m."]
    N.revisar(session, noche + timedelta(hours=8))
    assert titulos(cel)[1:] == ["Tienes 5 novedades"]
    assert N.revisar(session, noche + timedelta(hours=9)) == 0


def test_post_pregunta_y_resumen(session, cel):
    session.add(Publicacion(cuando=T + timedelta(hours=9), texto="Un post", estado="borrador"))
    session.add(Publicacion(cuando=T + timedelta(hours=9), texto="Ya aprobado", estado="aprobada"))
    session.add(Answer(question_raw="Nueva", question_norm="nueva"))
    session.add(Application(company_name="A", title="B", portal="correo", applied_at=T))
    session.commit()
    N.revisar(session, T)
    assert titulos(cel) == ["Un post espera tu aprobación", "1 pregunta de formularios sin responder"]
    N.revisar(session, T.replace(hour=19, minute=1))
    N.revisar(session, T.replace(hour=19, minute=30))
    assert titulos(cel)[2:] == ["Hoy salió 1 postulación"]


def test_apagar_un_tipo(session, cel):
    N.guardar_ajustes({"tipos": {"respuestas": False}})
    correo(session, 1, "oferta", company="Empresa Uno")
    assert N.revisar(session, T) == 0
    with pytest.raises(ValueError):
        N.guardar_ajustes({"desde_h": 30})


def test_sin_internet_lo_intenta_otra_vez_y_el_desinstalado_se_quita(session, cel):
    correo(session, 1, "oferta", company="Empresa Uno")
    cel.codigo = 500
    assert N.revisar(session, T) == 0
    cel.codigo = 201
    assert N.revisar(session, T) == 1
    correo(session, 2, "oferta", company="Empresa Dos")
    cel.codigo = 410
    assert N.revisar(session, T) == 0 and not N.hay_aparatos(session)


@pytest.mark.parametrize("url", ["http://fcm.googleapis.com/x", "https://127.0.0.1/x", "https://fcm.googleapis.com.malo.com/x", "https://malo.com/fcm.googleapis.com",
                                 "https://fcm.googleapis.com:8080/x", "https://xpush.apple.com/x", ""])
def test_no_manda_a_cualquier_direccion(session, url):
    s = Celular().suscripcion | {"endpoint": url}
    with pytest.raises(ValueError):
        N.agregar(session, s, "x", "s")


def test_cerrar_la_sesion_calla_ese_aparato(red):
    """De punta a punta por la API: el celular que se perdió deja de recibir; el otro sigue."""
    from fastapi.testclient import TestClient
    from sqlmodel import Session

    from app.db import engine
    from app.main import app
    pc, movil = TestClient(app), TestClient(app)
    datos = {"correo": "ana@ejemplo.com", "clave": "una-clave-larga-9"}
    assert pc.get("/api/notificaciones").status_code == 401 and pc.get("/sw.js").status_code == 200
    from app import auth, usuario
    uid = auth.registrar("Ana", **datos).id
    pc.post("/api/auth/entrar", json=datos)
    movil.post("/api/auth/entrar", json=datos)
    for cli, n in ((pc, 1), (movil, 2)):
        c = Celular(n)
        red[c.url] = c
        assert cli.post("/api/notificaciones/aparatos", json={"suscripcion": c.suscripcion, "nombre": f"A{n}"}).status_code == 200
    assert pc.post("/api/notificaciones/probar").json() == {"enviadas": 2}
    assert len(base64.urlsafe_b64decode(pc.get("/api/notificaciones").json()["llave"] + "=")) == 65
    assert movil.post("/api/auth/salir").status_code == 200

    with usuario.como(uid), Session(engine()) as s:
        assert [d.nombre for d in s.exec(select(N.Dispositivo)).all()] == ["A1"]
