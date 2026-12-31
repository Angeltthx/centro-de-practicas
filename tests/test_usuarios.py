"""Fase 2 de PLAN_SESIONES.md: cada usuario con sus propios datos."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import auth, chrome_real, db, profile, usuario, vault
from app.main import app
from app.models import Email, Job

CLAVE = "una-clave-larga-1"


@pytest.fixture(autouse=True)
def central():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    viejo = auth._engine
    auth.usar_engine(eng)
    yield eng
    auth._engine = viejo


def cliente_registrado(nombre, correo, codigo=""):
    c = TestClient(app)
    r = c.post("/api/auth/registro", json={"nombre": nombre, "correo": correo, "clave": CLAVE, "codigo": codigo})
    assert r.status_code == 200, r.text
    return c, r.json()


def dos_usuarios():
    admin, a = cliente_registrado("Ana Pérez", "ana@ejemplo.com")
    codigo = admin.post("/api/auth/invitaciones", json={"nota": "Laura"}).json()["codigo"]
    otra, b = cliente_registrado("Laura Pérez", "laura@ejemplo.com", codigo)
    return admin, a, otra, b


def test_registro_pide_invitacion_y_sirve_una_vez(central):
    admin, a = cliente_registrado("Ana Pérez", "ana@ejemplo.com")
    sin = TestClient(app).post("/api/auth/registro", json={"nombre": "X", "correo": "x@ejemplo.com", "clave": CLAVE})
    assert sin.status_code == 403
    malo = TestClient(app).post("/api/auth/registro",
                                json={"nombre": "X", "correo": "x@ejemplo.com", "clave": CLAVE, "codigo": "AAAA-BBBB-CCCC"})
    assert malo.status_code == 403
    codigo = admin.post("/api/auth/invitaciones", json={}).json()["codigo"]
    c, b = cliente_registrado("Laura Pérez", "laura@ejemplo.com", codigo.lower().replace("-", " "))  # tolera formato
    assert b["rol"] == "usuario"
    otra = TestClient(app).post("/api/auth/registro",
                                json={"nombre": "Y", "correo": "y@ejemplo.com", "clave": CLAVE, "codigo": codigo})
    assert otra.status_code == 403                                  # ya se usó
    lista = admin.get("/api/auth/invitaciones").json()
    assert lista[0]["estado"] == "usada" and lista[0]["usada_por"] == "Laura Pérez"
    with Session(central) as s:                                     # el código no queda guardado tal cual
        assert all(codigo.replace("-", "") not in i.codigo_hash for i in s.exec(select(auth.Invitacion)).all())


def test_solo_admin_invita(central):
    admin, a, otra, b = dos_usuarios()
    assert otra.post("/api/auth/invitaciones", json={}).status_code == 403
    assert otra.get("/api/auth/invitaciones").status_code == 403


def test_correo_repetido(central):
    admin, a = cliente_registrado("Ana Pérez", "ana@ejemplo.com")
    codigo = admin.post("/api/auth/invitaciones", json={}).json()["codigo"]
    r = TestClient(app).post("/api/auth/registro",
                             json={"nombre": "Otro", "correo": "ANA@ejemplo.com", "clave": CLAVE, "codigo": codigo})
    assert r.status_code == 409


def test_cada_usuario_ve_solo_sus_datos(datos_aislados):
    admin, a, otra, b = dos_usuarios()
    with usuario.como(a["id"]):
        with Session(db.engine()) as s:
            s.add(Job(source="linkedin", url="https://x/1", title="Practicante SOC", company_name="Banco A"))
            s.commit()
    with usuario.como(b["id"]):
        with Session(db.engine()) as s:
            assert s.exec(select(Job)).all() == []                 # la base de Laura está vacía
    assert (datos_aislados / "usuarios" / str(a["id"]) / "practicas.db").exists()
    assert (datos_aislados / "usuarios" / str(b["id"]) / "practicas.db").exists()
    # por la API: cada quien su perfil
    assert admin.put("/api/perfil", json={"personal.telefono": "111"}).status_code == 200
    assert otra.put("/api/perfil", json={"personal.telefono": "222"}).status_code == 200
    assert admin.get("/api/perfil").json()["secciones"]["personal"]["telefono"] == "111"
    assert otra.get("/api/perfil").json()["secciones"]["personal"]["telefono"] == "222"


def test_cuenta_nueva_arranca_con_perfil_en_blanco(datos_aislados):
    admin, a, otra, b = dos_usuarios()
    p = otra.get("/api/perfil").json()
    assert p["secciones"]["personal"]["nombre_completo"] is None
    assert all(d["ok"] is False for d in p["documentos"])


def test_documentos_no_se_cruzan(datos_aislados):
    import base64
    admin, a, otra, b = dos_usuarios()
    pdf = base64.b64encode(b"%PDF-1.4 hoja de Ana").decode()
    assert admin.post("/api/perfil/documento/cv", json={"contenido": pdf}).status_code == 200
    assert admin.get("/api/perfil/documento/cv").status_code == 200
    assert otra.get("/api/perfil/documento/cv").status_code == 404
    assert (datos_aislados / "usuarios" / str(a["id"]) / "cv" / "Hoja_de_vida.pdf").exists()


def test_estado_en_memoria_por_usuario():
    from app import queue
    with usuario.como(1):
        queue._ventana(7, "abierta", "de Ana")
    with usuario.como(2):
        assert queue.ventanas() == {}
        queue._ventana(7, "abriendo", "de Laura")
    with usuario.como(1):
        assert queue.ventanas()[7]["msg"] == "de Ana"


def test_hilo_sigue_con_el_mismo_usuario():
    visto = {}
    with usuario.como(5):
        h = usuario.hilo(lambda: visto.setdefault("uid", usuario.actual_id()))
    h.start()
    h.join()
    assert visto["uid"] == 5


def test_sin_usuario_no_hay_datos():
    t = usuario.fijar(None)
    try:
        with pytest.raises(usuario.SinUsuario):
            usuario.carpeta()
    finally:
        usuario.soltar(t)


def test_puertos_de_chrome_por_usuario():
    with usuario.como(1):
        assert chrome_real.puerto("magneto") == 9333            # el de siempre para el dueño
        assert chrome_real.carpeta("magneto").parts[-3:] == ("1", "sessions", "chrome-magneto")
    with usuario.como(2):
        assert chrome_real.puerto("magneto") == 9343


def test_baul_por_usuario(monkeypatch):
    guardado = {}
    monkeypatch.setattr(vault, "_usar_archivo", lambda: False)
    monkeypatch.setattr(vault.keyring, "set_password", lambda svc, k, v: guardado.__setitem__(k, v))
    monkeypatch.setattr(vault.keyring, "get_password", lambda svc, k: guardado.get(k))
    guardado["gmail_app_password"] = "clave-de-antes"            # secreto de antes de las cuentas
    with usuario.como(2):
        assert vault.get_secret("gmail_app_password") is None    # Laura no hereda nada
        vault.set_secret("gmail_app_password", "de-laura")
    usuario.carpeta(1).joinpath(usuario.MARCA_DUENO).write_text("x")
    with usuario.como(1):
        assert vault.get_secret("gmail_app_password") == "clave-de-antes"
    assert guardado[f"u1.{usuario.llave_baul(1)}:gmail_app_password"] == "clave-de-antes"   # pasó a su dueño
    assert guardado[f"u2.{usuario.llave_baul(2)}:gmail_app_password"] == "de-laura"
    # si la cuenta 2 se borra y otra nueva recibe el id 2 (carpeta nueva), no hereda el secreto
    import shutil
    shutil.rmtree(usuario.carpeta(2))
    usuario.preparar(2)
    with usuario.como(2):
        assert vault.get_secret("gmail_app_password") is None


def test_migracion_de_datos_previos(datos_aislados, monkeypatch):
    from app import config
    monkeypatch.setattr(config.get_settings(), "portal_email", "ana@ejemplo.com")
    d = datos_aislados
    con = sqlite3.connect(d / "practicas.db")
    con.execute("create table prueba (x int)")
    con.execute("insert into prueba values (42)")
    con.commit()
    con.close()
    (d / "profile.yaml").write_text("personal:\n  nombre_completo: Ana\n", encoding="utf-8")
    (d / "cvs.json").write_text(json.dumps([{"id": "general", "archivo": "data/cv/CV.pdf"}]), encoding="utf-8")
    (d / "cv").mkdir()
    (d / "cv" / "CV.pdf").write_bytes(b"%PDF")
    (d / "sessions" / "linkedin").mkdir(parents=True)
    (d / "logs" / "capturas").mkdir(parents=True)
    (d / "logs" / "servidor.log").write_text("log del servidor")
    (d / "targets.yaml").write_text("compartido")

    r = usuario.migrar_datos_previos(7)
    c = d / "usuarios" / "7"
    assert r["pendientes"] == []
    assert (c / "practicas.db").exists() and not (d / "practicas.db").exists()
    assert (c / "sessions" / "linkedin").is_dir() and (c / "logs" / "capturas").is_dir()
    assert (d / "logs" / "servidor.log").exists() and (d / "targets.yaml").exists()   # lo compartido se queda
    assert usuario.dueno_id() == 7
    assert json.loads((c / "ajustes.json").read_text())["portal_email"] == "ana@ejemplo.com"
    respaldo = r["respaldo"]
    assert respaldo and sqlite3.connect(f"{respaldo}/practicas.db").execute("select x from prueba").fetchone() == (42,)
    with usuario.como(7):                                       # las rutas viejas siguen funcionando
        assert usuario.archivo("data/cv/CV.pdf").exists()
        assert profile.load_profile()["personal"]["nombre_completo"] == "Ana"
    assert not usuario.hay_datos_previos()
