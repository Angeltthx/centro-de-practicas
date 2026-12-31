"""Fase 5 de PLAN_SESIONES.md: lista para el servidor (recuperar contraseña, avisos, admin, IA compartida, respaldo)."""
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import auth, avisos, cuotas, llm, respaldo, usuario, vault
from app.main import app

CLAVE = "una-clave-larga-1"


@pytest.fixture(autouse=True)
def central(monkeypatch, datos_aislados):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    viejo = auth._engine
    auth.usar_engine(eng)
    auth._confirmadas.clear()
    monkeypatch.setattr(cuotas, "DATA", datos_aislados)
    monkeypatch.setattr(respaldo, "DATA", datos_aislados)
    yield eng
    auth._engine = viejo


@pytest.fixture
def correos(monkeypatch):
    enviados = []
    monkeypatch.setattr(avisos, "enviar_luego", lambda para, asunto, cuerpo: enviados.append((para, asunto, cuerpo)))
    return enviados


def registrar(nombre, correo, codigo=""):
    c = TestClient(app)
    r = c.post("/api/auth/registro", json={"nombre": nombre, "correo": correo, "clave": CLAVE, "codigo": codigo})
    assert r.status_code == 200, r.text
    return c, r.json()


def dos():
    admin, a = registrar("Ana Pérez", "ana@ejemplo.com")
    codigo = admin.post("/api/auth/invitaciones", json={}).json()["codigo"]
    c, b = registrar("Laura Pérez", "laura@ejemplo.com", codigo)
    return admin, a, c, b


def confirmar(c):
    assert c.post("/api/auth/confirmar", json={"clave": CLAVE}).status_code == 200


# ---------- recuperar contraseña ----------
def test_recuperar_contrasena(correos):
    admin, a, c, b = dos()
    anon = TestClient(app)
    assert anon.post("/api/auth/recuperar", json={"correo": "nadie@ejemplo.com"}).json() == {"ok": True}
    assert correos == []                                         # no existe: misma respuesta, sin correo
    assert anon.post("/api/auth/recuperar", json={"correo": "LAURA@ejemplo.com"}).json() == {"ok": True}
    assert len(correos) == 1 and correos[0][0] == "laura@ejemplo.com"
    token = re.search(r"restablecer=([\w-]+)", correos[0][2]).group(1)
    r = anon.post("/api/auth/restablecer", json={"token": token, "clave": "nueva-clave-larga-2"})
    assert r.status_code == 200 and r.json()["correo"] == "laura@ejemplo.com"
    assert anon.get("/api/auth/yo").status_code == 200            # quedó adentro
    assert c.get("/api/auth/yo").status_code == 401               # la sesión de antes se cerró
    otra = TestClient(app)
    assert otra.post("/api/auth/restablecer", json={"token": token, "clave": "otra-clave-larga-3"}).status_code == 400
    assert otra.post("/api/auth/entrar", json={"correo": "laura@ejemplo.com", "clave": "nueva-clave-larga-2"}).status_code == 200
    with Session(auth.engine()) as s:                            # el token no se guarda tal cual
        assert all(token not in x.token_hash for x in s.exec(select(auth.Recuperacion)).all())


def test_recuperar_tiene_limite_y_vence(correos):
    dos()
    anon = TestClient(app)
    for _ in range(5):
        anon.post("/api/auth/recuperar", json={"correo": "laura@ejemplo.com"})
    assert len(correos) == auth.MAX_RECUPERACIONES               # 3 por hora
    token = re.search(r"restablecer=([\w-]+)", correos[0][2]).group(1)
    with Session(auth.engine()) as s:
        for r in s.exec(select(auth.Recuperacion)).all():
            r.vence = auth.now() - timedelta(minutes=1)
            s.add(r)
        s.commit()
    r = anon.post("/api/auth/restablecer", json={"token": token, "clave": "nueva-clave-larga-2"})
    assert r.status_code == 400 and "venció" in r.json()["detail"]


def test_aviso_de_ingreso_desde_ip_nueva(correos):
    dos()
    TestClient(app).post("/api/auth/entrar", json={"correo": "laura@ejemplo.com", "clave": CLAVE})
    assert correos == []                                          # misma IP de siempre (y el primer ingreso no avisa)
    with Session(auth.engine()) as s:                             # como si los ingresos anteriores fueran desde otra IP
        for i in s.exec(select(auth.Intento)).all():
            i.ip = "200.1.2.3"
            s.add(i)
        s.commit()
    TestClient(app).post("/api/auth/entrar", json={"correo": "laura@ejemplo.com", "clave": CLAVE})
    assert len(correos) == 1 and "Nuevo ingreso" in correos[0][1] and correos[0][0] == "laura@ejemplo.com"


