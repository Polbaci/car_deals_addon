from __future__ import annotations

import logging
import os
import signal
import threading
import time

from . import ha
from .config import load_settings
from .pipeline import Runner
from .scheduler import Scheduler
from .server import serve
from .store import Store


def main() -> None:
    settings = load_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log = logging.getLogger("main")

    tz = ha.get_timezone()
    if tz:  # programarea foloseste ora locala din Home Assistant
        os.environ["TZ"] = tz
        time.tzset()
        log.info("Fus orar: %s", tz)

    store = Store(os.path.join(settings.data_dir, "car_deals.db"))
    runner = Runner(settings, store)

    last = store.last_run()
    if last:  # dupa o repornire, senzorul din HA apare imediat cu ultimul raport (fara notificare noua)
        runner.publish(last, notify=False)
    if not settings.searches:
        log.warning("Nu ai nicio cautare configurata: adauga linkuri in optiunea 'searches'.")

    stop = threading.Event()
    scheduler = Scheduler(lambda: settings.run_times, runner.run, settings.run_on_start)
    threading.Thread(target=scheduler.run_forever, args=(stop,), name="scheduler", daemon=True).start()

    httpd = serve(runner, store, settings)

    def shutdown(*_):
        log.info("Opresc...")
        stop.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
