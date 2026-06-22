"""Gemeinsame Datentypen (frei von externen Abhängigkeiten → testbar)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class Project:
    page_id: str
    name: str
    url: str
    auto_run: bool
    paused: bool
    priority: str           # Hoch | Mittel | Niedrig | ""
    autonomy: str           # plan | branch | full | ""
    status: str
    repo_path: str
    branch: str
    next_task: str
    max_usd: float | None
    max_turns: int | None
    model: str              # default|opus|sonnet|haiku|""
    last_run: datetime | None
    runs_total: int
    notion_doc: bool
    run_now: bool = False       # manueller Trigger aus Notion ("Jetzt ausfuehren")


@dataclass
class RunResult:
    ok: bool
    outcome: str            # Erfolg | Fehler | Abgebrochen | Budget erreicht | Timeout
    summary: str
    text: str               # vollständige Ausgabe (für Notion-Doku)
    cost_usd: float
    input_tokens: int
    output_tokens: int
    duration_min: float
    branch: str
    num_turns: int
