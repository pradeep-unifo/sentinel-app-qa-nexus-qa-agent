#!/usr/bin/env bash
# The SEA Job Report test, all steps in order (Phase 1 -> 2 -> 3 existing-pre-alert check -> 4). Nothing is generated: the Job Report is used as given.
# Sends REAL emails (Steps 1 and 4). Works from any folder.
#   ./run_sea.sh --dry-run                       show the steps, run nothing
#   ./run_sea.sh --yes                           run everything, send without asking
#   ./run_sea.sh --yes --delete-existing         also delete the earlier pre-alert of the PDF first (saved first; never "don't delete" / REG-)
#   ./run_sea.sh --report-file <xlsx> --pdf <pdf> --ipa IPA/3413/2026-27   other files / a chosen pre-alert for the dropdown check
#   ./run_sea.sh --help                          all options
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python environment not found: $PY"; exit 2; }
cd "$ROOT"
exec "$PY" "$HERE/jr_sea.py" "$@"
