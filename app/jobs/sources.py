"""Fuentes de vacantes. Todas son públicas y no usan tus cuentas.

LinkedIn se consulta por su buscador público (sin iniciar sesión) y con pausas,
así tu cuenta nunca está en riesgo. Workday, Magneto y otros que bloquean consultas
directas van por navegador en portals/."""
import html
import json
import re
from datetime import datetime
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from app.jobs.base import JobPosting, http, polite_sleep, relative_date


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()


def _slug(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


# ---------- LinkedIn (buscador público) ----------
LI_SEARCH = ("https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
             "?keywords={kw}&location={loc}&f_TPR={tpr}&start={start}")


def parse_linkedin(html_text: str) -> list[JobPosting]:
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    for card in soup.select("div.base-search-card"):
        a = card.select_one("a.base-card__full-link")
        title = card.select_one(".base-search-card__title")
        comp = card.select_one(".base-search-card__subtitle")
        if not (a and title):
            continue
        urn = card.get("data-entity-urn", "")
        jid = urn.split(":")[-1] if urn else None
        url = f"https://www.linkedin.com/jobs/view/{jid}/" if jid else a["href"].split("?")[0]
        loc = card.select_one(".job-search-card__location")
        date = card.select_one("time")
        posted = None
        if date and date.get("datetime"):
            try:
                posted = datetime.fromisoformat(date["datetime"])
            except ValueError:
                pass
        pagina, logo = card.select_one("a.hidden-nested-link[href]"), card.select_one("img[data-delayed-url]")
        out.append(JobPosting("linkedin", url, _clean(title.get_text()), _clean(comp.get_text() if comp else ""),
                              location=_clean(loc.get_text()) if loc else None, posted_at=posted,
                              ats_type="linkedin", empresa_url=pagina["href"].split("?")[0] if pagina else None,
                              empresa_logo=logo["data-delayed-url"] if logo else None))
    return out


def linkedin(keywords: list[str], location: str = "Bogotá, Colombia", tpr: str = "r604800",
             pages: int = 2) -> list[JobPosting]:
    out: list[JobPosting] = []
    with http() as c:
        for kw in keywords:
            for p in range(pages):
                r = c.get(LI_SEARCH.format(kw=quote(kw), loc=quote(location), tpr=tpr, start=p * 10))
                if r.status_code == 429:
                    polite_sleep(20, 40)
                    break
                if r.status_code != 200 or not r.text.strip():
                    break
                found = parse_linkedin(r.text)
                out += found
                polite_sleep()
                if len(found) < 10:
                    break
    return out


def linkedin_description(job_url: str) -> str | None:
    jid = re.search(r"/view/(?:[^/]*-)?(\d+)", job_url)
    if not jid:
        return None
    with http() as c:
        r = c.get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid.group(1)}")
    if r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    d = soup.select_one(".show-more-less-html__markup, .description__text")
    return d.get_text("\n", strip=True) if d else None


# ---------- Computrabajo ----------
CT_BASE = "https://co.computrabajo.com"


def parse_computrabajo(html_text: str) -> list[JobPosting]:
    soup = BeautifulSoup(html_text, "html.parser")
    out = []
    for art in soup.select("article.box_offer"):
        a = art.select_one("a.js-o-link")
        if not a:
            continue
        comp = art.select_one("a[offer-grid-article-company-url]")
        if comp:
            company = _clean(comp.get_text())
        else:
            p = art.select("p.fs16")
            company = _clean(p[0].get_text()) if p else ""
        ps = art.select("p.fs16")
        loc = _clean(ps[1].get_text()) if len(ps) > 1 else None
        sal = art.select_one(".i_salary")
        salary = _clean(sal.parent.get_text()) if sal else None
        date = art.select_one("p.fc_aux")
        out.append(JobPosting("computrabajo", urljoin(CT_BASE, a["href"].split("#")[0]), _clean(a.get_text()),
                              company or "Empresa confidencial", location=loc, salary=salary,
                              posted_at=relative_date(date.get_text() if date else ""), ats_type="computrabajo"))
    return out


