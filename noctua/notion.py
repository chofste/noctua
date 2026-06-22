"""Schlanker Notion-REST-Client (Control-Plane des Orchestrators).

Liest Projekte/Steuerung, schreibt Runs & Status zurück. Der reichhaltige
Projekt-Kontext kann zusätzlich von Claude selbst per Notion-MCP geholt werden;
für das Briefing zieht der Orchestrator hier den Seitentext via REST.
"""
from __future__ import annotations

from datetime import datetime, timezone

import requests

from .config import NotionCfg
from .models import Project

API = "https://api.notion.com/v1"


class Notion:
    def __init__(self, cfg: NotionCfg):
        if not cfg.token:
            raise RuntimeError("NOTION_TOKEN fehlt (in .env setzen)")
        self.cfg = cfg
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {cfg.token}",
            "Notion-Version": cfg.api_version,
            "Content-Type": "application/json",
        })

    # ---- HTTP -------------------------------------------------------------
    def _req(self, method: str, path: str, **kw) -> dict:
        r = self.s.request(method, f"{API}{path}", timeout=30, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"Notion {method} {path} → {r.status_code}: {r.text[:400]}")
        return r.json() if r.text else {}

    def _query(self, db_id: str, payload: dict | None = None) -> list[dict]:
        out, cursor = [], None
        while True:
            body = dict(payload or {})
            if cursor:
                body["start_cursor"] = cursor
            data = self._req("POST", f"/databases/{db_id}/query", json=body)
            out.extend(data.get("results", []))
            if not data.get("has_more"):
                return out
            cursor = data["next_cursor"]

    # ---- Property-Parser --------------------------------------------------
    @staticmethod
    def _text(prop: dict, kind: str) -> str:
        return "".join(t.get("plain_text", "") for t in (prop.get(kind) or []))

    @classmethod
    def _parse_project(cls, page: dict) -> Project:
        p = page["properties"]

        def chk(n): return bool((p.get(n) or {}).get("checkbox"))
        def sel(n): return ((p.get(n) or {}).get("select") or {}).get("name") or ""
        def num(n): return (p.get(n) or {}).get("number")
        def rt(n):  return cls._text(p.get(n, {}), "rich_text")
        def date(n):
            d = (p.get(n) or {}).get("date") or {}
            raw = d.get("start")
            if not raw:
                return None
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                return None
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

        return Project(
            page_id=page["id"],
            name=cls._text(p.get("Name", {}), "title") or "(ohne Titel)",
            url=page.get("url", ""),
            auto_run=chk("Auto-Run"),
            paused=chk("Pausiert"),
            priority=sel("Prioritaet"),
            autonomy=sel("Autonomie"),
            status=sel("Status"),
            repo_path=rt("Repo-Pfad"),
            branch=rt("Branch"),
            next_task=rt("Naechste Aufgabe"),
            max_usd=num("Max EUR pro Lauf"),
            max_turns=int(num("Max Turns")) if num("Max Turns") else None,
            model=sel("Modell"),
            last_run=date("Zuletzt gelaufen"),
            runs_total=int(num("Laeufe gesamt") or 0),
            notion_doc=chk("Notion-Doku"),
            run_now=chk("Jetzt ausfuehren"),
        )

    # ---- Öffentliche API --------------------------------------------------
    def projects(self) -> list[Project]:
        rows = self._query(self.cfg.projects_db)
        return [self._parse_project(r) for r in rows]

    def control(self) -> dict:
        rows = self._query(self.cfg.control_db)
        if not rows:
            return {"page_id": None, "master_pause": False}
        row = rows[0]
        return {
            "page_id": row["id"],
            "master_pause": bool((row["properties"].get("Master-Pause") or {}).get("checkbox")),
            "run_all_now": bool((row["properties"].get("Jetzt laufen") or {}).get("checkbox")),
        }

    def clear_checkbox(self, page_id: str, prop: str) -> None:
        self._req("PATCH", f"/pages/{page_id}",
                  json={"properties": {prop: {"checkbox": False}}})

    def update_control(self, page_id: str, *, last_tick: datetime, decision: str,
                       reset_at: datetime | None, window_fill: float,
                       weekly_fill: float, running: bool, note: str = "") -> None:
        props = {
            "Letzter Tick": {"date": {"start": last_tick.isoformat()}},
            "Letzte Entscheidung": _rt(decision),
            "Fenster-Verbrauch %": {"number": round(window_fill * 100, 1)},
            "Woche-Verbrauch %": {"number": round(weekly_fill * 100, 1)},
            "Laeuft gerade": {"checkbox": running},
        }
        if reset_at:
            props["Fenster-Reset"] = {"date": {"start": reset_at.isoformat()}}
        if note:
            props["Notiz"] = _rt(note)
        self._req("PATCH", f"/pages/{page_id}", json={"properties": props})

    def update_project_after_run(self, p: Project, *, now: datetime,
                                 new_status: str | None) -> None:
        props = {
            "Zuletzt gelaufen": {"date": {"start": now.isoformat()}},
            "Laeufe gesamt": {"number": p.runs_total + 1},
        }
        if new_status:
            props["Status"] = {"select": {"name": new_status}}
        self._req("PATCH", f"/pages/{p.page_id}", json={"properties": props})

    def create_run(self, *, project: Project, when: datetime, result,
                   usd_to_eur: float = 0.92) -> None:
        props = {
            "Name": {"title": [{"text": {"content":
                f"{project.name} · {when.strftime('%Y-%m-%d %H:%M')}"}}]},
            "Projekt": {"relation": [{"id": project.page_id}]},
            "Zeitpunkt": {"date": {"start": when.isoformat()}},
            "Dauer min": {"number": round(result.duration_min, 1)},
            "Kosten EUR": {"number": round(result.cost_usd * usd_to_eur, 4)},
            "Modell": _rt(project.model or "default"),
            "Autonomie": _rt(project.autonomy or ""),
            "Ergebnis": {"select": {"name": result.outcome}},
            "Branch": _rt(result.branch),
            "Input Tokens": {"number": result.input_tokens},
            "Output Tokens": {"number": result.output_tokens},
            "Zusammenfassung": _rt(result.summary[:1900]),
        }
        self._req("POST", "/pages",
                  json={"parent": {"database_id": self.cfg.runs_db}, "properties": props})

    def append_doc(self, page_id: str, title: str, body: str) -> None:
        children = [{
            "object": "block", "type": "heading_2",
            "heading_2": {"rich_text": _rt_inline(title)},
        }]
        children.extend(_markdown_to_blocks(body))
        # Notion erlaubt max. 100 Blöcke pro Aufruf.
        for i in range(0, len(children), 90):
            self._req("PATCH", f"/blocks/{page_id}/children",
                      json={"children": children[i:i + 90]})

    def page_text(self, page_id: str, max_chars: int = 6000) -> str:
        out: list[str] = []
        self._collect_text(page_id, out, depth=0)
        text = "\n".join(out).strip()
        return text[:max_chars]

    def _collect_text(self, block_id: str, out: list[str], depth: int) -> None:
        if depth > 3:
            return
        cursor = None
        while True:
            params = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            data = self._req("GET", f"/blocks/{block_id}/children", params=params)
            for b in data.get("results", []):
                t = b.get("type", "")
                payload = b.get(t, {})
                txt = "".join(r.get("plain_text", "") for r in payload.get("rich_text", []))
                if txt:
                    prefix = {"heading_1": "# ", "heading_2": "## ", "heading_3": "### ",
                              "bulleted_list_item": "- ", "numbered_list_item": "- ",
                              "to_do": "- [ ] ", "quote": "> "}.get(t, "")
                    out.append(prefix + txt)
                if b.get("has_children"):
                    self._collect_text(b["id"], out, depth + 1)
            if not data.get("has_more"):
                return
            cursor = data["next_cursor"]


