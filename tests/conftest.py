import os
import shutil
from pathlib import Path

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("CP_NO_SCHEDULER", "1")

from app import auth, db, llm, notificaciones, profile, usuario, vault  # noqa: E402, F401  (notificaciones registra sus tablas)


EJEMPLO = Path(__file__).parent / "fixtures"            # datos inventados: nunca los de una cuenta de verdad


@pytest.fixture(autouse=True)
def datos_aislados(tmp_path, monkeypatch):
    """Cada prueba trabaja en una carpeta temporal como el usuario 1: nunca toca data/ de verdad."""
    monkeypatch.setattr(usuario, "DATA", tmp_path)
    monkeypatch.setattr(usuario, "USUARIOS", tmp_path / "usuarios")
    c = tmp_path / "usuarios" / "1"
    c.mkdir(parents=True)
    (c / "cv").mkdir()
    for origen, destino in (("perfil.yaml", "profile.yaml"), ("inicial.json", "inicial.json"), ("cv_contenido.json", "cv/contenido.json")):
        shutil.copy2(EJEMPLO / origen, c / destino)
    db.olvidar()
    profile._olvidar_cache()
    with usuario.como(1):
        yield tmp_path
    db.olvidar()
    profile._olvidar_cache()


@pytest.fixture
def session():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        yield s


@pytest.fixture(autouse=True)
def cuentas_en_memoria(monkeypatch):
    """Ninguna prueba abre data/central.db, la base de cuentas de verdad."""
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    monkeypatch.setattr(auth, "_engine", eng)
    auth.usar_engine(eng)
    yield eng


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    """Por defecto las pruebas corren sin IA, como hoy sin clave."""
    def boom(*a, **k):
        raise llm.LLMNotConfigured("test")
    monkeypatch.setattr(llm, "chat", boom)
    monkeypatch.setattr(llm, "chat_json", boom)


@pytest.fixture(autouse=True)
def baul_en_memoria(monkeypatch):
    """Las pruebas nunca leen ni escriben el baúl real de Windows."""
    guardado: dict = {}
    monkeypatch.setattr(vault, "_usar_archivo", lambda: False)
    monkeypatch.setattr(vault.keyring, "get_password", lambda svc, k: guardado.get(k))
    monkeypatch.setattr(vault.keyring, "set_password", lambda svc, k, v: guardado.__setitem__(k, v))
    monkeypatch.setattr(vault.keyring, "delete_password", lambda svc, k: guardado.pop(k, None))
    return guardado
