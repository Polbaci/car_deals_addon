"""Filtru de locatie: judet sau localitate, potrivit in textul anuntului.

Multe site-uri arata doar orasul (ex: "Zalau", nu "Salaj"), asa ca pentru cateva judete avem si localitatile mari.
Un nume care nu e in tabel se cauta ca atare (prefix de cuvant, deci 'cluj' prinde si 'Cluj-Napoca').
Localitatile din tabel se potrivesc doar ca cuvant intreg, ca sa nu prinda cuvinte obisnuite."""
from __future__ import annotations

import re
import unicodedata


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


COUNTY_PLACES: dict[str, list[str]] = {
    "cluj": [
        "cluj napoca", "dej", "turda", "campia turzii", "gherla", "huedin", "floresti", "apahida", "baciu", "gilau",
        "feleacu", "chinteni", "cojocna", "jucu", "mociu", "aghiresu", "ciurila", "bontida", "caseiu",
    ],
    "timis": [
        "timisoara", "lugoj", "sannicolau mare", "jimbolia", "ghiroda", "giroc", "dumbravita", "recas", "buzias",
        "faget", "ciacova", "gataia", "sacalaz", "mosnita noua", "mosnita veche", "utvin", "remetea mare",
        "ortisoara", "becicherecu mic", "chisoda", "dudestii vechi", "cenad", "periam", "barna", "otelec", "peciu nou",
    ],
    "salaj": [
        "zalau", "simleu silvaniei", "jibou", "cehu silvaniei", "surduc", "nusfalau", "crasna", "sarmasag",
        "bobota", "creaca", "carei zalau",
    ],
}
# 'salaj' scris cu diacritice ajunge la fel dupa norm(); 'Timis' / 'Timiș' la fel.


def location_terms(locations: list[str]) -> list[tuple[str, bool]]:
    """(termen normalizat, doar_cuvant_intreg) pentru fiecare locatie dorita."""
    out: list[tuple[str, bool]] = []
    for loc in locations:
        n = norm(loc)
        if not n:
            continue
        out.append((n, False))
        for place in COUNTY_PLACES.get(n, []):
            out.append((place, True))
    return out


def matches_location(text: str, locations: list[str]) -> bool:
    """True daca textul contine oricare dintre locatii (sau localitatile cunoscute ale judetului)."""
    t = " " + norm(text) + " "
    for term, whole in location_terms(locations):
        pat = rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])" if whole else rf"(?<![a-z0-9]){re.escape(term)}"
        if re.search(pat, t):
            return True
    return False
