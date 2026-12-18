#!/usr/bin/env bash
# Phase 5: every Job Report mapping condition, one case after the other (default: the positive cases A-01 ... C-05).
#   ./run_phase5.sh --env prod_lin --dry-run        plan only, nothing is sent
#   ./run_phase5.sh --env prod_lin --cases A-01      one case
#   ./run_phase5.sh --env prod_lin --yes            sends mails; pauses after each case so YOU can delete the new pre-alert
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python environment not found: $PY"; exit 2; }
cd "$ROOT"
exec "$PY" "$HERE/jr_phase5.py" "$@"
