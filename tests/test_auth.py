"""Cuentas y sesiones del panel (fase 1 de PLAN_SESIONES.md)."""
import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

os.environ.setdefault("CP_NO_SCHEDULER", "1")

from app import auth, main  # noqa: E402
from app.main import app  # noqa: E402

CLAVE = "una-clave-larga-1"


@pytest.fixture(autouse=True)
def central():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    viejo = auth._engine
    auth.usar_engine(eng)
    yield eng
    auth._engine = viejo


@pytest.fixture
def client():
    return TestClient(app)   # sin "with": no arranca el reloj ni toca la base real


def registrar(c, correo="ana@ejemplo.com", clave=CLAVE, nombre="Ana Pérez"):
    return c.post("/api/auth/registro", json={"nombre": nombre, "correo": correo, "clave": clave})


def test_api_sin_sesion_pide_entrar(client):
    assert client.get("/api/resumen").status_code == 401
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/yo").status_code == 401


def test_primer_registro_es_admin_y_luego_se_cierra(client):
    assert client.get("/api/auth/estado").json() == {"registro_abierto": True}
    r = registrar(client)
    assert r.status_code == 200
    assert r.json()["rol"] == "admin" and r.json()["iniciales"] == "AP"
    assert client.get("/api/auth/yo").json()["correo"] == "ana@ejemplo.com"
    assert client.get("/api/auth/estado").json() == {"registro_abierto": False}
    otro = TestClient(app)
    assert registrar(otro, "otra@ejemplo.com").status_code == 403


def test_cookie_protegida_y_token_no_guardado(client, central):
    r = registrar(client)
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    token = client.cookies.get(auth.COOKIE)
    with Session(central) as s:
        guardados = [x.token_hash for x in s.exec(select(auth.Sesion)).all()]
        clave_hash = s.exec(select(auth.Usuario)).one().clave_hash
    assert token not in guardados and auth._hash_token(token) in guardados
    assert CLAVE not in clave_hash and clave_hash.startswith("$argon2")


def test_validaciones_de_registro(client):
    assert registrar(client, clave="corta").status_code == 400
    assert registrar(client, correo="no-es-correo").status_code == 400
    assert registrar(client, nombre=" ").status_code == 400


def test_entrar_salir_y_clave_mala(client):
    registrar(client)
    otro = TestClient(app)
    mala = otro.post("/api/auth/entrar", json={"correo": "ana@ejemplo.com", "clave": "equivocada-123"})
    nadie = otro.post("/api/auth/entrar", json={"correo": "nadie@ejemplo.com", "clave": "equivocada-123"})
    assert mala.status_code == nadie.status_code == 401
    assert mala.json()["detail"] == nadie.json()["detail"]     # no revela si el correo existe
    ok = otro.post("/api/auth/entrar", json={"correo": " ANA@ejemplo.com ", "clave": CLAVE})
    assert ok.status_code == 200
    assert otro.get("/api/auth/yo").status_code == 200
    token = otro.cookies.get(auth.COOKIE)
    otro.post("/api/auth/salir")
    assert auth.validar(token) is None
    otro.cookies.set(auth.COOKIE, token)                       # aunque alguien guardara el token viejo
    assert otro.get("/api/auth/yo").status_code == 401


def test_limite_de_intentos(client):
    registrar(client)
    otro = TestClient(app)
    for _ in range(auth.MAX_INTENTOS):
        otro.post("/api/auth/entrar", json={"correo": "ana@ejemplo.com", "clave": "equivocada-123"})
    r = otro.post("/api/auth/entrar", json={"correo": "ana@ejemplo.com", "clave": CLAVE})
    assert r.status_code == 429                                 # ni con la clave buena, hasta que pase la ventana


