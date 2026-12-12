"""Extrage anunturi din paginile de cautare.

Site-urile auto moderne (Autovit, OLX, AutoScout24) isi pun lista de anunturi intr-un JSON incorporat in
pagina (__NEXT_DATA__, __PRERENDERED_STATE__, JSON-LD). In loc de selectori CSS fragili, cautam recursiv in
acel JSON obiecte care arata a anunt: au link, titlu si pret. Functioneaza la fel pe site-uri diferite si
rezista la schimbari mici de structura.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone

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
        loc = loc.get("city", {}).get("name") if isinstance(loc.get("city"), dict) else loc.get("name") or loc.get("cityName")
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


def parse_listings(html: str, url: str) -> tuple[list[Listing], dict]:
    """Returneaza (anunturi, info de diagnostic)."""
    blobs = extract_blobs(html)
    found: dict[str, Listing] = {}
    for blob in blobs:
        for d in walk(blob):
            lst = dict_to_listing(d, url)
            if lst:
                found.setdefault(lst.url.split("?")[0], lst)
    info = {"bytes": len(html), "json_blobs": len(blobs), "listings": len(found)}
    return list(found.values()), info
