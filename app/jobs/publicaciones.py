"""Vacantes que llegan como PUBLICACIONES (no como ofertas de un portal): lo que el usuario pega o reenvía (incluidos
pantallazos de Instagram, Facebook, TikTok o WhatsApp), noticias de convocatorias (Google Noticias), canales
públicos de Telegram y publicaciones de LinkedIn.

Todas pasan por el mismo lector: DeepSeek saca de cada publicación las vacantes (empresa, cargo, ciudad, enlace
para postularse, correo, fecha límite) y salen como JobPosting, así que pasan por los mismos filtros que el resto.
No se raspan Instagram/Facebook/TikTok: lo de ahí entra por el buzón (El usuario lo pega o lo reenvía)."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import logging
import re
import subprocess
import tempfile
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from app import llm
from app import usuario
from app.jobs.base import UA, JobPosting

log = logging.getLogger(__name__)

NOTICIAS_CONSULTAS = ["convocatoria prácticas Bogotá", "convocatoria prácticas laborales 2027",
                      "Estado Joven convocatoria prácticas", "prácticas ingeniería de sistemas Colombia",
                      "practicantes tecnología ciberseguridad Colombia convocatoria"]
LINKEDIN_CONSULTAS = ["practicantes sistemas Bogotá", "#practicas Bogotá", "prácticas profesionales Bogotá",
                      "convocatoria prácticas profesionales Colombia", "buscamos practicante Bogotá",
                      "practicante ciberseguridad Colombia", "practicante desarrollo software Bogotá"]


# ---------- lo ya leído (para no pagarle a DeepSeek dos veces la misma publicación) ----------
def _vistas() -> dict:
    try:
        return json.loads(usuario.ruta("publicaciones_vistas.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _marcar(clave: str) -> None:
    d = _vistas()
    d[clave] = datetime.now().isoformat(timespec="seconds")
    # solo se guardan los últimos 60 días
    limite = (datetime.now() - timedelta(days=60)).isoformat()
    d = {k: v for k, v in d.items() if v >= limite}
    usuario.ruta("publicaciones_vistas.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def _clave(texto: str, url: str | None) -> str:
    return hashlib.sha1(((url or "") + "|" + re.sub(r"\s+", " ", texto)[:2000]).encode("utf-8")).hexdigest()[:16]


# ---------- lector común ----------
_SISTEMA = (
    "Lees publicaciones de redes sociales, noticias o mensajes que anuncian vacantes o convocatorias de empleo. "
    "Saca SOLO las vacantes o convocatorias concretas que aparezcan (no inventes ninguna). Para cada una da: "
    "empresa (o entidad), cargo, ciudad (o 'Remoto'), pais, modalidad (presencial, híbrido, remoto o null), "
    "enlace (la URL para POSTULARSE a la vacante si aparece; no uses enlaces de agendar entrevistas, calendarios, "
    "perfiles ni redes sociales; si no hay, null), correo (si piden enviar hoja de vida a un "
    "correo, si no null), fecha_limite (YYYY-MM-DD si aparece, si no null), carreras (lista corta de carreras a las "
    "que va dirigida, si aparece), es_practica (true si es práctica, pasantía, aprendiz, trainee o semillero) y "
    "resumen (2 o 3 frases con requisitos y lo que ofrecen). Responde un json {\"vacantes\": [...]}; "
    "si la publicación no anuncia ninguna vacante concreta, {\"vacantes\": []}.")


def extraer(texto: str, url: str | None, fuente: str, enlaces: list[str] | None = None) -> list[JobPosting]:
    """Vacantes de una publicación. `url` es la de la publicación (para volver a ella)."""
    texto = (texto or "").strip()
    if len(texto) < 40:
        return []
    usuario = f"Publicación (fuente {fuente}{', ' + url if url else ''}):\n{texto[:6000]}"
    if enlaces:
        usuario += "\n\nEnlaces que trae la publicación:\n" + "\n".join(enlaces[:15])
    try:
        datos = llm.chat_json(_SISTEMA, usuario)
    except Exception as e:  # noqa: BLE001
        log.warning("publicaciones: DeepSeek no respondió (%s)", e)
        return []
    out: list[JobPosting] = []
    for v in (datos or {}).get("vacantes") or []:
        if not isinstance(v, dict) or not v.get("cargo"):
            continue
        pais = (v.get("pais") or "Colombia").strip()
        if pais and not re.search(r"colombia|remot", pais, re.I):
            continue                                      # publicaciones de Perú, México… no sirven
        enlace = v.get("enlace") if str(v.get("enlace") or "").startswith("http") else None
        from app.portals.adapters import detect_ats
        ats = detect_ats(enlace) if enlace else "publicacion"
        base = enlace or url or "publicacion:"
        # la misma publicación puede traer varias vacantes: cada una con su propia dirección
        unica = base if enlace else f"{base}#{_clave(v.get('cargo', '') + (v.get('empresa') or ''), None)}"
        como = []
        if v.get("correo"):
            como.append(f"Se postula enviando la hoja de vida a {v['correo']}")
        if not enlace:
            como.append("La publicación no trae enlace directo: revisa la publicación para ver cómo postularte")
        if v.get("carreras"):
            como.append("Carreras: " + ", ".join(map(str, v["carreras"]))[:300])
        desc = "\n".join(filter(None, [v.get("resumen"), *como, f"Publicación original: {url}" if url else None,
                                       "", texto[:2500]]))
        cierre = None
        if re.match(r"\d{4}-\d{2}-\d{2}$", str(v.get("fecha_limite") or "")):
            try:
                cierre = datetime.fromisoformat(v["fecha_limite"])
            except ValueError:
                cierre = None
        out.append(JobPosting(source=fuente, url=unica, title=str(v["cargo"])[:200],
                              company_name=(v.get("empresa") or "Por verificar")[:200],
                              location=v.get("ciudad"), modality=v.get("modalidad"), description=desc,
                              posted_at=datetime.now(), closes_at=cierre, ats_type=ats))
    return out


# ---------- 1. Buzón: lo que el usuario pega, sube o reenvía ----------
def ocr_imagen(ruta: str | Path) -> str:
    """Texto de un pantallazo con el OCR de Windows (en español). Sin instalar nada."""
    script = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$await = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Esperar($op, $tipo) { $t = $await.MakeGenericMethod($tipo).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime] | Out-Null
$f = Esperar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($args[0])) ([Windows.Storage.StorageFile])
$s = Esperar ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$d = Esperar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
$b = Esperar ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$lang = New-Object Windows.Globalization.Language 'es-ES'
$e = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if (-not $e) { $e = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
$r = Esperar ($e.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$r.Lines | ForEach-Object { $_.Text }
"""
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8-sig") as fh:
        fh.write(script)
        ps1 = fh.name
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, str(Path(ruta).resolve())],
                           capture_output=True, timeout=90)
        return r.stdout.decode("utf-8", "ignore").strip()
    finally:
        Path(ps1).unlink(missing_ok=True)


