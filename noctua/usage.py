"""Verbrauchsschätzung aus den lokalen Claude-Code-Logs (~/.claude/projects).

Es gibt keine offizielle API für "verbleibende Credits". Wir parsen daher die
JSONL-Session-Logs (Ansatz wie das Community-Tool ccusage):

* Reset-Zeitpunkt des 5h-Fensters lässt sich aus den Timestamps EXAKT bestimmen.
* Das Volumen (USD-Äquivalent) ist eine kalibrierbare Schätzung über eine
  eingebaute Preis-Tabelle.

Gemessen wird in USD-Äquivalent, weil das über Modelle hinweg vergleichbar ist
und zu `total_cost_usd` aus `claude -p --output-format json` passt.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator

# Preise in USD pro 1 Mio. Tokens. Näherungswerte – bei Bedarf anpassen.
# Schlüssel: Teilstring des Modellnamens (erste Übereinstimmung gewinnt).
PRICING: list[tuple[str, dict[str, float]]] = [
    ("opus",   {"in": 15.0, "out": 75.0, "cache_write": 18.75, "cache_read": 1.50}),
    ("sonnet", {"in": 3.0,  "out": 15.0, "cache_write": 3.75,  "cache_read": 0.30}),
    ("haiku",  {"in": 0.80, "out": 4.0,  "cache_write": 1.00,  "cache_read": 0.08}),
]
DEFAULT_PRICE = {"in": 3.0, "out": 15.0, "cache_write": 3.75, "cache_read": 0.30}


@dataclass
class Entry:
    ts: datetime
    model: str
    input: int
    output: int
    cache_write: int
    cache_read: int
    cost_usd: float


def price_for(model: str) -> dict[str, float]:
    m = (model or "").lower()
    for key, price in PRICING:
        if key in m:
            return price
    return DEFAULT_PRICE


def entry_cost(model: str, usage: dict) -> float:
    p = price_for(model)
    return (
        usage.get("input_tokens", 0) * p["in"]
        + usage.get("output_tokens", 0) * p["out"]
        + usage.get("cache_creation_input_tokens", 0) * p["cache_write"]
        + usage.get("cache_read_input_tokens", 0) * p["cache_read"]
    ) / 1_000_000


def _parse_ts(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iter_entries(logs_dir: str | Path) -> Iterator[Entry]:
    """Liest alle *.jsonl unter logs_dir und liefert Assistant-Usage-Einträge.

    Dedupliziert über (message.id, requestId) wie ccusage, um doppelte Zeilen
    (Resume/Replay) nicht doppelt zu zählen.
    """
    root = Path(logs_dir).expanduser()
    if not root.exists():
        return
    seen: set[str] = set()
    for jsonl in sorted(root.rglob("*.jsonl")):
        try:
            lines = jsonl.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            msg = rec.get("message") or {}
            usage = msg.get("usage")
            if not usage:
                continue
            dedupe = f"{msg.get('id')}:{rec.get('requestId')}"
            if msg.get("id") and rec.get("requestId"):
                if dedupe in seen:
                    continue
                seen.add(dedupe)
            ts = _parse_ts(rec.get("timestamp", ""))
            if ts is None:
                continue
            model = msg.get("model", "") or rec.get("model", "")
            cost = rec.get("costUSD")
            if cost is None:
                cost = entry_cost(model, usage)
            yield Entry(
                ts=ts,
                model=model,
                input=usage.get("input_tokens", 0),
                output=usage.get("output_tokens", 0),
                cache_write=usage.get("cache_creation_input_tokens", 0),
                cache_read=usage.get("cache_read_input_tokens", 0),
                cost_usd=cost,
            )


@dataclass
class WindowState:
    active: bool
    start: datetime | None
    reset_at: datetime | None
    reset_in_minutes: float | None
    cost_usd: float
    fill: float            # cost / budget


@dataclass
class WeeklyState:
    cost_usd: float
    fill: float


def _floor_hour(dt: datetime) -> datetime:
    return dt.replace(minute=0, second=0, microsecond=0)


def active_window(
    entries: list[Entry], now: datetime, window_hours: float, budget_usd: float
) -> WindowState:
    """Bestimmt das aktuell aktive 5h-Fenster (Block-Logik wie ccusage).

    Ein Block beginnt beim ersten Eintrag (auf die Stunde abgerundet) und dauert
    window_hours. Ein neuer Block startet, sobald seit Blockbeginn window_hours
    vergangen sind ODER die Lücke zum letzten Eintrag >= window_hours ist.
    Aktiv ist das Fenster, wenn jetzt < reset_at und seit dem letzten Eintrag
    weniger als window_hours vergangen sind.
    """
    dur = timedelta(hours=window_hours)
    items = sorted(entries, key=lambda e: e.ts)
    if not items:
        return WindowState(False, None, None, None, 0.0, 0.0)

    block_start = _floor_hour(items[0].ts)
    block_cost = 0.0
    last_ts = items[0].ts
    for e in items:
        if (e.ts - block_start >= dur) or (e.ts - last_ts >= dur):
            block_start = _floor_hour(e.ts)
            block_cost = 0.0
        block_cost += e.cost_usd
        last_ts = e.ts

    reset_at = block_start + dur
    active = now < reset_at and (now - last_ts) < dur
    reset_in = (reset_at - now).total_seconds() / 60.0 if active else None
    fill = block_cost / budget_usd if budget_usd > 0 else 0.0
    return WindowState(active, block_start, reset_at, reset_in, block_cost, fill)


def weekly_usage(entries: Iterable[Entry], now: datetime, budget_usd: float) -> WeeklyState:
    cutoff = now - timedelta(days=7)
    cost = sum(e.cost_usd for e in entries if e.ts >= cutoff)
    fill = cost / budget_usd if budget_usd > 0 else 0.0
    return WeeklyState(cost, fill)


def snapshot(logs_dir, now, window_hours, window_budget, weekly_budget):
    entries = list(iter_entries(logs_dir))
    win = active_window(entries, now, window_hours, window_budget)
    week = weekly_usage(entries, now, weekly_budget)
    return win, week
