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


def test_elempleo_reconoce_la_sesion_en_cualquier_pagina_propia():
    from types import SimpleNamespace as P
    from app.connections import _elempleo_listo
    pag = lambda ruta, texto="": P(url="https://www.elempleo.com/co/" + ruta, inner_text=lambda _: texto)  # noqa: E731
    assert _elempleo_listo(pag("homeusuario/"))                       # tras recuperar la contraseña llega aquí
    assert _elempleo_listo(pag("hoja-de-vida", "85 % Última modificación"))
    for ruta in ("iniciar-sesion", "iniciar-sesion?returnUrl=/co/homeusuario", "recuperar-contrasena", "cambiar-contrasena/x",
                 "registro-hoja-de-vida/", "hoja-de-vida", "ofertas-trabajo/x"):
        assert not _elempleo_listo(pag(ruta)), ruta