def leer_url(url: str) -> tuple[str, list[str]]:
    """Texto de una página o publicación pública (título, descripción y cuerpo) y sus enlaces. Instagram y
    Facebook dejan ver el texto de la publicación en la descripción de la página aunque no se inicie sesión."""
    try:
        r = httpx.get(url, headers=UA, timeout=25, follow_redirects=True)
        h = r.text
    except Exception as e:  # noqa: BLE001
        log.info("leer_url %s: %s", url, e)
        return "", []
    metas = re.findall(r'<meta[^>]+(?:property|name)="(?:og:title|og:description|description|twitter:description)"'
                       r'[^>]+content="([^"]*)"', h, re.I)
    cuerpo = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", h, flags=re.I)
    cuerpo = html.unescape(re.sub(r"<[^>]+>", " ", cuerpo))
    cuerpo = re.sub(r"\s+", " ", cuerpo)
    enlaces = list(dict.fromkeys(re.findall(r'href="(https?://[^"#]+)"', h)))[:40]
    return "\n".join(html.unescape(m) for m in metas) + "\n\n" + cuerpo[:5000], enlaces


def desde_buzon(texto: str = "", url: str | None = None, imagen_b64: str | None = None,
                fuente: str = "buzon") -> list[JobPosting]:
    """Lo que el usuario pega en el Centro: texto, un enlace, un pantallazo (o varias cosas a la vez)."""
    partes, enlaces = [texto or ""], re.findall(r"https?://\S+", texto or "")
    if url:
        t, e = leer_url(url)
        partes.append(t)
        enlaces += e
    if imagen_b64:
        datos = base64.b64decode(imagen_b64.split(",", 1)[-1])
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(datos)
            ruta = fh.name
        try:
            partes.append(ocr_imagen(ruta))
        finally:
            Path(ruta).unlink(missing_ok=True)
    return extraer("\n\n".join(p for p in partes if p), url, fuente, enlaces)


