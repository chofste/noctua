# Noctua — Open-Core & Notion-Store Plan

Strategy for publishing Noctua as open source **and** selling a polished Notion
template. Status: planning + partial execution.

## Product split (open-core)

| | Free — GitHub (AGPL-3.0) | Paid — Notion Marketplace |
|---|---|---|
| **What** | The engine (orchestrator, usage logic, jail, metrics), the provisioning script, monitoring stack, full docs | A polished, one-click-duplicate Notion template: pre-built views, dashboards, callouts, icons, sample data, buttons, instructions |
| **For whom** | Self-hosters / developers willing to run a server | Anyone who wants the workspace ready in 30 seconds, no API/integration setup |
| **Value** | The actual automation | Design + convenience + zero setup |

**Why this split is natural:** the public Notion API can create databases and
pages but **cannot create saved views** (boards, filtered tables, dashboards,
layouts). So the free `python -m noctua.provision` only ever yields a functional
*skeleton*. The thing people will happily pay a few euros for — the *arranged,
beautiful* workspace — is exactly what the API can't generate. The paid template
isn't gated code; it's design the script literally cannot reproduce.

## Licensing

- **AGPL-3.0-or-later** for the code (consistent with the sibling project
  `notion-anki-sync`). Copyleft: anyone running a modified version as a network
  service must publish their source — discourages a closed-source SaaS clone,
  while individuals self-hosting stay completely free.
- **Selling the Notion template is compatible with AGPL.** The AGPL covers the
  *software*. A Notion template (page structure, views, copy, visual design) is
  content/design, not a derivative work of the Python code. Keep template assets
  out of the AGPL source tree (or under a separate, clearly-marked license) so
  there's no ambiguity.
- Before release: vendor the full license text
  (`curl -L https://www.gnu.org/licenses/agpl-3.0.txt -o LICENSE`).

## What goes on GitHub

Recommendation: **the full repo** (engine + provisioning + monitoring + guide),
not just a sync script. A lone script without the engine isn't compelling, and
the moat is the polished template + convenience, not the source. The README is
the on-ramp; `python -m noctua.provision` is the "clone → working Notion" path.

## Making the template "schick" (store-ready checklist)

- Page **icon + cover**; each database an emoji icon.
- **Pre-built views** the API can't make: Projects *board by Status*, *"Active
  for night-shift"* filtered table, Runs *timeline/most-recent*, a **dashboard**
  page with linked metrics + a getting-started callout.
- **Notion buttons**: "Run now" (sets the *Jetzt ausfuehren* checkbox), "Pause
  all" (toggles Master-Pause) — turns the control DB into a real cockpit.
- **Sample/example project** with realistic context so buyers see how to use it.
- **Synced instruction blocks** / toggle FAQ embedded on the hub page.
- Clean naming, consistent colors, callouts for the safety model.
- For the listing: 4–6 screenshots, a short demo gif, crisp value copy, a price
  (template comps sit ~€9–€29; start low, bundle the GitHub guide as a freebie).

## Open risks / decisions

- **Name / trademark.** "Noctua" is a well-known PC-cooling brand. Fine for an
  OSS repo, but for a *paid marketplace* product it's worth a distinct name to
  avoid trademark friction. Candidates: *NightShift*, *Owlwork*, *Restcredit*,
  *DuskRunner*. Decide before the store listing.
- **Full English migration (pending).** The code/docs are being moved to
  English, but the **live Notion schema still uses German property names**
  (`Auto-Run`, `Naechste Aufgabe`, `Prioritaet`, select values like `Idee`,
  `Erfolg`, …) because the running bidiac deployment depends on them. To ship an
  English schema:
  1. Set Master-Pause + `systemctl --user stop noctua.timer noctua-trigger.timer`.
  2. Rename properties **and select options** in the 3 databases (Notion API
     `RENAME COLUMN` / option edits).
  3. Update the property-name/value string literals in `noctua/notion.py`,
     `noctua/orchestrator.py`, `noctua/selector.py`, `noctua/provision.py`.
  4. Reinstall, `noctua doctor`, `noctua dry-run --force`, then restart timers
     and clear Master-Pause.
  Do this supervised — it touches the live workspace.

## Status checklist

- [x] AGPL LICENSE notice + SPDX
- [x] `python -m noctua.provision` (recreate Notion structure via API)
- [x] Monitoring + Grafana dashboard
- [ ] Vendor full AGPL text
- [ ] Translate code comments/strings to English
- [ ] English Notion schema migration (live, supervised)
- [ ] Build polished template + store listing
- [ ] Final name decision