def test_token_alterado_o_vencido(client, central):
    registrar(client)
    token = client.cookies.get(auth.COOKIE)
    assert auth.validar(token[:-1] + ("A" if token[-1] != "A" else "B")) is None
    assert auth.validar("x" * 500) is None
    with Session(central) as s:
        ses = s.exec(select(auth.Sesion)).one()
        ses.ultimo_uso = auth.now() - auth.INACTIVIDAD - timedelta(minutes=1)
        s.add(ses)
        s.commit()
    assert auth.validar(token) is None                          # 7 días sin uso
    assert client.get("/api/auth/yo").status_code == 401


def test_sesion_se_renueva_con_el_uso(client, central):
    registrar(client)
    token = client.cookies.get(auth.COOKIE)
    with Session(central) as s:
        ses = s.exec(select(auth.Sesion)).one()
        ses.ultimo_uso = auth.now() - timedelta(days=2)
        ses.vence = auth.now() + timedelta(days=1)
        s.add(ses)
        s.commit()
    assert auth.validar(token) is not None
    with Session(central) as s:
        ses = s.exec(select(auth.Sesion)).one()
    assert ses.vence > auth.now() + timedelta(days=29)


def test_origen_ajeno_rechazado(client):
    registrar(client)
    r = client.post("/api/auth/salir", headers={"Origin": "https://sitio-malo.com"})
    assert r.status_code == 403
    assert client.get("/api/auth/yo").status_code == 200        # la sesión sigue
    assert client.post("/api/auth/salir", headers={"Origin": "http://testserver"}).status_code == 200


def test_cambiar_clave_cierra_sesiones(client):
    registrar(client)
    token = client.cookies.get(auth.COOKIE)
    auth.cambiar_clave("ana@ejemplo.com", "otra-clave-larga-2")
    assert auth.validar(token) is None
    otro = TestClient(app)
    assert otro.post("/api/auth/entrar", json={"correo": "ana@ejemplo.com", "clave": CLAVE}).status_code == 401
    assert otro.post("/api/auth/entrar",
                     json={"correo": "ana@ejemplo.com", "clave": "otra-clave-larga-2"}).status_code == 200


def _envejecer(central, **atras):
    with Session(central) as s:
        ses = s.exec(select(auth.Sesion)).one()
        ses.ultimo_uso -= timedelta(**atras)
        ses.vence -= timedelta(**atras)
        s.add(ses)
        s.commit()


def test_en_este_pc_la_sesion_dura_hasta_cerrarla(central, monkeypatch):
    monkeypatch.setattr(main, "_ip", lambda r: "127.0.0.1")
    pc = TestClient(app, base_url="http://127.0.0.1:8765")
    r = registrar(pc)
    assert f"max-age={400 * 86400}" in r.headers["set-cookie"].lower()
    _envejecer(central, days=200)
    r = pc.get("/api/auth/yo")
    assert r.status_code == 200 and "max-age=34560000" in r.headers["set-cookie"].lower()
    _envejecer(central, days=200)
    assert pc.get("/api/auth/yo").status_code == 200 and auth.sesiones_activas(1) == 1
    token = pc.cookies.get(auth.COOKIE)
    pc.post("/api/auth/salir")
    assert auth.validar(token, en_pc=True) is None              # cerrar sesión sí la termina


def test_sesion_que_ya_estaba_abierta_en_el_pc_queda_fija(central, monkeypatch):
    monkeypatch.setattr(main, "_ip", lambda r: "127.0.0.1")
    pc = TestClient(app, base_url="http://127.0.0.1:8765")
    registrar(pc)
    with Session(central) as s:
        ses = s.exec(select(auth.Sesion)).one()
        ses.vence = auth.now() + auth.DURACION
        s.add(ses)
        s.commit()
    assert pc.get("/api/auth/yo").status_code == 200
    _envejecer(central, days=60)
    assert pc.get("/api/auth/yo").status_code == 200


def test_fuera_del_pc_sigue_venciendo(client, central):
    registrar(client)
    _envejecer(central, days=8)
    assert client.get("/api/auth/yo").status_code == 401
