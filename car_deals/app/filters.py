"""Filtre (pret, an, kilometraj, autonomie, vechimea anuntului, cuvinte cheie) si scor de oferta."""
from __future__ import annotations

import re
import statistics
from datetime import datetime, timezone

from .config import Settings
from .ranges import model_name, resolve_range
from .sites import Listing

_NON_ELECTRIC = re.compile(r"\b(diesel|benzin[aă]?|hybrid|hibrid|mhev|phev|gpl)\b", re.I)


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
    reasons: list[str] = []
    flags: list[str] = []

    lst.price_eur = round(to_eur(lst.price, lst.currency, cfg.ron_per_eur), 0)
    lst.range_km, lst.range_source = resolve_range(lst.title, lst.text, cfg.range_overrides)

    if lst.price_eur > cfg.max_price_eur:
        reasons.append(f"pret {lst.price_eur:.0f} EUR peste buget")

    if lst.year is None:
        flags.append("an necunoscut")
    elif lst.year < cfg.min_year:
        reasons.append(f"an {lst.year} < {cfg.min_year}")
    elif lst.year == cfg.min_year:
        flags.append(f"{lst.year}: verifica luna primei inmatriculari")

    if cfg.max_km and lst.km is not None and lst.km > cfg.max_km:
        reasons.append(f"{lst.km} km peste limita")

    if lst.range_km is None:
        if cfg.include_unknown_range:
            flags.append("autonomie necunoscuta: verific-o")
        else:
            reasons.append("autonomie necunoscuta")
    elif lst.range_km < cfg.min_range_km:
        reasons.append(f"autonomie {lst.range_km} km < {cfg.min_range_km}")
    elif lst.range_source != "anunt":
        flags.append(f"autonomie ~{lst.range_km} km (estimare, verific-o)")

    age, age_source = effective_age_days(lst, first_seen_ts, now)
    if age is not None and age > cfg.max_listing_age_days:
        reasons.append(f"anunt de {age:.1f} zile")
    if age_source == "prima vedere":
        flags.append("data anuntului lipseste: ma bazez pe prima vedere")

    text = f"{lst.title} {lst.text}".casefold()
    hit = next((k for k in cfg.exclude_keywords if k in text), None)
    if hit:
        reasons.append(f"contine '{hit}'")
    if cfg.include_keywords and not any(k in text for k in cfg.include_keywords):
        reasons.append("nu contine cuvintele cerute")
    if _NON_ELECTRIC.search(lst.title):
        reasons.append("nu pare 100% electrica")

    return {"ok": not reasons, "reasons": reasons, "flags": flags, "age_days": age, "age_source": age_source}


def score_deals(deals: list[dict], cfg: Settings) -> None:
    """Adauga 'below_market_pct' si 'score' pe fiecare oferta; sorteaza lista pe loc (cele mai bune primele)."""
    by_model: dict[str, list[float]] = {}
    for d in deals:
        by_model.setdefault(model_key(d["title"]), []).append(d["price_eur"])
    for d in deals:
        prices = by_model[model_key(d["title"])]
        pct = None
        if len(prices) >= 3:
            med = statistics.median(prices)
            if med > 0:
                pct = round((med - d["price_eur"]) / med * 100, 1)
        d["below_market_pct"] = pct
        score = (pct or 0.0)
        if d.get("range_km"):
            score += (min(d["range_km"], 500) - cfg.min_range_km) / 40
        if d.get("is_new"):
            score += 3
        if d.get("price_drop"):
            score += 3
        if d.get("km"):
            score -= d["km"] / 20000
        d["score"] = round(score, 1)
    deals.sort(key=lambda d: (-d["score"], d["price_eur"]))
