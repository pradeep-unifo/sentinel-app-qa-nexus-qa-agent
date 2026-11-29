#!/usr/bin/env bash
# Run several tenants' regressions AT THE SAME TIME (one runner per tenant; cases inside a tenant stay sequential).
#   ./run_parallel.sh india:air-daily "japan:JPN-AIR-001 JPN-AIR-002" "dubai:DXB-004 SEA-DXB-012"
#   ./run_parallel.sh --dry-run india:air-daily dubai:DXB-008          -> preview only, sends nothing
# Per tenant: Air cases are sent and validated case by case (run_regression.sh --validate); Sea cases are sent, then validated
# (mapping + Master + House) once Nexus had time to process them. Emails of ALL tenants still go out one by one, >= 30 s apart
# (one send gate for every tenant: state/send_gate.json), because they share the pre-alert mailbox.
# Each tenant: its own log runs/_parallel/<stamp>/<tenant>.log, its own live page; all of them on runs/_parallel/<stamp>/index.html.
# Nothing asks a question mid-run: a case whose sample is already in Nexus is NOT sent and waits in state/<tenant>/pending_approval.json.
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")" && source .venv/bin/activate || exit 1
dry=(); jobs_=()
for a in "$@"; do
  case "$a" in
    --dry-run) dry=(--dry-run) ;;
    india:*|japan:*|dubai:*) jobs_+=("$a") ;;
    *) echo "unknown argument: $a (use tenant:CASES, e.g. india:air-daily)"; exit 2 ;;
  esac
done
[ ${#jobs_[@]} -eq 0 ] && { sed -n '2,9p' "$0"; exit 2; }
stamp=$(date +%Y%m%d_%H%M%S); out="runs/_parallel/$stamp"; mkdir -p "$out"

live_page() {   # tenant -> its live page
  case "$1" in india) echo "runs/_live/index.html" ;; *) echo "runs/$1/_live/index.html" ;; esac
}
{ echo "<!doctype html><meta charset=utf-8><title>Parallel run $stamp</title><style>body{font-family:sans-serif;margin:12px;background:#fff}"
  echo "iframe{width:100%;height:46vh;border:1px solid #ccc;margin-bottom:10px}h2{margin:6px 0}</style><h1>Parallel run $stamp</h1>"
  for j in "${jobs_[@]}"; do t="${j%%:*}"; echo "<h2>${t^} — ${j#*:}</h2><iframe src=\"../../../$(live_page "$t")\"></iframe>"; done
} > "$out/index.html"
(xdg-open "$out/index.html" >/dev/null 2>&1 &)
echo "Parallel run $stamp: ${jobs_[*]}"
echo "Combined live page: $out/index.html   (per tenant: tail -f $out/<tenant>.log)"

run_tenant() {
  local t="$1"; shift
  if [ ${#dry[@]} -eq 0 ]; then                     # one run ID per tenant: every command of this tenant's runner joins it
    NEXUS_RUN_ID=$(python -m nexus_agent --tenant "$t" run-start --label "$*" 2>/dev/null | tail -1); export NEXUS_RUN_ID
    echo "Run ID ($t): $NEXUS_RUN_ID"
    trap 'python -m nexus_agent --tenant "$t" run-finalise "$NEXUS_RUN_ID" --interrupted --no-open; exit 130' INT TERM HUP
  fi
  # Air and Sea alike: sent and checked case by case in ONE browser (preflight, mapping, Master, House, documents)
  ./run_regression.sh --tenant "$t" "${dry[@]}" $([ ${#dry[@]} -eq 0 ] && echo --validate) "$@"
  [ ${#dry[@]} -eq 0 ] && python -m nexus_agent --tenant "$t" run-finalise "$NEXUS_RUN_ID" --no-open
}

export NEXUS_LIVE_NO_OPEN=1                         # the combined page shows every tenant's live page: no extra tab per tenant
pids=(); n=0
for j in "${jobs_[@]}"; do
  t="${j%%:*}"; read -r -a cs <<< "${j#*:}"
  ( [ $n -gt 0 ] && sleep $((n * 60)); run_tenant "$t" "${cs[@]}" ) > "$out/$t.log" 2>&1 &   # starts 1 min apart (browsers, CPU)
  pids+=($!); echo "  $t started (pid $!), log $out/$t.log"; n=$((n + 1))
done
rc=0; i=0
for p in "${pids[@]}"; do
  t="${jobs_[$i]%%:*}"
  if wait "$p"; then echo "  $t finished"; else echo "  $t finished with problems (see $out/$t.log)"; rc=1; fi
  i=$((i + 1))
done
{ echo "<h2>Run reports</h2><ul>"                  # the finished runs' reports, linked from the one combined page
  for j in "${jobs_[@]}"; do t="${j%%:*}"; rid=$(grep -m1 -o "Run ID ($t): [A-Z]*-[0-9]*-[0-9]*" "$out/$t.log" | awk '{print $NF}')
    [ -n "$rid" ] && page=$(ls -d runs/*/"$rid"/report/index.html runs/"$t"/*/"$rid"/report/index.html 2>/dev/null | head -1) || page=""
    [ -n "$page" ] && echo "<li><a href=\"../../../$page\">${t^}: $rid</a></li>" || echo "<li>${t^}: no run report</li>"; done
  echo "</ul>"; } >> "$out/index.html"
ids=(); for j in "${jobs_[@]}"; do t="${j%%:*}"; rid=$(grep -m1 -o "Run ID ($t): [A-Z]*-[0-9]*-[0-9]*" "$out/$t.log" | awk '{print $NF}'); [ -n "$rid" ] && ids+=("$rid"); done
if [ ${#ids[@]} -gt 0 ]; then                       # ONE unified dashboard for the tenants of this parallel run, opened once
  dash=$(python -m nexus_agent dashboard --runs "${ids[@]}" 2>/dev/null | grep -o "/.*index.html")
  echo "<p><b><a href=\"file://$dash\">Unified dashboard</a></b></p>" >> "$out/index.html"
  echo "Unified dashboard: $dash"
fi
echo "All tenants done. Run reports are linked on $out/index.html"
exit $rc
