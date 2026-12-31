"""Personas para conectar: búsqueda en GitHub, elección de la IA, foto y tarjetas. Sin red."""
import pytest
from sqlmodel import select

from app import linkedin, llm, personas
from app.personas import Persona

JPG = b"\xff\xd8\xff" + b"0" * 5000


@pytest.fixture
def github(monkeypatch):
    est = {"pedidas": [], "limite": 999, "enviado": None}
    gente = {f"u{i}": {"name": f"Ana{'abcdefgh'[i]} Pérez", "bio": "Security engineer", "avatar_url": "https://avatars.githubusercontent.com/u/1?v=4"} for i in range(8)}
    gente["u2"]["bio"] = None
    redes = {f"u{i}": [{"url": f"https://www.linkedin.com/in/ana-{i}/"}] for i in range(8)}
    redes["u1"] = [{"url": "https://x.com/ana"}]
    redes["u3"] = [{"url": "https://linkedin.com/in/ANA-0"}]                    # el mismo LinkedIn de u0

    def pedir(c, ruta, **params):
        est["pedidas"].append((ruta, params))
        if len(est["pedidas"]) > est["limite"]:
            raise personas._Limite
        if ruta == "/search/users":
            return {"items": [{"login": k} for k in gente]}
        login = ruta.split("/")[2]
        return redes[login] if ruta.endswith("social_accounts") else gente[login]

    def chat(system, user, temperature=0.0):
        est["enviado"] = user
        return {"personas": [{"numero": 0, "sirve": True, "cargo": "Ingeniera", "por_que": "Te sirve.", "mensaje": "¿Trabajas en seguridad? Me interesa.", "puntaje": 90},
                             {"numero": 1, "sirve": False}, {"numero": 2, "sirve": True, "cargo": "Jefa", "mensaje": "x" * 300, "puntaje": "raro"}, "mal", {"numero": "x"}]}
    monkeypatch.setattr(personas, "_pedir", pedir)
    monkeypatch.setattr(personas, "_bajar_foto", lambda login, url: False)
    monkeypatch.setattr(llm, "chat_json", chat)
    return est


def test_enlaces_de_linkedin():
    v = personas._vanity
    assert v("https://www.linkedin.com/in/ana-perez/?x=1") == "ana-perez" and v("co.linkedin.com/in/jos%C3%A9") == "josé"
    for malo in ("https://www.linkedin.com/company/x", "https://malo.com/linkedin.com/in/ana", "https://linkedin.com.malo.co/in/ana", "", None, "https://linkedin.com/in/a%22onclick"):
        assert v(malo) == "", malo


def test_busca_escoge_y_no_repite(session, github):
    assert personas.preparar(session) == "2 personas nuevas"
    ps = {p.github: p for p in session.exec(select(Persona)).all()}
    assert set(ps) == {"u0", "u4", "u5"} and ps["u4"].estado == "quitada" and ps["u4"].nombre == ""     # sin LinkedIn, sin bio y repetido no pasan
    assert ps["u0"].mensaje == "Hola Anaa, trabajas en seguridad? Me interesa" and len(ps["u5"].mensaje) <= 200 and ps["u5"].puntaje == 50
    assert "Pérez" not in github["enviado"] and "u0" not in github["enviado"]        # a la IA no le va quién es
    antes = github["pedidas"][0][1]
    github["pedidas"].clear()
    personas.preparar(session)
    assert github["pedidas"][0][1] != antes                                          # sigue donde quedó
    assert not any("/u0" in r for r, _ in github["pedidas"])


def test_se_detiene_en_el_limite(session, github):
    github["limite"] = 3
    assert personas.preparar(session) == "1 personas nuevas"


def test_conectar_devolver_y_quitar(session, monkeypatch):
    monkeypatch.setattr(personas.httpx, "get", lambda *a, **k: type("R", (), {"status_code": 200, "content": JPG}))
    assert personas._bajar_foto("ana", "https://avatars.githubusercontent.com/u/1?v=4") and not personas._bajar_foto("ana", "https://otro.com/a.jpg")
    p = Persona(github="ana", vanity="ana", nombre="Ana", foto=True)
    session.add(p)
    session.commit()
    assert personas.foto(session, p.id) == (JPG, "image/jpeg")
    personas.cambiar(session, p.id, "enviada")
    d = personas.panel(session)
    assert d["semana"] == 1 and d["nuevas"] == [] and d["enviadas"][0]["url"] == "https://www.linkedin.com/in/ana/"
    personas.cambiar(session, p.id, "nueva")
    with pytest.raises(ValueError):
        personas.cambiar(session, p.id, "otra")
    personas.cambiar(session, p.id, "quitada")
    assert p.nombre == "" and p.vanity == "" and p.github == "ana"                  # no quedan sus datos
    with pytest.raises(LookupError):
        personas.foto(session, p.id)
    with pytest.raises(LookupError):
        personas.cambiar(session, p.id, "nueva")


def test_con_suficientes_no_busca(session, github):
    for i in range(personas.QUIETO):
        session.add(Persona(github=f"x{i}"))
    session.commit()
    personas.preparar(session)
    assert github["pedidas"] == []
    assert set(linkedin.TEMAS) == set(personas.BUSCAR)
