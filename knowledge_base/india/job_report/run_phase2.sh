#!/usr/bin/env bash
# Phase 2: is the uploaded Job Report in the Job Number dropdown of Master and House? (read-only). Works from any folder.
#   ./run_phase2.sh                  random pre-alert of the Job Report's MOT, browser in the background
#   ./run_phase2.sh --headed         same, with a visible browser window
#   ./run_phase2.sh --with-phase1 --yes --headed   send the mail + Phase 1 first (sends a real mail!)
#   ./run_phase2.sh --ipa IPA/3277/2026-27         test one pre-alert you choose
#   ./run_phase2.sh --help           all options
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "Python environment not found: $PY"; exit 2; }
cd "$ROOT"
exec "$PY" "$HERE/jr_phase2.py" "$@"
