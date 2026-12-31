"""Prueba de humo del VPS: ¿los portales aceptan postulaciones desde la IP de un servidor?

Se corre en el servidor como el usuario centro, con la pantalla virtual:
    DISPLAY=:99 .venv/bin/python -m deploy.vps.prueba ip
    DISPLAY=:99 .venv/bin/python -m deploy.vps.prueba conectar linkedin|magneto   (El usuario inicia sesión por noVNC)
    DISPLAY=:99 .venv/bin/python -m deploy.vps.prueba estado
    DISPLAY=:99 .venv/bin/python -m deploy.vps.prueba postular <job_id>
Todo queda anotado en data/logs/prueba_vps.jsonl.
"""
import json
import re
import sys
import time
from datetime import datetime

from app.config import DATA

BITACORA = DATA / "logs" / "prueba_vps.jsonl"     # del servidor (no es dato personal)


def anotar(**d) -> None:
    BITACORA.parent.mkdir(parents=True, exist_ok=True)
    d["at"] = datetime.now().isoformat(timespec="seconds")
    with BITACORA.open("a", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(json.dumps(d, ensure_ascii=False, indent=1))


def ip() -> None:
    import httpx
    d = httpx.get("https://ipinfo.io/json", timeout=15).json()
    anotar(paso="ip", ip=d.get("ip"), pais=d.get("country"), ciudad=d.get("city"), red=d.get("org"))


def conectar_linkedin() -> None:
    from app.browser import browser, page_of
    with browser("linkedin", headless=False) as ctx:
        page = page_of(ctx)
        page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded")
        print("Inicia sesión en la ventana (noVNC). Espero hasta 15 minutos…")
        fin, vistos = time.time() + 900, []
        while time.time() < fin:
            u = page.url
            if not vistos or vistos[-1] != u:
                vistos.append(u)         # deja ver si LinkedIn pidió verificación (checkpoint)
            if any(c["name"] == "li_at" for c in ctx.cookies("https://www.linkedin.com")) \
                    and not re.search(r"login|checkpoint|authwall", u):
                anotar(paso="conectar", portal="linkedin", ok=True,
                       verificacion=any("checkpoint" in x for x in vistos), recorrido=vistos[-6:])
                return
            page.wait_for_timeout(2000)
        anotar(paso="conectar", portal="linkedin", ok=False, recorrido=vistos[-6:])


def conectar_magneto() -> None:
    from app import chrome_real
    from app.connections import _magneto_listo
    chrome_real.cerrar("magneto")
    chrome_real._preferencias("magneto")
    if not chrome_real.abrir("magneto", "https://web.magneto365.com/sign-in"):
        anotar(paso="conectar", portal="magneto", ok=False, motivo="No abrió Google Chrome")
        return
    print("Entra con Google en la ventana (noVNC). Espero hasta 15 minutos…")
    ok = chrome_real.esperar("magneto", _magneto_listo, timeout_s=900)
    anotar(paso="conectar", portal="magneto", ok=ok,
           pestanas=[t.get("url", "")[:120] for t in chrome_real.pestanas("magneto") or []])


def estado() -> None:
    from app import connections
    for k in ("linkedin", "magneto"):
        fn = getattr(connections, f"_{k}")
        try:
            st, det = fn()
        except Exception as e:  # noqa: BLE001
            st, det = "error", f"{e.__class__.__name__}: {e}"[:300]
        anotar(paso="estado", portal=k, estado=st, detalle=det)


def postular(job_id: int) -> None:
    from sqlmodel import Session

    from app import queue
    from app.db import engine
    from app.models import Job
    with Session(engine()) as s:
        job = s.get(Job, job_id)
        if not job:
            anotar(paso="postular", job=job_id, ok=False, motivo="No existe esa vacante en la copia del servidor")
            return
        t0 = time.time()
        res = queue.submit(s, job, interactive=False)
        s.refresh(job)
        anotar(paso="postular", job=job_id, empresa=job.company_name, cargo=job.title, url=job.url,
               resultado=res, nota=job.queue_note, segundos=round(time.time() - t0))


def _main(a: list[str]) -> None:
    if not a:
        print(__doc__)
    elif a[0] == "ip":
        ip()
    elif a[0] == "conectar" and len(a) > 1:
        {"linkedin": conectar_linkedin, "magneto": conectar_magneto}[a[1]]()
    elif a[0] == "estado":
        estado()
    elif a[0] == "postular" and len(a) > 1:
        postular(int(a[1]))
    else:
        print(__doc__)


if __name__ == "__main__":
    from app import usuario
    from app.tasks import uid_reloj
    uid = uid_reloj()
    if uid is None and usuario.hay_datos_previos():      # servidor recién instalado, aún sin cuentas
        usuario.migrar_datos_previos(1)
        uid = 1
    with usuario.como(uid or 1):
        _main(sys.argv[1:])