def desde_correos(session) -> list[JobPosting]:
    """Correos reenviados a tu-correo+practicas@gmail.com (o con «#practica» en el asunto)."""
    from sqlmodel import select
    from app.models import Email
    out: list[JobPosting] = []
    vistas = _vistas()
    hace = datetime.now() - timedelta(days=10)
    for m in session.exec(select(Email).where(Email.received_at >= hace)).all():
        destino = (getattr(m, "to_address", "") or "").lower()
        asunto = m.subject or ""
        if "+practica" not in destino and "#practica" not in asunto.lower():
            continue
        clave = f"correo:{m.id}"
        if clave in vistas:
            continue
        cuerpo = f"{asunto}\n{m.body_text or ''}"
        out += extraer(cuerpo, None, "buzon_correo", re.findall(r"https?://[^\s\"'<>]+", cuerpo))
        _marcar(clave)
    return out


# ---------- 2. Noticias de convocatorias (Google Noticias, sin cuenta) ----------
def noticias(consultas: list[str] | None = None, dias: int = 7) -> list[JobPosting]:
    out: list[JobPosting] = []
    vistas = _vistas()
    for q in consultas or NOTICIAS_CONSULTAS:
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(f"{q} when:{dias}d")
               + "&hl=es-419&gl=CO&ceid=CO:es-419")
        try:
            xml = httpx.get(url, headers=UA, timeout=25).text
        except Exception as e:  # noqa: BLE001
            log.info("noticias %s: %s", q, e)
            continue
        for item in re.findall(r"<item>([\s\S]*?)</item>", xml)[:12]:
            titulo = html.unescape(re.sub(r"<[^>]+>", "", (re.search(r"<title>([\s\S]*?)</title>", item) or [None, ""])[1]))
            enlace = (re.search(r"<link>([\s\S]*?)</link>", item) or [None, ""])[1].strip()
            desc = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape((re.search(r"<description>([\s\S]*?)</description>", item) or [None, ""])[1])))
            clave = _clave(titulo, enlace)
            if clave in vistas or not re.search(r"pr[aá]ctica|pasant|practicante|convocatoria|aprendiz|semillero", titulo, re.I):
                continue
            out += extraer(f"{titulo}\n{desc}", enlace, "noticias")
            _marcar(clave)
    return out


# ---------- 3. Canales públicos de Telegram (t.me/s/<canal>, sin iniciar sesión) ----------
def telegram(canales: list[str]) -> list[JobPosting]:
    out: list[JobPosting] = []
    vistas = _vistas()
    for canal in canales:
        canal = canal.strip().lstrip("@").replace("https://t.me/", "").replace("s/", "")
        try:
            h = httpx.get(f"https://t.me/s/{canal}", headers=UA, timeout=25).text
        except Exception as e:  # noqa: BLE001
            log.info("telegram %s: %s", canal, e)
            continue
        for m in re.finditer(r'data-post="([^"]+)"[\s\S]*?<div class="tgme_widget_message_text[^"]*"[^>]*>([\s\S]*?)</div>', h):
            post, cuerpo = m.group(1), m.group(2)
            if f"tg:{post}" in vistas:
                continue
            enlaces = re.findall(r'href="(https?://[^"]+)"', cuerpo)
            texto = html.unescape(re.sub(r"<[^>]+>", " ", cuerpo.replace("<br/>", "\n")))
            out += extraer(texto, f"https://t.me/{post}", "telegram", enlaces)
            _marcar(f"tg:{post}")
    return out


# ---------- 4. Publicaciones de LinkedIn (con la sesión del usuario, a ritmo humano) ----------
_POSTS_JS = r"""() => [...document.querySelectorAll('[role=listitem], [role=article], article')]
  .map(e => ({texto: (e.innerText || '').slice(0, 4000),
              url: (e.querySelector('a[href*="/feed/update/"]') || {}).href || null,
              enlaces: [...e.querySelectorAll('a[href]')].map(a => a.href).filter(h => /^https?:/.test(h)
                        && !/linkedin\.com\/(in|company|feed\/hashtag|search)\//.test(h)).slice(0, 10)}))
  .filter(p => /Publicaci[oó]n en el feed|Feed post/i.test(p.texto) || p.url)"""


