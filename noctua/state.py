"""Persistenter Zustand für Metriken (Zähler überleben Neustarts)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_DEFAULT: dict[str, Any] = {
    "runs_total": {},          # {outcome: count}
    "cost_usd_total": 0.0,
    "duration_min_total": 0.0,
    "last_run_ts": None,       # ISO
    "last_run_cost_usd": 0.0,
    "last_run_project": "",
    "last_run_outcome": "",
    "last_tick_ts": None,      # ISO
    "last_decision": "",
}


def _path(cfg) -> Path:
    return Path(os.path.expanduser(cfg.paths.state_file))


def load(cfg) -> dict[str, Any]:
    p = _path(cfg)
    data = dict(_DEFAULT)
    if p.exists():
        try:
            data.update(json.loads(p.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    data.setdefault("runs_total", {})
    return data


def save(cfg, data: dict[str, Any]) -> None:
    p = _path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(p)


def record_tick(cfg, decision: str) -> None:
    data = load(cfg)
    data["last_tick_ts"] = datetime.now(timezone.utc).isoformat()
    data["last_decision"] = decision
    save(cfg, data)


def record_run(cfg, *, project: str, outcome: str, cost_usd: float,
               duration_min: float) -> None:
    data = load(cfg)
    data["runs_total"][outcome] = data["runs_total"].get(outcome, 0) + 1
    data["cost_usd_total"] = round(data.get("cost_usd_total", 0.0) + cost_usd, 6)
    data["duration_min_total"] = round(
        data.get("duration_min_total", 0.0) + duration_min, 3)
    data["last_run_ts"] = datetime.now(timezone.utc).isoformat()
    data["last_run_cost_usd"] = round(cost_usd, 6)
    data["last_run_project"] = project
    data["last_run_outcome"] = outcome
    save(cfg, data)
