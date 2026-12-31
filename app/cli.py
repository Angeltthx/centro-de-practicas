"""Comandos de consola (desde la carpeta del proyecto, con .venv\\Scripts\\python -m app.cli ...).

init                        crea la base y carga las postulaciones conocidas
secreto guardar <nombre>    guarda una contraseña en el baúl (no se ve al escribir)
secreto ver <nombre>        dice si el secreto existe (no lo muestra)
login outlook|linkedin|computrabajo|magneto
                            abre una ventana para iniciar sesión una vez, la sesión queda guardada
sincronizar [elempleo|computrabajo|todos]
                            copia tu perfil a las hojas de vida de los portales
llm                         prueba la conexión con DeepSeek
perfil                      muestra los datos pendientes de confirmar
tarea <nombre>              corre una tarea ya (correo, buscar, rues, postular, estados, clasificar)
usuario lista               muestra las cuentas del panel
usuario invitar [nota]      crea un código de invitación para que alguien cree su cuenta
respaldo                    copia ya los datos de todas las cuentas a data/respaldos/ (se hace solo a las 3:10 a. m.)
usuario migrar              mueve a su dueño los datos de antes de las cuentas que hayan quedado sueltos

Los comandos de datos trabajan para el dueño de los datos previos; para otro: --usuario <id> al final.
usuario clave <correo>      pone una contraseña nueva a esa cuenta y cierra todas sus sesiones
"""
import getpass
import re
import sys
from urllib.parse import urlparse

from sqlmodel import Session

from app import profile, vault
from app.db import engine, init_db
from app.seed import seed

LOGINS = {
    "outlook": ("https://outlook.office.com/mail/", lambda p: ("outlook.office.com/mail" in p.url or "outlook.cloud.microsoft/mail" in p.url)
                and p.query_selector("[data-convid]") is not None),
    "linkedin": ("https://www.linkedin.com/login", lambda p: any(
        c["name"] == "li_at" for c in p.context.cookies("https://www.linkedin.com"))
        and any(x in p.url for x in ("/feed", "/jobs", "/mynetwork", "/in/", "/messaging"))),
    # Detectan el host real de la página (urlparse), no texto dentro de la URL: los ?ReturnUrl= engañan
    "computrabajo": ("https://candidato.co.computrabajo.com/acceso/", lambda p: urlparse(p.url).netloc
                     == "candidato.co.computrabajo.com" and "acceso" not in urlparse(p.url).path),
    # Magneto: sign-in -> login.magneto365.com -> web.magneto365.com/auth/callback -> panel del candidato
    "magneto": ("https://web.magneto365.com/sign-in", lambda p: urlparse(p.url).netloc == "web.magneto365.com"
                and urlparse(p.url).path.strip("/") != ""
                and not re.search(r"sign|auth|callback|login|registro", urlparse(p.url).path, re.I)),
}


def main(argv: list[str]) -> int:
    from app import usuario
    from app.tasks import uid_reloj
    uid = None
    if "--usuario" in argv:
        i = argv.index("--usuario")
        uid = int(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    if not argv:
        print(__doc__)
        return 1
    if argv[0] == "usuario":
        return _usuario(argv)
    if argv[0] == "respaldo":
        from app import respaldo
        print("Respaldo en", respaldo.crear())
        return 0
    uid = uid or uid_reloj()
    if uid is None:
        print("Todavía no hay cuentas: abre el panel y crea la tuya primero.")
        return 1
    with usuario.como(uid):
        return _main(argv)


def _usuario(argv: list[str]) -> int:
    from app import auth, usuario
    if argv[1:2] == ["lista"]:
        dueno = usuario.dueno_id()
        for u in auth.usuarios():
            print(f"{u.id:>3}  {u.correo:<35} {u.nombre:<30} {u.rol:<8} {'activo' if u.activo else 'inactivo'}"
                  f"{'  (dueño de los datos previos)' if u.id == dueno else ''}")
    elif len(argv) == 3 and argv[1] == "clave":
        clave = getpass.getpass("Contraseña nueva (no se ve al escribir): ")
        if clave != getpass.getpass("Repítela: "):
            print("No coinciden.")
            return 1
        try:
            u = auth.cambiar_clave(argv[2], clave)
        except auth.AuthError as e:
            print(e.msg)
            return 1
        print(f"Listo: clave nueva para {u.correo}. Se cerraron todas sus sesiones.")
    elif argv[1:2] == ["invitar"]:
        admins = [u for u in auth.usuarios() if u.rol == "admin"]
        if not admins:
            print("Primero crea tu cuenta en el panel.")
            return 1
        codigo = auth.crear_invitacion(admins[0].id, " ".join(argv[2:]))
        print(f"Código de invitación: {codigo}  (vence en {auth.INVITACION_DURA.days} días, sirve una sola vez)")
    elif argv[1:2] == ["migrar"]:
        usuario.al_arrancar()
        print("Listo." if not usuario.hay_datos_previos() else "Quedaron cosas sin mover (¿un Chrome abierto?): mira el log.")
    else:
        print(__doc__)
        return 1
    return 0


def _main(argv: list[str]) -> int:
    cmd = argv[0]

    if cmd == "init":
        init_db()
        with Session(engine()) as s:
            n = seed(s)
        print(f"Base lista. Postulaciones cargadas: {n}")
    elif cmd == "secreto" and len(argv) == 3:
        action, name = argv[1], argv[2]
        if action == "guardar":
            vault.set_secret(name, getpass.getpass(f"Valor para '{name}': "))
            print("Guardado en el baúl, a nombre de este usuario.")
        elif action == "ver":
            print("Existe." if vault.get_secret(name) else "No existe.")
        else:
            print(__doc__)
            return 1
    elif cmd == "login" and len(argv) == 2 and argv[1] in LOGINS:
        from app.browser import interactive_login
        url, ok = LOGINS[argv[1]]
        print("Se abre una ventana. Inicia sesión y espera, se cierra sola cuando detecte la sesión (máx. 10 min).")
        print("Sesión guardada." if interactive_login(argv[1], url, ok) else "No detecté la sesión, intenta de nuevo.")
    elif cmd == "sincronizar":
        # Deja la hoja de vida igual al perfil (data/profile.yaml) en los portales con sesión guardada
        from app.portals import profile_sync
        cuales = argv[1:] or ["todos"]
        if "todos" in cuales:
            cuales = ["elempleo", "computrabajo"]
        for c in cuales:
            fn = {"elempleo": lambda: profile_sync.sync_elempleo(
                      headless=True, sections=("personal", "perfil", "experiencia", "estudios")),
                  "computrabajo": profile_sync.sync_computrabajo}.get(c)
            print(c, "->", fn() if fn else "portal no soportado todavía")
    elif cmd == "llm":
        from app.llm import chat
        print(chat("Responde en una sola línea.", "Di 'conexión ok' en español."))
    elif cmd == "perfil":
        p = profile.load_profile()
        print("Perfil de:", p["personal"]["nombre_completo"])
        print("Pendientes de confirmar:", ", ".join(profile.pending()) or "ninguno")
    elif cmd == "tarea" and len(argv) == 2:
        from app.tasks import TASKS, run_task
        if argv[1] not in TASKS:
            print("Tareas:", ", ".join(TASKS))
            return 1
        init_db()
        tr = run_task(argv[1])
        print("OK" if tr and tr.ok else "FALLÓ", "-", tr.message if tr else "ya estaba corriendo")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
