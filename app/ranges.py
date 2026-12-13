"""Autonomie: o citim din anunt daca e scrisa, altfel o estimam din modelul vehiculului.

Tabelele contin autonomia WLTP *minima intalnita des* pentru model (varianta cu bateria mica), ca sa nu
promita mai mult decat poate fi reala. Valorile sunt orientative: verifica mereu in anunt/fisa tehnica.
Le poti suprascrie din optiunea `range_overrides` (ex: "mg4=350", "niu=70").
"""
from __future__ import annotations

import re
import unicodedata

RANGE_TABLE: dict[str, int] = {
    # peste 300 km
    "tesla model 3": 420, "tesla model y": 455,
    "mg4": 350, "mg 4": 350, "mg zs": 320, "mg5": 345,
    "byd dolphin": 320, "byd atto 3": 420,
    "mokka e": 320, "mokka electric": 320,
    "e 208": 340, "e 2008": 320, "e 308": 400,
    "corsa e": 330, "corsa electric": 330,
    "e c4": 350, "c4 electric": 350,
    "megane e tech": 300, "zoe": 390, "5 e tech": 300, "4 e tech": 300,
    "id 3": 350, "id 4": 340,
    "enyaq": 390, "elroq": 375, "cupra born": 340,
    "kona electric": 377, "kona ev": 377, "ioniq 5": 380, "inster": 320,
    "niro ev": 450, "ev3": 430, "ev6": 390,
    "avenger": 400, "volvo ex30": 340, "polestar 2": 440,
    "geely ex5": 420, "leapmotor c10": 420, "xpeng g6": 430,
    # sub 300 km (le recunoastem ca sa fie excluse corect)
    "nissan leaf": 270, "leaf": 270, "dacia spring": 230, "spring": 230,
    "leapmotor t03": 265, "mx 30": 200, "e up": 250,
}

# Scutere/motorete electrice: autonomie prudenta pentru varianta de baza (de obicei o singura baterie).
SCOOTER_TABLE: dict[str, int] = {
    "niu nqi": 60, "niu mqi": 45, "niu uqi": 40, "niu": 55,
    "yadea": 55, "super soco cux": 60, "super soco cpx": 80, "super soco": 60,
    "segway e110": 55, "segway e125": 65, "segway": 50,
    "horwin ek3": 100, "horwin": 70, "askoll": 60, "silence s01": 100, "silence": 100,
    "gogoro": 85, "vespa elettrica": 70, "bmw ce 04": 130, "ce 04": 130, "ce 02": 90,
    "zero sr": 150, "zero s": 150, "zero ds": 150, "kymco ionex": 60, "kymco": 55,
    "govecs": 60, "unu": 50, "sunra": 55, "rieju": 60, "honda em1": 40, "peugeot e ludix": 60,
    "e ludix": 60, "e vivacity": 60, "emco": 45,
}

_RANGE_PATTERNS = [
    re.compile(r"autonomi[ea][^0-9]{0,25}(?<![\d.,])(\d{2,3})\s*km", re.I),
    re.compile(r"(?<![\d.,])(\d{2,3})\s*km\s*(?:\(?wltp|autonomi)", re.I),
    re.compile(r"wltp[^0-9]{0,15}(?<![\d.,])(\d{2,3})\s*km", re.I),
    re.compile(r"range[^0-9]{0,15}(?<![\d.,])(\d{2,3})\s*km", re.I),
]
_BOUNDS = {"car": (100, 1000), "scooter": (20, 400)}


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))  # ă→a, ș→s, ț→t, î→i, é→e ...
    for a, b in (("-", " "), (".", " "), ("_", " ")):
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", t)


_CC_UNIT = re.compile(r"(?<![\d.,])(\d{2,4})\s*(?:cc|cmc|cm3|cm³|cm\^3|cm\s*cubi|cm)\b", re.I)
_CC_BARE = re.compile(r"(?<![\d.,])(\d{2,4})(?=\s|i\b|abs\b|cbs\b|r\b|$|-)", re.I)


def parse_cc(title: str, text: str = "") -> int | None:
    """Cilindreea in cmc: din titlu/text cu unitate ('125 cc', '125 cmc'), altfel un numar tipic din titlu ('SH 125i')."""
    for src in (title, text):
        m = _CC_UNIT.search(src or "")
        if m and 30 <= int(m.group(1)) <= 2500:
            return int(m.group(1))
    for m in _CC_BARE.finditer(title or ""):  # 'SH 125i', 'NMAX 155', 'Forza 350'; anii (19xx/20xx) nu sunt cilindree
        n = int(m.group(1))
        if 49 <= n <= 1300 and not 1900 <= n <= 2100:
            return n
    return None


def parse_range(text: str, kind: str = "car") -> int | None:
    lo, hi = _BOUNDS.get(kind, _BOUNDS["car"])
    for pat in _RANGE_PATTERNS:
        for m in pat.finditer(text):
            if lo <= int(m.group(1)) <= hi:
                return int(m.group(1))
    return None


def _tables(kind: str | None) -> list[dict[str, int]]:
    if kind == "scooter":
        return [SCOOTER_TABLE]
    if kind == "car":
        return [RANGE_TABLE]
    return [RANGE_TABLE, SCOOTER_TABLE]


def _find(title: str, overrides: dict[str, int] | None = None, kind: str | None = "car") -> tuple[str, int] | None:
    t = _norm(title)
    tables = []
    if overrides:
        tables.append({_norm(k): v for k, v in overrides.items()})
    tables.extend(_tables(kind))
    for table in tables:
        for key in sorted(table, key=len, reverse=True):
            if re.search(rf"(?<![a-z0-9]){re.escape(_norm(key))}(?![a-z0-9])", t):
                return key, table[key]
    return None


def lookup_range(title: str, overrides: dict[str, int] | None = None, kind: str = "car") -> int | None:
    found = _find(title, overrides, kind)
    return found[1] if found else None


def model_name(title: str) -> str | None:
    """Modelul recunoscut din titlu (ex: 'mg4', 'tesla model 3'), fara spatii; None daca nu e in tabele."""
    found = _find(title, None, None)
    return found[0].replace(" ", "") if found else None


def resolve_range(title: str, text: str, overrides: dict[str, int] | None = None, kind: str = "car") -> tuple[int | None, str]:
    km = parse_range(text, kind)
    if km:
        return km, "anunt"
    km = lookup_range(title, overrides, kind)
    if km:
        return km, "estimare model"
    return None, ""
