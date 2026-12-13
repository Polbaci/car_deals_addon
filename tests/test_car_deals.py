import json
import unittest
from datetime import datetime, timedelta, timezone

from app import fetch
from app.config import load_settings
from app.filters import evaluate, score_deals
from app.pipeline import build_message, run_all
from app.ranges import lookup_range, parse_range, resolve_range
from app.scheduler import due_slots, past_slots
from app.sites import Listing, parse_amount, parse_listings
from app.store import Store

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)


def _iso(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat()


def autovit_html(items):
    """Imita structura Next.js cu urqlState (JSON in sir JSON)."""
    inner = {"advertSearch": {"edges": [{"node": n} for n in items]}}
    data = {"props": {"pageProps": {"urqlState": {"abc": {"data": json.dumps(inner) + " " * 200}}}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>'


def autovit_node(i, title, price, year, km, days_ago, desc=""):
    return {
        "id": str(i), "title": title, "url": f"https://www.autovit.ro/autoturisme/anunt/{title.replace(' ', '-')}-ID{i}.html",
        "createdAt": _iso(days_ago), "shortDescription": desc,
        "price": {"amount": {"units": str(price), "currencyCode": "EUR", "value": str(price)}},
        "parameters": [
            {"key": "year", "displayValue": str(year), "value": str(year)},
            {"key": "mileage", "displayValue": f"{km} km", "value": str(km)},
        ],
    }


class AmountTests(unittest.TestCase):
    def test_amounts(self):
        self.assertEqual(parse_amount("21.990"), 21990)
        self.assertEqual(parse_amount("€ 21.990"), 21990)
        self.assertEqual(parse_amount("9 990 €"), 9990)
        self.assertEqual(parse_amount("9,989.76"), 9989.76)
        self.assertEqual(parse_amount("9.989,76"), 9989.76)
        self.assertEqual(parse_amount(19990), 19990)
        self.assertIsNone(parse_amount("La cerere"))


class ParseTests(unittest.TestCase):
    def test_autovit_urql(self):
        html = autovit_html([autovit_node(1, "BYD Dolphin 156 CP", 19500, 2025, 3200, 1)])
        items, diag = parse_listings(html, "https://www.autovit.ro/autoturisme")
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual((it.site, it.price, it.currency, it.year, it.km), ("Autovit", 19500.0, "EUR", 2025, 3200))
        self.assertAlmostEqual((NOW - it.created_at).total_seconds() / 86400, 1, places=2)

    def test_olx_prerendered(self):
        state = {"listing": {"listing": {"ads": [{
            "id": 7, "title": "Byd Atto 3 Design 2024 autonomie 420 km", "url": "/d/oferta/byd-atto-3-ID7.html",
            "created_time": _iso(2), "last_refresh_time": _iso(0),
            "params": [
                {"key": "price", "value": {"value": 18900, "currency": "EUR", "label": "18 900 €"}},
                {"key": "year", "value": {"key": "2024", "label": "2024"}},
                {"key": "rulaj", "value": {"key": "43282", "label": "43 282 km"}},
            ],
        }]}}}
        html = "<script>window.__PRERENDERED_STATE__= " + json.dumps(json.dumps(state)) + ";</script>"
        items, _ = parse_listings(html, "https://www.olx.ro/auto/")
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual((it.site, it.price, it.year, it.km), ("OLX", 18900.0, 2024, 43282))
        self.assertAlmostEqual((NOW - it.created_at).total_seconds() / 86400, 2, places=2)  # created, nu refresh
        self.assertEqual(it.url, "https://www.olx.ro/d/oferta/byd-atto-3-ID7.html")

    def test_autoscout_next_data(self):
        data = {"props": {"pageProps": {"listings": [{
            "id": "x1", "url": "/oferta/opel-mokka-e-x1",
            "vehicle": {"make": "Opel", "model": "Mokka-e", "modelVersionInput": "GS Line", "mileageInKm": "3.287 km"},
            "price": {"priceFormatted": "€ 21.990"},
            "tracking": {"firstRegistration": "09-2024", "mileage": "3287"},
        }]}}}
        html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
        items, _ = parse_listings(html, "https://www.autoscout24.ro/lst")
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual((it.title, it.price, it.year, it.km), ("Opel Mokka-e GS Line", 21990.0, 2024, 3287))

    def test_json_ld(self):
        ld = {"@type": "Car", "name": "Tesla Model 3", "url": "https://x.ro/a/1", "offers": {"price": "19900", "priceCurrency": "EUR"}}
        html = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
        items, _ = parse_listings(html, "https://x.ro/")
        self.assertEqual([(i.title, i.price) for i in items], [("Tesla Model 3", 19900.0)])

    def test_no_json_gives_diagnostics(self):
        items, diag = parse_listings("<html>nimic</html>", "https://x.ro/")
        self.assertEqual((items, diag["json_blobs"]), ([], 0))


class RangeTests(unittest.TestCase):
    def test_parse_and_lookup(self):
        self.assertEqual(parse_range("100% electric, autonomie 420km!"), 420)
        self.assertEqual(parse_range("Geely EX5 218 CP Electric 425 km WLTP"), 425)
        self.assertEqual(lookup_range("Peugeot e-208 GT"), 340)
        self.assertEqual(lookup_range("Opel Mokka-e GS Line"), 320)
        self.assertEqual(lookup_range("Dacia Spring Extreme"), 230)
        self.assertIsNone(lookup_range("Marca Necunoscuta X"))
        self.assertEqual(lookup_range("MG4 Luxury", {"mg4": 450}), 450)
        self.assertEqual(resolve_range("BYD Dolphin", "BYD Dolphin autonomie 427 km"), (427, "anunt"))
        self.assertEqual(resolve_range("BYD Dolphin", "BYD Dolphin"), (320, "estimare model"))


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.cfg = load_settings({"searches": [{"name": "t", "url": "https://x.ro"}], "exclude_keywords": ["avariat"]})

    def lst(self, **kw):
        base = dict(site="Autovit", id="1", url="https://x/1", title="BYD Atto 3", price=19000.0, year=2025, km=5000,
                    created_at=NOW - timedelta(days=1), text="BYD Atto 3")
        base.update(kw)
        return Listing(**base)

    def test_good_listing_passes(self):
        ev = evaluate(self.lst(), self.cfg, None, NOW)
        self.assertTrue(ev["ok"], ev["reasons"])

    def test_rejections(self):
        cases = {
            "buget": self.lst(price=21000.0),
            "an": self.lst(year=2022),
            "vechime anunt": self.lst(created_at=NOW - timedelta(days=6)),
            "autonomie mica": self.lst(title="Dacia Spring", text="Dacia Spring"),
            "cuvant exclus": self.lst(text="BYD Atto 3 avariat"),
            "hibrid": self.lst(title="Toyota hybrid"),
        }
        for name, l in cases.items():
            with self.subTest(name):
                self.assertFalse(evaluate(l, self.cfg, None, NOW)["ok"])

    def test_ron_conversion(self):
        ev = evaluate(self.lst(price=95000.0, currency="RON"), self.cfg, None, NOW)
        self.assertTrue(ev["ok"])  # 95000 / 5 = 19000 EUR

    def test_age_falls_back_to_first_seen(self):
        l = self.lst(created_at=None)
        old = evaluate(l, self.cfg, (NOW - timedelta(days=9)).timestamp(), NOW)
        new = evaluate(l, self.cfg, (NOW - timedelta(days=1)).timestamp(), NOW)
        self.assertFalse(old["ok"])
        self.assertTrue(new["ok"])
        self.assertIn("data anuntului lipseste", " ".join(new["flags"]))

    def test_unknown_range_toggle(self):
        l = self.lst(title="Marca X", text="Marca X")
        self.assertTrue(evaluate(l, self.cfg, None, NOW)["ok"])
        self.cfg.include_unknown_range = False
        self.assertFalse(evaluate(l, self.cfg, None, NOW)["ok"])

    def test_scoring_prefers_cheaper_than_market(self):
        deals = [
            {"title": "MG4 Luxury", "price_eur": 18000, "range_km": 350, "km": 1000, "is_new": False, "price_drop": 0},
            {"title": "MG4 Comfort", "price_eur": 15000, "range_km": 350, "km": 1000, "is_new": False, "price_drop": 0},
            {"title": "MG4 Standard", "price_eur": 17000, "range_km": 350, "km": 1000, "is_new": False, "price_drop": 0},
        ]
        score_deals(deals, self.cfg)
        self.assertEqual(deals[0]["title"], "MG4 Comfort")
        self.assertGreater(deals[0]["below_market_pct"], 0)


class ModelKeyTests(unittest.TestCase):
    def test_model_grouping(self):
        from app.filters import model_key
        self.assertEqual(model_key("MG4 Luxury 64 kWh"), model_key("MG 4 Comfort"))
        self.assertNotEqual(model_key("Tesla Model 3 RWD"), model_key("Tesla Model Y Long Range"))
        self.assertEqual(model_key("Marca Rara Xyz Ceva"), "marca rara")


class BrandTests(unittest.TestCase):
    def test_matches_brand(self):
        from app.filters import matches_brand
        self.assertTrue(matches_brand("MG4 Luxury", ["mg"]))
        self.assertTrue(matches_brand("MG ZS Comfort", ["mg"]))
        self.assertFalse(matches_brand("Smart EQ fortwo", ["mg"]))        # 'mg' nu apare la inceput de cuvant
        self.assertTrue(matches_brand("VW ID.4 Pro", ["volkswagen"]))     # alias
        self.assertTrue(matches_brand("Volkswagen ID.3", ["vw"]))
        self.assertTrue(matches_brand("Lynk & Co 01", ["lynk & co"]))
        self.assertFalse(matches_brand("Tesla Model 3", ["byd", "mg"]))

    def test_brand_filter_in_evaluate(self):
        cfg = load_settings({"searches": [], "brands": ["BYD", "Tesla"]})
        self.assertEqual(cfg.brands, ["byd", "tesla"])
        ok = Listing(site="A", id="1", url="u", title="BYD Atto 3", price=18000.0, year=2025, km=1000,
                     created_at=NOW - timedelta(days=1), text="BYD Atto 3")
        bad = Listing(site="A", id="2", url="u2", title="MG4 Luxury", price=18000.0, year=2025, km=1000,
                      created_at=NOW - timedelta(days=1), text="MG4 Luxury")
        self.assertTrue(evaluate(ok, cfg, None, NOW)["ok"])
        ev = evaluate(bad, cfg, None, NOW)
        self.assertFalse(ev["ok"])
        self.assertIn("marca nu e in lista ta", ev["reasons"])


class UiSettingsTests(unittest.TestCase):
    def test_sanitize(self):
        from app.config import sanitize_ui
        out = sanitize_ui({
            "brands": ["BYD", " mg ", ""], "max_price_eur": "18000", "min_range_km": "320", "run_times": ["8:00", "18:30", "xx"],
            "searches": [{"name": "", "url": "https://www.autovit.ro/x"}], "evil": "ignored", "max_listing_age_days": "2.5",
        })
        self.assertEqual(out["brands"], ["BYD", "mg"])
        self.assertEqual((out["max_price_eur"], out["min_range_km"], out["max_listing_age_days"]), (18000, 320, 2.5))
        self.assertEqual(out["run_times"], ["08:00", "18:30"])
        self.assertEqual(out["searches"], [{"name": "www.autovit.ro", "url": "https://www.autovit.ro/x", "kind": "car"}])
        self.assertNotIn("evil", out)

    def test_sanitize_errors(self):
        from app.config import sanitize_ui
        for bad in ({"max_price_eur": "abc"}, {"max_price_eur": 5}, {"run_times": ["xx"]}, {"searches": ["ftp://x"]}):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    sanitize_ui(bad)

    def test_ui_overrides_options_and_reset(self):
        import os
        import tempfile
        from app.config import apply_in_place, clear_ui, write_ui, load_settings as load
        with tempfile.TemporaryDirectory() as d:
            opts = os.path.join(d, "options.json")
            with open(opts, "w") as fh:
                json.dump({"max_price_eur": 20000, "brands": [], "searches": []}, fh)
            old = dict(os.environ)
            os.environ.update({"DATA_DIR": d, "OPTIONS_PATH": opts})
            try:
                shared = load()
                self.assertEqual((shared.max_price_eur, shared.brands), (20000, []))
                write_ui(d, {"max_price_eur": 17000, "brands": ["BYD"]})
                apply_in_place(shared, load())
                self.assertEqual((shared.max_price_eur, shared.brands), (17000, ["byd"]))
                clear_ui(d)
                apply_in_place(shared, load())
                self.assertEqual((shared.max_price_eur, shared.brands), (20000, []))
            finally:
                os.environ.clear()
                os.environ.update(old)

    def test_http_roundtrip(self):
        import os
        import tempfile
        import threading
        import urllib.request
        from app.pipeline import Runner
        from app.server import serve
        with tempfile.TemporaryDirectory() as d:
            opts = os.path.join(d, "options.json")
            with open(opts, "w") as fh:
                json.dump({"searches": []}, fh)
            old = dict(os.environ)
            os.environ.update({"DATA_DIR": d, "OPTIONS_PATH": opts})
            try:
                s = load_settings()
                s.port = 0
                st = Store(":memory:")
                httpd = serve(Runner(s, st), st, s)
                port = httpd.server_address[1]
                threading.Thread(target=httpd.serve_forever, daemon=True).start()

                def call(path, body=None):
                    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                                                 method="GET" if body is None else "POST")
                    try:
                        with urllib.request.urlopen(req) as r:
                            return r.status, json.loads(r.read())
                    except urllib.error.HTTPError as e:
                        return e.code, json.loads(e.read())

                code, data = call("/api/settings")
                self.assertEqual(code, 200)
                self.assertIn("BYD", data["known_brands"])
                code, data = call("/api/settings", {"brands": ["BYD", "MG"], "max_price_eur": 18000})
                self.assertEqual(code, 200)
                self.assertEqual(s.brands, ["byd", "mg"])        # obiectul partajat s-a actualizat imediat
                self.assertEqual(s.max_price_eur, 18000)
                self.assertTrue(os.path.exists(os.path.join(d, "ui_settings.json")))
                code, data = call("/api/settings", {"max_price_eur": "abc"})
                self.assertEqual(code, 400)
                code, data = call("/api/settings/reset", {})
                self.assertEqual((code, s.brands, s.max_price_eur), (200, [], 20000.0))
                httpd.shutdown()
            finally:
                os.environ.clear()
                os.environ.update(old)


OLX_HTML = """
<html><body>
<div data-cy="l-card"><a href="/d/oferta/niu-nqi-gt-ID1.html"><h6>Scuter electric Niu NQi GT 2024</h6></a>
  <p>2.490 €</p><p>Bucuresti, Sectorul 3 - Azi la 10:20</p><span>2024 - 1.850 km</span></div>
<div data-cy="l-card"><a href="/d/oferta/yadea-ID2.html"><h6>Scuter Yadea autonomie 80 km</h6></a>
  <p>1 900 €</p><p>Cluj-Napoca - Reactualizat la 10 decembrie 2026</p><span>2023 - 5.200 km</span></div>
<div data-cy="l-card"><a href="/d/oferta/trotineta-ID3.html"><h6>Trotineta electrica Xiaomi</h6></a>
  <p>350 €</p><p>Iasi - Ieri la 18:00</p><span>2024</span></div>
<div data-cy="l-card"><a href="/d/oferta/niu-vechi-ID4.html"><h6>Scuter electric Niu MQi</h6></a>
  <p>1.200 €</p><p>Timisoara - 02 octombrie 2026</p><span>2022</span></div>
</body></html>
"""


class ScooterTests(unittest.TestCase):
    def setUp(self):
        self.cfg = load_settings({"searches": [{"name": "s", "url": "https://www.olx.ro/oferte/q-scuter-electric/", "kind": "scooter"}]})

    def test_kinds_and_defaults(self):
        self.assertEqual(self.cfg.searches[0].kind, "scooter")
        car, sc = self.cfg.profile_for("car"), self.cfg.profile_for("scooter")
        self.assertEqual((car.max_price_eur, car.min_range_km), (20000, 300))
        self.assertEqual((sc.max_price_eur, sc.min_range_km), (3000, 50))
        self.assertIn("trotineta", sc.exclude_keywords)
        self.assertEqual(load_settings({"searches": [{"url": "https://x.ro", "kind": "scuter"}]}).searches[0].kind, "scooter")
        self.assertEqual(load_settings({"searches": [{"url": "https://x.ro", "kind": "???"}]}).searches[0].kind, "car")

    def test_scooter_ranges(self):
        self.assertEqual(parse_range("Scuter autonomie 80 km", "scooter"), 80)
        self.assertIsNone(parse_range("Scuter 5000 km rulaj", "scooter"))
        self.assertEqual(resolve_range("Niu NQi GT", "Niu NQi GT", None, "scooter"), (60, "estimare model"))
        self.assertEqual(resolve_range("Dacia Spring", "Dacia Spring", None, "scooter"), (None, ""))  # tabel diferit
        self.assertEqual(resolve_range("BMW CE 04", "", {"ce 04": 120}, "scooter"), (120, "estimare model"))

    def test_scooter_uses_own_profile(self):
        l = Listing(site="OLX", id="1", url="u", title="Scuter electric Niu NQi GT", price=2490.0, year=2024, km=1850,
                    created_at=NOW - timedelta(days=1), text="Scuter electric Niu NQi GT", kind="scooter")
        self.assertTrue(evaluate(l, self.cfg, None, NOW)["ok"])
        l.price = 3500.0  # peste bugetul de scutere (3000), dar sub cel de masini (20000)
        self.assertFalse(evaluate(l, self.cfg, None, NOW)["ok"])
        l.kind = "car"
        self.assertTrue(evaluate(l, self.cfg, None, NOW)["ok"])
        l.kind, l.price = "scooter", 2490.0
        l.created_at = NOW - timedelta(days=5)  # limita de vechime e per profil; aici ambele au 4 zile
        self.assertFalse(evaluate(l, self.cfg, None, NOW)["ok"])
        self.cfg.scooter_max_listing_age_days = 10
        self.assertTrue(evaluate(l, self.cfg, None, NOW)["ok"])

    def test_html_cards_parser(self):
        items, diag = parse_listings(OLX_HTML, "https://www.olx.ro/oferte/q-scuter-electric/", NOW)
        self.assertEqual(diag["mode"], "html")
        by = {i.title: i for i in items}
        self.assertEqual(len(items), 4)
        niu = by["Scuter electric Niu NQi GT 2024"]
        self.assertEqual((niu.price, niu.currency, niu.year, niu.km, niu.site), (2490.0, "EUR", 2024, 1850, "OLX"))
        self.assertEqual(niu.url, "https://www.olx.ro/d/oferta/niu-nqi-gt-ID1.html")
        self.assertAlmostEqual((NOW - niu.created_at).total_seconds(), 0, delta=1)           # "Azi"
        y = by["Scuter Yadea autonomie 80 km"]
        self.assertIsNone(y.created_at)                                                       # "Reactualizat" se ignora
        self.assertEqual(y.year, 2023)                                                        # nu 2026 din data reactualizarii
        self.assertEqual(y.km, 5200)                                                          # 80 km e autonomie, nu rulaj
        self.assertEqual((by["Trotineta electrica Xiaomi"].created_at - (NOW - timedelta(days=1))).total_seconds(), 0)
        self.assertEqual(by["Scuter electric Niu MQi"].created_at.date().isoformat(), "2026-10-02")

    def test_pipeline_scooter_end_to_end(self):
        cfg = self.cfg
        run = run_all(cfg, Store(":memory:"), lambda url: OLX_HTML, NOW, pause=0)
        titles = sorted(d["title"] for d in run["deals"])
        # Niu NQi (azi, ok) si Yadea (data necunoscuta -> prima vedere = acum, autonomie 80 din anunt).
        # Trotineta e exclusa de cuvant cheie, Niu MQi e prea vechi (octombrie).
        self.assertEqual(titles, ["Scuter Yadea autonomie 80 km", "Scuter electric Niu NQi GT 2024"])
        self.assertTrue(all(d["kind"] == "scooter" for d in run["deals"]))
        self.assertEqual(run["searches"][0]["mode"], "html")
        title, msg = build_message(run, 5)
        self.assertIn("Scutere", title)
        self.assertIn("[scuter]", msg)

    def test_mixed_kinds_scored_separately(self):
        deals = [
            {"title": "Niu NQi GT", "kind": "scooter", "price_eur": 2000, "range_km": 60, "km": 1000, "is_new": False, "price_drop": 0},
            {"title": "Niu NQi Sport", "kind": "scooter", "price_eur": 1500, "range_km": 60, "km": 1000, "is_new": False, "price_drop": 0},
            {"title": "Niu NQi X", "kind": "scooter", "price_eur": 1800, "range_km": 60, "km": 1000, "is_new": False, "price_drop": 0},
            {"title": "Tesla Model 3", "kind": "car", "price_eur": 19000, "range_km": 420, "km": 8000, "is_new": False, "price_drop": 0},
        ]
        score_deals(deals, self.cfg)
        self.assertEqual(deals[0]["title"], "Niu NQi Sport")
        self.assertIsNone(next(d for d in deals if d["kind"] == "car")["below_market_pct"])  # nu se compara cu scuterele

    def test_sanitize_scooter_fields(self):
        from app.config import sanitize_ui
        out = sanitize_ui({"scooter_max_price_eur": "2500", "scooter_brands": "Niu, Yadea", "searches": [{"url": "https://x.ro/a", "kind": "scooter"}]})
        self.assertEqual((out["scooter_max_price_eur"], out["scooter_brands"]), (2500, ["Niu", "Yadea"]))
        self.assertEqual(out["searches"][0]["kind"], "scooter")
        with self.assertRaises(ValueError):
            sanitize_ui({"scooter_max_price_eur": "50"})


YAMAHA_HTML = """
<html><body>
<article><a href="/anunt/yamaha-xmax-125-cluj-1.html"><h2>Yamaha XMAX 125 ABS</h2></a><p>2.900 lei</p><p>Cluj-Napoca, Cluj - Azi la 09:10</p><span>2018 - 31.000 km</span></article>
<article><a href="/anunt/honda-sh-125-zalau-2.html"><h2>Honda SH 125i</h2></a><p>2 500 lei</p><p>Zalau - Ieri la 20:00</p><span>2016 - 40.000 km</span></article>
<article><a href="/anunt/honda-pcx-125-bucuresti-3.html"><h2>Honda PCX 125</h2></a><p>2.800 lei</p><p>Bucuresti, Sectorul 2 - Azi la 11:00</p><span>2017</span></article>
<article><a href="/anunt/yamaha-nmax-155-timis-4.html"><h2>Yamaha NMAX 155</h2></a><p>2.700 lei</p><p>Timisoara - Azi la 08:00</p><span>2019</span></article>
<article><a href="/anunt/yamaha-aerox-timis-5.html"><h2>Yamaha Aerox 125 cmc</h2></a><p>3.400 lei</p><p>Lugoj, Timis - Azi la 08:05</p><span>2015</span></article>
<article><a href="/anunt/honda-forza-timis-6.html"><h2>Honda Forza scuter</h2></a><p>2.950 lei</p><p>Lugoj - Azi la 07:00</p><span>2014</span></article>
<article><a href="/anunt/yamaha-xmax-125-vechi-7.html"><h2>Yamaha XMAX 125</h2></a><p>2.600 lei</p><p>Cluj-Napoca - 02 decembrie 2026</p><span>2015</span></article>
<article><a href="/anunt/suzuki-burgman-125-cluj-8.html"><h2>Suzuki Burgman 125</h2></a><p>2.300 lei</p><p>Cluj-Napoca - Azi la 06:00</p><span>2012</span></article>
<article><a href="/anunt/yamaha-xmax-125-eur-9.html"><h2>Yamaha XMAX 125 import</h2></a><p>650 €</p><p>Dej, Cluj - Azi la 05:00</p><span>2017</span></article>
</body></html>
"""


class PetrolScooterTests(unittest.TestCase):
    """Filtrul cerut: scuter Yamaha/Honda 125 cmc, max 3000 lei, din Salaj/Cluj/Timis, anunt de max 4 zile."""

    def setUp(self):
        self.cfg = load_settings({
            "searches": [{"name": "P", "url": "https://www.publi24.ro/anunturi/auto-moto/motociclete-second-hand/yamaha/cluj/", "kind": "scooter"}],
            "scooter_brands": ["Yamaha", "Honda"], "scooter_max_price_ron": 3000, "scooter_max_price_eur": 100000,
            "scooter_min_cc": 125, "scooter_max_cc": 125, "scooter_locations": ["Salaj", "Cluj", "Timis"],
            "scooter_electric_only": False, "scooter_min_year": 2000, "scooter_max_listing_age_days": 4, "max_pages_per_search": 1,
        })

    def search(self):
        return run_all(self.cfg, Store(":memory:"), lambda url: YAMAHA_HTML, NOW, pause=0)

    def test_end_to_end(self):
        run = self.search()
        got = sorted(d["title"] for d in run["deals"])
        # Trec: XMAX 125 (Cluj, 2900 lei), SH 125i (Zalau = Salaj, 2500 lei) si Forza (Lugoj = Timis, 2950 lei, cilindree necunoscuta).
        self.assertEqual(got, ["Honda Forza scuter", "Honda SH 125i", "Yamaha XMAX 125 ABS"])
        rej = " | ".join(run["rejected"])
        for why in ("alta locatie",              # PCX din Bucuresti
                    "cilindree N cmc",           # NMAX 155
                    "lei peste buget",           # Aerox 3400 lei si XMAX import 650 EUR = 3250 lei
                    "marca nu e in lista ta",    # Suzuki
                    "anunt de N zile"):          # XMAX din 2 decembrie
            self.assertIn(why, rej)

    def test_unknown_cc_is_kept_with_flag(self):
        forza = next(d for d in self.search()["deals"] if d["title"] == "Honda Forza scuter")
        self.assertIsNone(forza["cc"])
        self.assertIn("cilindree necunoscuta: verific-o", forza["flags"])

    def test_no_range_requirement_for_petrol(self):
        from app.pipeline import format_deal
        self.assertIn("2.900 lei", format_deal(next(d for d in self.search()["deals"] if "ABS" in d["title"])))
        for d in self.search()["deals"]:
            self.assertIsNone(d["range_km"])
            self.assertNotIn("autonomie", " ".join(d["flags"]))
            self.assertIn(d["cc"], (125, None))

    def test_parse_cc(self):
        from app.ranges import parse_cc
        self.assertEqual(parse_cc("Honda SH 125i"), 125)
        self.assertEqual(parse_cc("Yamaha NMAX 155"), 155)
        self.assertEqual(parse_cc("Scuter 125 cc Yamaha"), 125)
        self.assertEqual(parse_cc("Yamaha Aerox", "motor 49 cmc"), 49)
        self.assertIsNone(parse_cc("Honda Forza 2019"))        # anul nu e cilindree
        self.assertIsNone(parse_cc("Honda Forza scuter"))

    def test_places(self):
        from app.places import matches_location
        locs = ["Salaj", "Cluj", "Timis"]
        for ok in ("Zalău, Sălaj", "Cluj-Napoca", "Lugoj", "Timișoara - Azi la 10:00", "Dej", "jud. Timiș"):
            self.assertTrue(matches_location(ok, locs), ok)
        for no in ("București, Sectorul 2", "Brașov", "Deva - Hunedoara", "Dejani"):
            self.assertFalse(matches_location(no, locs), no)

    def test_eur_listing_converted_to_lei(self):
        l = Listing(site="X", id="1", url="u", title="Yamaha XMAX 125", price=650.0, currency="EUR", year=2017, km=None,
                    created_at=NOW, text="Cluj", kind="scooter", location="Cluj")
        self.assertFalse(evaluate(l, self.cfg, None, NOW)["ok"])     # 650 EUR * 5 = 3250 lei > 3000
        l.price = 590.0                                               # 2950 lei
        self.assertTrue(evaluate(l, self.cfg, None, NOW)["ok"])


class NotifyTests(unittest.TestCase):
    """Notificare doar pentru ce nu s-a trimis inca; ora la ora, fara spam."""

    def setUp(self):
        from unittest import mock
        from app import ha
        from app.pipeline import Runner
        self.cfg = load_settings({
            "searches": [{"name": "A", "url": "https://www.autovit.ro/autoturisme?x=1", "kind": "car"}],
            "notify_service": "notify.mobile_app_telefon", "max_pages_per_search": 1, "run_every_hours": 1,
        })
        self.store = Store(":memory:")
        self.sent = []
        self.ok = True
        self.pages = {"html": autovit_html([autovit_node(1, "BYD Dolphin 156 CP", 19500, 2025, 3200, 1)])}

        def fake_notify(service, title, message, url=None, tag=None):
            self.sent.append((service, title, message, url, tag))
            return self.ok

        self.patches = [mock.patch.object(ha, "notify", fake_notify), mock.patch.object(ha, "set_state", lambda *a, **k: None),
                        mock.patch.object(ha, "fire_event", lambda *a, **k: None)]
        for p in self.patches:
            p.start()
        self.runner = Runner(self.cfg, self.store)

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def cycle(self, hours):
        run = run_all(self.cfg, self.store, lambda url: self.pages["html"], NOW + timedelta(hours=hours), pause=0)
        self.runner.publish(run)
        return run

    def test_hourly_times(self):
        self.assertEqual(len(self.cfg.run_times), 24)
        self.assertEqual(self.cfg.run_times[:3], ["00:00", "01:00", "02:00"])
        self.assertEqual(load_settings({"run_every_hours": 6, "searches": []}).run_times, ["00:00", "06:00", "12:00", "18:00"])
        self.assertEqual(load_settings({"run_every_hours": 0, "run_times": ["09:15"], "searches": []}).run_times, ["09:15"])

    def test_notifies_only_once_per_listing(self):
        self.cycle(0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("1 oferta noua", self.sent[0][1])
        self.assertEqual(self.sent[0][4], "car_deals")
        self.cycle(1)
        self.cycle(2)
        self.assertEqual(len(self.sent), 1)                       # aceleasi anunturi: nicio notificare noua

    def test_new_listing_triggers_second_notification(self):
        self.cycle(0)
        self.pages["html"] = autovit_html([
            autovit_node(1, "BYD Dolphin 156 CP", 19500, 2025, 3200, 1),
            autovit_node(2, "Peugeot e-208 GT", 17900, 2024, 8000, 0.1),
        ])
        self.cycle(1)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("e-208", self.sent[1][2])
        self.assertNotIn("Dolphin", self.sent[1][2])              # doar ce e nou

    def test_price_drop_renotifies(self):
        self.cycle(0)
        self.pages["html"] = autovit_html([autovit_node(1, "BYD Dolphin 156 CP", 18200, 2025, 3200, 1)])
        self.cycle(1)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("pret scazut", self.sent[1][2])

    def test_failed_send_is_retried_next_hour(self):
        self.ok = False
        self.cycle(0)
        self.ok = True
        self.cycle(1)
        self.assertEqual(len(self.sent), 2)                       # prima a esuat, deci nu a fost marcata

    def test_no_notification_when_nothing_matches(self):
        self.pages["html"] = autovit_html([autovit_node(9, "Tesla Model 3", 40000, 2025, 100, 1)])
        self.cycle(0)
        self.assertEqual(self.sent, [])

    def test_all_mode_repeats(self):
        self.cfg.notify_only_new = False
        self.cycle(0)
        self.cycle(1)
        self.assertEqual(len(self.sent), 2)

    def test_notify_service_validation(self):
        from app.config import sanitize_ui
        self.assertEqual(sanitize_ui({"notify_service": " notify.mobile_app_pixel_8 "})["notify_service"], "notify.mobile_app_pixel_8")
        self.assertEqual(sanitize_ui({"notify_service": ""})["notify_service"], "")
        with self.assertRaises(ValueError):
            sanitize_ui({"notify_service": "light.turn_on"})
        self.assertEqual(sanitize_ui({"run_every_hours": "2"})["run_every_hours"], 2)
        with self.assertRaises(ValueError):
            sanitize_ui({"run_every_hours": "30"})


class SchedulerTests(unittest.TestCase):
    def test_slots(self):
        t = datetime(2026, 12, 12, 9, 30)
        self.assertEqual(past_slots(["08:00", "18:00"], t), {"2026-12-12 08:00"})
        self.assertEqual(due_slots(["08:00", "18:00"], t, set()), ["2026-12-12 08:00"])
        self.assertEqual(due_slots(["08:00", "18:00"], t, {"2026-12-12 08:00"}), [])
        self.assertEqual(due_slots(["08:00", "18:00"], datetime(2026, 12, 12, 18, 1), {"2026-12-12 08:00"}), ["2026-12-12 18:00"])

    def test_config_times(self):
        cfg = load_settings({"run_times": ["8:00", "25:00", "18:30", "bad"], "searches": []})
        self.assertEqual(cfg.run_times, ["08:00", "18:30"])


class PipelineTests(unittest.TestCase):
    def test_full_run_with_fake_fetch(self):
        cfg = load_settings({
            "searches": [{"name": "Autovit test", "url": "https://www.autovit.ro/autoturisme?x=1"}],
            "max_pages_per_search": 3,
        })
        pages = {
            "https://www.autovit.ro/autoturisme?x=1": autovit_html([
                autovit_node(1, "BYD Dolphin 156 CP", 19500, 2025, 3200, 1),
                autovit_node(2, "Tesla Model 3 Long Range", 24000, 2025, 9000, 1),   # peste buget
                autovit_node(3, "MG4 Luxury", 18500, 2025, 12000, 7),                 # prea vechi
            ]),
            "https://www.autovit.ro/autoturisme?x=1&page=2": autovit_html([
                autovit_node(4, "Peugeot e-208 GT", 17900, 2024, 8000, 2),
            ]),
            "https://www.autovit.ro/autoturisme?x=1&page=3": autovit_html([]),
        }
        calls = []

        def fake_fetch(url):
            calls.append(url)
            if url not in pages:
                raise fetch.FetchError("404")
            return pages[url]

        store = Store(":memory:")
        run = run_all(cfg, store, fake_fetch, NOW, pause=0)
        self.assertEqual(run["total_parsed"], 4)
        self.assertEqual(sorted(d["title"] for d in run["deals"]), ["BYD Dolphin 156 CP", "Peugeot e-208 GT"])
        self.assertEqual(run["new"], 2)
        self.assertTrue(any("peste buget" in k for k in run["rejected"]))
        title, msg = build_message(run, 5)
        self.assertIn("2 oferte", title)
        self.assertIn("BYD Dolphin", msg)

        run2 = run_all(cfg, store, fake_fetch, NOW + timedelta(hours=1), pause=0)
        self.assertEqual(run2["new"], 0)  # nimic nou a doua oara
        self.assertEqual(store.last_run()["passed"], 2)

    def test_fetch_error_is_reported_not_raised(self):
        cfg = load_settings({"searches": [{"name": "x", "url": "https://x.ro/a"}]})

        def boom(url):
            raise fetch.FetchError("HTTP 403 (site-ul pare sa blocheze cererea automata)")

        run = run_all(cfg, Store(":memory:"), boom, NOW, pause=0)
        self.assertEqual(run["passed"], 0)
        self.assertIn("403", run["searches"][0]["error"])


class FetchTests(unittest.TestCase):
    def test_with_page(self):
        self.assertEqual(fetch.with_page("https://x.ro/a?q=1", 1), "https://x.ro/a?q=1")
        self.assertEqual(fetch.with_page("https://x.ro/a?q=1&page=2", 3), "https://x.ro/a?q=1&page=3")


if __name__ == "__main__":
    unittest.main()