# ---------- administrar cuentas ----------
def test_administrar_cuentas():
    admin, a, c, b = dos()
    assert c.get("/api/admin/usuarios").status_code == 403        # Laura no es admin
    lista = admin.get("/api/admin/usuarios").json()["usuarios"]
    assert [x["correo"] for x in lista] == ["ana@ejemplo.com", "laura@ejemplo.com"]
    assert admin.put(f"/api/admin/usuarios/{b['id']}", json={"activo": False}).status_code == 403   # pide contraseña
    confirmar(admin)
    assert admin.put(f"/api/admin/usuarios/{a['id']}", json={"activo": False}).status_code == 400   # a sí mismo no
    assert admin.put(f"/api/admin/usuarios/{b['id']}", json={"activo": False}).status_code == 200
    assert c.get("/api/auth/yo").status_code == 401               # sus sesiones se cerraron
    assert TestClient(app).post("/api/auth/entrar", json={"correo": "laura@ejemplo.com", "clave": CLAVE}).status_code == 401
    from app import tasks
    assert b["id"] not in tasks.usuarios_activos()                # el reloj ya no trabaja por ella
    assert admin.put(f"/api/admin/usuarios/{b['id']}", json={"activo": True}).status_code == 200
    assert admin.put(f"/api/admin/usuarios/{b['id']}", json={"limite_ia": 5}).status_code == 200
    assert cuotas.limite_ia(b["id"]) == 5
    assert admin.put(f"/api/admin/usuarios/{b['id']}", json={"limite_ia": "mucho"}).status_code == 400


# ---------- DeepSeek compartido con límite ----------
def test_ia_compartida_con_limite(monkeypatch):
    guardado = {}
    monkeypatch.setattr(vault, "_usar_archivo", lambda: False)
    monkeypatch.setattr(vault.keyring, "get_password", lambda svc, k: guardado.get(k))
    monkeypatch.setattr(vault.keyring, "set_password", lambda svc, k, v: guardado.__setitem__(k, v))
    admin, a, c, b = dos()
    usuario.carpeta(a["id"]).joinpath(usuario.MARCA_DUENO).write_text("x")
    with usuario.como(b["id"]):
        assert llm.origen() == (None, "ninguna")
    with usuario.como(a["id"]):
        vault.set_secret("deepseek_api_key", "sk-del-dueno")
    cuotas.poner_limite_ia(b["id"], 2)
    with usuario.como(b["id"]):
        assert llm.origen() == ("sk-del-dueno", "compartida")
        llm.client()
        llm.client()
        with pytest.raises(llm.LLMNotConfigured, match="límite diario"):
            llm.client()                                          # la tercera del día ya no
        assert cuotas.uso_ia(b["id"]) == 2
    with usuario.como(a["id"]):                                   # el dueño no tiene límite
        for _ in range(5):
            llm.client()
        assert cuotas.uso_ia(a["id"]) == 0


# ---------- respaldo ----------
def test_respaldo_diario(datos_aislados):
    admin, a, c, b = dos()
    carpeta = usuario.carpeta(b["id"])
    (carpeta / "sessions" / "linkedin").mkdir(parents=True)
    (carpeta / "sessions" / "linkedin" / "pesado.bin").write_bytes(b"x" * 1000)
    (carpeta / "cv").mkdir(exist_ok=True)
    (carpeta / "cv" / "Hoja_de_vida.pdf").write_bytes(b"%PDF")
    import sqlite3
    with auth.engine().connect() as conn:                         # en las pruebas central.db vive en memoria
        destino = sqlite3.connect(datos_aislados / "central.db")
        conn.connection.dbapi_connection.backup(destino)
        destino.close()
    d = respaldo.crear()
    assert (d / "central.db").exists()
    copia = d / "usuarios" / str(b["id"])
    assert (copia / "profile.yaml").exists() and (copia / "cv" / "Hoja_de_vida.pdf").exists()
    assert not (copia / "sessions").exists()                      # los perfiles de navegador no
    con = sqlite3.connect(d / "central.db")
    assert con.execute("select count(*) from usuario").fetchone()[0] == 2
    con.close()
    for i in range(1, 10):                                        # solo quedan los últimos 7
        respaldo.crear(date.today() - timedelta(days=i))
    assert len([p for p in (datos_aislados / "respaldos").iterdir()]) == respaldo.GUARDAR


# ---------- cabeceras ----------
def test_cabeceras_de_seguridad():
    r = TestClient(app).get("/")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    api = TestClient(app).get("/api/auth/estado")
    assert api.headers["cache-control"] == "no-store"
