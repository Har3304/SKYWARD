#!/usr/bin/env bash
# One-command demo: sets up on first use, then serves UI + API on http://127.0.0.1:8000
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] && [ -f frontend/dist/index.html ] || ./scripts/setup.sh
cd backend
echo "SKYWARD: open http://127.0.0.1:${1:-8000} and choose 'Open the demo workspace'"
exec ../.venv/bin/python -m skyward.cli serve "${1:-8000}"