def linkedin_posts(consultas: list[str] | None = None, max_por_consulta: int = 25) -> list[JobPosting]:
    import random
    from app.browser import browser, page_of
    out: list[JobPosting] = []
    vistas = _vistas()
    with browser("linkedin", headless=False, offscreen=True) as ctx:
        page = page_of(ctx)
        for q in consultas or LINKEDIN_CONSULTAS:
            url = ("https://www.linkedin.com/search/results/content/?keywords=" + urllib.parse.quote(q)
                   + "&sortBy=%22date_posted%22&datePosted=%22past-month%22")
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(5000)
                if "login" in page.url or "authwall" in page.url:
                    log.info("linkedin_posts: sin sesión")
                    break
                for _ in range(7):                  # LinkedIn carga ~6 publicaciones por tanda
                    page.mouse.wheel(0, 3000)
                    page.wait_for_timeout(random.randint(1200, 2200))
                posts = page.evaluate(_POSTS_JS)[:max_por_consulta]
            except Exception as e:  # noqa: BLE001
                log.info("linkedin_posts %s: %s", q, e)
                continue
            for p in posts:
                clave = "li:" + (p.get("url") or _clave(p.get("texto", ""), None))
                if clave in vistas or not re.search(r"pr[aá]ctica|practicante|pasant|aprendiz|intern|trainee|semillero",
                                                    p.get("texto", ""), re.I):
                    continue
                out += extraer(p["texto"], p.get("url"), "linkedin_posts", p.get("enlaces"))
                _marcar(clave)
                vistas[clave] = "1"
            page.wait_for_timeout(random.randint(2500, 5000))      # ritmo humano entre búsquedas
    return out


# ---------- 5. Instagram y Facebook: cuentas y grupos que el usuario escoge (con su sesión, una vez al día) ----------
# siempre se revisan, aunque el usuario no haya escogido cuentas (publicaciones recientes de cualquier cuenta)
HASHTAGS_FIJOS = ["https://www.instagram.com/explore/tags/practicasbogota/",
                  "https://www.instagram.com/explore/tags/practicasprofesionales/",
                  "https://www.instagram.com/explore/tags/practicantes/"]


def cuentas_redes() -> list[str]:
    try:
        return json.loads(usuario.ruta("redes.json").read_text(encoding="utf-8")).get("cuentas", [])
    except Exception:  # noqa: BLE001
        return []


def guardar_cuentas_redes(cuentas: list[str]) -> list[str]:
    limpias = []
    for c in cuentas:
        c = str(c).strip()
        if not c:
            continue
        if c.startswith("@"):
            c = "https://www.instagram.com/" + c[1:].strip("/") + "/"
        elif not c.startswith("http"):
            c = "https://www.instagram.com/" + c.strip("/") + "/"
        if c not in limpias:
            limpias.append(c)
    usuario.ruta("redes.json").write_text(json.dumps({"cuentas": limpias[:30]}, ensure_ascii=False, indent=1), encoding="utf-8")
    return limpias[:30]


