"""Sección LinkedIn: vigilar temas, forma de escribir del usuario, borradores y lectura del archivo de datos."""
import base64
import io
import zipfile
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import linkedin, linkedin_api, llm, profile, usuario
from app.linkedin import Idea, Publicacion

BUENO = ("Un paquete muy usado estuvo tres horas repartiendo malware y casi nadie se enteró, uno instala eso con un comando y ni mira "
         "qué viene adentro, la verdad a mí me parece que toca fijar versiones aunque dé pereza")


@pytest.fixture
def ia(monkeypatch):
    """IA de mentira: `textos` en orden (repite el último) y `problemas` es lo que ve el revisor."""
    est = {"textos": [BUENO], "problemas": [], "pedidos": []}

    def chat(system, user, temperature=0.0):
        if system == linkedin.REVISOR:
            return {"problemas": est["problemas"]}
        if system == linkedin.ESCOGE:
            return {"escogidos": [{"numero": n, "titulo": f"Tema {n}", "por_que": "te sirve", "puntaje": 90 - (n if type(n) is int else 0)}
                                  for n in (0, 1, 2, 3, 3, 99, "x", None)]}
        est["pedidos"].append(user)
        return {"texto": est["textos"].pop(0) if len(est["textos"]) > 1 else est["textos"][0]}
    monkeypatch.setattr(llm, "chat_json", chat)
    monkeypatch.setattr(linkedin, "buscar", lambda temas: [
        {"titulo": f"Title {i}", "url": f"https://ejemplo.com/{i}", "resumen": "algo", "fuente": "Medio"} for i in range(5)])
    return est


def test_al_estilo():
    f = linkedin.al_estilo
    assert f("¿Lo han probado? ¡Es muy bueno!") == "Lo han probado?\n\nEs muy bueno"
    assert f("Salió ayer. Me gustó mucho. Lo voy a probar.") == "Salió ayer\nMe gustó mucho\nLo voy a probar"
    assert f("Hay algo raro: nadie avisó; ni ellos…") == "Hay algo raro, nadie avisó, ni ellos"
    assert f("Python 3.14 salió a las 10:30 con Node.js, ver https://a.co/b.") == "Python 3.14 salió a las 10:30 con Node.js, ver https://a.co/b"
    assert f("Lo dijo EE. UU. y ya — en serio") == "Lo dijo EEUU y ya, en serio"


def test_defectos():
    d = linkedin._defectos
    assert d(BUENO, ["Acme Uno"]) == []
    assert "Acme Uno" in d(BUENO + "\nEn acme uno pasa", ["Acme Uno"])[0]
    for malo in ("\nNo es un problema técnico, es de confianza", "\nEsto es crucial", "\n#seguridad", "\nEn mi trabajo pasa", "\nHe visto varios", "\nYo tengo eso montado"):
        assert len(d(BUENO + malo, [])) == 1, malo
    assert "párrafos" in d(BUENO + "\n\nOtra idea\n\nY otra", [])[0] and "pregunta" in d(BUENO + "\n\nUstedes qué hacen?", [])[0]
    assert "jerga" in d(BUENO + "\n\nQué embarrada", [])[0] and "palabras" in d("Muy corta", [])[0]


def todas(s):
    return s.exec(select(Publicacion).order_by(Publicacion.cuando)).all()


@pytest.fixture
def tres(session):
    """Rutina de tres, sin la del domingo (la que tenían las cuentas de antes)."""
    linkedin.guardar_rutina(session, linkedin.RUTINA[:3])


