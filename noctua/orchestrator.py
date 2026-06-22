"""Tick-Logik: prüfen, entscheiden, Projekte abarbeiten, Status zurückschreiben."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from . import decision, events, selector, state, usage
from .config import Config
from .models import Project, RunResult
from .notify import notify
from .projects_fs import PathError, ensure_dir, resolve_project_dir
from .runner import run_claude

log = logging.getLogger("noctua")


class _Lock:
    """Einfacher Datei-Lock (flock), verhindert parallele Läufe."""
    def __init__(self, path: str):
        self.path = os.path.expanduser(path)
        self.fh = None

    def __enter__(self):
        import fcntl
        self.fh = open(self.path, "w")
        try:
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.fh.close()
            self.fh = None
            return None
        self.fh.write(str(os.getpid()))
        self.fh.flush()
        return self

    def __exit__(self, *a):
        if self.fh:
            import fcntl
            fcntl.flock(self.fh, fcntl.LOCK_UN)
            self.fh.close()


def setup_logging(cfg: Config) -> None:
    log_path = Path(os.path.expanduser(cfg.paths.log_file))
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(log_path), logging.StreamHandler()],
    )


def _snapshot(cfg: Config, now: datetime):
    return usage.snapshot(cfg.paths.claude_logs, now, cfg.window.hours,
                          cfg.window.budget_usd, cfg.weekly.budget_usd)


def sync_project_dirs(cfg: Config, projects: list[Project]) -> list[tuple[Project, str, str]]:
    """Stellt sicher, dass die in Notion definierten Projekt-Ordner (sicher im
    Jail unter projects.root) auf dem Server existieren. Gibt (Projekt, Pfad,
    Status) je Eintrag zurück. Setzt p.repo_path auf den aufgelösten Pfad."""
    out: list[tuple[Project, str, str]] = []
    for p in projects:
        if not p.repo_path:
            continue
        try:
            real = resolve_project_dir(p.repo_path, cfg.projects.root,
                                       cfg.projects.allow_outside_root)
        except PathError as e:
            out.append((p, p.repo_path, f"ABGELEHNT: {e}"))
            continue
        if real is None:
            continue
        p.repo_path = str(real)
        status = "ok"
        if cfg.projects.auto_create:
            need_git = ((p.autonomy or cfg.defaults.autonomy) in ("branch", "full")
                        and cfg.projects.git_init)
            try:
                created = ensure_dir(real, git_init=need_git)
                status = "neu erstellt" if created else "ok"
            except OSError as e:
                status = f"FEHLER: {e}"
        out.append((p, str(real), status))
    return out


def _per_run_cap_usd(p: Project, cfg: Config) -> float:
    """Pro-Lauf-Obergrenze in USD (Projektwert in EUR → USD)."""
    eur = p.max_usd if p.max_usd else None
    project_usd = (eur / cfg.claude.usd_to_eur) if eur else cfg.limits.max_usd_per_run
    return min(project_usd, cfg.limits.max_usd_per_run)


def run_tick(cfg: Config, *, dry_run: bool = False, force: bool = False) -> None:
    from .notion import Notion  # lazy: braucht NOTION_TOKEN

    if not cfg.notion.token or cfg.notion.token in ("PLEASE_SET_ME", ""):
        log.warning("NOTION_TOKEN nicht gesetzt – Tick übersprungen. "
                    "Trage den Token der Notion-Integration in .env ein.")
        return

    with _Lock(cfg.paths.lockfile) as lock:
        if lock is None:
            log.info("Ein anderer Noctua-Lauf läuft bereits – überspringe.")
            return
        nt = Notion(cfg.notion)
        now = datetime.now(timezone.utc)
        try:
            ctrl = nt.control()
        except RuntimeError as e:
            log.warning("Notion nicht lesbar (Bereich mit Integration geteilt? "
                        "DB-IDs korrekt?) – Tick übersprungen. Details: %s", e)
            return
        win, week = _snapshot(cfg, now)
        master_pause = ctrl["master_pause"] and not force
        dec = decision.evaluate(cfg, now, win, week, master_pause)

        log.info("Fenster aktiv=%s fill=%.0f%% reset_in=%s | Woche fill=%.0f%% | %s",
                 win.active, win.fill * 100,
                 f"{win.reset_in_minutes:.0f}min" if win.reset_in_minutes else "-",
                 week.fill * 100, dec.reason)

        if not dry_run:
            state.record_tick(cfg, dec.reason)
            events.log_event(cfg, "tick", decision=dec.reason, go=dec.go,
                             window_fill=round(win.fill, 4), weekly_fill=round(week.fill, 4),
                             window_active=win.active)
        if ctrl["page_id"] and not dry_run:
            nt.update_control(ctrl["page_id"], last_tick=now, decision=dec.reason,
                              reset_at=win.reset_at, window_fill=win.fill,
                              weekly_fill=week.fill, running=False)

        # Ordner-Sync läuft bei JEDEM Tick (auch außerhalb des Zeitfensters),
        # damit in Notion definierte Projekt-Ordner zeitnah auf dem Server liegen.
        all_projects = nt.projects()
        for p, path, status in sync_project_dirs(cfg, all_projects):
            log.info("Ordner-Sync: %s → %s [%s]", p.name, path, status)

        if not dec.go:
            return

        projects = selector.order(all_projects)
        if not projects:
            log.info("Keine berechtigten Projekte (Auto-Run an, nicht pausiert).")
            return

        if dry_run:
            log.info("DRY-RUN. Würde abarbeiten (Reihenfolge):")
            for p in projects:
                log.info("  - %s [%s/%s] next=%r",
                         p.name, p.priority or "-", p.autonomy or cfg.defaults.autonomy,
                         p.next_task[:60])
            return

        _execute(cfg, nt, ctrl, projects, dec)


def _run_one_project(cfg, nt, ctrl, p: Project, *, trigger: str) -> RunResult | None:
    """Führt EIN Projekt aus, schreibt Ergebnis nach Notion + State/Events zurück."""
    now = datetime.now(timezone.utc)
    autonomy = p.autonomy or cfg.defaults.autonomy
    log.info("→ Starte Projekt %r (Autonomie=%s, Modell=%s, Trigger=%s)",
             p.name, autonomy, p.model or cfg.defaults.model, trigger)
    events.log_event(cfg, "run_start", project=p.name, autonomy=autonomy, trigger=trigger)
    if ctrl["page_id"]:
        win, week = _snapshot(cfg, now)
        nt.update_control(ctrl["page_id"], last_tick=now, decision=f"läuft: {p.name}",
                          reset_at=win.reset_at, window_fill=win.fill,
                          weekly_fill=week.fill, running=True)

    try:
        context = nt.page_text(p.page_id)
    except Exception as e:
        log.warning("Kontext konnte nicht geladen werden: %s", e)
        context = ""

    try:
        result = run_claude(p, context, cfg)
    except Exception as e:
        log.exception("Lauf fehlgeschlagen: %s", e)
        events.log_event(cfg, "run_error", project=p.name, error=str(e))
        return None

    cap = _per_run_cap_usd(p, cfg)
    if result.outcome == "Erfolg" and result.cost_usd > cap:
        result.outcome = "Budget erreicht"

    try:
        nt.create_run(project=p, when=now, result=result, usd_to_eur=cfg.claude.usd_to_eur)
        new_status = "Warten auf Review" if (result.ok and autonomy in ("branch", "full")) else None
        nt.update_project_after_run(p, now=now, new_status=new_status)
        if p.notion_doc and result.text:
            nt.append_doc(p.page_id,
                          f"🦉 Noctua-Lauf {now.strftime('%Y-%m-%d %H:%M UTC')} "
                          f"({autonomy})", result.text)
    except Exception as e:
        log.exception("Zurückschreiben nach Notion fehlgeschlagen: %s", e)

    state.record_run(cfg, project=p.name, outcome=result.outcome,
                     cost_usd=result.cost_usd, duration_min=result.duration_min)
    events.log_event(cfg, "run_done", project=p.name, outcome=result.outcome,
                     cost_usd=round(result.cost_usd, 6), cost_eur=round(result.cost_usd*cfg.claude.usd_to_eur, 4),
                     duration_min=round(result.duration_min, 2), branch=result.branch,
                     trigger=trigger)
    log.info("✓ %s – %s, %.2f USD, %.1f min",
             p.name, result.outcome, result.cost_usd, result.duration_min)
    return result


def _execute(cfg, nt, ctrl, projects, dec) -> None:
    spent_usd = 0.0
    runs_done = 0
    activity: list[str] = []

    for p in projects:
        now = datetime.now(timezone.utc)

        # Kill-Switch & Tore bei jeder Iteration neu prüfen (Zeit/Budget verbrauchen sich).
        if nt.control().get("master_pause"):
            log.info("Master-Pause während des Laufs gesetzt – stoppe.")
            break
        win, week = _snapshot(cfg, now)
        d = decision.evaluate(cfg, now, win, week, master_pause=False)
        if not d.go:
            log.info("Stoppe Schleife: %s", d.reason)
            break
        if runs_done >= cfg.limits.max_runs_per_window:
            log.info("max_runs_per_window erreicht (%d).", cfg.limits.max_runs_per_window)
            break
        if spent_usd >= cfg.limits.max_usd_per_window:
            log.info("max_usd_per_window erreicht (%.2f USD).", spent_usd)
            break

        result = _run_one_project(cfg, nt, ctrl, p, trigger="auto")
        if result is None:
            continue
        spent_usd += result.cost_usd
        runs_done += 1
        activity.append(f"{p.name}: {result.outcome} "
                        f"({result.cost_usd*cfg.claude.usd_to_eur:.2f} €, "
                        f"{result.duration_min:.0f} min"
                        f"{', '+result.branch if result.branch else ''})")

    # Abschluss-Status.
    now = datetime.now(timezone.utc)
    win, week = _snapshot(cfg, now)
    summary = (f"{runs_done} Lauf/Läufe, {spent_usd*cfg.claude.usd_to_eur:.2f} € gesamt"
               if runs_done else "keine Läufe ausgeführt")
    if ctrl["page_id"]:
        nt.update_control(ctrl["page_id"], last_tick=now,
                          decision=f"fertig: {summary}", reset_at=win.reset_at,
                          window_fill=win.fill, weekly_fill=week.fill, running=False,
                          note="\n".join(activity)[:1900])
    log.info("Tick fertig: %s", summary)

    if activity or not cfg.notify.only_on_activity:
        notify(cfg, f"Noctua: {summary}", "\n".join(activity) or "Keine Aktivität.")


def run_now(cfg: Config, *, project_names: list[str] | None = None,
            from_notion: bool = False) -> int:
    """Manueller Lauf – ignoriert Zeit-/Budget-Tore, respektiert aber Master-Pause.

    Auslösbar direkt aus Notion (Checkbox „Jetzt ausfuehren" je Projekt bzw.
    „Jetzt laufen" in der Steuerung) oder per CLI mit --project.
    Gibt die Anzahl gestarteter Läufe zurück.
    """
    from .notion import Notion

    if not cfg.notion.token or cfg.notion.token in ("PLEASE_SET_ME", ""):
        log.warning("NOTION_TOKEN nicht gesetzt – manueller Lauf nicht möglich.")
        return 0

    with _Lock(cfg.paths.lockfile) as lock:
        if lock is None:
            log.info("Ein anderer Noctua-Lauf läuft bereits – überspringe manuellen Lauf.")
            return 0
        nt = Notion(cfg.notion)
        try:
            ctrl = nt.control()
        except RuntimeError as e:
            log.warning("Notion nicht lesbar: %s", e)
            return 0
        if ctrl.get("master_pause"):
            log.info("Master-Pause aktiv – manueller Lauf wird nicht gestartet.")
            return 0

        all_projects = nt.projects()
        for p, path, status in sync_project_dirs(cfg, all_projects):
            log.info("Ordner-Sync: %s → %s [%s]", p.name, path, status)

        targets: list[Project] = []
        clear_global = False
        if project_names:
            want = {n.strip().lower() for n in project_names}
            targets = [p for p in all_projects
                       if p.name.lower() in want or any(w in p.name.lower() for w in want)]
            missing = want - {p.name.lower() for p in targets}
            for m in missing:
                log.warning("Projekt nicht gefunden: %r", m)
        if from_notion:
            targets += [p for p in all_projects if p.run_now and p not in targets]
            if ctrl.get("run_all_now"):
                clear_global = True
                ordered = selector.order(all_projects)
                if ordered and ordered[0] not in targets:
                    targets.append(ordered[0])

        if not targets:
            log.info("Kein manuell ausgelöstes Projekt gefunden.")
            return 0

        started = 0
        for p in targets:
            _run_one_project(cfg, nt, ctrl, p, trigger="manual")
            started += 1
            try:
                if p.run_now:
                    nt.clear_checkbox(p.page_id, "Jetzt ausfuehren")
            except Exception as e:
                log.warning("Konnte 'Jetzt ausfuehren' nicht zuruecksetzen: %s", e)

        if clear_global and ctrl.get("page_id"):
            try:
                nt.clear_checkbox(ctrl["page_id"], "Jetzt laufen")
            except Exception as e:
                log.warning("Konnte 'Jetzt laufen' nicht zuruecksetzen: %s", e)

        now = datetime.now(timezone.utc)
        win, week = _snapshot(cfg, now)
        if ctrl.get("page_id"):
            nt.update_control(ctrl["page_id"], last_tick=now,
                              decision=f"manueller Lauf: {started} Projekt(e)",
                              reset_at=win.reset_at, window_fill=win.fill,
                              weekly_fill=week.fill, running=False)
        log.info("Manueller Lauf fertig: %d Projekt(e).", started)
        return started
