"""Create the Noctua Notion workspace via the public API.

For people who clone the repo: this builds the same structure (hub page +
Projects / Runs / Control databases + seed rows) the engine expects, under a
parent page you share with your integration, and writes the resulting database
IDs into your config.

NOTE: The public Notion API can create databases, properties and pages, but it
CANNOT create saved views (boards, filtered tables, dashboards). The free
script gives you a functional skeleton; the polished, pre-arranged template
(with all views/dashboards) is the paid Notion-store product — see PLAN.md.
"""
from __future__ import annotations

import argparse
import os
import sys

import requests

API = "https://api.notion.com/v1"

# Property schemas (Notion API "create database" format). Names match what the
# engine reads in noctua/notion.py. Keep them in sync.
PROJECTS_PROPS = {
    "Name": {"title": {}},
    "Auto-Run": {"checkbox": {}},
    "Pausiert": {"checkbox": {}},
    "Prioritaet": {"select": {"options": [
        {"name": "Hoch", "color": "red"}, {"name": "Mittel", "color": "yellow"},
        {"name": "Niedrig", "color": "gray"}]}},
    "Autonomie": {"select": {"options": [
        {"name": "plan", "color": "blue"}, {"name": "branch", "color": "green"},
        {"name": "full", "color": "red"}]}},
    "Status": {"select": {"options": [
        {"name": "Idee", "color": "gray"}, {"name": "Aktiv", "color": "green"},
        {"name": "Warten auf Review", "color": "orange"},
        {"name": "Pausiert", "color": "yellow"}, {"name": "Fertig", "color": "blue"}]}},
    "Repo-Pfad": {"rich_text": {}},
    "Branch": {"rich_text": {}},
    "Naechste Aufgabe": {"rich_text": {}},
    "Max EUR pro Lauf": {"number": {"format": "euro"}},
    "Max Turns": {"number": {"format": "number"}},
    "Modell": {"select": {"options": [
        {"name": "default", "color": "gray"}, {"name": "opus", "color": "purple"},
        {"name": "sonnet", "color": "blue"}, {"name": "haiku", "color": "green"}]}},
    "Zuletzt gelaufen": {"date": {}},
    "Laeufe gesamt": {"number": {"format": "number"}},
    "Notion-Doku": {"checkbox": {}},
    "Jetzt ausfuehren": {"checkbox": {}},
}

RUNS_PROPS_BASE = {
    "Name": {"title": {}},
    "Zeitpunkt": {"date": {}},
    "Dauer min": {"number": {"format": "number"}},
    "Kosten EUR": {"number": {"format": "euro"}},
    "Modell": {"rich_text": {}},
    "Autonomie": {"rich_text": {}},
    "Ergebnis": {"select": {"options": [
        {"name": "Erfolg", "color": "green"}, {"name": "Fehler", "color": "red"},
        {"name": "Abgebrochen", "color": "gray"},
        {"name": "Budget erreicht", "color": "orange"},
        {"name": "Timeout", "color": "yellow"}]}},
    "Branch": {"rich_text": {}},
    "Input Tokens": {"number": {"format": "number"}},
    "Output Tokens": {"number": {"format": "number"}},
    "Zusammenfassung": {"rich_text": {}},
}

CONTROL_PROPS = {
    "Name": {"title": {}},
    "Master-Pause": {"checkbox": {}},
    "Letzter Tick": {"date": {}},
    "Letzte Entscheidung": {"rich_text": {}},
    "Fenster-Reset": {"date": {}},
    "Fenster-Verbrauch %": {"number": {"format": "number"}},
    "Woche-Verbrauch %": {"number": {"format": "number"}},
    "Laeuft gerade": {"checkbox": {}},
    "Jetzt laufen": {"checkbox": {}},
    "Notiz": {"rich_text": {}},
}


class Provisioner:
    def __init__(self, token: str, version: str = "2022-06-28", dry_run: bool = False):
        self.dry_run = dry_run
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {token}",
            "Notion-Version": version,
            "Content-Type": "application/json",
        })

    def _post(self, path: str, payload: dict) -> dict:
        if self.dry_run:
            print(f"  [dry-run] POST {path}: {payload.get('title') or list(payload)}")
            return {"id": f"dry-{path}"}
        r = self.s.post(f"{API}{path}", json=payload, timeout=30)
        if r.status_code >= 400:
            raise SystemExit(f"Notion {path} -> {r.status_code}: {r.text[:400]}")
        return r.json()

    def _db(self, parent_page: str, title: str, props: dict) -> str:
        data = self._post("/databases", {
            "parent": {"type": "page_id", "page_id": parent_page},
            "title": [{"type": "text", "text": {"content": title}}],
            "properties": props,
        })
        print(f"  created database: {title} -> {data['id']}")
        return data["id"]

    def run(self, parent_page: str) -> dict[str, str]:
        print("Creating Noctua workspace...")
        projects = self._db(parent_page, "Projects", PROJECTS_PROPS)

        runs_props = dict(RUNS_PROPS_BASE)
        runs_props["Projekt"] = {"relation": {
            "database_id": projects, "type": "dual_property", "dual_property": {}}}
        runs = self._db(parent_page, "Runs", runs_props)

        control = self._db(parent_page, "Steuerung", CONTROL_PROPS)

        # Seed rows.
        self._post("/pages", {"parent": {"database_id": control}, "properties": {
            "Name": {"title": [{"text": {"content": "Noctua Control"}}]},
            "Master-Pause": {"checkbox": False}}})
        self._post("/pages", {"parent": {"database_id": projects}, "properties": {
            "Name": {"title": [{"text": {"content": "Example project"}}]},
            "Auto-Run": {"checkbox": False}, "Autonomie": {"select": {"name": "plan"}},
            "Status": {"select": {"name": "Idee"}}, "Notion-Doku": {"checkbox": True}}})

        ids = {"projects_db": projects, "runs_db": runs, "control_db": control}
        print("\nDone. Add these to your config.yaml under `notion:`")
        for k, v in ids.items():
            print(f"  {k}: \"{v}\"")
        return ids


def _write_config(config_path: str, ids: dict[str, str]) -> None:
    import yaml
    with open(config_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    cfg.setdefault("notion", {}).update(ids)
    with open(config_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)
    print(f"\nWrote database IDs into {config_path}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Provision the Noctua Notion workspace (databases + seed rows).")
    ap.add_argument("--parent-page", required=True,
                    help="ID/URL of a Notion page shared with your integration")
    ap.add_argument("--token", default=os.environ.get("NOTION_TOKEN", ""),
                    help="Notion integration token (default: $NOTION_TOKEN)")
    ap.add_argument("--api-version", default="2022-06-28")
    ap.add_argument("--write-config", metavar="PATH",
                    help="Write the resulting DB IDs into this config.yaml")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print what would be created without calling the API")
    args = ap.parse_args(argv)

    if not args.token and not args.dry_run:
        print("No token. Set $NOTION_TOKEN or pass --token.", file=sys.stderr)
        return 2

    page = args.parent_page.rstrip("/").split("/")[-1].split("-")[-1].split("?")[0]
    prov = Provisioner(args.token, args.api_version, args.dry_run)
    ids = prov.run(page)
    if args.write_config and not args.dry_run:
        _write_config(args.write_config, ids)
    return 0


if __name__ == "__main__":
    sys.exit(main())