def test_el_domingo_sale_la_idea_de_fondo(session, ia, monkeypatch):
    vistos, chat = [], llm.chat_json
    monkeypatch.setattr(llm, "chat_json", lambda sistema, *a, **k: (vistos.append(linkedin.FONDO in sistema), chat(sistema, *a, **k))[1])
    linkedin.preparar(session)
    ps = todas(session)
    assert len(ps) == 4 and [p.fondo for p in ps] == [p.cuando.weekday() == 6 for p in ps] and sum(vistos) == 1
    linkedin.guardar_rutina(session, [{"dia": 1, "hora": "10:00", "fondo": True}] + linkedin.RUTINA[:1] + [{"dia": 3, "hora": "08:00"}, {"dia": 5, "hora": "08:00"}])
    ps = todas(session)
    assert [p.fondo for p in ps] == [p.cuando.weekday() == 1 for p in ps] and sum(p.fondo for p in ps) == 1       # la de fondo sigue en su turno


def test_prepara_tres_en_la_rutina(session, ia, tres):
    linkedin.preparar(session)
    ps = todas(session)
    assert len(ps) == 3 and all(p.cuando > datetime.now() and p.cuando.weekday() in (0, 2, 4) and p.cuando.hour == 9 for p in ps)
    assert linkedin.preparar(session).endswith("0 borradores")
    assert session.exec(select(Idea.titulo_es).where(Idea.estado == "nueva")).all() == ["Tema 3", "Tema 0"]     # lo inválido se ignora; la segunda vuelta trae uno
    linkedin.cambiar_estado(session, ps[1].id, "descartada")
    assert linkedin.escribir_de(session, 4).cuando == ps[1].cuando                                    # toma el turno libre
    with pytest.raises(ValueError):
        linkedin.escribir_de(session, 4)


def test_tres_por_semana_aunque_mueva_una(session, ia, tres):
    lunes = datetime(2027, 3, 1, 9)
    for d in (1, 3, 4):                                     # martes, jueves y viernes: el lunes y miércoles quedan sin nada
        session.add(Publicacion(cuando=lunes + timedelta(days=d)))
    session.commit()
    assert linkedin.libres(session, 1, lunes - timedelta(days=1)) == [lunes + timedelta(days=7)]


def test_mover_y_cambiar_de_puesto(session, ia, tres):
    linkedin.preparar(session)
    a, b, c = todas(session)
    ca, cb = a.cuando, b.cuando
    linkedin.mover(session, a.id, datetime.combine(cb.date(), ca.time()))
    assert (a.cuando, b.cuando) == (cb, ca)
    linkedin.mover(session, c.id, c.cuando.replace(hour=18, minute=30))
    assert c.cuando.hour == 18
    with pytest.raises(ValueError):
        linkedin.mover(session, c.id, datetime.now() - timedelta(hours=1))


def test_cambiar_la_rutina(session, ia, tres):
    linkedin.preparar(session)
    orden = [p.id for p in todas(session)]
    linkedin.guardar_rutina(session, [{"dia": 5, "hora": "18:00"}, {"dia": 1, "hora": "08:30"}, {"dia": 3, "hora": "12:00"}])
    ps = todas(session)
    assert [p.id for p in ps] == orden and {(p.cuando.weekday(), p.cuando.hour) for p in ps} == {(1, 8), (3, 12), (5, 18)}
    for mala in ([], [{"dia": 1, "hora": "08:00"}] * 3, [{"dia": n, "hora": "25:00"} for n in range(3)]):
        with pytest.raises(ValueError):
            linkedin.guardar_rutina(session, mala)


# ---------- publicar ----------
@pytest.fixture
def api_li(monkeypatch):
    est = {"mandadas": [], "falla": None}

    def publicar(texto):
        if est["falla"]:
            raise est["falla"]
        est["mandadas"].append(texto)
        return "urn:li:share:7"
    monkeypatch.setattr(linkedin_api, "publicar", publicar)
    monkeypatch.setattr(linkedin_api, "estado", lambda: {"ok": True})
    return est


def lista(session, estado="aprobada", hace=1):
    p = Publicacion(cuando=datetime.now() - timedelta(minutes=hace), texto="Hola", texto_original="Hola", estado=estado)
    session.add(p)
    session.commit()
    return p


