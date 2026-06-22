"""Konfiguration laden und validieren."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def expand(p: str) -> str:
    return os.path.expanduser(os.path.expandvars(p))


@dataclass
class RunWindow:
    start: str = "23:00"
    end: str = "07:00"
    days: list[str] = field(default_factory=lambda: list(DAY_NAMES))


@dataclass
class WindowCfg:
    hours: float = 5.0
    lead_minutes: int = 90
    require_active: bool = True
    budget_usd: float = 35.0
    max_fill_before_run: float = 0.85


@dataclass
class WeeklyCfg:
    budget_usd: float = 250.0
    reserve_fraction: float = 0.80


@dataclass
class Limits:
    max_usd_per_run: float = 2.0
    max_usd_per_window: float = 6.0
    max_runs_per_window: int = 4
    run_timeout_minutes: int = 25
    max_turns: int = 50


@dataclass
class Defaults:
    model: str = "default"
    autonomy: str = "plan"


@dataclass
class ClaudeCfg:
    binary: str = "claude"
    usd_to_eur: float = 0.92
    worktree_root: str = "~/.local/state/noctua/worktrees"
    push_branches: bool = False
    mcp_config: str = ""


@dataclass
class NotionCfg:
    api_version: str = "2022-06-28"
    projects_db: str = ""
    runs_db: str = ""
    control_db: str = ""
    token: str = ""


@dataclass
class ProjectsCfg:
    root: str = "~/noctua-projects"
    auto_create: bool = True
    allow_outside_root: bool = False
    git_init: bool = True


@dataclass
class Paths:
    claude_logs: str = "~/.claude/projects"
    state_file: str = "~/.local/state/noctua/state.json"
    lockfile: str = "/tmp/noctua.lock"
    log_file: str = "~/.local/state/noctua/noctua.log"
    events_file: str = "~/.local/state/noctua/events.jsonl"


@dataclass
class MetricsCfg:
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 9777
    cache_seconds: int = 30


@dataclass
class NotifyCfg:
    enabled: bool = False
    kind: str = "ntfy"
    ntfy_url: str = ""
    only_on_activity: bool = True


@dataclass
class Config:
    run_window: RunWindow
    window: WindowCfg
    weekly: WeeklyCfg
    limits: Limits
    defaults: Defaults
    claude: ClaudeCfg
    notion: NotionCfg
    projects: ProjectsCfg
    paths: Paths
    metrics: MetricsCfg
    notify: NotifyCfg


def _merge(dc_cls, data: dict[str, Any] | None):
    data = data or {}
    known = {f.name for f in dc_cls.__dataclass_fields__.values()}
    unknown = set(data) - known
    if unknown:
        raise ValueError(f"Unbekannte Schlüssel in {dc_cls.__name__}: {sorted(unknown)}")
    return dc_cls(**{k: v for k, v in data.items() if k in known})


def load_env(env_path: str | os.PathLike | None) -> None:
    """Minimaler .env-Loader (kein externes Paket nötig)."""
    if not env_path:
        return
    p = Path(env_path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


def load(config_path: str | os.PathLike) -> Config:
    path = Path(config_path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    # .env aus dem gleichen Verzeichnis automatisch mitladen.
    load_env(path.parent / ".env")

    cfg = Config(
        run_window=_merge(RunWindow, raw.get("run_window")),
        window=_merge(WindowCfg, raw.get("window")),
        weekly=_merge(WeeklyCfg, raw.get("weekly")),
        limits=_merge(Limits, raw.get("limits")),
        defaults=_merge(Defaults, raw.get("defaults")),
        claude=_merge(ClaudeCfg, raw.get("claude")),
        notion=_merge(NotionCfg, raw.get("notion")),
        projects=_merge(ProjectsCfg, raw.get("projects")),
        paths=_merge(Paths, raw.get("paths")),
        metrics=_merge(MetricsCfg, raw.get("metrics")),
        notify=_merge(NotifyCfg, raw.get("notify")),
    )
    cfg.notion.token = os.environ.get("NOTION_TOKEN", cfg.notion.token)
    _validate(cfg)
    return cfg


def _validate(cfg: Config) -> None:
    errs = []
    for d in cfg.run_window.days:
        if d not in DAY_NAMES:
            errs.append(f"run_window.days: '{d}' ungültig (erlaubt: {DAY_NAMES})")
    if cfg.defaults.autonomy not in ("plan", "branch", "full"):
        errs.append("defaults.autonomy muss plan|branch|full sein")
    if not (0 < cfg.weekly.reserve_fraction <= 1):
        errs.append("weekly.reserve_fraction muss in (0,1] liegen")
    if not (0 < cfg.window.max_fill_before_run <= 1):
        errs.append("window.max_fill_before_run muss in (0,1] liegen")
    for name in ("projects_db", "runs_db", "control_db"):
        if not getattr(cfg.notion, name):
            errs.append(f"notion.{name} fehlt")
    if errs:
        raise ValueError("Konfigurationsfehler:\n  - " + "\n  - ".join(errs))
