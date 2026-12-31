from pathlib import Path

from app.jobs import sources
from app.jobs.base import JobPosting
from app.jobs.filter import hard_filter, parse_salary, score
from app.jobs.run import upsert
from app.portals.answers import answer, pick_option, save_answer
from app.portals.rues import parse as rues_parse
from app.queue import clean_style, template_letter
from app.models import Job, Answer
from app.tracking import find_application, norm_company, set_status
from app.seed import seed

FX = Path(__file__).parent / "fixtures"


def test_parse_linkedin():
    jobs = sources.parse_linkedin((FX / "linkedin_search.html").read_text(encoding="utf-8", errors="ignore"))
    assert len(jobs) >= 5
    assert all(j.url.startswith("https://www.linkedin.com/jobs/view/") and j.title and j.company_name for j in jobs)


def test_parse_computrabajo():
    jobs = sources.parse_computrabajo((FX / "computrabajo.html").read_text(encoding="utf-8", errors="ignore"))
    assert len(jobs) >= 10 and jobs[0].title and jobs[0].url.startswith("https://co.computrabajo.com/")


def test_parse_elempleo():
    jobs = sources.parse_elempleo((FX / "elempleo.html").read_text(encoding="utf-8", errors="ignore"))
    assert len(jobs) >= 10 and any(j.company_name == "TIVIT COLOMBIA SAS" for j in jobs)


def J(title, company="Bancolombia", desc="", loc="Bogotá", salary=None):
    return JobPosting("test", f"https://x/{title}{company}", title, company, location=loc, description=desc, salary=salary)


def test_filtro_duro():
    assert hard_filter(J("Practicante de ciberseguridad"))[0] == "apta"
    assert hard_filter(J("Practicante", desc="mínimo 2 años de experiencia"))[0] == "descartada"
    assert hard_filter(J("Desarrollador Senior"))[0] == "descartada"
    assert hard_filter(J("Practicante", desc="requiere tarjeta profesional"))[0] == "descartada"
    assert hard_filter(J("Aprendiz", desc="aprendiz SENA técnico en sistemas"))[0] == "descartada"
    assert hard_filter(J("Practicante sistemas", company="Empresa confidencial"))[0] == "confidencial"
    assert hard_filter(J("Practicante sistemas", company="Adecco Colombia"))[0] == "descartada"
    assert hard_filter(J("Practicante sistemas", loc="Medellín, Antioquia"))[0] == "descartada"
    assert hard_filter(J("Marketing and Communications Intern"))[0] == "descartada"
    assert hard_filter(J("Legal Intern (Practicante de Derecho)"))[0] == "descartada"
    assert hard_filter(J("Practicante", desc="buscamos estudiante de ingeniería de sistemas"))[0] == "apta"
    assert hard_filter(J("Practicante sistemas", company="Agencia de Empleo y Fomento Empresarial Compensar"))[0] == "descartada"


