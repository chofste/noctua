# 🦉 Noctua — autonomous Claude Code night-shift

Noctua spends your **otherwise-wasted Claude allowance just before your
5-hour-window resets** on projects you pick in Notion — **without** eating into
your **weekly** limit long-term. Built for the night: while you sleep, allowance
that would expire is invested into your projects instead.

> You keep ideas, concepts and context in Notion. At night Noctua reads that as
> a briefing, lets Claude Code work, and writes the results back.

A self-hostable Python service + a Notion workspace. Open source (AGPL-3.0).

---

## How it works

Every **tick** (~15 min via a systemd timer):

1. **Gates** (pure, side-effect free):
   - Master-Pause off? Inside the allowed run window (default 23:00–07:00)?
   - **Weekly reserve** still free? (rolling 7 days < `reserve_fraction`)
   - Is a **5h window active** and its **reset near** (`lead_minutes`)? Is the
     window not too full yet (`max_fill_before_run`)?
2. If all pass → fetch projects from Notion, order by priority and
   least-recently-run.
3. Per project: the Notion page text + "next task" become the briefing for one
   **headless Claude Code run** with hard cost/time/turn limits.
4. **Write back**: a *Runs* log entry (cost, duration, outcome, branch), update
   project status / last-run, optionally append the result as documentation.
5. Re-check budget after each run → next project, until the window resets, the
   budget is spent, or the run limit is hit.

**Usage measurement:** there is no official "remaining credits" API. Noctua
parses the local session logs in `~/.claude/projects` (the `ccusage` approach).
The window **reset timing** is derived *exactly*; the **volume** is a
*calibratable* estimate in USD-equivalent via a built-in price table
(`noctua/usage.py`, `PRICING`).

---

## The Notion workspace

Three databases under a hub page:

| DB | Purpose |
|----|---------|
| **Projects** | your projects + per-project controls |
| **Runs** | automatic run log (cost / duration / outcome) |
| **Steuerung** (Control) | Master-Pause + live status + manual triggers |

**Create it automatically** (after sharing a parent page with your integration):

```bash
export NOTION_TOKEN=ntn_xxx
python -m noctua.provision --parent-page <page-id-or-url> --write-config config.yaml
```

> The public Notion API cannot create **views** (boards, filtered tables,
> dashboards) — only databases, properties and pages. The script gives you a
> functional skeleton; the polished one-click template (with all views) is the
> paid Notion-store product. See [PLAN.md](PLAN.md).

Key **Projects** properties: `Auto-Run` (eligible for night runs), `Pausiert`
(paused), `Prioritaet`, `Autonomie` (`plan`/`branch`/`full`), `Repo-Pfad`,
`Naechste Aufgabe` (next task), `Max EUR pro Lauf`, `Notion-Doku`,
`Jetzt ausfuehren` (run now). Put your **context/ideas in the page body** — that
is Claude's briefing.

> Property names are currently German (the original deployment); an English
> schema migration is planned — see [PLAN.md](PLAN.md).

---

## Install

```bash
git clone <repo> && cd noctua
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

cp config.example.yaml config.yaml
cp .env.example .env          # set NOTION_TOKEN

# Create the Notion workspace (or duplicate the paid template instead)
python -m noctua.provision --parent-page <page> --write-config config.yaml

noctua doctor                 # checks claude CLI, token, Notion access
noctua status                 # current consumption + decision
noctua dry-run --force        # show which projects would run
```

Requirements: **Claude Code CLI installed & logged in** with your Max plan
(`claude` on PATH), Python ≥ 3.10. A Notion **internal integration** token, with
the hub page shared to that integration.

---

## Configuration & calibration

Everything lives in `config.yaml` (commented). The two key knobs:

- `window.budget_usd` — when is your 5h window considered "full"?
- `weekly.budget_usd` + `weekly.reserve_fraction` — how much of the week stays
  reserved for you?

**Calibrate** by comparing `noctua status` with Claude Code's own `/usage` when
you hit your limit, and set `budget_usd` to the value where you actually get
throttled. The absolute USD numbers are estimates — what matters is that the
*ratios* track your real limit. Per-model prices: `noctua/usage.py` (`PRICING`).

