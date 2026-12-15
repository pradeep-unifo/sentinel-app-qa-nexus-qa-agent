#!/usr/bin/env bash
# Offline tests for the Job Report scripts (no network, nothing is sent). Works from any folder.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python environment not found: $PY"; exit 2; }
cd "$ROOT"
"$PY" -m pytest "$HERE" -q -p no:cacheprovider "$@"
rc=$?
find "$HERE" -name __pycache__ -prune -exec rm -r {} + 2>/dev/null || true
exit $rc
