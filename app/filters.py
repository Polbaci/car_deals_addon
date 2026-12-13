"""Filtre (pret, an, kilometraj, autonomie, vechimea anuntului, marci, cuvinte cheie) si scor de oferta.
Filtrele se iau din profilul vehiculului (`car` sau `scooter`), dupa `Listing.kind`."""
from __future__ import annotations

import re
import statistics
from datetime import datetime, timezone

from .config import Settings
from .places import matches_location
from .ranges import _norm, model_name, parse_cc, resolve_range
from .sites import Listing

_NON_ELECTRIC = re.compile(r"\b(diesel|benzin[aă]?|hybrid|hibrid|mhev|phev|gpl|termic)\b", re.I)
_BRAND_ALIASES = {"volkswagen": ("vw",), "vw": ("volkswagen",), "mercedes": ("mercedes benz",)}


def matches_brand(title: str, brands: list[str]) -> bool:
    """Marca trebuie sa apara la inceputul unui cuvant din titlu (deci 'mg' prinde si 'MG4', 'vw' prinde 'VW ID.4')."""
    t = _norm(title)
    for b in brands:
        for name in (b, *_BRAND_ALIASES.get(b, ())):
            if re.search(rf"(?<![a-z0-9]){re.escape(_norm(name))}", t):
                return True
    return False


def to_eur(price: float, currency: str, ron_per_eur: float) -> float:
    return price / ron_per_eur if currency.upper() in ("RON", "LEI") else price


def model_key(title: str) -> str:
    """Grupeaza anunturile aceluiasi model ca sa comparam preturile: modelul din tabel, altfel primele 2 cuvinte."""
    name = model_name(title)
    if name:
        return name
    words = re.findall(r"[a-z0-9]+", title.casefold())
    return " ".join(words[:2])


def effective_age_days(lst: Listing, first_seen_ts: float | None, now: datetime) -> tuple[float | None, str]:
    if lst.created_at:
        return max(0.0, (now - lst.created_at).total_seconds() / 86400), "data anuntului"
    if first_seen_ts:
        return max(0.0, (now.timestamp() - first_seen_ts) / 86400), "prima vedere"
    return None, ""


def evaluate(lst: Listing, cfg: Settings, first_seen_ts: float | None, now: datetime | None = None) -> dict:
    """Intoarce {'ok': bool, 'reasons': [...], 'flags': [...], 'age_days': float|None, 'age_source': str}."""
    now = now or datetime.now(timezone.utc)
    p = cfg.profile_for(lst.kind)
    reasons: list[str] = []
    flags: list[str] = []

    lst.price_eur = round(to_eur(lst.price, lst.currency, cfg.ron_per_eur), 0)
    if p.electric_only:
        lst.range_km, lst.range_source = resolve_range(lst.title, lst.text, cfg.range_overrides, lst.kind)
    else:
        lst.range_km, lst.range_source = None, ""

    if lst.price_eur > p.max_price_eur:
        reasons.append(f"pret {lst.price_eur:.0f} EUR peste buget")
    if p.max_price_ron:
        price_ron = lst.price if lst.currency.upper() in ("RON", "LEI") else lst.price * cfg.ron_per_eur
        if price_ron > p.max_price_ron:
            reasons.append(f"pret {price_ron:.0f} lei peste buget")

    if p.locations:
        place = f"{lst.location} {lst.text}" if lst.location else lst.text
        if not matches_location(place, p.locations):
            reasons.append("alta locatie")

    if p.min_cc or p.max_cc:
        lst.cc = parse_cc(lst.title, lst.text)
        if lst.cc is None:
            flags.append("cilindree necunoscuta: verific-o")
        elif (p.min_cc and lst.cc < p.min_cc) or (p.max_cc and lst.cc > p.max_cc):
            reasons.append(f"cilindree {lst.cc} cmc")

    if p.brands and not matches_brand(lst.title, p.brands):
        reasons.append("marca nu e in lista ta")

    if lst.year is None:
        flags.append("an necunoscut")
    elif lst.year < p.min_year:
        reasons.append(f"an {lst.year} < {p.min_year}")
    elif lst.year == p.min_year and lst.kind == "car":
        flags.append(f"{lst.year}: verifica luna primei inmatriculari")

    if p.max_km and lst.km is not None and lst.km > p.max_km:
        reasons.append(f"{lst.km} km peste limita")

    if p.electric_only:
        if lst.range_km is None:
            if cfg.include_unknown_range:
                flags.append("autonomie necunoscuta: verific-o")
            else:
                reasons.append("autonomie necunoscuta")
        elif lst.range_km < p.min_range_km:
            reasons.append(f"autonomie {lst.range_km} km < {p.min_range_km}")
        elif lst.range_source != "anunt":
            flags.append(f"autonomie ~{lst.range_km} km (estimare, verific-o)")

    age, age_source = effective_age_days(lst, first_seen_ts, now)
    if age is not None and age > p.max_listing_age_days:
        reasons.append(f"anunt de {age:.1f} zile")
    if age_source == "prima vedere":
        flags.append("data anuntului lipseste: ma bazez pe prima vedere")

    text = f"{lst.title} {lst.text}".casefold()
    hit = next((k for k in p.exclude_keywords if k in text), None)
    if hit:
        reasons.append(f"contine '{hit}'")
    if p.include_keywords and not any(k in text for k in p.include_keywords):
        reasons.append("nu contine cuvintele cerute")
    if p.electric_only and _NON_ELECTRIC.search(lst.title):
        reasons.append("nu pare 100% electric")

    return {"ok": not reasons, "reasons": reasons, "flags": flags, "age_days": age, "age_source": age_source}


def score_deals(deals: list[dict], cfg: Settings) -> None:
    """Adauga 'below_market_pct' si 'score' pe fiecare oferta; sorteaza lista pe loc (cele mai bune primele)."""
    by_model: dict[tuple[str, str], list[float]] = {}
    for d in deals:
        by_model.setdefault((d.get("kind", "car"), model_key(d["title"])), []).append(d["price_eur"])
    for d in deals:
        kind = d.get("kind", "car")
        prices = by_model[(kind, model_key(d["title"]))]
        pct = None
        if len(prices) >= 3:
            med = statistics.median(prices)
            if med > 0:
                pct = round((med - d["price_eur"]) / med * 100, 1)
        d["below_market_pct"] = pct
        p = cfg.profile_for(kind)
        score = (pct or 0.0)
        if d.get("range_km"):
            cap = 500 if kind == "car" else 150
            score += (min(d["range_km"], cap) - p.min_range_km) / (40 if kind == "car" else 15)
        if d.get("is_new"):
            score += 3
        if d.get("price_drop"):
            score += 3
        if d.get("km"):
            score -= d["km"] / (20000 if kind == "car" else 5000)
        d["score"] = round(score, 1)
    deals.sort(key=lambda d: (-d["score"], d["price_eur"]))
