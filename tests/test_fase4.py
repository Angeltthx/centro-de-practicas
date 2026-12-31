"""Fase 4 de PLAN_SESIONES.md: usuarios nuevos desde cero (asistente, textos sin Ana, seguridad de la cuenta)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from app import auth, db, profile, queue, usuario
from app.jobs import filter as filtro
from app.jobs.base import JobPosting
from app.main import app
from app.models import Job
from app.portals import answers

CLAVE = "una-clave-larga-1"


@pytest.fixture(autouse=True)
def central():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    viejo = auth._engine
    auth.usar_engine(eng)
    auth._confirmadas.clear()
    yield eng
    auth._engine = viejo


def registrar(nombre, correo, codigo=""):
    c = TestClient(app)
    r = c.post("/api/auth/registro", json={"nombre": nombre, "correo": correo, "clave": CLAVE, "codigo": codigo})
    assert r.status_code == 200, r.text
    return c, r.json()


def nueva_cuenta():
    """Admin (Ana) + una cuenta invitada en blanco, de otra carrera y otra ciudad."""
    admin, _ = registrar("Ana Pérez", "ana@ejemplo.com")
    codigo = admin.post("/api/auth/invitaciones", json={}).json()["codigo"]
    c, u = registrar("Laura Pérez", "laura@ejemplo.com", codigo)
    return c, u


def llenar_asistente(c):
    r = c.put("/api/primeros-pasos", json={"paso": "datos", "nombres": "Laura Sofía", "apellidos": "Pérez Gómez",
                                           "telefono": "+57 310 555 1234", "ciudad": "Medellín", "departamento": "Antioquia"})
    assert r.status_code == 200, r.text
    r = c.put("/api/primeros-pasos", json={"paso": "estudios", "universidad": "Universidad EAFIT",
                                           "carrera": "Ingeniería Industrial", "semestre": "7", "grado_estimado": "2027-12",
                                           "correo_institucional": "laura@otrauniversidad.edu.co", "ingles": "B1"})
    assert r.status_code == 200, r.text
    r = c.put("/api/primeros-pasos", json={"paso": "busqueda", "areas": ["Logística", "Calidad"], "aspiracion": "1.800.000",
                                           "exp_empresa": "Almacenes Éxito", "exp_cargo": "Auxiliar de inventarios",
                                           "exp_inicio": "2025-02"})
    assert r.status_code == 200, r.text
    return r.json()


def test_asistente_deja_el_perfil_y_arma_lo_derivado():
    c, u = nueva_cuenta()
    pp = c.get("/api/primeros-pasos").json()
    assert [x["hecho"] for x in pp["pasos"]] == [False] * 5
    pp = llenar_asistente(c)
    assert [x["k"] for x in pp["pasos"] if x["hecho"]] == ["datos", "estudios"]
    with usuario.como(u["id"]):
        p = profile.reload_profile()
        assert p["personal"]["nombre_completo"] == "Laura Sofía Pérez Gómez"
        assert p["personal"]["primer_apellido"] == "Pérez" and p["personal"]["segundo_apellido"] == "Gómez"
        assert p["personal"]["correo_postulaciones"] == "laura@ejemplo.com"     # el de su cuenta
        assert p["educacion"]["semestre"] == 7
        assert p["experiencia"][0]["empresa"] == "Almacenes Éxito"              # en una lista que estaba vacía
        assert p["busqueda"]["aspiracion_salarial_cop"] == 1800000
        assert p["busqueda"]["palabras_portales"] == ["practicante logística", "practicante calidad"]
        assert usuario.dominio_universidad() == "otrauniversidad.edu.co"
    with usuario.como(1):                                       # nada de esto tocó el perfil de Ana
        assert "Laura" not in str(profile.reload_profile()["personal"])


def test_asistente_valida():
    c, _ = nueva_cuenta()
    assert c.put("/api/primeros-pasos", json={"paso": "datos", "nombres": "Laura"}).status_code == 400
    assert c.put("/api/primeros-pasos", json={"paso": "datos", "nombres": "L", "apellidos": "P", "telefono": "llámame",
                                              "ciudad": "Cali"}).status_code == 400
    assert c.put("/api/primeros-pasos", json={"paso": "estudios", "universidad": "U", "carrera": "C", "semestre": "7",
                                              "grado_estimado": "diciembre"}).status_code == 400
    assert c.put("/api/primeros-pasos", json={"paso": "otro"}).status_code == 400


def test_carta_y_respuestas_con_los_datos_de_cada_uno():
    c, u = nueva_cuenta()
    llenar_asistente(c)
    job = Job(source="x", url="u", title="Practicante de Logística", company_name="Nutresa")
    with usuario.como(u["id"]):
        carta = queue.template_letter(job)
        assert carta.startswith("Hola, soy Laura Sofía Pérez Gómez, estudiante de séptimo semestre de Ingeniería "
                                "Industrial en la Universidad EAFIT")
        assert "Auxiliar de inventarios" in carta or "auxiliar de inventarios" in carta
        for nada in ("Ana", "Empresa Ejemplo", "Universidad de Ejemplo", "ciberataques"):
            assert nada not in carta
        assert profile.con_nombre("Ayudas a {N}") == "Ayudas a Laura"
        s = Session(db.engine())
        r = lambda q: answers.answer(s, q, use_llm=False)  # noqa: E731
        assert r("Ciudad") == "Medellín"
        assert r("¿Estás ubicado en Bogotá?") == "No"
        assert r("¿Puedes hacer la práctica en Bogotá?") == "No"
        assert r("¿Tienes título profesional?") == "No, estoy en 7.º semestre"
        assert r("What is your English proficiency level?") == "B1 (Intermediate)"
        s.close()
    with usuario.como(1), Session(db.engine()) as s:            # Ana: lo de siempre
        assert answers.answer(s, "Ciudad", use_llm=False) == "Bogotá"
        assert answers.answer(s, "¿Puedes hacer la práctica en Bogotá?", use_llm=False) == "Sí"


def test_filtro_y_busqueda_segun_la_carrera():
    c, u = nueva_cuenta()
    llenar_asistente(c)
    from app.jobs import run
    otra_ing = JobPosting(source="x", url="u", title="Practicante Ingeniería Industrial", company_name="Nutresa",
                          location="Medellín, Antioquia")
    en_bogota = JobPosting(source="x", url="u2", title="Practicante de Calidad", company_name="Alpina", location="Bogotá")
    with usuario.como(u["id"]):
        assert not filtro.es_sistemas() and filtro.ciudad() == "medellin"
        assert filtro.hard_filter(otra_ing)[0] == "apta"
        assert filtro.hard_filter(en_bogota) == ("descartada", "Ubicación Bogotá")
        li, portales, remoto = run.palabras()
        assert portales == ["practicante logística", "practicante calidad"] and not remoto
    with usuario.como(1):
        assert filtro.es_sistemas()
        assert filtro.hard_filter(otra_ing)[0] == "descartada"          # para Ana no es de sistemas
        assert run.palabras()[0] == run.LI_KEYWORDS


def test_cv_automatico_solo_para_el_dueno():
    c, _ = nueva_cuenta()
    assert c.get("/api/cvs").json()["auto"] == {}


def test_mis_sesiones_y_confirmar_clave():
    c, u = nueva_cuenta()
    otro = TestClient(app)
    assert otro.post("/api/auth/entrar", json={"correo": "laura@ejemplo.com", "clave": CLAVE}).status_code == 200
    ss = c.get("/api/auth/sesiones").json()
    assert len(ss) == 2 and sum(x["actual"] for x in ss) == 1
    lejana = next(x for x in ss if not x["actual"])
    assert c.delete(f"/api/auth/sesiones/{lejana['id']}").status_code == 403      # pide la contraseña
    assert c.post("/api/auth/confirmar", json={"clave": "mala-clave-123"}).status_code == 400
    assert c.post("/api/auth/confirmar", json={"clave": CLAVE}).status_code == 200
    assert c.delete(f"/api/auth/sesiones/{lejana['id']}").status_code == 200
    assert otro.get("/api/auth/yo").status_code == 401                            # la cerró de verdad
    # no puede cerrar sesiones de otra cuenta
    with auth.Session(auth.engine()) as s:
        ajena = auth.select(auth.Sesion).where(auth.Sesion.usuario_id != u["id"])
        sid = s.exec(ajena).first().id
    assert c.delete(f"/api/auth/sesiones/{sid}").status_code == 404


def test_cambiar_clave_cierra_las_demas():
    c, u = nueva_cuenta()
    otro = TestClient(app)
    otro.post("/api/auth/entrar", json={"correo": "laura@ejemplo.com", "clave": CLAVE})
    assert c.post("/api/auth/clave", json={"nueva": "otra-clave-larga-2"}).status_code == 403
    c.post("/api/auth/confirmar", json={"clave": CLAVE})
    assert c.post("/api/auth/clave", json={"nueva": "corta"}).status_code == 400
    r = c.post("/api/auth/clave", json={"nueva": "otra-clave-larga-2"})
    assert r.status_code == 200 and r.json()["cerradas"] == 1
    assert otro.get("/api/auth/yo").status_code == 401
    assert c.get("/api/auth/yo").status_code == 200
    assert TestClient(app).post("/api/auth/entrar", json={"correo": "laura@ejemplo.com",
                                                          "clave": "otra-clave-larga-2"}).status_code == 200


def test_guardar_clave_de_gmail_pide_confirmar():
    c, _ = nueva_cuenta()
    r = c.post("/api/conexiones/gmail/conectar", json={"correo": "x@gmail.com", "clave": "abcd efgh ijkl mnop"})
    assert r.status_code == 403 and "confirmar_clave" in r.text
