"""Setari: citite din /data/options.json (add-on HA), cu OPTIONS_PATH pentru teste locale."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


@dataclass
class Search:
    name: str
    url: str


@dataclass
class Settings:
    run_times: list[str] = field(default_factory=lambda: ["08:00"])
    run_on_start: bool = False
    searches: list[Search] = field(default_factory=list)
    max_price_eur: float = 20000
    min_range_km: int = 300
    min_year: int = 2024
    max_listing_age_days: float = 4
    max_km: int = 0
    include_unknown_range: bool = True
    max_pages_per_search: int = 3
    include_keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    ron_per_eur: float = 5.0
    range_overrides: dict[str, int] = field(default_factory=dict)
    notify_service: str = ""
    notify_when_empty: bool = False
    top_n_in_notification: int = 5
    log_level: str = "info"
    data_dir: str = "/data"
    port: int = 8099


def _norm_time(value: str) -> str | None:
    m = _TIME_RE.match(str(value).strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def _str_list(raw) -> list[str]:
    if isinstance(raw, str):  # tolerant: "a, b"
        raw = raw.split(",")
    return [str(x).strip() for x in (raw or []) if str(x).strip()]


def load_settings(opts: dict | None = None) -> Settings:
    if opts is None:
        opts = {}
        path = os.environ.get("OPTIONS_PATH", "/data/options.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                opts = json.load(fh)

    s = Settings()
    times = [t for t in (_norm_time(x) for x in _str_list(opts.get("run_times", s.run_times))) if t]
    s.run_times = sorted(set(times)) or ["08:00"]
    s.run_on_start = bool(opts.get("run_on_start", s.run_on_start))

    searches = []
    for item in opts.get("searches") or []:
        if isinstance(item, dict) and str(item.get("url") or "").startswith(("http://", "https://")):
            name = str(item.get("name") or "").strip() or str(item["url"]).split("/")[2]
            searches.append(Search(name=name, url=str(item["url"]).strip()))
    s.searches = searches

    s.max_price_eur = float(opts.get("max_price_eur", s.max_price_eur))
    s.min_range_km = int(opts.get("min_range_km", s.min_range_km))
    s.min_year = int(opts.get("min_year", s.min_year))
    s.max_listing_age_days = float(opts.get("max_listing_age_days", s.max_listing_age_days))
    s.max_km = int(opts.get("max_km", s.max_km))
    s.include_unknown_range = bool(opts.get("include_unknown_range", s.include_unknown_range))
    s.max_pages_per_search = max(1, int(opts.get("max_pages_per_search", s.max_pages_per_search)))
    s.include_keywords = [k.casefold() for k in _str_list(opts.get("include_keywords"))]
    s.exclude_keywords = [k.casefold() for k in _str_list(opts.get("exclude_keywords"))]
    s.ron_per_eur = float(opts.get("ron_per_eur", s.ron_per_eur)) or 5.0

    overrides: dict[str, int] = {}
    for item in opts.get("range_overrides") or []:  # "model=km", ex: "mg4=350"
        key, _, km = str(item).partition("=")
        if key.strip() and km.strip().isdigit():
            overrides[key.strip().casefold()] = int(km.strip())
    s.range_overrides = overrides

    s.notify_service = str(opts.get("notify_service") or "").strip()
    s.notify_when_empty = bool(opts.get("notify_when_empty", s.notify_when_empty))
    s.top_n_in_notification = max(1, int(opts.get("top_n_in_notification", s.top_n_in_notification)))
    s.log_level = str(opts.get("log_level") or s.log_level)
    s.data_dir = os.environ.get("DATA_DIR", s.data_dir)
    return s
