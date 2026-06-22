"""Optionale Benachrichtigung (ntfy). E-Mail kann hier ergänzt werden."""
from __future__ import annotations

import logging

import requests

from .config import Config

log = logging.getLogger("noctua")


def notify(cfg: Config, title: str, body: str) -> None:
    if not cfg.notify.enabled or cfg.notify.kind == "none":
        return
    try:
        if cfg.notify.kind == "ntfy" and cfg.notify.ntfy_url:
            requests.post(cfg.notify.ntfy_url, data=body.encode("utf-8"),
                          headers={"Title": title}, timeout=15)
    except Exception as e:  # Benachrichtigung darf nie den Lauf beeinflussen
        log.warning("Benachrichtigung fehlgeschlagen: %s", e)
