import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app import profile, vault
from app.models import Application
from app.seed import seed


def test_perfil_datos_confirmados():
    assert profile.get("personal.telefono") == "+57 300 000 0000"
    assert profile.get("habilidades.ingles") == "B2"
    assert profile.get("busqueda.aspiracion_salarial_cop") == 2500000


def test_perfil_pendientes_no_se_responden():
    # Valor sin confirmar (null): nunca se responde
    with pytest.raises(profile.PendingValue):
        profile.get("documentos.certificado_notas")


@pytest.mark.parametrize("path", ["habilidades.sql", "personal.autorizado_trabajar_colombia",
                                  "busqueda.inicio_preferido"])
def test_perfil_confirmados_26nov(path):
    assert profile.get(path)


def test_password_generada_cumple_politicas():
    pwd = vault.generate_password()
    assert len(pwd) == 18
    assert any(c.isupper() for c in pwd) and any(c.isdigit() for c in pwd)


def test_seed_idempotente():
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        first = seed(s)
        assert seed(s) == 0
        assert len(s.exec(select(Application)).all()) == first == 4
