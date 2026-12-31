"""Representación común de un correo, venga de Gmail o de Outlook, y utilidades de parseo."""
import email
import email.policy
import re
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parseaddr, parsedate_to_datetime

from bs4 import BeautifulSoup

NOREPLY_RE = re.compile(
    r"(no-?reply|do-?not-?reply|donotreply|noreply|notifications?|notificaciones|alert|alertas|"
    r"mailer|bounce|postmaster|jobs-noreply|jobalerts|info@|news|newsletter|marketing|automat)",
    re.I,
)
URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")


@dataclass
class RawEmail:
    account: str
    message_id: str
    sender: str
    sender_name: str
    to_address: str
    subject: str
    body_text: str
    received_at: datetime
    thread_id: str | None = None
    links: list[str] = field(default_factory=list)
    ics: str | None = None

    @property
    def is_noreply(self) -> bool:
        return bool(NOREPLY_RE.search(self.sender))


def html_to_text(html: str) -> tuple[str, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "head"]):
        t.decompose()
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith("http"):
            label = a.get_text(" ", strip=True)
            links.append(f"{label} | {href}" if label else href)
    for img in soup.find_all("img", src=True):
        src = img["src"].strip()
        if src.startswith("http") and re.search(r"fecha|date|\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}", src, re.I):
            links.append(f"IMG | {src}")
    text = soup.get_text("\n", strip=True)
    return re.sub(r"\n{3,}", "\n\n", text), links


def parse_rfc822(raw: bytes, account: str) -> RawEmail:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    name, addr = parseaddr(str(msg.get("From", "")))
    _, to = parseaddr(str(msg.get("Delivered-To") or msg.get("To") or ""))
    try:
        received = parsedate_to_datetime(str(msg.get("Date"))).astimezone().replace(tzinfo=None)
    except Exception:
        received = datetime.now()

    plain, html, ics = None, None, None
    for part in msg.walk():
        ctype = part.get_content_type()
        if part.is_multipart():
            continue
        try:
            content = part.get_content()
        except Exception:
            continue
        if ctype == "text/calendar" or (part.get_filename() or "").lower().endswith(".ics"):
            ics = content if isinstance(content, str) else content.decode("utf-8", "ignore")
        elif ctype == "text/plain" and plain is None and part.get_content_disposition() != "attachment":
            plain = content
        elif ctype == "text/html" and html is None:
            html = content

    links: list[str] = []
    if html:
        text, links = html_to_text(html)
        if plain and len(plain) > len(text) * 0.5:
            text = plain
    else:
        text = plain or ""
    if not links:
        links = URL_RE.findall(text)

    return RawEmail(
        account=account,
        message_id=str(msg.get("Message-ID") or f"{addr}-{received.isoformat()}").strip(),
        thread_id=str(msg.get("In-Reply-To") or "") or None,
        sender=addr.lower(),
        sender_name=name,
        to_address=to.lower(),
        subject=str(msg.get("Subject") or ""),
        body_text=text[:50000],
        received_at=received,
        links=links[:200],
        ics=ics,
    )
