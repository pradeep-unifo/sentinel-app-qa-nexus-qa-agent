#!/usr/bin/env bash
# Phase 1: send the Job Report mail, wait 2 minutes, check the Others tab. Works from any folder.
#   ./run_phase1.sh --dry-run        plan only, nothing is sent
#   ./run_phase1.sh                  asks you to type yes, then sends
#   ./run_phase1.sh --yes            sends without asking
#   ./run_phase1.sh --message-id ID  check a mail that was already sent (nothing is sent)
#   ./run_phase1.sh --file "path.xlsx" ...   use another Job Report file
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python environment not found: $PY"; exit 2; }
cd "$ROOT"
DEFAULT_FILE="$HERE/air/JR_Report_Doc_AIR_Mutiple PO number/Copy of Copy of LIN   - Copy (1).xlsx"
case " $* " in
  *" --file "*|*" --message-id "*|*" --sent-at "*) exec "$PY" "$HERE/jr_upload_check.py" "$@" ;;
  *) exec "$PY" "$HERE/jr_upload_check.py" --file "$DEFAULT_FILE" "$@" ;;
esac
