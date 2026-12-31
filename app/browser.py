"""Navegador del programa (Playwright). Cada portal guarda su sesión en data/usuarios/<id>/sessions/<perfil>,
así el usuario inicia sesión una sola vez y el programa reutiliza la sesión."""
import json
import threading
import time
from contextlib import contextmanager

from playwright.sync_api import BrowserContext, Page, sync_playwright

from app import usuario


def sesiones():
    return usuario.ruta("sessions")


_lock = threading.Lock()   # un navegador a la vez: más simple y menos sospechoso para los portales

CAPTCHA_SELECTORS = [
    "iframe[src*='recaptcha']", "iframe[src*='hcaptcha']", "iframe[src*='challenges.cloudflare']",
    "iframe[title*='captcha' i]", "div.g-recaptcha", "div.h-captcha", "#captcha", "[id*='captcha' i]",
]


class NeedsHuman(Exception):
    """El programa no puede seguir solo (CAPTCHA, login, pregunta nueva...)."""

    def __init__(self, reason: str, url: str | None = None):
        super().__init__(reason)
        self.reason, self.url = reason, url


@contextmanager
def browser(profile: str, headless: bool = True, offscreen: bool = False):
    """headless: sin ventana. offscreen: ventana real pero fuera de la pantalla, para sitios
    que no cargan sin ventana (RUES, Workday). headless=False y offscreen=False: ventana visible."""
    SESSIONS = sesiones()
    SESSIONS.mkdir(parents=True, exist_ok=True)
    args = ["--window-position=-2400,-2400"] if offscreen else []
    with _lock, sync_playwright() as p:
        ctx: BrowserContext = p.chromium.launch_persistent_context(
            str(SESSIONS / profile),
            headless=headless and not offscreen,
            args=args,
            locale="es-CO",
            timezone_id="America/Bogota",
            viewport={"width": 1366, "height": 900},
        )
        ctx.set_default_timeout(20000)
        ctx.set_default_navigation_timeout(45000)
        jar = SESSIONS / f"{profile}.cookies.json"
        _restore_cookies(ctx, jar)
        try:
            yield ctx
        finally:
            try:
                jar.write_text(json.dumps(ctx.cookies()), encoding="utf-8")
            except Exception:
                pass
            ctx.close()


def _restore_cookies(ctx: BrowserContext, jar) -> None:
    """Chromium borra al cerrar las cookies 'de sesión' (LinkedIn, Microsoft si no marcas
    'mantener sesión'). Las guardamos aparte al cerrar y las devolvemos al abrir."""
    if not jar.exists():
        return
    try:
        now = time.time()
        saved = [c for c in json.loads(jar.read_text(encoding="utf-8"))
                 if c.get("expires", -1) == -1 or c["expires"] > now]
        have = {(c["name"], c["domain"], c["path"]) for c in ctx.cookies()}
        missing = [c for c in saved if (c["name"], c["domain"], c["path"]) not in have]
        if missing:
            ctx.add_cookies(missing)
    except Exception:
        pass


def page_of(ctx: BrowserContext) -> Page:
    return ctx.pages[0] if ctx.pages else ctx.new_page()


def has_captcha(page: Page) -> bool:
    for sel in CAPTCHA_SELECTORS:
        try:
            for el in page.query_selector_all(sel):
                if not el.is_visible():
                    continue
                src = el.get_attribute("src") or ""
                bb = el.bounding_box() or {}
                # La insignia de reCAPTCHA invisible (iframe 'anchor' de ~256x60 en una esquina) no es un
                # desafío: solo cuenta el recuadro "No soy un robot" o la ventana de imágenes (bframe)
                if "recaptcha" in src and "anchor" in src and bb.get("height", 0) <= 64 and "size=invisible" in src:
                    continue
                if "recaptcha" in src and "anchor" in src and bb.get("width", 0) >= 250 and bb.get("height", 0) <= 64                         and "enterprise" in src:
                    continue
                return True
        except Exception:
            continue
    return False


def wait_for_human(page: Page, done, timeout_s: int = 300, poll_s: float = 2.0) -> bool:
    """Deja la ventana abierta para que el usuario resuelva algo (CAPTCHA, login) y espera.
    `done(page)` devuelve True cuando ya se puede seguir."""
    end = time.time() + timeout_s
    # pestañas que ya estaban abiertas (en el Chrome compartido pueden ser de OTRAS postulaciones, p. ej. una
    # página de «Gracias por aplicar»): no cuentan; solo esta y las que se abran desde ahora
    try:
        previas = {id(p) for p in page.context.pages if p is not page}
    except Exception:
        previas = set()
    while time.time() < end:
        # revisa también pestañas nuevas: el login a veces termina en una pestaña o ventana nueva
        try:
            pages = [p for p in page.context.pages if id(p) not in previas]
        except Exception:
            pages = []
        if not pages or page.is_closed():          # cerraron la ventana
            return False
        for pg in pages:
            try:
                if done(pg):
                    print(f"Listo en {pg.url[:90]}")
                    return True
            except Exception:
                pass
        # wait_for_timeout (no time.sleep): deja que Playwright procese los eventos del navegador;
        # con time.sleep la propiedad page.url se queda congelada y el login nunca se detecta
        try:
            page.wait_for_timeout(poll_s * 1000)
        except Exception:
            time.sleep(poll_s)
    return False


def interactive_login(profile: str, url: str, logged_in, timeout_s: int = 600) -> bool:
    """Abre una ventana visible para que el usuario inicie sesión. La sesión queda guardada."""
    with browser(profile, headless=False) as ctx:
        page = page_of(ctx)
        page.goto(url)
        ok = wait_for_human(page, logged_in, timeout_s)
        if ok:
            # Chromium guarda las cookies en disco con unos segundos de retraso: esperar antes de cerrar
            page.wait_for_timeout(8000)
        return ok
