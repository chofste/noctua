"""Sichere Verwaltung der Projekt-Ordner auf dem Server (Jail).

Kernidee: Projekt-Ordner dürfen NUR innerhalb eines einzigen erlaubten
Wurzelverzeichnisses (`projects.root`) angelegt werden. Damit kann man über
Notion nicht „überall wilde Ordner" auf dem Server erzeugen. Pfad-Traversal
(`../`) und absolute Pfade außerhalb des Roots werden abgewiesen.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


class PathError(Exception):
    """Ungültiger/unsicherer Projektpfad."""


def resolve_project_dir(repo_path: str, root: str, allow_outside: bool) -> Path | None:
    """Wandelt das Notion-Feld `Repo-Pfad` in einen sicheren absoluten Pfad um.

    - leer                -> None
    - relativer Pfad      -> unter `root`
    - absoluter Pfad      -> muss innerhalb `root` liegen (außer allow_outside)
    Wirft PathError, wenn der Pfad den Root verlassen würde.
    """
    raw = (repo_path or "").strip()
    if not raw:
        return None

    root_p = Path(os.path.expanduser(root)).resolve()
    candidate = Path(os.path.expanduser(raw))
    if not candidate.is_absolute():
        candidate = root_p / raw
    # textuelle Normalisierung (löst ../ auf, ohne Existenz vorauszusetzen)
    real = Path(os.path.normpath(str(candidate)))

    if not allow_outside:
        try:
            real.relative_to(root_p)
        except ValueError:
            raise PathError(
                f"Pfad '{real}' liegt außerhalb des erlaubten Roots '{root_p}'. "
                f"Erlaubt sind nur Ordner unter {root_p} "
                f"(in Notion z. B. nur den Projektnamen eintragen)."
            )
    return real


def ensure_dir(path: Path, *, git_init: bool) -> bool:
    """Legt das Verzeichnis an (falls fehlt). Gibt True zurück, wenn neu erstellt."""
    created = not path.exists()
    path.mkdir(parents=True, exist_ok=True)
    if git_init and not (path / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=str(path),
                       capture_output=True, text=True)
    return created
