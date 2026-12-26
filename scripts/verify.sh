#!/usr/bin/env bash
# Runs every available check from a CLEAN virtualenv with no SKYWARD_* variables and stores raw logs.
set -uo pipefail
cd "$(dirname "$0")/.."
OUT=docs/verification; mkdir -p $OUT
for v in $(env | grep -o '^SKYWARD_[A-Z_]*'); do unset "$v"; done
SUM=$OUT/summary.tsv; printf "command\texit\tlog\n" > $SUM
run() { local name=$1; shift; { echo "\$ $*"; echo "cwd: $(pwd)"; echo "started: $(date -u +%FT%TZ)"; "$@"; rc=$?; echo "exit: $rc"; } > "$OLDPWD_ROOT/$OUT/$name.log" 2>&1; printf "%s\t%s\t%s\n" "$*" "$(tail -1 "$OLDPWD_ROOT/$OUT/$name.log" | sed 's/exit: //')" "$OUT/$name.log" >> "$OLDPWD_ROOT/$SUM"; }
OLDPWD_ROOT=$(pwd)
{ date -u +%FT%TZ; uname -a; python3 --version; node --version; npm --version; google-chrome --version 2>/dev/null; git rev-parse HEAD 2>/dev/null || echo "git: no commit yet"; git status --short 2>/dev/null | wc -l | sed 's/$/ uncommitted paths/'; } > $OUT/environment.txt 2>&1
rm -rf /tmp/skyward-clean && python3 -m venv /tmp/skyward-clean
run clean_install /tmp/skyward-clean/bin/pip install -q -r backend/requirements-dev.txt
PY=/tmp/skyward-clean/bin/python
cd backend
run ruff $PY -m ruff check .
run mypy $PY -m mypy skyward --ignore-missing-imports
run pytest $PY -m pytest -v -p no:cacheprovider
run pytest_repeat_critical $PY -m pytest -q -p no:cacheprovider tests/test_api_flow.py -k "isolation or recovery or stale or role_matrix or idempotency or failed_step"
cd ../frontend
run npm_ci npm ci --no-audit --no-fund
run typecheck npm run typecheck
run vitest npm test
run build npm run build
cd ..
run e2e env SKYWARD_WRITE_EVIDENCE=1 $PY -m pytest e2e -v -p no:cacheprovider
run assisted_evidence env SKYWARD_WRITE_EVIDENCE=1 $PY -m pytest backend/tests/test_assisted.py -q -p no:cacheprovider -c backend/pytest.ini --rootdir backend
run benchmark $PY scripts/benchmark.py
cat $SUM
