#!/usr/bin/env bash
# Phase 3: fresh (unrelated) Consol ID / Shipment ID in a COPY of the Job Report, re-upload it, check the new jobs in the dropdown. Works from any folder.
#   ./run_phase3.sh --dry-run                  show the new numbers, write / send / delete nothing
#   ./run_phase3.sh --skip-upload              only build the copy and list earlier pre-alerts of the document
#   ./run_phase3.sh --yes                      build the copy, send it (REAL mail), check the dropdown
#   ./run_phase3.sh --delete-existing --yes    also delete the earlier pre-alert of the document first (saves the document; skips "don't delete" and REG- pre-alerts)
#   ./run_phase3.sh --help                     all options
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python environment not found: $PY"; exit 2; }
cd "$ROOT"
exec "$PY" "$HERE/jr_phase3.py" "$@"