def computrabajo(keywords: list[str]) -> list[JobPosting]:
    out: list[JobPosting] = []
    with http() as c:
        for kw in keywords:
            r = c.get(f"{CT_BASE}/trabajo-de-{_slug(kw)}-en-bogota-dc")
            if r.status_code == 200:
                out += parse_computrabajo(r.text)
            polite_sleep()
    return out


# ---------- elempleo ----------
EE_BASE = "https://www.elempleo.com"


def parse_elempleo(html_text: str) -> list[JobPosting]:
    soup = BeautifulSoup(html_text, "html.parser")
    out, seen = [], set()
    for a in soup.select("a.js-offer-title"):
        href = a.get("href")
        if not href or href in seen:
            continue
        seen.add(href)
        box = a.find_parent(class_=re.compile("result-item")) or a.find_parent("div")
        comp = box.select_one(".js-offer-company") if box else None
        city = box.select_one(".js-offer-city") if box else None
        date = box.select_one(".js-offer-date") if box else None
        sal = None
        if box:
            m = re.search(r"\$[\d.,]+\s*(a\s*\$[\d.,]+)?\s*millones|\$[\d.,]+", box.get_text(" "))
            sal = m.group(0) if m else None
        out.append(JobPosting("elempleo", urljoin(EE_BASE, href), _clean(a.get("title") or a.get_text()),
                              _clean(comp.get_text()) if comp else "Empresa confidencial",
                              location=_clean(city.get_text()) if city else None, salary=sal,
                              posted_at=relative_date(date.get_text() if date else ""), ats_type="elempleo"))
    return out


def elempleo(keywords: list[str]) -> list[JobPosting]:
    out: list[JobPosting] = []
    with http() as c:
        for kw in keywords:
            r = c.get(f"{EE_BASE}/co/ofertas-empleo/trabajo-{_slug(kw)}")
            if r.status_code == 200:
                out += parse_elempleo(r.text)
            polite_sleep()
    return out


# ---------- Tableros de empresas (Greenhouse, Lever, Ashby) ----------
COLOMBIA_RE = re.compile(r"(colombia|bogot)", re.I)


def greenhouse(board: str) -> list[JobPosting]:
    with http() as c:
        r = c.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
    if r.status_code != 200:
        return []
    out = []
    for j in r.json().get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        if not COLOMBIA_RE.search(loc + " " + j.get("title", "")):
            continue
        desc = BeautifulSoup(html.unescape(j.get("content") or ""), "html.parser").get_text("\n", strip=True)
        out.append(JobPosting("greenhouse", j["absolute_url"], j["title"].strip(), board.capitalize(), location=loc,
                              description=desc[:20000], posted_at=_iso(j.get("updated_at")), ats_type="greenhouse"))
    return out


def lever(company: str) -> list[JobPosting]:
    with http() as c:
        r = c.get(f"https://api.lever.co/v0/postings/{company}?mode=json")
    if r.status_code != 200:
        return []
    out = []
    for j in r.json():
        loc = (j.get("categories") or {}).get("location", "") or ""
        if not COLOMBIA_RE.search(loc + " " + j.get("text", "")):
            continue
        out.append(JobPosting("lever", j["hostedUrl"], j["text"], company.capitalize(), location=loc,
                              description=(j.get("descriptionPlain") or "")[:20000],
                              posted_at=datetime.fromtimestamp(j["createdAt"] / 1000) if j.get("createdAt") else None,
                              ats_type="lever"))
    return out


