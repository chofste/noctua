"""Auswahl & Reihenfolge der Projekte für die Nacht-Schicht."""
from __future__ import annotations

from datetime import datetime, timezone

from .models import Project

PRIORITY_RANK = {"Hoch": 0, "Mittel": 1, "Niedrig": 2, "": 3}
_DONE_STATES = {"Fertig"}


def is_eligible(p: Project) -> bool:
    return p.auto_run and not p.paused and p.status not in _DONE_STATES


def order(projects: list[Project]) -> list[Project]:
    """Sortiert nach Priorität, dann „am längsten nicht gelaufen" (None zuerst).

    So bekommt jedes berechtigte Projekt fair Rechenzeit (Round-Robin über
    mehrere Nächte), Hochprioritäres aber zuerst.
    """
    eligible = [p for p in projects if is_eligible(p)]
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)

    def key(p: Project):
        return (PRIORITY_RANK.get(p.priority, 3), p.last_run or epoch)

    return sorted(eligible, key=key)
