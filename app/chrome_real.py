"""Google Chrome normal (el instalado en el computador) para portales que solo dejan entrar con Google.

Google bloquea el inicio de sesión en navegadores automatizados. Aquí se abre Chrome sin automatización,
con una carpeta de perfil propia (no toca el Chrome de todos los días). La persona inicia sesión a mano;
mientras tanto el programa solo consulta qué páginas hay abiertas (sin controlar la ventana). Después,
con la sesión ya iniciada, el programa se conecta a ese Chrome para buscar y postular.
"""
import json
import os
import shutil
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from app import usuario

# magneto: inicio de sesión con Google. empresas: formularios de empresas en «Abrir y llenar» (los CAPTCHA
# de Google bloquean la ventana automatizada; en Chrome normal basta con marcar la casilla).
PUERTOS = {"magneto": 9333, "empresas": 9334, "redes": 9335}   # redes: Instagram y Facebook


def puerto(perfil: str) -> int:
    """Cada usuario tiene sus propios puertos (usuario 1: 9333-9335, usuario 2: 9343-9345...), así nadie se
    conecta por accidente al Chrome de otra persona, con su sesión abierta."""
    return PUERTOS[perfil] + 10 * (usuario.actual_id() - 1)


def chrome_exe() -> str | None:
    for p in (os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
              os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
              os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe")):
        if Path(p).exists():
            return p
    # Linux (servidor): Google Chrome estable instalado con apt
    return shutil.which("google-chrome") or shutil.which("google-chrome-stable") or shutil.which("chrome")


def carpeta(perfil: str) -> Path:
    return usuario.ruta("sessions", f"chrome-{perfil}")


def pestanas(perfil: str) -> list[dict] | None:
    """Páginas abiertas en ese Chrome (None si no está abierto). Solo lee la lista, no controla nada."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto(perfil)}/json/list", timeout=2) as r:
            return [t for t in json.load(r) if t.get("type") == "page"]
    except Exception:  # noqa: BLE001
        return None


def abierto(perfil: str) -> bool:
    return pestanas(perfil) is not None


def abrir(perfil: str, url: str, fuera_de_pantalla: bool = False) -> bool:
    """Abre Chrome con su perfil propio. Si ya está abierto, abre la url en una pestaña nueva."""
    if abierto(perfil):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{puerto(perfil)}/json/new?{url}", method="PUT")
            urllib.request.urlopen(req, timeout=3).close()
        except Exception:  # noqa: BLE001
            pass
        return True
    exe = chrome_exe()
    if not exe:
        return False
    carpeta(perfil).mkdir(parents=True, exist_ok=True)
    _preferencias(perfil)
    args = [exe, f"--user-data-dir={carpeta(perfil)}", f"--remote-debugging-port={puerto(perfil)}",
            "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check"]
    if fuera_de_pantalla:
        args += ["--window-position=-2400,-2400", "--window-size=1280,900"]
    subprocess.Popen(args + [url], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    for _ in range(30):
        if abierto(perfil):
            return True
        time.sleep(0.5)
    return abierto(perfil)


def _preferencias(perfil: str) -> None:
    """«Continuar donde lo dejaste»: así Chrome guarda también las cookies de sesión al cerrarse
    (Magneto mantiene la sesión de Google en una de esas) y no pregunta por restaurar páginas."""
    pref = carpeta(perfil) / "Default" / "Preferences"
    pref.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(pref.read_text(encoding="utf-8")) if pref.exists() else {}
    except Exception:  # noqa: BLE001
        data = {}
    data.setdefault("session", {})["restore_on_startup"] = 1
    data.setdefault("profile", {})["exit_type"] = "Normal"
    data["profile"]["exited_cleanly"] = True
    pref.write_text(json.dumps(data), encoding="utf-8")


def esperar(perfil: str, listo, timeout_s: int = 900) -> bool:
    """Espera (sin tocar la ventana) a que alguna pestaña cumpla listo(url). False si la cierran o se acaba el tiempo."""
    fin = time.time() + timeout_s
    while time.time() < fin:
        tabs = pestanas(perfil)
        if tabs is None:
            return False
        if any(listo(t.get("url", "")) for t in tabs):
            return True
        time.sleep(2)
    return False


@contextmanager
def conectar(perfil: str):
    """Se conecta al Chrome ya abierto (con la sesión iniciada) para que el programa trabaje en él."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{puerto(perfil)}")
        try:
            yield b.contexts[0] if b.contexts else b.new_context()
        finally:
            try:
                b.close()        # solo suelta la conexión; Chrome sigue abierto
            except Exception:  # noqa: BLE001
                pass


@contextmanager
def pagina(perfil: str, url: str):
    """Abre `url` en una pestaña nueva de ese Chrome (lo abre si hace falta) y entrega la página para que el
    programa la llene. Al salir solo suelta la conexión: la pestaña y Chrome quedan abiertos."""
    if not abrir(perfil, "about:blank"):
        raise RuntimeError("No encontré Google Chrome instalado")
    with conectar(perfil) as ctx:
        page = ctx.new_page()
        try:
            page.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        # la pestaña en blanco con que arranca Chrome sobra
        for p in list(ctx.pages):
            if p is not page and p.url in ("about:blank", "chrome://newtab/", "chrome://new-tab-page/"):
                try:
                    p.close()
                except Exception:  # noqa: BLE001
                    pass
        yield page


def cerrar(perfil: str) -> None:
    """Cierra ese Chrome (el de su perfil propio, no el de todos los días)."""
    if not abierto(perfil):
        return
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            b = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{puerto(perfil)}")
            b.new_browser_cdp_session().send("Browser.close")
    except Exception:  # noqa: BLE001
        pass
    for _ in range(20):
        if not abierto(perfil):
            return
        time.sleep(0.5)