def test_publica_lo_aprobado_una_sola_vez(session, api_li):
    lista(session, "borrador")
    p, futura = lista(session), lista(session, hace=-60)
    assert linkedin.publicar_pendientes(session) == 1 and linkedin.publicar_pendientes(session) == 0
    assert api_li["mandadas"] == ["Hola"] and p.estado == "publicada" and p.urn == "urn:li:share:7" and futura.estado == "aprobada"
    with pytest.raises(ValueError):
        linkedin.publicar_una(session, p.id, ("borrador", "aprobada"))


def test_si_falla_no_publica_dos_veces(session, api_li):
    p = lista(session)
    api_li["falla"] = linkedin_api.NoSalio("sin internet", luego=True)
    linkedin.publicar_pendientes(session)
    assert p.estado == "aprobada"                           # es seguro reintentar
    api_li["falla"] = linkedin_api.NoSeSabe("se cortó")
    linkedin.publicar_pendientes(session)
    api_li["falla"] = None
    assert p.estado == "revisar" and linkedin.publicar_pendientes(session) == 0 and api_li["mandadas"] == []
    q = lista(session)
    api_li["falla"] = linkedin_api.NoSalio("rechazada")
    linkedin.publicar_pendientes(session)
    assert q.estado == "borrador" and "rechazada" in q.aviso


def test_muy_tarde_no_sale_a_deshoras(session, api_li):
    p = lista(session, hace=60 * 13)
    assert linkedin.publicar_pendientes(session) == 0 and p.estado == "borrador" and p.cuando > datetime.now()


def test_no_se_aprueba_con_la_hora_vencida(session):
    with pytest.raises(ValueError):
        linkedin.cambiar_estado(session, lista(session, "borrador").id, "aprobada")


def conectar(monkeypatch, codigo=201, cabeceras=None, cuerpo="{}"):
    class R:
        def __init__(self, status, d=None, h=None, text=""):
            self.status_code, self._d, self.headers, self.text = status, d or {}, h or {}, text

        def json(self):
            return self._d

        def raise_for_status(self):
            pass
    pedidos = []

    def post(url, **k):
        pedidos.append((url, k))
        if url == linkedin_api.CANJEAR:
            return R(200, {"access_token": "tok", "expires_in": 5184000, "scope": "openid,profile,w_member_social"})
        return R(codigo, h=cabeceras or {"x-restli-id": "urn:li:share:9"}, text=cuerpo)
    monkeypatch.setattr(linkedin_api.httpx, "post", post)
    monkeypatch.setattr(linkedin_api.httpx, "get", lambda url, **k: R(200, {"sub": "abc", "name": "Ana"}))
    return pedidos


def test_conectar_y_publicar_por_la_api(monkeypatch):
    pedidos = conectar(monkeypatch)
    with pytest.raises(linkedin_api.NoSalio):
        linkedin_api.publicar("Hola")
    url = linkedin_api.empezar("http://localhost:8765" + linkedin_api.RUTA, "abcd12345678", "secreto-largo")
    st = url.split("state=")[1].split("&")[0]
    uid, regreso = linkedin_api.dueno_de(st)
    assert uid == usuario.actual_id() and linkedin_api.dueno_de(st) is None       # sirve una sola vez
    assert linkedin_api.terminar("codigo", regreso) == "Ana" and linkedin_api.estado()["ok"]
    assert linkedin_api.publicar("Hola") == "urn:li:share:9"
    assert pedidos[-1][1]["json"]["author"] == "urn:li:person:abc"
    for codigo, cuerpo, error in ((401, "", linkedin_api.NoSalio), (422, "duplicate", linkedin_api.NoSalio), (500, "", linkedin_api.NoSeSabe)):
        conectar(monkeypatch, codigo, cuerpo=cuerpo)
        with pytest.raises(error):
            linkedin_api.publicar("Hola")
    linkedin_api.desconectar()
    assert not linkedin_api.estado()["ok"]