_MESES = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                        "september", "october", "november", "december"], 1)}
_MESES.update({m: i for i, m in enumerate(["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                                           "septiembre", "octubre", "noviembre", "diciembre"], 1)})


def _vieja(meta: str, dias: int = 45) -> bool:
    """La descripción de Instagram trae la fecha («el November 14, 2025» / «el 14 de noviembre de 2025»)."""
    m = re.search(r"\b(\w+) (\d{1,2}), (\d{4})", meta or "") or re.search(r"(\d{1,2}) de (\w+) de (\d{4})", meta or "")
    if not m:
        return False
    try:
        if m.group(1).isdigit():
            d, mes, a = int(m.group(1)), _MESES.get(m.group(2).lower()), int(m.group(3))
        else:
            mes, d, a = _MESES.get(m.group(1).lower()), int(m.group(2)), int(m.group(3))
        return bool(mes) and datetime(a, mes, d) < datetime.now() - timedelta(days=dias)
    except ValueError:
        return False


def _texto_de_imagen(page, selector: str) -> str:
    """Lee con OCR la imagen principal de la publicación (en Instagram casi todo viene en el afiche): la más
    grande visible (las pequeñas son fotos de perfil)."""
    try:
        imgs = page.locator(selector)
        img, area = None, 0
        for i in range(min(imgs.count(), 20)):
            b = imgs.nth(i).bounding_box() or {}
            a = (b.get("width") or 0) * (b.get("height") or 0)
            if a > area and (b.get("width") or 0) > 250:
                img, area = imgs.nth(i), a
        if img is None:
            return ""
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            ruta = fh.name
        img.screenshot(path=ruta, timeout=8000)
        try:
            return ocr_imagen(ruta)
        finally:
            Path(ruta).unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        return ""


def _instagram(page, cuenta: str, vistas: dict, maximo: int) -> list[JobPosting]:
    import random
    out: list[JobPosting] = []
    page.goto(cuenta, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(random.randint(4000, 6000))
    enlaces = page.evaluate("""() => [...new Set([...document.querySelectorAll('a[href*="/p/"], a[href*="/reel/"]')]
        .map(a => a.href.split('?')[0]))]""")[:maximo]
    for url in enlaces:
        if f"red:{url}" in vistas:
            continue
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(random.randint(3000, 5000))
        meta = page.evaluate("""() => [...document.querySelectorAll('meta[property="og:description"], meta[name=description]')]
            .map(m => m.content).join(' || ')""")
        _marcar(f"red:{url}")
        if _vieja(meta):
            continue                           # publicación de hace más de 45 días: la convocatoria ya pasó
        texto_pag = page.locator("article, main").first.inner_text()[:3000] if page.locator("article, main").count() else ""
        imagen = _texto_de_imagen(page, "article img, main img")
        texto = "\n".join(t for t in (meta, texto_pag, "Texto del afiche: " + imagen if imagen else "") if t)
        if re.search(r"pr[aá]ctica|practicante|pasant|aprendiz|convocatoria|vacante|semillero|intern", texto, re.I):
            out += extraer(texto, url, "redes", re.findall(r"https?://[^\s\"'<>]+", texto))
    return out


_FB_JS = r"""() => [...document.querySelectorAll('[role=article]')].map(e => ({
    texto: (e.innerText || '').slice(0, 4000),
    url: ([...e.querySelectorAll('a[href*="/posts/"], a[href*="/permalink/"], a[href*="story_fbid"]')][0] || {}).href || null,
    enlaces: [...e.querySelectorAll('a[href]')].map(a => a.href).filter(h => /^https?:/.test(h) && !/facebook\.com/.test(h)).slice(0, 10)
  })).filter(p => p.texto.length > 80)"""


def _facebook(page, cuenta: str, vistas: dict, maximo: int) -> list[JobPosting]:
    import random
    out: list[JobPosting] = []
    page.goto(cuenta, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(random.randint(4000, 6000))
    for _ in range(4):
        page.mouse.wheel(0, 2500)
        page.wait_for_timeout(random.randint(1500, 2500))
    for p in page.evaluate(_FB_JS)[:maximo]:
        clave = "red:" + (p.get("url") or _clave(p["texto"], cuenta))
        if clave in vistas:
            continue
        _marcar(clave)
        if re.search(r"pr[aá]ctica|practicante|pasant|aprendiz|convocatoria|vacante|semillero|intern", p["texto"], re.I):
            out += extraer(p["texto"], p.get("url") or cuenta, "redes", p.get("enlaces"))
    return out


def redes(cuentas: list[str] | None = None, maximo: int = 6) -> list[JobPosting]:
    """Revisa las últimas publicaciones de las cuentas y grupos escogidos (Instagram y Facebook), con la sesión
    del usuario en su Chrome de redes, fuera de la pantalla y a ritmo humano."""
    import random
    from app import chrome_real
    cuentas = cuentas if cuentas is not None else cuentas_redes() + HASHTAGS_FIJOS
    if not cuentas or not chrome_real.carpeta("redes").exists():
        return []
    if not chrome_real.abierto("redes"):
        chrome_real.abrir("redes", "about:blank", fuera_de_pantalla=True)
    out: list[JobPosting] = []
    vistas = _vistas()
    with chrome_real.conectar("redes") as ctx:
        page = ctx.new_page()
        try:
            for cuenta in cuentas:
                try:
                    if "instagram.com" in cuenta:
                        out += _instagram(page, cuenta, vistas, maximo)
                    elif "facebook.com" in cuenta:
                        out += _facebook(page, cuenta, vistas, maximo)
                except Exception as e:  # noqa: BLE001
                    log.info("redes %s: %s", cuenta, e)
                page.wait_for_timeout(random.randint(4000, 8000))
        finally:
            page.close()
    return out
