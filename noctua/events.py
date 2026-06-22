"""Strukturierte JSON-Events (eine Zeile pro Ereignis) für Loki/Grafana."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def log_event(cfg, event: str, **fields: Any) -> None:
    """Schreibt ein JSON-Event als Zeile in paths.events_file (best effort)."""
    rec: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
    }
    rec.update({k: v for k, v in fields.items() if v is not None})
    try:
        p = Path(os.path.expanduser(cfg.paths.events_file))
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass
