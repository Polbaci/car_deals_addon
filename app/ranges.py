"""Autonomie: o citim din anunt daca e scrisa, altfel o estimam din modelul masinii.

Tabelul contine autonomia WLTP *minima intalnita des* pentru model (varianta cu bateria mica), ca sa nu
promita mai mult decat poate fi reala. Valorile sunt orientative: verifica mereu in anunt/fisa tehnica.
Le poti suprascrie din optiunea `range_overrides` (ex: "mg4=350").
"""
from __future__ import annotations

import re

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

_RANGE_PATTERNS = [
    re.compile(r"autonomie[^0-9]{0,25}(\d{3})\s*km", re.I),
    re.compile(r"(\d{3})\s*km\s*(?:\(?wltp|autonomie)", re.I),
    re.compile(r"wltp[^0-9]{0,15}(\d{3})\s*km", re.I),
]


def _norm(text: str) -> str:
    t = text.casefold()
    for a, b in (("ë", "e"), ("é", "e"), ("è", "e"), ("-", " "), (".", " "), ("_", " ")):
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", t)


def parse_range(text: str) -> int | None:
    for pat in _RANGE_PATTERNS:
        m = pat.search(text)
        if m and 100 <= int(m.group(1)) <= 1000:
            return int(m.group(1))
    return None


def _find(title: str, overrides: dict[str, int] | None = None) -> tuple[str, int] | None:
    t = _norm(title)
    tables = []
    if overrides:
        tables.append({_norm(k): v for k, v in overrides.items()})
    tables.append(RANGE_TABLE)
    for table in tables:
        for key in sorted(table, key=len, reverse=True):
            if re.search(rf"(?<![a-z0-9]){re.escape(_norm(key))}(?![a-z0-9])", t):
                return key, table[key]
    return None


def lookup_range(title: str, overrides: dict[str, int] | None = None) -> int | None:
    found = _find(title, overrides)
    return found[1] if found else None


def model_name(title: str) -> str | None:
    """Modelul recunoscut din titlu (ex: 'mg4', 'tesla model 3'), fara spatii; None daca nu e in tabel."""
    found = _find(title)
    return found[0].replace(" ", "") if found else None


def resolve_range(title: str, text: str, overrides: dict[str, int] | None = None) -> tuple[int | None, str]:
    km = parse_range(text)
    if km:
        return km, "anunt"
    km = lookup_range(title, overrides)
    if km:
        return km, "estimare model"
    return None, ""