def test_regreso_sin_state_valido_no_conecta(monkeypatch):
    from app.main import app
    pedidos = conectar(monkeypatch)
    r = TestClient(app, base_url="http://localhost:8765").get(linkedin_api.RUTA + "?code=x&state=inventado", follow_redirects=False)
    assert r.status_code == 303 and "linkedin=error" in r.headers["location"] and pedidos == []


def test_corrige_y_si_no_puede_avisa(session, ia):
    ia["textos"] = [BUENO + "\nEsto es crucial", BUENO]
    idea = Idea(url="https://ejemplo.com/a", titulo="T", resumen="r", fuente="Medio")
    assert linkedin._escribir(session, idea)["aviso"] is None and "crucial" in ia["pedidos"][1]
    ia["problemas"] = ["tres horas: el artículo dice dos"]
    assert "dice dos" in linkedin._escribir(session, idea)["aviso"]
    ia["problemas"] = []
    assert "titular" in linkedin._escribir(session, Idea(url="https://ejemplo.com/b", titulo="T", fuente="Medio"))["aviso"]


def test_no_se_escapa_la_empresa(monkeypatch):
    monkeypatch.setattr(profile, "load_profile", lambda: {"experiencia": [
        {"empresa": "Acme Uno", "cargo": "Desarrollador", "fin": None}, {"empresa": "Vieja", "fin": "2024"}]})
    assert linkedin.ajustes()["nunca"] == ["Acme Uno"] and "Acme" not in str(linkedin._perfil_corto())


def test_editar_y_aprender(session, ia):
    linkedin.preparar(session)
    x = todas(session)[0]
    linkedin.editar(session, x.id, BUENO + "\nAsí lo digo yo.")
    linkedin.cambiar_estado(session, x.id, "aprobada")
    assert linkedin._voz(session)["correcciones"][0]["como_lo_dejo"].endswith("Así lo digo yo.")       # lo suyo no se toca
    with pytest.raises(ValueError):
        linkedin.otra_version(session, x.id)
    with pytest.raises(ValueError):
        linkedin.cambiar_estado(session, x.id, "publicada")                    # eso solo lo dice LinkedIn


def test_lee_fuentes(monkeypatch):
    hoy = format_datetime(datetime.now(timezone.utc))
    viejo = format_datetime(datetime.now(timezone.utc) - timedelta(days=30))
    item = "<item><title><![CDATA[{}]]></title><link>{}</link><pubDate>{}</pubDate><description>&lt;p&gt;Hola &amp;amp; ya&lt;/p&gt;</description></item>"
    xml = item.format("Nuevo", "https://a.com/1", hoy) + item.format("Viejo", "https://a.com/2", viejo) + item.format("Raro", "javascript:1", hoy)

    class R:
        text = xml
        raise_for_status = staticmethod(lambda: None)
    monkeypatch.setattr(linkedin.httpx, "get", lambda *a, **k: R)
    assert linkedin._leer_fuente("X", "https://a.com") == [{"titulo": "Nuevo", "url": "https://a.com/1", "resumen": "Hola & ya", "fuente": "X"}]


def test_ajustes():
    assert linkedin.guardar_ajustes(temas=["Datos", "Datos", " "])["temas"] == ["Datos"]
    with pytest.raises(ValueError):
        linkedin.guardar_ajustes(temas=[])


def test_lee_el_archivo_de_linkedin():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("Profile.csv", "First Name,Headline,Summary\nAna,Seguridad y software,Hola\n")
        z.writestr("Positions.csv", "Company Name,Title\nAcme,Desarrolladora\n")
        z.writestr("Shares.csv", 'Date,ShareCommentary\n2026-01-01,"' + "texto propio " * 10 + '"\n')
        z.writestr("messages.csv", "FROM,CONTENT\nalguien,privado\n")
    r = linkedin.importar_perfil(b.getvalue())
    assert r["titular"] == "Seguridad y software" and r["cargos"] == 1 and r["publicaciones"] == 1
    assert "privado" not in linkedin._archivo().read_text("utf8")
    with pytest.raises(ValueError):
        linkedin.importar_perfil(base64.b64decode("aG9sYQ=="))
