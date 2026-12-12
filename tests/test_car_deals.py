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
