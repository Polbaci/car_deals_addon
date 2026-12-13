"""Client mic pentru API-ul Home Assistant (prin Supervisor). Erorile sunt doar logate, nu opresc add-on-ul."""
from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request

log = logging.getLogger("ha")
BASE = os.environ.get("HA_API", "http://supervisor/core/api")


def _request(method: str, path: str, body=None):
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    if not token:
        log.debug("Fara SUPERVISOR_TOKEN (rulare locala): sar peste %s %s", method, path)
        return None
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}
    except (urllib.error.URLError, OSError, ValueError) as err:
        log.warning("HA API %s %s: %s", method, path, err)
        return None


def get_timezone() -> str | None:
    cfg = _request("GET", "/config")
    return cfg.get("time_zone") if isinstance(cfg, dict) else None


def set_state(entity_id: str, state, attributes: dict) -> None:
    _request("POST", f"/states/{entity_id}", {"state": state, "attributes": attributes})


def fire_event(name: str, data: dict) -> None:
    _request("POST", f"/events/{name}", data)


def notify(service: str, title: str, message: str, url: str | None = None, tag: str | None = None) -> bool:
    domain, _, name = service.partition(".")
    if domain != "notify" or not name:
        log.warning("notify_service invalid ('%s'): foloseste forma notify.mobile_app_telefonul_tau", service)
        return False
    extra: dict = {}
    if url:
        extra.update({"url": url, "clickAction": url})
    if tag:
        extra["tag"] = tag  # o notificare noua o inlocuieste pe cea veche cu acelasi tag, nu se aduna
    data: dict = {"title": title, "message": message}
    if extra:
        data["data"] = extra
    return _request("POST", f"/services/notify/{name}", data) is not None
