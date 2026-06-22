#!/usr/bin/env bash
# Wrapper für cron/systemd: führt einen Noctua-Tick aus.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if [ -d .venv ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
exec python3 -m noctua --config "${NOCTUA_CONFIG:-$ROOT/config.yaml}" tick
