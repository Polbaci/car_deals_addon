"""Server HTTP mic pentru interfata web (ingress): rezultate, "ruleaza acum", "testeaza un link"."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import fetch
from .sites import parse_listings

log = logging.getLogger("server")
_WEB_DIR = os.path.join(os.path.dirname(__file__), "web")


def make_handler(runner, store, settings):
    with open(os.path.join(_WEB_DIR, "index.html"), "rb") as fh:
        index_html = fh.read()

    class Handler(BaseHTTPRequestHandler):
        server_version = "CarDeals/0.1"

        def log_message(self, fmt, *args):
            log.debug("%s - %s", self.address_string(), fmt % args)

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def _path(self) -> str:
            return re.sub(r"/+", "/", urlparse(self.path).path).rstrip("/") or "/"

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length or length > 100_000:
                return {}
            try:
                return json.loads(self.rfile.read(length))
            except ValueError:
                return {}

        def do_GET(self):
            path = self._path()
            if path in ("/", "/index.html"):
                self._send(200, index_html, "text/html; charset=utf-8")
            elif path == "/api/health":
                self._json({"ok": True})
            elif path == "/api/results":
                self._json(
                    {
                        "run": store.last_run(),
                        "running": runner.running,
                        "error": runner.last_error,
                        "config": {
                            "run_times": settings.run_times,
                            "max_price_eur": settings.max_price_eur,
                            "min_range_km": settings.min_range_km,
                            "min_year": settings.min_year,
                            "max_listing_age_days": settings.max_listing_age_days,
                            "searches": [s.name for s in settings.searches],
                        },
                    }
                )
            else:
                self._json({"error": "negasit"}, 404)

        def do_POST(self):
            path = self._path()
            if path == "/api/run":
                if runner.running:
                    self._json({"started": False, "message": "O cautare este deja in curs."})
                    return
                threading.Thread(target=runner.run, args=("manual",), daemon=True).start()
                self._json({"started": True})
            elif path == "/api/debug":
                url = str(self._body().get("url") or "").strip()
                if not url.startswith(("http://", "https://")):
                    self._json({"error": "Lipeste un link complet (http/https)."}, 400)
                    return
                try:
                    html = fetch.get(url)
                except fetch.FetchError as err:
                    self._json({"error": str(err)}, 502)
                    return
                items, diag = parse_listings(html, url)
                debug_dir = os.path.join(settings.data_dir, "debug")
                os.makedirs(debug_dir, exist_ok=True)
                with open(os.path.join(debug_dir, "last.html"), "w", encoding="utf-8") as fh:
                    fh.write(html)
                self._json(
                    {
                        **diag,
                        "saved_to": "/data/debug/last.html",
                        "sample": [
                            {"title": i.title, "price": i.price, "currency": i.currency, "year": i.year, "km": i.km,
                             "created_at": i.created_at.isoformat() if i.created_at else None, "url": i.url}
                            for i in items[:8]
                        ],
                    }
                )
            else:
                self._json({"error": "negasit"}, 404)

    return Handler


def serve(runner, store, settings) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("0.0.0.0", settings.port), make_handler(runner, store, settings))
    log.info("Interfata web pe portul %d", settings.port)
    return httpd
