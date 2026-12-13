"""Programare: ruleaza la orele din `run_times` (ora locala din Home Assistant). Orele pot fi schimbate din panou."""
from __future__ import annotations

import logging
import threading
from datetime import datetime

log = logging.getLogger("scheduler")


def slot_key(now: datetime, hhmm: str) -> str:
    return f"{now:%Y-%m-%d} {hhmm}"


def past_slots(run_times: list[str], now: datetime) -> set[str]:
    """Toate orele de azi care au trecut deja (la pornire sau la schimbarea orelor nu le rulam retroactiv)."""
    return {slot_key(now, t) for t in run_times if t <= f"{now:%H:%M}"}


def due_slots(run_times: list[str], now: datetime, done: set[str]) -> list[str]:
    return [slot_key(now, t) for t in run_times if t <= f"{now:%H:%M}" and slot_key(now, t) not in done]


class Scheduler:
    def __init__(self, get_times, run_fn, run_on_start: bool = False):
        """`get_times` este o functie care intoarce orele curente (ca schimbarile din panou sa se aplice imediat)."""
        self.get_times = get_times
        self.run_fn = run_fn
        self.run_on_start = run_on_start

    def run_forever(self, stop: threading.Event, clock=datetime.now) -> None:
        times = tuple(self.get_times())
        done = past_slots(list(times), clock())
        log.info("Programat zilnic la: %s", ", ".join(times))
        if self.run_on_start:
            self.run_fn("pornire")
        while not stop.is_set():
            now = clock()
            current = tuple(self.get_times())
            if current != times:
                times = current
                done |= past_slots(list(times), now)
                log.info("Ore noi de rulare: %s", ", ".join(times))
            due = due_slots(list(times), now, done)
            if due:
                done.update(due)
                self.run_fn("programat")
            if now.hour == 0 and now.minute == 0:  # curatam sloturile zilei trecute
                done = {k for k in done if k.startswith(f"{now:%Y-%m-%d}")}
            stop.wait(20)
