#!/usr/bin/env bash
# One-time setup (Linux/macOS). No credentials needed.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r backend/requirements.txt
(cd frontend && npm ci --no-audit --no-fund && npm run build)
echo "Setup complete. Start with: ./scripts/demo.sh"