| Key | Meaning | Default |
|-----|---------|---------|
| `run_window.start/end` | allowed window (overnight ok) | 23:00–07:00 |
| `window.lead_minutes` | how close to reset it may start | 90 |
| `window.require_active` | only drain a running window, never open a new one | true |
| `window.max_fill_before_run` | don't start if window already this full | 0.85 |
| `weekly.reserve_fraction` | share of the week kept for you | 0.80 |
| `limits.max_usd_per_run/_window` | hard cost caps | 2 / 6 |
| `limits.run_timeout_minutes` | hard per-run timeout | 25 |

---

## Autonomy levels

Per project via the **Autonomie** property (default `defaults.autonomy`):

- **`plan`** — think only: research, concepts, an implementation plan. **No**
  file changes. The result is written into the page (if `Notion-Doku`). Zero
  risk — ideal to start.
- **`branch`** — code on a branch: Claude works in an isolated **git worktree**
  on a new branch (`noctua/<project>-<date>`), commits, but **never merges or
  pushes** (push optional). Project status → *"Warten auf Review"*.
- **`full`** — full rights (`--dangerously-skip-permissions`) in the repo.
  Maximum output, higher risk.

---

## Manual run (without waiting for the window)

Master-Pause is always respected; the time/budget gates are intentionally
skipped:

1. **From Notion (recommended):** tick **"Jetzt ausfuehren"** on a project, or
   **"Jetzt laufen"** in *Control* (picks the top-priority eligible project). The
   `noctua-trigger.timer` checks **every 2 minutes**, runs it, and clears the box.
2. **CLI:** `noctua run-now --project "My project"`
3. **All Notion triggers now:** `noctua run-now --from-notion`

---

## Project folders & safety (jail)

Setting **`Repo-Pfad`** on a project makes Noctua create that folder
automatically — but **only** inside `projects.root` (default `~/noctua-projects`).
Paths outside (`/etc/...`, `../../`) are **rejected** (no traversal). So Notion
can never spawn arbitrary folders on the server. Prefer entering just the project
name (e.g. `my-project`). `branch`/`full` get an automatic `git init`.

---

## Monitoring & Grafana

- **Prometheus exporter** `noctua metrics-serve` (`noctua-metrics.service`,
  default `127.0.0.1:9777/metrics`): window/weekly fill, time to reset, runs by
  outcome, cumulative cost, last run, …
- **Structured JSON events** (`events.jsonl`) + a human log for Loki/Promtail.

A turnkey stack with a ready dashboard is under [`monitoring/`](monitoring/)
(`docker compose up -d`). Integrating into an **existing** Grafana/Prometheus:
[monitoring/README.md](monitoring/README.md).

---

## Services (systemd --user)

| Unit | Cadence | Purpose |
|------|---------|---------|
| `noctua.timer` | 15 min | main tick (credit logic, folder sync, autonomous runs) |
| `noctua-trigger.timer` | 2 min | pick up manual Notion runs |
| `noctua-metrics.service` | always | Prometheus exporter |

```bash
systemctl --user list-timers 'noctua*'
journalctl --user -u noctua.service -f
loginctl enable-linger $USER     # runs without an active session
```

---

## Commands

```bash
noctua status            # consumption (window/week) + current decision
noctua dry-run [--force] # show plan/order without executing
noctua tick [--force]    # one real tick (the timer's job)
noctua sync              # create/check project folders from Notion (jail)
noctua run-now [--project NAME] [--from-notion]   # manual run
noctua metrics-serve     # Prometheus exporter
noctua doctor            # setup check
python -m noctua.provision --parent-page <page>   # create the Notion workspace
```

---

## Limits & assumptions

- **USD estimate, not exact.** Anthropic publishes no token limits; the volume
  values are calibratable approximations. The reset *timing* is exact.
- `branch`/`full` need a real git repo at `Repo-Pfad`.
- Headless runs can't hard-stop mid-run at "$X"; protection is via `max_turns`,
  timeout, and a pre-run budget check — actual cost is logged afterwards.
- Model `default` lets Claude Code choose; `opus/sonnet/haiku` force a model.

---

## License

AGPL-3.0-or-later — see [LICENSE](LICENSE). The commercial Notion template is
content/design and may be sold separately; see [PLAN.md](PLAN.md).

🤖 Built with [Claude Code](https://claude.com/claude-code)