# ---- Helfer ---------------------------------------------------------------
def _rt(text: str) -> dict:
    return {"rich_text": _rt_inline(text)}


def _rt_inline(text: str) -> list[dict]:
    return [{"type": "text", "text": {"content": (text or "")[:1990]}}]


def _markdown_to_blocks(md: str) -> list[dict]:
    """Sehr einfache Markdown→Notion-Block-Konvertierung (Absätze, Listen, Code)."""
    blocks: list[dict] = []
    in_code, code_buf = False, []
    for line in (md or "").splitlines():
        if line.startswith("```"):
            if in_code:
                blocks.append({"object": "block", "type": "code", "code": {
                    "rich_text": _rt_inline("\n".join(code_buf)), "language": "plain text"}})
                code_buf, in_code = [], False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue
        s = line.rstrip()
        if not s:
            continue
        if s.startswith("## "):
            blocks.append(_blk("heading_2", s[3:]))
        elif s.startswith("# "):
            blocks.append(_blk("heading_1", s[2:]))
        elif s.startswith(("- ", "* ")):
            blocks.append(_blk("bulleted_list_item", s[2:]))
        else:
            blocks.append(_blk("paragraph", s))
    if in_code and code_buf:
        blocks.append({"object": "block", "type": "code", "code": {
            "rich_text": _rt_inline("\n".join(code_buf)), "language": "plain text"}})
    return blocks


def _blk(kind: str, text: str) -> dict:
    return {"object": "block", "type": kind, kind: {"rich_text": _rt_inline(text)}}
