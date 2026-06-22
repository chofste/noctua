"""Prometheus-Exporter für Noctua.

`noctua metrics-serve` startet einen kleinen HTTP-Server (Default 127.0.0.1:9777),
der unter /metrics aktuelle Kennzahlen im Prometheus-Format liefert. Werte werden
live aus den ~/.claude-Logs (gecacht) + dem State-File berechnet.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import decision, state, usage
from .config import Config

_cache: dict = {"ts": 0.0, "win": None, "week": None}


def _snapshot(cfg: Config):
    age = time.monotonic() - _cache["ts"]
    if _cache["win"] is None or age > cfg.metrics.cache_seconds:
        now = datetime.now(timezone.utc)
        win, week = usage.snapshot(cfg.paths.claude_logs, now, cfg.window.hours,
                                   cfg.window.budget_usd, cfg.weekly.budget_usd)
        _cache.update(ts=time.monotonic(), win=win, week=week)
    return _cache["win"], _cache["week"]


def _ts_seconds(iso: str | None) -> float:
    if not iso:
        return 0.0
    try:
        return datetime.fromisoformat(iso).timestamp()
    except ValueError:
        return 0.0


def render(cfg: Config) -> str:
    now = datetime.now(timezone.utc)
    win, week = _snapshot(cfg)
    st = state.load(cfg)
    out: list[str] = []

    def metric(name, value, help_, mtype="gauge", labels=""):
        out.append(f"# HELP {name} {help_}")
        out.append(f"# TYPE {name} {mtype}")
        lbl = f"{{{labels}}}" if labels else ""
        out.append(f"{name}{lbl} {value}")

    metric("noctua_up", 1, "Exporter ist erreichbar")
    metric("noctua_in_run_window", int(decision.in_run_window(cfg, now)),
           "1 = aktuelle Zeit liegt im erlaubten Lauf-Zeitfenster")

    metric("noctua_window_active", int(win.active), "1 = ein 5h-Fenster ist aktiv")
    metric("noctua_window_fill_ratio", round(win.fill, 5),
           "Füllgrad des aktuellen 5h-Fensters (0..1)")
    metric("noctua_window_cost_usd", round(win.cost_usd, 4),
           "Geschätzter Verbrauch im aktuellen 5h-Fenster (USD)")
    metric("noctua_window_budget_usd", cfg.window.budget_usd, "Budget je 5h-Fenster (USD)")
    reset_secs = (win.reset_in_minutes or 0) * 60 if win.active else 0
    metric("noctua_window_reset_seconds", round(reset_secs),
           "Sekunden bis zum Reset des aktuellen Fensters (0 wenn inaktiv)")

    metric("noctua_weekly_fill_ratio", round(week.fill, 5),
           "Füllgrad der rollenden 7-Tage-Woche (0..1)")
    metric("noctua_weekly_cost_usd", round(week.cost_usd, 4),
           "Geschätzter 7-Tage-Verbrauch (USD)")
    metric("noctua_weekly_budget_usd", cfg.weekly.budget_usd, "Wochenbudget (USD)")
    metric("noctua_weekly_reserve_ratio", cfg.weekly.reserve_fraction,
           "Anteil der Woche, bis zu dem autonome Läufe erlaubt sind")

    metric("noctua_last_tick_timestamp_seconds", round(_ts_seconds(st.get("last_tick_ts"))),
           "Unix-Zeit des letzten Ticks")
    metric("noctua_last_run_timestamp_seconds", round(_ts_seconds(st.get("last_run_ts"))),
           "Unix-Zeit des letzten Laufs")
    metric("noctua_last_run_cost_usd", round(st.get("last_run_cost_usd", 0.0), 4),
           "Kosten des letzten Laufs (USD)")

    metric("noctua_run_cost_usd_total", round(st.get("cost_usd_total", 0.0), 4),
           "Summe aller Lauf-Kosten (USD)", mtype="counter")
    metric("noctua_run_duration_minutes_total", round(st.get("duration_min_total", 0.0), 2),
           "Summe aller Lauf-Dauern (Minuten)", mtype="counter")

    runs = st.get("runs_total", {})
    out.append("# HELP noctua_runs_total Anzahl Läufe nach Ergebnis")
    out.append("# TYPE noctua_runs_total counter")
    if runs:
        for outcome, count in sorted(runs.items()):
            safe = outcome.replace('"', "").replace("\\", "")
            out.append(f'noctua_runs_total{{outcome="{safe}"}} {count}')
    else:
        out.append('noctua_runs_total{outcome="none"} 0')

    return "\n".join(out) + "\n"


class _Handler(BaseHTTPRequestHandler):
    cfg: Config

    def do_GET(self):  # noqa: N802
        if self.path.rstrip("/") in ("/metrics", ""):
            body = render(self.cfg).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):  # Zugriffe nicht auf stderr spammen
        pass


def serve(cfg: Config) -> None:
    handler = type("Handler", (_Handler,), {"cfg": cfg})
    server = ThreadingHTTPServer((cfg.metrics.host, cfg.metrics.port), handler)
    print(f"noctua metrics-serve auf http://{cfg.metrics.host}:{cfg.metrics.port}/metrics")
    server.serve_forever()
