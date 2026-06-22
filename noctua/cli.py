"""Kommandozeile: tick | dry-run | status | doctor."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from datetime import datetime, timezone

from . import __version__, config, decision, usage


def _default_config() -> str:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.environ.get("NOCTUA_CONFIG", os.path.join(here, "config.yaml"))


def _fmt_usd(cfg, usd: float) -> str:
    return f"{usd:.2f} USD ({usd*cfg.claude.usd_to_eur:.2f} €)"


def cmd_status(cfg, args) -> int:
    now = datetime.now(timezone.utc)
    win, week = usage.snapshot(cfg.paths.claude_logs, now, cfg.window.hours,
                               cfg.window.budget_usd, cfg.weekly.budget_usd)
    print(f"Noctua {__version__} – Status @ {now.isoformat(timespec='seconds')}")
    print(f"  Zeitfenster erlaubt:  {decision.in_run_window(cfg, now)} "
          f"({cfg.run_window.start}–{cfg.run_window.end})")
    print("  5h-Fenster:")
    print(f"    aktiv:    {win.active}")
    if win.reset_at:
        print(f"    Reset um: {win.reset_at.isoformat(timespec='minutes')}"
              + (f"  (in {win.reset_in_minutes:.0f} min)" if win.reset_in_minutes else ""))
    print(f"    Verbrauch:{_fmt_usd(cfg, win.cost_usd)}  von {_fmt_usd(cfg, cfg.window.budget_usd)}"
          f"  → {win.fill:.0%}")
    print("  Woche (rollend 7 Tage):")
    print(f"    Verbrauch:{_fmt_usd(cfg, week.cost_usd)}  von {_fmt_usd(cfg, cfg.weekly.budget_usd)}"
          f"  → {week.fill:.0%}  (Reserve-Limit {cfg.weekly.reserve_fraction:.0%})")

    master_pause = False
    if cfg.notion.token:
        try:
            from .notion import Notion
            master_pause = Notion(cfg.notion).control().get("master_pause", False)
        except Exception as e:
            print(f"  (Notion-Steuerung nicht lesbar: {e})")
    dec = decision.evaluate(cfg, now, win, week, master_pause)
    print(f"\n  Entscheidung: {'LOS' if dec.go else 'WARTEN'} – {dec.reason}")
    if dec.go:
        print(f"    Spielraum Fenster: {_fmt_usd(cfg, dec.window_room_usd)}")
        print(f"    Spielraum Woche:   {_fmt_usd(cfg, dec.weekly_room_usd)}")
    return 0


def cmd_tick(cfg, args) -> int:
    from .orchestrator import run_tick, setup_logging
    setup_logging(cfg)
    run_tick(cfg, dry_run=False, force=args.force)
    return 0


def cmd_dry_run(cfg, args) -> int:
    from .orchestrator import run_tick, setup_logging
    setup_logging(cfg)
    run_tick(cfg, dry_run=True, force=args.force)
    return 0


def cmd_sync(cfg, args) -> int:
    from .notion import Notion
    from .orchestrator import sync_project_dirs
    nt = Notion(cfg.notion)
    rows = sync_project_dirs(cfg, nt.projects())
    root = os.path.expanduser(cfg.projects.root)
    print(f"Projekt-Ordner (erlaubter Root: {root})")
    if not rows:
        print("  (keine Projekte mit gesetztem Repo-Pfad)")
        return 0
    rc = 0
    for p, path, status in rows:
        print(f"  [{status}] {p.name} → {path}")
        if status.startswith("ABGELEHNT") or status.startswith("FEHLER"):
            rc = 1
    return rc


def cmd_run_now(cfg, args) -> int:
    from .orchestrator import run_now, setup_logging
    setup_logging(cfg)
    started = run_now(cfg, project_names=args.project or None,
                      from_notion=args.from_notion or not args.project)
    print(f"{started} Lauf/Läufe gestartet.")
    return 0


def cmd_metrics(cfg, args) -> int:
    from . import metrics
    metrics.serve(cfg)
    return 0


def cmd_doctor(cfg, args) -> int:
    ok = True
    binp = shutil.which(cfg.claude.binary) or cfg.claude.binary
    have_claude = shutil.which(cfg.claude.binary) is not None
    print(f"claude-Binary:   {'OK' if have_claude else 'FEHLT'}  ({binp})")
    ok &= have_claude
    print(f"NOTION_TOKEN:    {'gesetzt' if cfg.notion.token else 'FEHLT'}")
    ok &= bool(cfg.notion.token)
    logs = os.path.expanduser(cfg.paths.claude_logs)
    print(f"Claude-Logs:     {'OK' if os.path.isdir(logs) else 'nicht gefunden'}  ({logs})")
    if cfg.notion.token:
        try:
            from .notion import Notion
            nt = Notion(cfg.notion)
            projs = nt.projects()
            ctrl = nt.control()
            print(f"Notion-Zugriff:  OK – {len(projs)} Projekt(e), "
                  f"Master-Pause={ctrl.get('master_pause')}")
        except Exception as e:
            print(f"Notion-Zugriff:  FEHLER – {e}")
            ok = False
    print("\n=>", "alles bereit" if ok else "es fehlt noch etwas (siehe oben)")
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="noctua", description="Autonome Nacht-Schicht für Claude Code")
    parser.add_argument("--config", default=_default_config(), help="Pfad zur config.yaml")
    parser.add_argument("--version", action="version", version=f"noctua {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    for name, fn, help_ in [
        ("tick", cmd_tick, "einen Tick ausführen (für cron/systemd)"),
        ("dry-run", cmd_dry_run, "prüfen & Plan zeigen, ohne auszuführen"),
        ("status", cmd_status, "aktuellen Verbrauch & Entscheidung zeigen"),
        ("sync", cmd_sync, "Projekt-Ordner aus Notion auf dem Server anlegen/prüfen"),
        ("doctor", cmd_doctor, "Setup prüfen"),
    ]:
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--force", action="store_true",
                        help="Master-Pause/Status-Tore ignorieren (nur tick/dry-run)")
        sp.set_defaults(fn=fn)

    # run-now: manueller Lauf (eigene Argumente)
    sp_run = sub.add_parser("run-now", help="ein Projekt sofort ausführen (Tore ignorieren)")
    sp_run.add_argument("--project", action="append", metavar="NAME",
                        help="Projektname (mehrfach möglich). Ohne Angabe: aus Notion-Triggern")
    sp_run.add_argument("--from-notion", action="store_true",
                        help="Projekte mit Checkbox 'Jetzt ausfuehren' / Steuerung 'Jetzt laufen'")
    sp_run.set_defaults(fn=cmd_run_now)

    # metrics-serve: Prometheus-Exporter
    sp_m = sub.add_parser("metrics-serve", help="Prometheus-/metrics-Exporter starten")
    sp_m.set_defaults(fn=cmd_metrics)

    args = parser.parse_args(argv)
    try:
        cfg = config.load(args.config)
    except FileNotFoundError:
        print(f"Konfiguration nicht gefunden: {args.config}\n"
              f"Kopiere config.example.yaml → config.yaml", file=sys.stderr)
        return 2
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    return args.fn(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