def ashby(board: str) -> list[JobPosting]:
    with http() as c:
        r = c.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
    if r.status_code != 200:
        return []
    out = []
    for j in r.json().get("jobs", []):
        loc = j.get("location", "") or ""
        if not COLOMBIA_RE.search(f"{loc} {j.get('title', '')} {json.dumps(j.get('secondaryLocations', []))}"):
            continue
        out.append(JobPosting("ashby", j["jobUrl"], j["title"], board.capitalize(), location=loc,
                              description=(j.get("descriptionPlain") or "")[:20000],
                              posted_at=_iso(j.get("publishedAt")), ats_type="ashby"))
    return out


def _iso(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


# ---------- Correos de alertas de empleo ----------
ALERT_LINK = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)")


def from_alert_links(links: list[str]) -> list[str]:
    """Saca las URL de vacantes de LinkedIn de los correos de alertas."""
    ids = {m.group(1) for l in links for m in [ALERT_LINK.search(l)] if m}
    return [f"https://www.linkedin.com/jobs/view/{i}/" for i in ids]


# ---------- Magneto (búsqueda pública; cada vacante trae sus datos en JobPosting) ----------
MG_BASE = "https://www.magneto365.com"
MG_LINK = re.compile(r"https://www\.magneto365\.com/co/empleos/[a-z0-9\-]+-\d+")
MG_LD = re.compile(r"<script[^>]*>(\{\"@context\".*?)</script>", re.S)


def parse_magneto_job(url: str, html_text: str) -> JobPosting | None:
    for raw in MG_LD.findall(html_text):
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("@type") != "JobPosting":
            continue
        lugares = d.get("jobLocation") or []
        lugares = lugares if isinstance(lugares, list) else [lugares]
        locs = []
        for lg in lugares:
            a = (lg or {}).get("address") or {}
            v = a.get("addressLocality") or ""
            locs += v if isinstance(v, list) else [v]
        loc = " - ".join(dict.fromkeys(str(x) for x in locs if x))
        val = ((d.get("baseSalary") or {}).get("value") or {})
        lo, hi = val.get("minValue"), val.get("maxValue")
        salario = (f"${lo:,.0f}".replace(",", ".") + (f" a ${hi:,.0f}".replace(",", ".") if hi and hi != lo else "")
                   if lo else None)
        desc = _clean(BeautifulSoup(html.unescape(d.get("description") or ""), "html.parser").get_text("\n", strip=True))
        extra = " · ".join(x for x in (d.get("industry"), d.get("occupationalCategory"), d.get("skills")) if x)
        modalidad = ("remoto" if re.search(r"\bremot", desc, re.I) else "híbrido" if re.search(r"h[ií]brid", desc, re.I)
                     else None)
        return JobPosting("magneto", url, _clean(d.get("title") or ""), _clean((d.get("hiringOrganization") or {})
                          .get("name") or "Confidencial"), location=loc or None, modality=modalidad, salary=salario,
                          description=(desc + ("\n\n" + extra if extra else ""))[:20000],
                          posted_at=_iso(d.get("datePosted")), closes_at=_iso(d.get("validThrough")),
                          ats_type="magneto")
    return None


def magneto(keywords: list[str], por_palabra: int = 15, conocidas: set[str] | None = None) -> list[JobPosting]:
    """Busca en Magneto (lo más reciente primero) y lee cada vacante nueva."""
    out: list[JobPosting] = []
    vistas: set[str] = set(conocidas or ())
    with http() as c:
        for kw in keywords:
            r = c.get(f"{MG_BASE}/co/trabajos/buscar/{_slug(kw)}?order=desc_date")
            if r.status_code != 200:
                continue
            nuevas = [u for u in dict.fromkeys(MG_LINK.findall(r.text)) if u not in vistas][:por_palabra]
            polite_sleep(1.0, 2.0)
            for u in nuevas:
                vistas.add(u)
                d = c.get(u)
                if d.status_code == 200:
                    p = parse_magneto_job(u, d.text)
                    if p:
                        out.append(p)
                polite_sleep(0.8, 1.8)
    return out
