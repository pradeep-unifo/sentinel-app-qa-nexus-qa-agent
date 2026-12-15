#!/usr/bin/env bash
# Phase 4: upload the pre-alert PDF, check the job is created and the Job Report's job numbers are on Master and House (uses the fresh copy from Phase 3). Works from any folder.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python environment not found: $PY"; exit 2; }
cd "$ROOT"
exec "$PY" "$HERE/jr_phase4.py" "$@"
