"""El candado que impide subir datos de un usuario al repositorio público."""
import json
import sqlite3

from app import privacidad


def test_reconoce_los_datos_de_cualquier_cuenta(tmp_path):
    for n, nombre, tel in ((1, "Laura Díaz Ríos", "+57 300 111 2233"), (2, "Pedro Ruiz Mora", "3004445566")):
        u = tmp_path / "usuarios" / str(n)
        u.mkdir(parents=True, exist_ok=True)
        (u / "profile.yaml").write_text(f"personal:\n  nombre_completo: {nombre}\n  telefono: '{tel}'\n  ciudad: Bogotá\nexperiencia:\n- empresa: Taller Zeta\n", "utf8")
    (tmp_path / "usuarios" / "2" / "ajustes.json").write_text(json.dumps({"gmail_address": "pedro.r@correo.co", "portal_email": ""}), "utf8")
    c = sqlite3.connect(tmp_path / "usuarios" / "1" / "practicas.db")
    c.execute("create table application (portal_url)")
    c.execute("insert into application values ('mailto:jefa@zeta.co')")
    c.commit()
    c.close()
    d = privacidad.datos(tmp_path)
    b = lambda t: privacidad.buscar(t, d)  # noqa: E731
    assert b("Hola, soy LAURA DIAZ RIOS") == {"nombre_completo"} and b("tel: 300-111-22-33") == {"telefono"} and b("(300) 444 5566") == {"telefono"}
    assert b("de pedro.r@correo.co") == {"correo"} and b("en taller zeta") == {"empresa donde trabajó"} and b("a jefa@zeta.co") == {"correo de un contacto"}
    assert b("Practicante en Bogotá, llama al 300 000 0000, x3001112233445") == set() and privacidad.buscar("algo", {}) == set()


def test_hoja_de_vida_sale_de_los_datos_del_usuario():
    from app import cv_builder, usuario
    (usuario.ruta("cv") / "cv_es.html").write_text("<html><head></head><body>vieja</body></html>", "utf8")
    c = cv_builder._contenido()
    h = cv_builder._html(c, c["variantes"]["desarrollo"])
    assert "vieja" not in h and "{{" not in h and "<li>Desarrollo web</li>" in h
    usuario.ruta("cv", "contenido.json").unlink()
    assert not cv_builder.disponible()
