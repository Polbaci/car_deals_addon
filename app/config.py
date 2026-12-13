"""Setari: citite din /data/options.json (add-on HA), iar peste ele setarile salvate din panoul add-on-ului
(/data/ui_settings.json). Panoul poate edita doar cheile din UI_KEYS.

Doua profiluri de cautare: `car` (campurile fara prefix) si `scooter` (campurile `scooter_*`). Fiecare sursa de
cautare (`searches`) are un `kind` care alege profilul aplicat anunturilor ei."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
UI_FILE = "ui_settings.json"
KINDS = ("car", "scooter")

# (cheie, minim, maxim, intreg?) pentru campurile numerice editabile din panou
_NUMBERS = (
    ("max_price_eur", 1000, 200000, True), ("min_range_km", 0, 1000, True), ("min_year", 2000, 2100, True),
    ("max_listing_age_days", 0.1, 365, False), ("max_km", 0, 500000, True),
    ("scooter_max_price_eur", 200, 100000, True), ("scooter_min_range_km", 0, 500, True),
    ("scooter_min_year", 2000, 2100, True), ("scooter_max_listing_age_days", 0.1, 365, False),
    ("scooter_max_km", 0, 300000, True), ("run_every_hours", 0, 24, True),
    ("scooter_max_price_ron", 0, 1000000, True), ("scooter_min_cc", 0, 2500, True), ("scooter_max_cc", 0, 2500, True),
)
_LISTS = ("brands", "include_keywords", "exclude_keywords", "scooter_brands", "scooter_include_keywords",
          "scooter_exclude_keywords", "locations", "scooter_locations")
UI_KEYS = ("searches", "run_times", "notify_service", "notify_only_new", "scooter_electric_only") + _LISTS + tuple(n[0] for n in _NUMBERS)
_NOTIFY_RE = re.compile(r"^notify\.[a-z0-9_]+$")

DEFAULT_SCOOTER_EXCLUDE = [
    "avariat", "lovit", "accidentat", "dezmembrez", "piese", "trotineta", "trotinetă", "bicicleta", "bicicletă",
    "ebike", "e-bike", "pliabil", "pliabila", "pliabilă",
]


@dataclass
class Search:
    name: str
    url: str
    kind: str = "car"


@dataclass
class Profile:
    kind: str = "car"
    max_price_eur: float = 20000
    min_range_km: int = 300
    min_year: int = 2024
    max_listing_age_days: float = 4
    max_km: int = 0
    brands: list[str] = field(default_factory=list)
    include_keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)  # judete/localitati; gol = oriunde
    electric_only: bool = True  # False = si vehicule termice: fara cerinte de autonomie / "electric"
    max_price_ron: int = 0  # 0 = fara limita in lei (limita in euro se aplica oricum)
    min_cc: int = 0  # cilindree minima in cmc (0 = oricare)
    max_cc: int = 0


@dataclass
class Settings:
    run_times: list[str] = field(default_factory=lambda: ["08:00"])
    run_every_hours: int = 0  # >0: ruleaza la fiecare N ore fixe (1 = la fiecare ora plina); suprascrie run_times
    run_on_start: bool = False
    searches: list[Search] = field(default_factory=list)
    # profil masini
    brands: list[str] = field(default_factory=list)
    max_price_eur: float = 20000
    min_range_km: int = 300
    min_year: int = 2024
    max_listing_age_days: float = 4
    max_km: int = 0
    include_keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    # profil scutere
    scooter_brands: list[str] = field(default_factory=list)
    scooter_max_price_eur: float = 3000
    scooter_min_range_km: int = 50
    scooter_min_year: int = 2022
    scooter_max_listing_age_days: float = 4
    scooter_max_km: int = 0
    scooter_include_keywords: list[str] = field(default_factory=list)
    scooter_exclude_keywords: list[str] = field(default_factory=lambda: list(DEFAULT_SCOOTER_EXCLUDE))
    scooter_locations: list[str] = field(default_factory=list)
    scooter_electric_only: bool = True
    scooter_max_price_ron: int = 0
    scooter_min_cc: int = 0
    scooter_max_cc: int = 0
    # comune
    include_unknown_range: bool = True
    max_pages_per_search: int = 3
    ron_per_eur: float = 5.0
    range_overrides: dict[str, int] = field(default_factory=dict)
    notify_service: str = ""
    notify_only_new: bool = True  # notifica doar anunturile (sau scaderile de pret) netrimise inca
    notify_when_empty: bool = False
    top_n_in_notification: int = 5
    log_level: str = "info"
    data_dir: str = "/data"
    port: int = 8099

    def profile_for(self, kind: str) -> Profile:
        if kind == "scooter":
            return Profile(
                "scooter", self.scooter_max_price_eur, self.scooter_min_range_km, self.scooter_min_year,
                self.scooter_max_listing_age_days, self.scooter_max_km, self.scooter_brands,
                self.scooter_include_keywords, self.scooter_exclude_keywords, self.scooter_locations,
                self.scooter_electric_only, self.scooter_max_price_ron, self.scooter_min_cc, self.scooter_max_cc,
            )
        return Profile(
            "car", self.max_price_eur, self.min_range_km, self.min_year, self.max_listing_age_days, self.max_km,
            self.brands, self.include_keywords, self.exclude_keywords, self.locations,
        )


def _norm_time(value: str) -> str | None:
    m = _TIME_RE.match(str(value).strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def _str_list(raw) -> list[str]:
    if isinstance(raw, str):  # tolerant: "a, b"
        raw = raw.split(",")
    return [str(x).strip() for x in (raw or []) if str(x).strip()]


def _kind(value) -> str:
    v = str(value or "car").strip().casefold()
    return "scooter" if v in ("scooter", "scuter", "scutere") else "car"


# --- setari salvate din panou ---------------------------------------------------------------------------


def read_ui(data_dir: str) -> dict:
    try:
        with open(os.path.join(data_dir, UI_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if k in UI_KEYS} if isinstance(data, dict) else {}


def write_ui(data_dir: str, values: dict) -> None:
    os.makedirs(data_dir, exist_ok=True)
    tmp = os.path.join(data_dir, UI_FILE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(values, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, os.path.join(data_dir, UI_FILE))


def clear_ui(data_dir: str) -> None:
    try:
        os.remove(os.path.join(data_dir, UI_FILE))
    except FileNotFoundError:
        pass


def _number(body: dict, key: str, lo: float, hi: float, as_int: bool):
    try:
        val = float(body[key])
    except (TypeError, ValueError):
        raise ValueError(f"'{key}' trebuie sa fie un numar") from None
    if not lo <= val <= hi:
        raise ValueError(f"'{key}' trebuie sa fie intre {lo:g} si {hi:g}")
    return int(val) if as_int else val


def sanitize_ui(body: dict) -> dict:
    """Valideaza ce trimite panoul. Cheile necunoscute sunt ignorate; erorile ridica ValueError cu mesaj clar."""
    out: dict = {}
    for key in _LISTS:
        if key in body:
            out[key] = [w[:60] for w in _str_list(body[key])][:60]
    if "run_times" in body:
        times = [t for t in (_norm_time(x) for x in _str_list(body["run_times"])) if t]
        if not times:
            raise ValueError("Pune cel putin o ora valida, ex: 08:00")
        out["run_times"] = sorted(set(times))
    if "searches" in body:
        searches = []
        for item in body["searches"] or []:
            raw = item if isinstance(item, dict) else {"url": item}
            url = str(raw.get("url") or "").strip()
            if not url:
                continue
            if not url.startswith(("http://", "https://")):
                raise ValueError(f"Link invalid (trebuie sa inceapa cu https://): {url[:60]}")
            name = str(raw.get("name") or "").strip()
            searches.append({"name": name[:60] or url.split("/")[2], "url": url, "kind": _kind(raw.get("kind"))})
        out["searches"] = searches[:30]
    for key, lo, hi, as_int in _NUMBERS:
        if key in body:
            out[key] = _number(body, key, lo, hi, as_int)
    if "notify_service" in body:
        svc = str(body["notify_service"] or "").strip()
        if svc and not _NOTIFY_RE.match(svc):
            raise ValueError("Serviciul de notificare trebuie sa arate ca notify.mobile_app_telefonul_tau")
        out["notify_service"] = svc
    if "notify_only_new" in body:
        out["notify_only_new"] = bool(body["notify_only_new"])
    if "scooter_electric_only" in body:
        out["scooter_electric_only"] = bool(body["scooter_electric_only"])
    mn, mx = out.get("scooter_min_cc"), out.get("scooter_max_cc")
    if mn and mx and mn > mx:
        raise ValueError("Cilindreea minima nu poate fi mai mare decat maxima")
    return out


def apply_in_place(target: Settings, new: Settings) -> None:
    """Actualizeaza obiectul de setari partajat (runner, scheduler, server) fara repornire."""
    target.__dict__.update(new.__dict__)


def editable_view(s: Settings) -> dict:
    view = {
        "searches": [{"name": x.name, "url": x.url, "kind": x.kind} for x in s.searches],
        "run_times": s.run_times,
        "notify_service": s.notify_service,
        "notify_only_new": s.notify_only_new,
        "scooter_electric_only": s.scooter_electric_only,
    }
    for key in _LISTS + tuple(n[0] for n in _NUMBERS):
        view[key] = getattr(s, key)
    return view


# --- incarcare ------------------------------------------------------------------------------------------


def load_settings(opts: dict | None = None, ui: dict | None = None) -> Settings:
    """Fara argumente: citeste options.json + ui_settings.json. Cu `opts` dat (teste): fara fisiere."""
    data_dir = os.environ.get("DATA_DIR", "/data")
    if opts is None:
        opts = {}
        path = os.environ.get("OPTIONS_PATH", "/data/options.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                opts = json.load(fh)
        if ui is None:
            ui = read_ui(data_dir)
    opts = {**opts, **(ui or {})}

    s = Settings()
    times = [t for t in (_norm_time(x) for x in _str_list(opts.get("run_times", s.run_times))) if t]
    s.run_times = sorted(set(times)) or ["08:00"]
    s.run_on_start = bool(opts.get("run_on_start", s.run_on_start))

    searches = []
    for item in opts.get("searches") or []:
        if isinstance(item, dict) and str(item.get("url") or "").startswith(("http://", "https://")):
            name = str(item.get("name") or "").strip() or str(item["url"]).split("/")[2]
            searches.append(Search(name=name, url=str(item["url"]).strip(), kind=_kind(item.get("kind"))))
    s.searches = searches

    for key, lo, hi, as_int in _NUMBERS:
        if key in opts:
            val = float(opts[key])
            setattr(s, key, int(val) if as_int else val)
    for key in ("brands", "scooter_brands", "include_keywords", "exclude_keywords", "scooter_include_keywords",
                "locations", "scooter_locations"):
        if key in opts:
            setattr(s, key, [k.casefold() for k in _str_list(opts.get(key))])
    if "scooter_exclude_keywords" in opts:
        s.scooter_exclude_keywords = [k.casefold() for k in _str_list(opts.get("scooter_exclude_keywords"))]
    else:
        s.scooter_exclude_keywords = [k.casefold() for k in DEFAULT_SCOOTER_EXCLUDE]

    s.scooter_electric_only = bool(opts.get("scooter_electric_only", s.scooter_electric_only))
    s.include_unknown_range = bool(opts.get("include_unknown_range", s.include_unknown_range))
    s.max_pages_per_search = max(1, int(opts.get("max_pages_per_search", s.max_pages_per_search)))
    s.ron_per_eur = float(opts.get("ron_per_eur", s.ron_per_eur)) or 5.0

    overrides: dict[str, int] = {}
    for item in opts.get("range_overrides") or []:  # "model=km", ex: "mg4=350"
        key, _, km = str(item).partition("=")
        if key.strip() and km.strip().isdigit():
            overrides[key.strip().casefold()] = int(km.strip())
    s.range_overrides = overrides

    if s.run_every_hours > 0:  # "la fiecare N ore" inlocuieste orele fixe: 00:00, 01:00, ... (N=1) / 00:00, 02:00, ... (N=2)
        s.run_times = [f"{h:02d}:00" for h in range(0, 24, s.run_every_hours)]

    s.notify_service = str(opts.get("notify_service") or "").strip()
    s.notify_only_new = bool(opts.get("notify_only_new", s.notify_only_new))
    s.notify_when_empty = bool(opts.get("notify_when_empty", s.notify_when_empty))
    s.top_n_in_notification = max(1, int(opts.get("top_n_in_notification", s.top_n_in_notification)))
    s.log_level = str(opts.get("log_level") or s.log_level)
    s.data_dir = data_dir
    return s
