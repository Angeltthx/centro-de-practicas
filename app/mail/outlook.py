"""Outlook de la U leído desde Outlook Web con la sesión guardada del navegador del programa.

Primer uso: python -m app.cli login outlook   (abre una ventana, inicias sesión una vez)

Alternativa más simple si la configuras: una regla de reenvío de Outlook hacia Gmail.
En ese caso gmail.py ya marca esos correos como cuenta 'outlook' y este lector sobra.

Nota: Outlook Web cambia su HTML de vez en cuando. Los selectores tienen varias opciones
(español e inglés) y si fallan se registra el error en Tareas para recalibrar."""
import hashlib
import re
from datetime import datetime

from playwright.sync_api import Page

from app import usuario
from app.browser import NeedsHuman, browser, interactive_login, page_of
from app.mail.base import RawEmail

PROFILE = "outlook"
INBOX_URL = "https://outlook.office.com/mail/"
ROW_SEL = "div[role='option'][data-convid], div[role='listitem'][data-convid]"
BODY_SEL = ("div[aria-label='Cuerpo del mensaje'], div[aria-label='Message body'], "
            "div[role='document']")


def logged_in(page: Page) -> bool:
    return ("outlook.office.com/mail" in page.url or "outlook.cloud.microsoft/mail" in page.url) and page.query_selector(ROW_SEL) is not None


def login() -> bool:
    return interactive_login(PROFILE, INBOX_URL, logged_in)


def _open_inbox(page: Page) -> None:
    page.goto(INBOX_URL)
    page.wait_for_load_state("domcontentloaded")
    if "login.microsoftonline.com" in page.url or "login.live.com" in page.url:
        raise NeedsHuman("Inicia sesión en Outlook de la U: python -m app.cli login outlook", INBOX_URL)
    try:
        page.wait_for_selector(ROW_SEL, timeout=30000)
    except Exception as e:
        if "login" in page.url or "microsoftonline" in page.url or "live.com" in page.url:
            raise NeedsHuman("Inicia sesión en Outlook de la U: python -m app.cli login outlook", INBOX_URL) from e
        raise NeedsHuman(f"Outlook Web no mostró la bandeja ({page.url[:80]}), revisa la sesión", INBOX_URL) from e


def _sender(page: Page) -> tuple[str, str]:
    """Remitente del último mensaje abierto. Outlook lo muestra como 'Nombre<correo>'."""
    els = page.query_selector_all("[id^='MSG_'][id$='_FROM']")
    if els:
        txt = (els[-1].inner_text() or "").strip()
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", txt)
        if m:
            return m.group(0).lower(), txt.split("<")[0].strip()
    for sel in ["span[title*='@']", "button[title*='@']", "[aria-label*='@']"]:
        el = page.query_selector(sel)
        if el:
            title = el.get_attribute("title") or el.get_attribute("aria-label") or ""
            m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", title)
            if m:
                name = (el.inner_text() or "").strip()
                return m.group(0).lower(), name
    return "", ""


_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2})\s*([AaPp]\.?\s*[Mm]\.?)?")


def parse_owa_date(text: str) -> datetime | None:
    """'Wed 11/25/2026 5:11 PM' (inglés, mes/día) o 'mié 25/11/2026 17:11' (español, día/mes)."""
    m = _DATE_RE.search(text or "")
    if not m:
        return None
    a, b, y, h, mi, ampm = m.groups()
    a, b, h, mi = int(a), int(b), int(h), int(mi)
    if ampm:  # formato de EE. UU.: mes/día y 12 horas
        month, day = a, b
        pm = ampm.lower().startswith("p")
        h = (h % 12) + (12 if pm else 0)
    else:
        day, month = a, b
    if month > 12:
        month, day = day, month
    try:
        return datetime(int(y), month, day, h, mi)
    except ValueError:
        return None


def _received(page: Page, row_date_title: str) -> datetime:
    els = page.query_selector_all("[data-testid='SentReceivedSavedTime']")
    for txt in ([(els[-1].inner_text() or "")] if els else []) + [row_date_title]:
        d = parse_owa_date(txt)
        if d:
            return d
    return datetime.now()


def fetch(max_items: int = 40, known_ids: set[str] | None = None) -> list[RawEmail]:
    known_ids = known_ids or set()
    out: list[RawEmail] = []
    with browser(PROFILE) as ctx:
        page = page_of(ctx)
        _open_inbox(page)
        try:  # esperar a que las filas terminen de pintar el remitente
            page.wait_for_selector(f"{ROW_SEL.split(',')[0]} span[title*='@']", timeout=10000)
        except Exception:
            pass
        page.wait_for_timeout(1500)
        rows = page.query_selector_all(ROW_SEL)[:max_items]
        meta = []
        for r in rows:
            dt = r.query_selector("span[title*='/20']")
            who = r.query_selector("span[title*='@']")
            meta.append((r.get_attribute("data-convid"), r.get_attribute("aria-label") or r.inner_text(),
                         dt.get_attribute("title") if dt else "",
                         ((who.get_attribute("title") or "").strip().lower(), (who.inner_text() or "").strip())
                         if who else ("", "")))
        for convid, label, row_date, row_from in meta:
            mid = f"owa:{convid}"
            if not convid or mid in known_ids:
                continue
            row = page.query_selector(f"[data-convid='{convid}']")
            if not row:
                continue
            who = row.query_selector("span[title*='@']")
            if who and "@" in (who.get_attribute("title") or ""):
                row_from = ((who.get_attribute("title") or "").strip().lower(), (who.inner_text() or "").strip())
            row.click()
            try:
                page.wait_for_selector(BODY_SEL, timeout=15000)
            except Exception:
                continue
            body_el = page.query_selector_all(BODY_SEL)[-1]
            body = body_el.inner_text()
            links = [f"{(a.inner_text() or '').strip()} | {a.get_attribute('href')}"
                     for a in body_el.query_selector_all("a[href^='http']")][:200]
            subject_el = page.query_selector("[id^='CONV_'][id$='_SUBJECT']")
            subject = ((subject_el.get_attribute("title") or subject_el.inner_text()) if subject_el
                       else label.split("\n")[0]).strip()
            sender, name = row_from if "@" in row_from[0] else _sender(page)
            out.append(RawEmail(
                account="outlook", message_id=mid, thread_id=convid, sender=sender, sender_name=name,
                to_address=usuario.outlook_address(), subject=subject, body_text=body[:50000],
                received_at=_received(page, row_date), links=links,
            ))
    return out


def send_reply(thread_id: str, body: str) -> str:
    """Responde dentro de la conversación (thread_id = data-convid)."""
    with browser(PROFILE) as ctx:
        page = page_of(ctx)
        _open_inbox(page)
        row = page.query_selector(f"[data-convid='{thread_id}']")
        if not row:
            raise NeedsHuman("No encontré la conversación en la bandeja de Outlook para responder")
        row.click()
        page.wait_for_selector(BODY_SEL)
        btn = page.query_selector("button[aria-label='Responder'], button[aria-label='Reply']")
        if not btn:
            raise NeedsHuman("No encontré el botón Responder en Outlook Web")
        btn.click()
        editor = page.wait_for_selector("div[contenteditable='true'][role='textbox']")
        editor.click()
        page.keyboard.insert_text(body)
        send = page.wait_for_selector("button[aria-label='Enviar'], button[aria-label='Send']")
        send.click()
        page.wait_for_timeout(3000)
    return "owa-reply-" + hashlib.sha1(body.encode()).hexdigest()[:10]
