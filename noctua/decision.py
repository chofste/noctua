"""Reine Entscheidungslogik (ohne Seiteneffekte → gut testbar)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from .config import Config, DAY_NAMES
from .usage import WindowState, WeeklyState


def _parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def in_run_window(cfg: Config, now: datetime) -> bool:
    """Liegt 'now' im erlaubten (ggf. über Mitternacht reichenden) Zeitfenster?"""
    rw = cfg.run_window
    start, end = _parse_hhmm(rw.start), _parse_hhmm(rw.end)
    t = now.time()
    if start <= end:
        in_time = start <= t < end
        day = now
    else:
        # über Nacht: 23:00–07:00 → Tag des "start" zählt für die Tagesprüfung
        in_time = t >= start or t < end
        day = now if t >= start else now - timedelta(days=1)
    if not in_time:
        return False
    return DAY_NAMES[day.weekday()] in rw.days


@dataclass
class Decision:
    go: bool
    reason: str
    # verbleibende Spielräume für die Lauf-Schleife (USD):
    window_room_usd: float = 0.0   # bis max_fill_before_run im 5h-Fenster
    weekly_room_usd: float = 0.0   # bis weekly.reserve_fraction
    seconds_to_reset: float = 0.0


def evaluate(cfg: Config, now: datetime, win: WindowState, week: WeeklyState,
             master_pause: bool) -> Decision:
    if master_pause:
        return Decision(False, "Master-Pause aktiv")

    if not in_run_window(cfg, now):
        return Decision(False, "außerhalb des erlaubten Zeitfensters")

    # Wochenreserve schützen – wichtigster Schutz, damit Claude nutzbar bleibt.
    weekly_cap = cfg.weekly.budget_usd * cfg.weekly.reserve_fraction
    weekly_room = weekly_cap - week.cost_usd
    if weekly_room <= 0:
        return Decision(False,
                        f"Wochenreserve geschützt ({week.fill:.0%} verbraucht, "
                        f"Limit {cfg.weekly.reserve_fraction:.0%})")

    w = cfg.window
    if w.require_active and not win.active:
        return Decision(False, "kein aktives 5h-Fenster (kein Restkontingent zu nutzen)")

    if win.active:
        if win.fill >= w.max_fill_before_run:
            return Decision(False,
                            f"5h-Fenster bereits zu voll ({win.fill:.0%} ≥ "
                            f"{w.max_fill_before_run:.0%})")
        if win.reset_in_minutes is not None and win.reset_in_minutes > w.lead_minutes:
            return Decision(False,
                            f"Reset noch nicht nah genug "
                            f"({win.reset_in_minutes:.0f} min > {w.lead_minutes} min)")

    # Spielraum im Fenster bis zur Füllgrenze:
    window_cap = w.budget_usd * w.max_fill_before_run
    window_room = max(0.0, window_cap - win.cost_usd)
    # zusätzlich durch das harte Pro-Fenster-Limit gedeckelt:
    window_room = min(window_room, cfg.limits.max_usd_per_window)

    secs_to_reset = (win.reset_in_minutes or 0) * 60 if win.active else 0.0

    return Decision(
        go=True,
        reason="bereit: Restkontingent vor Reset nutzbar",
        window_room_usd=window_room,
        weekly_room_usd=weekly_room,
        seconds_to_reset=secs_to_reset,
    )