def test_filtro_otras_carreras():
    """Palabras que parecen de sistemas y no lo son («desarrollo», «programa», «redes»)."""
    psico = "Se requieren estudiantes de últimos semestres de Psicología con aval de la universidad"
    fuera = [J("Practicante psicología (área formación y desarrollo)", desc=psico),
             J("Practicante formación y desarrollo", desc=psico), J("Practicante de desarrollo", desc=psico),
             J("Practicante desarrollo organizacional"), J("Practicante de desarrollo de negocios"),
             J("Practicante SIG (Sistemas Integrados de Gestión)"), J("Practicante de redes sociales"),
             J("Practicante (programa técnico administrativo)"),
             J("Practicante universitario", desc="Carreras: Ingeniería Mecánica, Ingeniería Industrial. Tratamiento de datos personales"),
             J("Aprendiz en seguridad y salud en el trabajo", company="Empresa confidencial"),
             J("Practicantes ingeniería ambiental", company="Empresa confidencial"),
             J("Aprendiz de redes medellin", company="Empresa confidencial")]
    for j in fuera:
        assert hard_filter(j)[0] == "descartada", j.title
    dentro = [J("Practicante desarrollo"), J("Practicante universitario, desarrollo de software"), J("Aprendiz de programación"),
              J("Practicante de Administración de Empresas e Ingeniería de Sistemas"), J("Practicante de redes y telecomunicaciones"),
              J("Practicante de desarrollo", desc="Estudiantes de ingeniería industrial o ingeniería de sistemas"),
              J("Practicante análisis de datos", desc="Estudiantes de economía o estadística"),
              J("Programa de Prácticas 2027", desc="Carreras: Ingeniería y tecnología, Negocios")]
    for j in dentro:
        assert hard_filter(j)[0] == "apta", j.title
    assert hard_filter(J("Practicante ingeniería", company="Empresa confidencial"))[0] == "confidencial"
    assert hard_filter(J("Practicante sistemas", desc="Universitario. Recuerda que no debes pagar para participar"))[0] == "apta"
    assert hard_filter(J("Practicante sistemas", desc="Universitario. Para participar debes pagar 50.000"))[0] == "descartada"
    social, why = score(J("Social Development Intern"))
    assert not any("ciberseguridad" in w for w in why)


def test_puntaje_prioriza_ciberseguridad():
    sec, _ = score(J("Practicante seguridad de la información"))
    back, _ = score(J("Practicante desarrollo backend"))
    otro, _ = score(J("Practicante administrativo"))
    assert sec > back > otro


def test_salario():
    assert parse_salary("$ 1.750.900,00 (Mensual)") == 1750900
    assert parse_salary("$1,5 a $2 millones") == 2000000


def test_upsert_marca_por_verificar_sin_rues(session):
    st = upsert(session, [J("Practicante ciberseguridad", company="Nueva SAS"), J("Gerente TI")])
    assert st["nuevas"] == 2 and st["por_verificar"] == 1 and st["descartadas"] == 1


def test_respuestas_formulario(session):
    assert answer(session, "Número de teléfono*", use_llm=False) == "+57 300 000 0000"
    assert answer(session, "Nombres y apellidos", use_llm=False) == "Ana María Pérez Gómez"
    assert answer(session, "Nivel de inglés", use_llm=False) == "B2"
    assert answer(session, "Expectativa salarial", use_llm=False) == "2500000"
    assert answer(session, "¿Tienes experiencia con SQL?", use_llm=False) == "Sí, nivel intermedio"
    assert answer(session, "¿Por qué tu color favorito es azul?", use_llm=False) is None
    save_answer(session, "¿Por qué tu color favorito es azul?", "Me gusta")
    assert answer(session, "¿Por qué tu color favorito es azul?", use_llm=False) == "Me gusta"


def test_pick_option():
    assert pick_option("Sí", ["Seleccione", "Sí", "No"]) == "Sí"
    assert pick_option("B2", ["A1", "A2", "B1", "B2", "C1"]) == "B2"
    assert pick_option("4.0 - 4.09 (escala 5.0)", ["3.5 - 3.99", "4.0 - 4.09", "4.1 - 4.5"]) == "4.0 - 4.09"


def test_rues_parse_formato_real():
    text = ("Cerca de 1 otros ...\n\nBETA PAGOS COLOMBIA SAS\n\nIdentificación\n\n900000000-1\n\nNumero de Inscripción\n\n"
            "Categoria\n\nSociedad\n\nCámara de Comercio\n\nBogota\n\nNúmero de Matrícula\n\n1234567\n\nEstado\n\nActiva\nVer")
    r = rues_parse(text, "Beta Pagos")
    assert r == {"status": "activa", "nit": "900000000-1", "legal_name": "BETA PAGOS COLOMBIA SAS"}


def test_estilo_carta():
    j = Job(source="t", url="u", title="Practicante de Ciberseguridad", company_name="Gama Red")
    t = template_letter(j)
    assert ":" not in t and " - " not in t and t.endswith(".") and t.count(".") <= 2
    assert clean_style("Hola: soy Ana. Me gusta — mucho") == "Hola, soy Ana, Me gusta, mucho."


