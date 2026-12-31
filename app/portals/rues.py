"""Verificación de empresas en RUES (rues.org.co). Página pública, no usa cuentas."""
import re
from datetime import datetime
from urllib.parse import quote

from sqlmodel import Session

from app.browser import browser, page_of
from app.models import Company

NIT_RE = re.compile(r"NIT\s*:?\s*([\d.\s]{6,15}-?\s?\d?)", re.I)


def lookup(name: str) -> dict:
    with browser("rues", offscreen=True) as ctx:
        page = page_of(ctx)
        page.goto(f"https://www.rues.org.co/buscar/RM/{quote(name)}")
        try:
            page.wait_for_selector("text=Identificación", timeout=15000)
        except Exception:
            page.wait_for_timeout(3000)
        for sel in ["button.btn-close", "button[aria-label='Close']", "button:has-text('Cerrar')",
                    "button:has-text('×')", ".modal button"]:
            b = page.query_selector(sel)
            if b and b.is_visible():
                b.click()
                page.wait_for_timeout(800)
                break
        inp = page.query_selector("input[type=text], input[type=search]")
        if inp and "Identificaci" not in page.inner_text("body"):
            inp.fill(name)
            btn = page.query_selector("button:has-text('Buscar')")
            if btn:
                btn.click()
            page.wait_for_timeout(5000)
        text = page.inner_text("body")
    return parse(text, name)


RESULT_RE = re.compile(
    r"([^\n]+)\n+Identificaci[oó]n\n+([\d.\-]+)\n+(?:.*\n+)*?Estado\n+(Activa|Cancelada|[^\n]+)", re.I)


def _key(s: str) -> str:
    return re.sub(r"\b(s ?a ?s|s ?a|ltda|de|colombia)\b|[^a-z0-9 ]", "", s.lower()).replace(" ", "")


def parse(text: str, name: str) -> dict:
    """Formato real de RUES (nov 2026):
    NOMBRE\\nIdentificación\\n901902470-8\\n...\\nEstado\\nActiva"""
    results = [(m.group(1).strip(), m.group(2), m.group(3).strip()) for m in RESULT_RE.finditer(text)]
    if not results:
        return {"status": "no_encontrada"}
    target = _key(name)
    matching = [r for r in results if target and (target in _key(r[0]) or _key(r[0]) in target)] or results
    side = re.compile(r"(fondo de empleados|cooperativa|sindicato|asociaci[oó]n|corporaci[oó]n de empleados|fundaci[oó]n)", re.I)
    matching.sort(key=lambda r: (bool(side.search(r[0])), not _key(r[0]).startswith(target), len(r[0])))
    active = [r for r in matching if r[2].lower() == "activa"]
    legal, nit, estado = (active or matching)[0]
    return {"status": "activa" if estado.lower() == "activa" else "cancelada",
            "nit": nit, "legal_name": legal[:200]}


def verify(session: Session, company: Company) -> Company:
    try:
        r = lookup(company.name)
    except Exception as e:  # noqa: BLE001  (bloqueo temporal: queda sin revisar para reintentar)
        company.notes = f"RUES falló, se reintenta luego: {str(e).splitlines()[0]}"[:300]
        session.add(company)
        session.commit()
        return company
    company.rues_status = r.get("status")
    company.nit = r.get("nit") or company.nit
    company.legal_name = r.get("legal_name") or company.legal_name
    company.verified_at = datetime.now()
    session.add(company)
    session.commit()
    return company
