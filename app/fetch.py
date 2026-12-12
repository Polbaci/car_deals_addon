"""Descarcare pagini web (doar biblioteca standard)."""
from __future__ import annotations

import gzip
import urllib.error
import urllib.parse
import urllib.request
import zlib

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)


class FetchError(Exception):
    pass


def with_page(url: str, page: int) -> str:
    """Pune/inlocuieste parametrul ?page=N (toate site-urile auto folosesc acelasi nume)."""
    if page <= 1:
        return url
    parts = urllib.parse.urlsplit(url)
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k != "page"]
    query.append(("page", str(page)))
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))


def get(url: str, timeout: int = 30) -> str:
    if not url.startswith(("http://", "https://")):
        raise FetchError(f"URL invalid: {url}")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            enc = (resp.headers.get("Content-Encoding") or "").lower()
            charset = resp.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as err:
        hint = " (site-ul pare sa blocheze cererea automata)" if err.code in (403, 429) else ""
        raise FetchError(f"HTTP {err.code}{hint}: {url}") from err
    except (urllib.error.URLError, OSError) as err:
        raise FetchError(f"Eroare retea: {err}") from err
    if enc == "gzip":
        raw = gzip.decompress(raw)
    elif enc == "deflate":
        raw = zlib.decompress(raw)
    return raw.decode(charset, errors="replace")
