#!/usr/bin/env bash
# All four steps in order (Phase 1 -> 2 -> 3 -> 4). Sends REAL emails: use --yes to skip the question. Works from any folder.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python environment not found: $PY"; exit 2; }
cd "$ROOT"
exec "$PY" "$HERE/jr_run_all.py" "$@"
