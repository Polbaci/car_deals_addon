"""O rulare completa: descarca cautarile, extrage anunturile, filtreaza, noteaza, publica in Home Assistant."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import Counter
from datetime import datetime, timezone

from . import fetch, ha
from .config import Settings
from .filters import evaluate, score_deals
from .sites import Listing, parse_listings
from .store import Store

log = logging.getLogger("pipeline")
SENSOR = "sensor.car_deals_count"


def _deal(lst: Listing, ev: dict, first_seen: float, prev_price: float | None, is_new: bool, search: str) -> dict:
    drop = prev_price - lst.price if prev_price and prev_price > lst.price else 0
    return {
        "key": lst.key,
        "kind": lst.kind,
        "title": lst.title,
        "url": lst.url,
        "site": lst.site,
        "search": search,
        "price_eur": lst.price_eur,
        "price": lst.price,
        "currency": lst.currency,
        "year": lst.year,
        "km": lst.km,
        "range_km": lst.range_km,
        "cc": lst.cc,
        "range_source": lst.range_source,
        "age_days": None if ev["age_days"] is None else round(ev["age_days"], 1),
        "age_source": ev["age_source"],
        "location": lst.location,
        "is_new": is_new,
        "price_drop": round(drop) if drop else 0,
        "flags": ev["flags"],
        "first_seen": first_seen,
    }


def run_all(cfg: Settings, store: Store, fetch_fn=fetch.get, now: datetime | None = None, pause: float = 2.0) -> dict:
    now = now or datetime.now(timezone.utc)
    searches_info: list[dict] = []
    seen: dict[str, tuple[Listing, str]] = {}

    for s in cfg.searches:
        info = {"name": s.name, "pages": 0, "parsed": 0, "error": None}
        for page in range(1, cfg.max_pages_per_search + 1):
            url = fetch.with_page(s.url, page)
            try:
                html = fetch_fn(url)
            except fetch.FetchError as err:
                info["error"] = str(err)
                log.warning("%s: %s", s.name, err)
                break
            items, diag = parse_listings(html, url, now)
            info["pages"] += 1
            info["mode"] = diag.get("mode", "")
            fresh = [i for i in items if i.key not in seen]
            for i in fresh:
                i.kind = s.kind
                seen[i.key] = (i, s.name)
            info["parsed"] += len(fresh)
            if not fresh:  # pagina goala sau doar repetitii -> ne oprim
                if page == 1 and not items:
                    info["error"] = f"niciun anunt gasit in pagina ({diag['json_blobs']} blocuri JSON, {diag['bytes']} octeti)"
                break
            if page < cfg.max_pages_per_search:
                time.sleep(pause)
        searches_info.append(info)

    deals: list[dict] = []
    rejected: Counter = Counter()
    for lst, search_name in seen.values():
        first_seen, prev_price, is_new = store.touch(lst.key, lst.price, now.timestamp())
        ev = evaluate(lst, cfg, first_seen, now)
        if ev["ok"]:
            deals.append(_deal(lst, ev, first_seen, prev_price, is_new, search_name))
        else:
            for r in ev["reasons"]:
                rejected[re.sub(r"\d[\d.,]*", "N", r)] += 1
    score_deals(deals, cfg)

    run = {
        "ts": now.timestamp(),
        "iso": now.isoformat(timespec="seconds"),
        "searches": searches_info,
        "total_parsed": len(seen),
        "passed": len(deals),
        "new": sum(1 for d in deals if d["is_new"]),
        "rejected": dict(rejected.most_common(8)),
        "deals": deals,
    }
    store.save_run(run)
    return run


# --- raport ---------------------------------------------------------------------------------------------


def format_deal(d: dict) -> str:
    ron = str(d.get("currency", "EUR")).upper() in ("RON", "LEI")
    parts = [(f"{d['price']:,.0f} lei" if ron else f"{d['price_eur']:,.0f} €").replace(",", ".")]
    if d.get("year"):
        parts.append(str(d["year"]))
    if d.get("km") is not None:
        parts.append(f"{d['km']:,} km".replace(",", "."))
    if d.get("cc"):
        parts.append(f"{d['cc']} cmc")
    if d.get("range_km"):
        parts.append(f"~{d['range_km']} km autonomie" + ("" if d["range_source"] == "anunt" else "*"))
    if d.get("age_days") is not None:
        parts.append(f"anunt de {d['age_days']:.1f} zile".replace(".", ","))
    extra = []
    if d.get("below_market_pct") and d["below_market_pct"] > 0:
        extra.append(f"{d['below_market_pct']:.0f}% sub piata")
    if d.get("price_drop"):
        extra.append(f"pret scazut cu {d['price_drop']:.0f}")
    prefix = "[scuter] " if d.get("kind") == "scooter" else ""
    return f"{prefix}{d['title']} - " + " · ".join(parts) + (f" ({', '.join(extra)})" if extra else "")


def build_message(run: dict, top_n: int, only_new: bool = False) -> tuple[str, str]:
    deals = run["deals"]
    kinds = {d.get("kind", "car") for d in deals}
    what = "Scutere" if kinds == {"scooter"} else "Masini electrice" if kinds <= {"car"} else "Vehicule"
    if only_new:
        n = len(deals)
        title = f"{what}: {n} " + ("oferta noua" if n == 1 else "oferte noi")
    else:
        title = f"{what}: {run['passed']} oferte" + (f" ({run['new']} noi)" if run["new"] else "")
    if not deals:
        return title, "Nicio oferta care sa respecte filtrele."
    lines = [f"{i}. {format_deal(d)}" for i, d in enumerate(deals[:top_n], 1)]
    if len(deals) > top_n:
        lines.append(f"... si inca {len(deals) - top_n} in panoul Oferte masini.")
    if any(d["range_source"] != "anunt" for d in deals[:top_n]):
        lines.append("* autonomie estimata din model, nu din anunt.")
    return title, "\n".join(lines)


class Runner:
    """Ruleaza cautarea (o singura data la un moment dat) si publica rezultatul in Home Assistant."""

    def __init__(self, cfg: Settings, store: Store):
        self.cfg, self.store = cfg, store
        self._lock = threading.Lock()
        self.running = False
        self.last_error: str | None = None

    def run(self, reason: str = "programat") -> dict | None:
        if not self._lock.acquire(blocking=False):
            log.info("O rulare este deja in curs; sar peste (%s)", reason)
            return None
        self.running = True
        try:
            log.info("Pornesc cautarea (%s)...", reason)
            run = run_all(self.cfg, self.store)
            run["reason"] = reason
            self.last_error = None
            self.publish(run, notify=reason != "pornire-fara-notificare")
            log.info("Gata: %d anunturi citite, %d oferte (%d noi)", run["total_parsed"], run["passed"], run["new"])
            return run
        except Exception as err:  # noqa: BLE001 - nu lasam firul de executie sa moara
            self.last_error = str(err)
            log.exception("Cautarea a esuat")
            return None
        finally:
            self.running = False
            self._lock.release()

    def publish(self, run: dict, notify: bool = True) -> None:
        top = [
            {k: d.get(k) for k in ("title", "url", "site", "kind", "price_eur", "year", "km", "range_km", "age_days", "is_new", "below_market_pct")}
            for d in run["deals"][:10]
        ]
        ha.set_state(
            SENSOR,
            run["passed"],
            {
                "friendly_name": "Oferte masini electrice",
                "icon": "mdi:car-electric",
                "unit_of_measurement": "oferte",
                "new": run["new"],
                "last_run": run["iso"],
                "deals": top,
            },
        )
        ha.fire_event("car_deals_report", {"count": run["passed"], "new": run["new"], "deals": top[:5]})
        if notify and self.cfg.notify_service:
            self._notify(run)

    def _notify(self, run: dict) -> None:
        cfg = self.cfg
        deals = run["deals"]
        if cfg.notify_only_new:
            pairs = [(d["key"], d["price"]) for d in deals if d.get("key")]
            fresh = self.store.unnotified(pairs)
            items = [d for d in deals if d.get("key") in fresh]
            if not items:  # nimic nou de la ultima notificare: nu deranjam
                return
            title, message = build_message({**run, "deals": items}, cfg.top_n_in_notification, only_new=True)
        else:
            if not deals and not cfg.notify_when_empty:
                return
            items = deals
            title, message = build_message(run, cfg.top_n_in_notification)
        ok = ha.notify(cfg.notify_service, title, message, url=items[0]["url"] if items else None, tag="car_deals")
        if ok and cfg.notify_only_new:  # marcam doar daca s-a trimis; altfel le reincercam la rularea urmatoare
            self.store.mark_notified([(d["key"], d["price"]) for d in items if d.get("key")])
        elif not ok:
            log.warning("Notificarea catre %s nu a putut fi trimisa", cfg.notify_service)
