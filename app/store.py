"""Stocare SQLite: cand am vazut prima data fiecare anunt, istoric de pret, ce am notificat deja, ultimele rulari."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    key TEXT PRIMARY KEY, first_seen REAL NOT NULL, last_seen REAL NOT NULL,
    price REAL NOT NULL, price_prev REAL, notified_price REAL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, data TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(SCHEMA)
            cols = {r[1] for r in self._db.execute("PRAGMA table_info(listings)")}
            if "notified_price" not in cols:  # baze create de versiunile vechi
                self._db.execute("ALTER TABLE listings ADD COLUMN notified_price REAL")
                self._db.commit()

    def touch(self, key: str, price: float, now: float | None = None) -> tuple[float, float | None, bool]:
        """Inregistreaza un anunt vazut acum. Returneaza (first_seen, pret_anterior_daca_s-a_schimbat, e_nou)."""
        now = now or time.time()
        with self._lock, self._db:
            row = self._db.execute("SELECT first_seen, price, price_prev FROM listings WHERE key=?", (key,)).fetchone()
            if row is None:
                self._db.execute(
                    "INSERT INTO listings (key, first_seen, last_seen, price) VALUES (?,?,?,?)", (key, now, now, price)
                )
                return now, None, True
            first_seen, old_price, prev = row
            if price != old_price:
                prev = old_price
                self._db.execute("UPDATE listings SET last_seen=?, price=?, price_prev=? WHERE key=?", (now, price, prev, key))
            else:
                self._db.execute("UPDATE listings SET last_seen=? WHERE key=?", (now, key))
            return first_seen, prev, False

    def unnotified(self, items: list[tuple[str, float]]) -> set[str]:
        """Dintre (cheie, pret), cele despre care nu am notificat inca sau al caror pret a scazut dupa ultima notificare."""
        out: set[str] = set()
        with self._lock:
            for key, price in items:
                row = self._db.execute("SELECT notified_price FROM listings WHERE key=?", (key,)).fetchone()
                if row is None or row[0] is None or price < row[0]:
                    out.add(key)
        return out

    def mark_notified(self, items: list[tuple[str, float]]) -> None:
        with self._lock, self._db:
            for key, price in items:
                self._db.execute("UPDATE listings SET notified_price=? WHERE key=?", (price, key))

    def save_run(self, data: dict, keep: int = 30) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO runs (ts, data) VALUES (?, ?)", (time.time(), json.dumps(data)))
            self._db.execute("DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)", (keep,))

    def last_run(self) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT data FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return json.loads(row[0]) if row else None
