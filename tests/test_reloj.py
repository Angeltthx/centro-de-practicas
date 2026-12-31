"""Fase 3 de PLAN_SESIONES.md: el reloj y los navegadores trabajan para cada usuario."""
import json
import threading

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import auth, autopilot, db, pruebas, tasks, usuario
from app.portals import answers, forms


@pytest.fixture(autouse=True)
def central():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    viejo = auth._engine
    auth.usar_engine(eng)
    yield eng
    auth._engine = viejo


@pytest.fixture(autouse=True)
def sin_perfil_copiado():
    """conftest copia el perfil real al usuario 1; aquí todas las cuentas arrancan en blanco."""
    for n in ("profile.yaml", "perfil_editado.json"):
        usuario.carpeta(1).joinpath(n).unlink(missing_ok=True)
    from app import profile
    profile._olvidar_cache()


@pytest.fixture
def reloj(monkeypatch):
    sch = BackgroundScheduler(timezone="America/Bogota")
    sch.start(paused=True)
    monkeypatch.setattr(tasks, "_sch", sch)
    yield sch
    sch.shutdown(wait=False)


def crear(nombre, correo, rol="usuario"):
    with Session(auth.engine()) as s:
        u = auth.Usuario(nombre=nombre, correo=correo, clave_hash="x", rol=rol)
        s.add(u)
        s.commit()
        s.refresh(u)
        usuario.preparar(u.id)
        return u.id


def perfil_listo(uid, activo=True, hora=9):
    c = usuario.carpeta(uid)
    (c / "cv" / "cv.pdf").write_bytes(b"%PDF")
    (c / "perfil_editado.json").write_text(json.dumps({
        "personal.nombre_completo": f"Persona {uid}", "personal.telefono": "300", "documentos.cv": "cv/cv.pdf",
        "educacion.carrera": "Ingeniería de Sistemas"}))
    (c / "piloto.json").write_text(json.dumps({"activo": activo, "hora": hora, "minuto": 0}))
    from app import profile
    profile._olvidar_cache(uid)


def test_cuenta_nueva_no_postula_sola():
    uid = crear("Nueva", "n@ejemplo.com")
    with usuario.como(uid):
        ok, motivo = autopilot.listo()
        assert not ok and "hoja de vida" in motivo and "nombre" in motivo and "carrera" in motivo
        assert autopilot.config()["activo"] is False          # el piloto arranca apagado
        ok, motivo = tasks.puede_correr("jornada")
        assert not ok
        assert tasks.puede_correr("correo") == (False, "sin correo conectado")


def test_tarea_que_postula_se_niega_con_perfil_a_medias():
    uid = crear("Nueva", "n@ejemplo.com")
    with usuario.como(uid):
        tr = tasks.run_task("postular")
        assert tr.ok is False and "No me postulo todavía" in tr.message


def test_reloj_corre_para_cada_usuario_listo(monkeypatch):
    a = crear("Ana", "a@ejemplo.com", "admin")
    b = crear("Laura", "l@ejemplo.com")
    c = crear("Sin perfil", "s@ejemplo.com")
    perfil_listo(a)
    perfil_listo(b)
    vistos = []
    monkeypatch.setitem(tasks.TASKS, "postular", ("prueba", lambda s: vistos.append(usuario.actual_id()) or "ok"))
    tasks._para_todos("postular")
    assert sorted(vistos) == sorted([a, b])                   # c no tiene perfil: no corre
    for uid in (a, b):                                       # cada quien con su registro, en su base
        with usuario.como(uid), Session(db.engine()) as s:
            assert [t.name for t in s.exec(select(tasks.TaskRun)).all()] == ["postular"]
    with usuario.como(c), Session(db.engine()) as s:
        assert s.exec(select(tasks.TaskRun)).all() == []


def test_un_usuario_con_error_no_frena_a_los_demas(monkeypatch):
    a = crear("Ana", "a@ejemplo.com", "admin")
    b = crear("Laura", "l@ejemplo.com")
    perfil_listo(a)
    perfil_listo(b)
    vistos = []

    def tarea(s):
        if usuario.actual_id() == a:
            raise RuntimeError("se cayó el portal")
        vistos.append(usuario.actual_id())
        return "ok"
    monkeypatch.setitem(tasks.TASKS, "postular", ("prueba", tarea))
    tasks._para_todos("postular")
    assert vistos == [b]


def test_jornada_a_la_hora_de_cada_uno(reloj):
    a = crear("Ana", "a@ejemplo.com", "admin")
    b = crear("Laura", "l@ejemplo.com")
    perfil_listo(a, hora=9)
    perfil_listo(b, hora=14)
    tasks.programar_usuario(a)
    tasks.programar_usuario(b)
    assert reloj.get_job(f"jornada:{a}").trigger.fields[5].expressions[0].first == 9
    with usuario.como(b):
        assert tasks.next_runs()["jornada"].endswith("14:00:00-05:00")
        autopilot.save_config({"hora": 16})
        tasks.apply_schedule()                               # cambiar su hora solo mueve SU jornada
        assert tasks.next_runs()["jornada"].endswith("16:00:00-05:00")
    with usuario.como(a):
        assert "T09:00:00" in tasks.next_runs()["jornada"]
    tasks.quitar_usuario(b)
    assert reloj.get_job(f"jornada:{b}") is None


def test_vacante_y_pregunta_por_hilo():
    forms.VACANTE.update(texto="vacante del hilo principal")
    answers._Q_ACTUAL["q"] = "pregunta principal"
    visto = {}

    def otro():
        forms.VACANTE.update(texto="otra")
        visto["v"], visto["q"] = forms.VACANTE["texto"], answers._Q_ACTUAL["q"]
    h = threading.Thread(target=otro)
    h.start()
    h.join()
    assert visto == {"v": "otra", "q": ""}
    assert forms.VACANTE["texto"] == "vacante del hilo principal"


def test_aviso_de_windows_solo_para_el_dueno(monkeypatch):
    llamadas = []
    monkeypatch.setattr(pruebas.subprocess, "run", lambda *a, **k: llamadas.append(a))
    a = crear("Ana", "a@ejemplo.com", "admin")
    b = crear("Laura", "l@ejemplo.com")
    usuario.carpeta(a).joinpath(usuario.MARCA_DUENO).write_text("x")
    with usuario.como(b):
        pruebas._notificar("Prueba", "de Laura")
    assert llamadas == []
    with usuario.como(a):
        pruebas._notificar("Prueba", "de Ana")
    assert len(llamadas) == 1


def test_arranque_del_reloj(monkeypatch):
    a = crear("Ana", "a@ejemplo.com", "admin")
    b = crear("Laura", "l@ejemplo.com")
    monkeypatch.setattr(tasks, "_para_todos", lambda name: None)    # que no corra nada de verdad
    sch = tasks.start_scheduler()
    try:
        ids = {j.id for j in sch.get_jobs()}
        assert {"correo", "estados", "postular", "recordatorios", "conexiones", f"jornada:{a}", f"jornada:{b}"} <= ids
        assert "jornada" not in ids
    finally:
        sch.shutdown(wait=False)
        tasks._sch = None
