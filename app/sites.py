"""Extrage anunturi din paginile de cautare.

Site-urile auto moderne (Autovit, OLX, AutoScout24) isi pun lista de anunturi intr-un JSON incorporat in
pagina (__NEXT_DATA__, __PRERENDERED_STATE__, JSON-LD). In loc de selectori CSS fragili, cautam recursiv in
acel JSON obiecte care arata a anunt: au link, titlu si pret. Functioneaza la fel pe site-uri diferite si
rezista la schimbari mici de structura.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

_JSON_SCRIPT_RE = re.compile(
    r'<script[^>]*(?:id="__NEXT_DATA__"|type="application/(?:ld\+)?json")[^>]*>(.*?)</script>', re.S | re.I
)
_PRERENDERED_RE = re.compile(r'__PRERENDERED_STATE__\s*=\s*("(?:[^"\\]|\\.)*")')
_YEAR_RE = re.compile(r"\b(19[89]\d|20[0-4]\d)\b")

_SITE_NAMES = {
    "autovit.ro": "Autovit",
    "olx.ro": "OLX",
    "autoscout24.ro": "AutoScout24",
    "autoscout24.com": "AutoScout24",
    "autoscout24.de": "AutoScout24",
    "mobile.de": "mobile.de",
    "publi24.ro": "Publi24",
    "lajumate.ro": "Lajumate",
    "okazii.ro": "Okazii",
    "kleinanzeigen.de": "Kleinanzeigen",
    "motoscout24.de": "MotoScout24",
    "autotrader.co.uk": "AutoTrader",
    "autovit.ro": "Autovit",
}


@dataclass
class Listing:
    site: str
    id: str
    url: str
    title: str
    price: float
    currency: str = "EUR"
    year: int | None = None
    km: int | None = None
    created_at: datetime | None = None
    text: str = ""
    location: str = ""
    range_km: int | None = None
    range_source: str = ""
    price_eur: float = 0.0
    kind: str = "car"
    cc: int | None = None

    @property
    def key(self) -> str:
        return f"{self.site}:{self.id}"


def site_name(url: str) -> str:
    host = urllib.parse.urlsplit(url).netloc.lower().removeprefix("www.")
    for domain, name in _SITE_NAMES.items():
        if host == domain or host.endswith("." + domain):
            return name
    return host or "necunoscut"


# --- JSON incorporat -----------------------------------------------------------------------------------


def extract_blobs(html: str) -> list:
    blobs: list = []
    for m in _JSON_SCRIPT_RE.finditer(html):
        try:
            blobs.append(json.loads(m.group(1)))
        except ValueError:
            continue
    for m in _PRERENDERED_RE.finditer(html):
        try:
            blobs.append(json.loads(json.loads(m.group(1))))
        except ValueError:
            continue
    return blobs


def walk(obj, depth: int = 0):
    """Produce toate dictionarele dintr-un JSON; deschide si sirurile JSON incluse in JSON (ex. urqlState Autovit)."""
    if depth > 40:
        return
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v, depth + 1)
    elif isinstance(obj, str) and len(obj) > 200 and obj[0] in "{[":
        try:
            inner = json.loads(obj)
        except ValueError:
            return
        yield from walk(inner, depth + 1)


# --- valori -------------------------------------------------------------------------------------------


def parse_amount(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None
    m = re.search(r"\d[\d.,\s ]*", value)
    if not m:
        return None
    s = re.sub(r"[\s ]", "", m.group(0)).rstrip(".,")
    if "." in s and "," in s:  # ultimul separator e zecimal
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        thou = "." if dec == "," else ","
        s = s.replace(thou, "").replace(dec, ".")
    elif "." in s or "," in s:
        sep = "." if "." in s else ","
        head, _, tail = s.rpartition(sep)
        if len(tail) == 3 and head.replace(sep, "").isdigit():  # 21.990 -> mii
            s = s.replace(sep, "")
        else:
            s = head.replace(sep, "") + "." + tail
    try:
        return float(s)
    except ValueError:
        return None


def guess_currency(text: str) -> str | None:
    t = text.casefold()
    if "eur" in t or "€" in t:
        return "EUR"
    if "ron" in t or "lei" in t:
        return "RON"
    return None


def _scalar(v):
    if isinstance(v, dict):
        for k in ("value", "key", "label", "displayValue"):
            if v.get(k) is not None:
                return v[k]
        return None
    return v


def params_dict(d: dict) -> dict:
    out: dict = {}
    for k in ("params", "parameters", "attributes", "specs"):
        v = d.get(k)
        if isinstance(v, list):
            for it in v:
                if isinstance(it, dict):
                    key = it.get("key") or it.get("id") or it.get("name")
                    if key:
                        val = it.get("value")
                        if val is None:
                            val = it.get("displayValue") or it.get("label")
                        out.setdefault(str(key).casefold(), val)
        elif isinstance(v, dict):
            for kk, vv in v.items():
                out.setdefault(str(kk).casefold(), vv)
    return out


def extract_price(d: dict, params: dict | None = None) -> tuple[float | None, str | None]:
    p = d.get("price")
    if p is None and isinstance(d.get("offers"), dict):  # JSON-LD
        o = d["offers"]
        p = {"value": o.get("price"), "currency": o.get("priceCurrency")}
    if p is None:
        p = (params or {}).get("price")
    cur: str | None = None
    cand = None
    if isinstance(p, dict):
        a = p.get("amount", p)
        if isinstance(a, dict):
            cur = a.get("currencyCode") or a.get("currency")
            cand = a.get("value", a.get("units"))
        else:
            cand = a
        cur = cur or p.get("currency") or p.get("currencyCode")
        if cand is None:
            cand = next((p[k] for k in ("priceRaw", "raw", "priceFormatted", "formatted", "label") if p.get(k) is not None), None)
    else:
        cand = p
    if isinstance(cand, str) and not cur:
        cur = guess_currency(cand)
    return parse_amount(cand), (str(cur).upper() if cur else None)


def parse_dt(v) -> datetime | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        ts = float(v) / 1000 if v > 1e11 else float(v)
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(v, str) and v:
        try:
            dt = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def _digits(v) -> int | None:
    s = _scalar(v)
    if s is None:
        return None
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return int(s)
    d = re.sub(r"[^\d]", "", str(s))
    return int(d) if d else None


def _year(v) -> int | None:
    s = _scalar(v)
    if s is None:
        return None
    m = _YEAR_RE.search(str(s))
    return int(m.group(1)) if m else None


def _first_str(d: dict, keys) -> str | None:
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


_DATE_KEYS = ("createdAt", "created_time", "createdTime", "createdDate", "publishedAt", "firstPublished",
              "last_refresh_time", "sortedAt", "date")


def dict_to_listing(d: dict, base_url: str) -> Listing | None:
    url = _first_str(d, ("url", "href", "link", "@id", "canonicalUrl"))
    title = _first_str(d, ("title", "name", "headline"))
    veh = d.get("vehicle") if isinstance(d.get("vehicle"), dict) else None  # AutoScout24
    if not title and veh:
        title = " ".join(str(veh[k]) for k in ("make", "model", "modelVersionInput") if veh.get(k)) or None
    if not url or not title:
        return None
    params = params_dict(d)
    price, cur = extract_price(d, params)
    if price is None or price <= 0:
        return None

    year = _year(d.get("year")) or _year(params.get("year")) or _year(params.get("an"))
    km = _digits(d.get("mileage")) or _digits(params.get("mileage")) or _digits(params.get("rulaj"))
    tracking = d.get("tracking") if isinstance(d.get("tracking"), dict) else None
    if tracking:
        year = year or _year(tracking.get("firstRegistration"))
        km = km or _digits(tracking.get("mileage"))
    if veh:
        km = km or _digits(veh.get("mileageInKm"))

    created = None
    for k in _DATE_KEYS:
        created = parse_dt(d.get(k))
        if created:
            break

    text_parts = [title] + [str(d[k]) for k in ("shortDescription", "description", "subtitle") if isinstance(d.get(k), str)]
    loc = d.get("location")
    if isinstance(loc, dict):
        parts = []
        for k in ("city", "region", "district"):
            v = loc.get(k)
            parts.append(v.get("name") if isinstance(v, dict) else v)
        parts += [loc.get("cityName"), loc.get("regionName"), loc.get("name")]
        loc = ", ".join(dict.fromkeys(str(p) for p in parts if isinstance(p, str) and p))
    full_url = urllib.parse.urljoin(base_url, url)
    return Listing(
        site=site_name(full_url if "://" in url else base_url),
        id=str(d.get("id") or full_url),
        url=full_url,
        title=title,
        price=price,
        currency=cur or "EUR",
        year=year,
        km=km,
        created_at=created,
        text=" ".join(text_parts),
        location=loc if isinstance(loc, str) else "",
    )


# --- parser de rezerva pentru pagini HTML fara JSON incorporat --------------------------------------------

_RO_MONTHS = {"ianuarie": 1, "februarie": 2, "martie": 3, "aprilie": 4, "mai": 5, "iunie": 6, "iulie": 7,
              "august": 8, "septembrie": 9, "octombrie": 10, "noiembrie": 11, "decembrie": 12}
_BLOCK_RES = [
    re.compile(r'<article\b[^>]*>(.*?)</article>', re.S | re.I),
    re.compile(r'<div[^>]*data-cy="l-card"[^>]*>(.*?)(?=<div[^>]*data-cy="l-card"|</body>|$)', re.S | re.I),
    re.compile(r'<li\b[^>]*>(.*?)</li>', re.S | re.I),
]
_PRICE_AFTER = re.compile(r"(\d{1,3}(?:[.\s ]\d{3})+|\d{3,6})(?:[.,]\d{1,2})?\s*(€|eur\b|euro\b|lei\b|ron\b)", re.I)
_PRICE_BEFORE = re.compile(r"(€|eur\b)\s*(\d{1,3}(?:[.\s ]\d{3})+|\d{3,6})", re.I)
_KM_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.\s ]\d{3})+|\d{1,6})\s*km\b", re.I)
_DATE_RE = re.compile(r"(?<!actualizat )(?<!actualizat la )\b(azi|ieri|(\d{1,2})\s+(" + "|".join(_RO_MONTHS) + r")(?:\s+(\d{4}))?)", re.I)


_DATE_IN_TEXT = re.compile(r"\b\d{1,2}\s+(?:" + "|".join(_RO_MONTHS) + r")\s+\d{4}\b|\b\d{1,2}[./]\d{1,2}[./]\d{4}\b", re.I)


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _html_date(text: str, now: datetime) -> datetime | None:
    """Data de publicare din text romanesc ('Azi la 10:20', 'Ieri', '12 decembrie 2026'). 'Reactualizat ...' se ignora,
    pentru ca nu e data crearii anuntului."""
    for m in _DATE_RE.finditer(text):
        if re.search(r"reactualizat[^.]{0,6}$", text[max(0, m.start() - 20):m.start()], re.I):
            continue
        word = m.group(1).casefold()
        if word == "azi":
            return now
        if word == "ieri":
            return now - timedelta(days=1)
        month = _RO_MONTHS[m.group(3).casefold()]
        year = int(m.group(4)) if m.group(4) else now.year
        try:
            dt = datetime(year, month, int(m.group(2)), 12, tzinfo=timezone.utc)
        except ValueError:
            continue
        return dt - timedelta(days=365) if dt > now + timedelta(days=1) else dt
    return None


def _html_mileage(text: str) -> int | None:
    for m in _KM_RE.finditer(text):
        around = text[max(0, m.start() - 18):m.end() + 14].casefold()
        if any(w in around for w in ("autonomi", "wltp", "range")):
            continue  # numarul de km e autonomie, nu rulaj
        val = _digits(m.group(1))
        if val is not None:
            return val
    return None


def _block_listing(block: str, base_url: str, now: datetime) -> Listing | None:
    href = re.search(r'<a\b[^>]*\bhref="([^"#]+)"', block, re.I)
    if not href:
        return None
    text = _text(block)
    price = cur = None
    m = _PRICE_AFTER.search(text)
    if m:
        price, cur = parse_amount(m.group(1)), guess_currency(m.group(2))
    else:
        m = _PRICE_BEFORE.search(text)
        if m:
            price, cur = parse_amount(m.group(2)), "EUR"
    if not price or price <= 0:
        return None
    heading = re.search(r"<h[1-6][^>]*>(.*?)</h[1-6]>", block, re.S | re.I)
    title = _text(heading.group(1)) if heading else None
    if not title:
        t = re.search(r'\btitle="([^"]{6,})"', block, re.I) or re.search(r'<a\b[^>]*>([^<]{6,})</a>', block, re.I)
        title = html_lib.unescape(t.group(1)).strip() if t else None
    if not title:
        return None
    full_url = urllib.parse.urljoin(base_url, html_lib.unescape(href.group(1)))
    # anul vehiculului: ignoram datele calendaristice din text ("10 decembrie 2026" e data anuntului, nu anul masinii)
    year = _year(_DATE_IN_TEXT.sub(" ", text))
    return Listing(
        site=site_name(full_url), id=full_url, url=full_url, title=title[:140], price=price, currency=cur or "EUR",
        year=year, km=_html_mileage(text), created_at=_html_date(text, now), text=text[:600],
    )


def parse_html_cards(html: str, url: str, now: datetime) -> list[Listing]:
    found: dict[str, Listing] = {}
    for rx in _BLOCK_RES:
        for m in rx.finditer(html):
            lst = _block_listing(m.group(1), url, now)
            if lst:
                found.setdefault(lst.url.split("?")[0], lst)
        if found:  # primul tipar de blocuri care da rezultate e cel bun
            break
    return list(found.values())


def parse_listings(html: str, url: str, now: datetime | None = None) -> tuple[list[Listing], dict]:
    """Returneaza (anunturi, info de diagnostic). Intai JSON-ul incorporat, apoi (daca nu da nimic) cardurile HTML."""
    now = now or datetime.now(timezone.utc)
    blobs = extract_blobs(html)
    found: dict[str, Listing] = {}
    for blob in blobs:
        for d in walk(blob):
            lst = dict_to_listing(d, url)
            if lst:
                found.setdefault(lst.url.split("?")[0], lst)
    mode = "json"
    if not found:
        for lst in parse_html_cards(html, url, now):
            found.setdefault(lst.url.split("?")[0], lst)
        mode = "html" if found else ""
    info = {"bytes": len(html), "json_blobs": len(blobs), "listings": len(found), "mode": mode}
    return list(found.values()), info
