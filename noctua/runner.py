"""Führt einen einzelnen Claude-Code-Lauf für ein Projekt aus (headless)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import Config
from .models import Project, RunResult

READ_ONLY_TOOLS = "Read,Grep,Glob,WebSearch,WebFetch,TodoWrite"
BRANCH_TOOLS = "Read,Grep,Glob,WebSearch,WebFetch,TodoWrite,Edit,Write,Bash"

MODEL_ALIAS = {"opus": "opus", "sonnet": "sonnet", "haiku": "haiku", "default": ""}


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:40] or "projekt"


def build_prompt(p: Project, context: str, autonomy: str) -> str:
    head = (
        f"Du arbeitest autonom und unbeaufsichtigt (nachts) am Projekt "
        f"„{p.name}\". Niemand kann Rückfragen beantworten – triff vernünftige "
        f"Annahmen und dokumentiere sie.\n\n"
        f"## Konkrete Aufgabe\n{p.next_task or '(keine spezifische Aufgabe gesetzt – '
        'mache den aus dem Kontext sinnvollsten nächsten Schritt)'}\n\n"
        f"## Projekt-Kontext (aus Notion)\n{context or '(kein Kontext hinterlegt)'}\n\n"
    )
    if autonomy == "plan":
        rules = (
            "## Modus: PLANEN/DENKEN (keine Dateiänderungen)\n"
            "- Recherchiere, analysiere, entwirf Konzepte oder einen Umsetzungsplan.\n"
            "- Ändere KEINE Dateien und führe keine schreibenden Befehle aus.\n"
            "- Liefere am Ende ein klar strukturiertes Markdown-Ergebnis "
            "(Erkenntnisse, Empfehlung, nächste Schritte). Dieses Ergebnis wird "
            "als Doku in die Notion-Seite übernommen.\n"
        )
    elif autonomy == "branch":
        rules = (
            "## Modus: CODE AUF BRANCH\n"
            "- Du arbeitest in einem isolierten Git-Worktree auf einem neuen Branch.\n"
            "- Implementiere die Aufgabe, halte Änderungen fokussiert und konsistent "
            "zum bestehenden Code.\n"
            "- MERGE NICHT in main und pushe nicht. Der Branch wird morgens manuell "
            "reviewt.\n"
            "- Fasse am Ende zusammen, was du geändert hast und was noch offen ist.\n"
        )
    else:  # full
        rules = (
            "## Modus: VOLLE AUTONOMIE\n"
            "- Du darfst Dateien ändern und Befehle ausführen.\n"
            "- Arbeite sorgfältig; vermeide destruktive/irreversible Aktionen.\n"
            "- Fasse am Ende klar zusammen, was du getan hast.\n"
        )
    return head + rules


def _git(args: list[str], cwd: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def _prepare_branch(p: Project, cfg: Config, now: datetime) -> tuple[str, str]:
    """Legt einen Worktree+Branch an. Gibt (workdir, branch_name) zurück."""
    repo = os.path.expanduser(p.repo_path)
    Path(repo).mkdir(parents=True, exist_ok=True)
    if not (Path(repo) / ".git").exists():
        init = _git(["init", "-q"], cwd=repo)
        if init.returncode != 0:
            raise RuntimeError(f"git init fehlgeschlagen ({repo}): {init.stderr.strip()}")
    # Lokale git-Identität sicherstellen (sonst scheitern Commits auf frischem Server).
    if _git(["config", "user.email"], cwd=repo).returncode != 0:
        _git(["config", "user.email", "noctua@localhost"], cwd=repo)
        _git(["config", "user.name", "Noctua"], cwd=repo)
    # Worktrees brauchen mindestens einen Commit als Basis (HEAD).
    if _git(["rev-parse", "HEAD"], cwd=repo).returncode != 0:
        _git(["commit", "--allow-empty", "-q", "-m", "noctua: init"], cwd=repo)
    prefix = (p.branch or "noctua/").rstrip("/")
    branch = f"{prefix}/{_slug(p.name)}-{now.strftime('%Y%m%d-%H%M')}"
    wt_root = Path(os.path.expanduser(cfg.claude.worktree_root))
    wt_root.mkdir(parents=True, exist_ok=True)
    workdir = str(wt_root / branch.replace("/", "_"))
    r = _git(["worktree", "add", "-b", branch, workdir, "HEAD"], cwd=repo)
    if r.returncode != 0:
        raise RuntimeError(f"git worktree add fehlgeschlagen: {r.stderr.strip()}")
    return workdir, branch


def _finalize_branch(repo: str, workdir: str, branch: str, cfg: Config, msg: str) -> None:
    _git(["add", "-A"], cwd=workdir)
    status = _git(["status", "--porcelain"], cwd=workdir)
    if status.stdout.strip():
        _git(["commit", "-m", msg], cwd=workdir)
        if cfg.claude.push_branches:
            _git(["push", "-u", "origin", branch], cwd=workdir)
    # Worktree entfernen – der Branch bleibt im Haupt-Repo zum Review erhalten.
    _git(["worktree", "remove", "--force", workdir], cwd=repo)


def run_claude(p: Project, context: str, cfg: Config) -> RunResult:
    now = datetime.now(timezone.utc)
    autonomy = p.autonomy or cfg.defaults.autonomy
    model = p.model or cfg.defaults.model
    max_turns = p.max_turns or cfg.limits.max_turns
    timeout = cfg.limits.run_timeout_minutes * 60
    prompt = build_prompt(p, context, autonomy)

    cmd = [cfg.claude.binary, "-p", prompt, "--output-format", "json",
           "--max-turns", str(max_turns)]
    alias = MODEL_ALIAS.get(model, "")
    if alias:
        cmd += ["--model", alias]
    if cfg.claude.mcp_config:
        cmd += ["--mcp-config", os.path.expanduser(cfg.claude.mcp_config)]

    repo = os.path.expanduser(p.repo_path) if p.repo_path else None
    workdir = repo or os.getcwd()
    branch = ""
    repo_for_cleanup = None

    if autonomy == "plan":
        cmd += ["--allowedTools", READ_ONLY_TOOLS, "--permission-mode", "plan"]
        if repo:
            cmd += ["--add-dir", repo]
    elif autonomy == "branch":
        workdir, branch = _prepare_branch(p, cfg, now)
        repo_for_cleanup = repo
        cmd += ["--allowedTools", BRANCH_TOOLS, "--permission-mode", "acceptEdits"]
    else:  # full
        cmd += ["--dangerously-skip-permissions"]

    start = time.monotonic()
    outcome, ok = "Erfolg", True
    stdout = ""
    try:
        proc = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True,
                              timeout=timeout)
        stdout = proc.stdout
        if proc.returncode != 0 and not stdout:
            ok, outcome = False, "Fehler"
    except subprocess.TimeoutExpired:
        ok, outcome = False, "Timeout"
    duration_min = (time.monotonic() - start) / 60.0

    text, summary, cost, in_tok, out_tok, turns = _parse_output(stdout)
    if outcome == "Erfolg" and (not text and not ok):
        outcome = "Fehler"

    if autonomy == "branch" and repo_for_cleanup:
        try:
            _finalize_branch(repo_for_cleanup, workdir, branch, cfg,
                             f"noctua: {p.name} – {p.next_task[:60]}")
        except Exception as e:  # Branch-Cleanup darf den Lauf nicht killen
            summary = (summary + f"\n[Branch-Finalisierung fehlgeschlagen: {e}]").strip()

    return RunResult(
        ok=ok, outcome=outcome,
        summary=summary or "(keine Zusammenfassung)",
        text=text, cost_usd=cost,  # echte USD; EUR-Umrechnung beim Notion-Schreiben
        input_tokens=in_tok, output_tokens=out_tok,
        duration_min=duration_min, branch=branch, num_turns=turns,
    )


def _parse_output(stdout: str):
    """Parst die JSON-Ausgabe von `claude -p --output-format json`."""
    text = stdout.strip()
    summary, cost, in_tok, out_tok, turns = "", 0.0, 0, 0, 0
    try:
        data = json.loads(stdout)
        if isinstance(data, dict):
            text = data.get("result", text)
            cost = float(data.get("total_cost_usd", 0) or 0)
            turns = int(data.get("num_turns", 0) or 0)
            u = data.get("usage", {}) or {}
            in_tok = int(u.get("input_tokens", 0) or 0)
            out_tok = int(u.get("output_tokens", 0) or 0)
    except (json.JSONDecodeError, ValueError):
        pass
    summary = " ".join(text.split())[:300]
    return text, summary, cost, in_tok, out_tok, turns