def test_tracking(session):
    seed(session)
    assert norm_company("BETA PAGOS COLOMBIA SAS") == "beta pagos"
    app = find_application(session, "Alfa Tech de Colombia S.A.")
    assert app and app.company_name == "Alfa Tech"
    assert set_status(session, app, "entrevista", "test")
    assert not set_status(session, app, "vista", "test")      # no retrocede
    assert set_status(session, app, "rechazada", "test")


def test_misma_vacante_en_varios_portales():
    from app import duplicados as d
    e = d.empresa_clave
    t = d.titulo_clave
    assert d.misma_empresa(e("G4S- SECURE SOLUTIONS COLOMBIA S.A."), e("G4S"))
    assert d.misma_empresa(e("GAMA RED"), e("Gama Red"))
    assert not d.misma_empresa(e("Banco Uno"), e("Banco Tres"))
    assert not d.misma_empresa(e("Confidencial"), e("Confidencial"))
    assert d.mismo_cargo(t("Practicante de Gobierno de Seguridad de La Información"),
                         t("Practicante de gobierno de seguridad de la informacion"))
    assert not d.mismo_cargo(t("Practicante de Proyectos de TI"), t("Practicante de Gobierno de Seguridad"))


def test_separar_alerta_linkedin():
    from app.jobs.run import separar_alerta
    cuerpo = "Hola\nIT Operations Intern\nBeta Pagos\nBogotá, Distrito Capital, Colombia\n\nSolicitar"
    assert separar_alerta("IT Operations Intern Beta Pagos · Bogotá, Distrito Capital, Colombia 2 personas", cuerpo) == (
        "IT Operations Intern", "Beta Pagos", "Bogotá, Distrito Capital, Colombia")


def test_familiares_o_trabajo_previo_en_la_empresa_es_no(session):
    assert answer(session, "¿Tienes familiares trabajando en la compañía?", use_llm=False) == "No"
    assert answer(session, "¿Tienes algún pariente que labore en la organización?", use_llm=False) == "No"
    assert answer(session, "¿Has trabajado anteriormente en Grupo Uno?", use_llm=False) == "No"
    assert answer(session, "Have you ever worked for us?", use_llm=False) == "No"
    # preguntas de conocimientos no son de vínculo con la empresa
    assert answer(session, "¿Has trabajado con Python?", use_llm=False) != "No"


def test_workday_apellidos_telefono(session):
    from app.portals.forms import _nacional
    assert answer(session, "Father's Family Name*", use_llm=False) == "Pérez"
    assert answer(session, "Mother's Family Name", use_llm=False) == "Gómez"
    assert answer(session, "Phone Extension", use_llm=False) is None
    assert answer(session, "Phone Device Type*", use_llm=False) == "Mobile"
    assert answer(session, "Have you ever worked for Acme?*", use_llm=False) == "No"
    assert _nacional("+57 300 000 0000") == "3000000000"


def test_patrocinio_visa_es_no_y_autorizado_es_si(session):
    assert answer(session, "Do you require visa sponsorship?", use_llm=False) == "No"
    assert answer(session, "Will you now or in the future require sponsorship for employment visa status?", use_llm=False) == "No"
    assert answer(session, "¿Requiere patrocinio de visa?", use_llm=False) == "No"
    assert answer(session, "Do you require work authorization to work in the country of origin for this position?", use_llm=False) == "No"
    assert answer(session, "Indicate highest degree earned or currently pursuing.*", use_llm=False) == "Bachelor's degree"
    assert answer(session, "Are you willing to relocate?", use_llm=False) == "No"


def test_detect_pandape_antes_que_computrabajo():
    from app.portals.adapters import detect_ats, DONE_RE
    assert detect_ats("https://empresa-sa.pandape.computrabajo.com/Detail/14234994") == "pandape"
    assert detect_ats("https://co.computrabajo.com/ofertas-de-trabajo/oferta") == "computrabajo"
    assert DONE_RE.search("¡Candidatura confirmada con éxito!")
