#!/usr/bin/env bash
# Run regression cases without Claude. EXECUTES (sends) by default.
#   ./run_regression.sh REG-001                 -> sends REG-001
#   ./run_regression.sh REG-006 REG-007         -> sends both (5 min gap between cases)
#   ./run_regression.sh air-daily               -> sends the whole AIR_SINGLE_HOUSE_DAILY set
# Tenant: --tenant <name> (default india: today's config/, state/, runs/); every command of the run uses that tenant only.
#   ./run_regression.sh --send-first india-all  -> SEND-FIRST: every case sent first (emails one by one, gaps kept), then checked in 2 read-only windows
# Flags: --send-first [--windows N] (send all, then check in N parallel windows; 24-Dec)  --validate (after EACH case is sent: wait 3 min buffer, poll until Nexus shows it, validate the mapping; headed)  --dry-run (preview only, sends nothing)  --no-wait (no 5-minute gap)  --no-force (skip cases that fail screening)
export PYTHONUNBUFFERED=1   # show output immediately, even through a pipe
cd "$(dirname "$0")" && source .venv/bin/activate || exit 1
cases=(); dry=(); force=(--force); wait=(); validate=0; tenant=(); nopf=(); sendfirst=(); windows=(); fucases=(); clear=()
while [ $# -gt 0 ]; do
  a="$1"; shift
  case "$a" in
    --tenant) [ $# -gt 0 ] || { echo "--tenant needs a name"; exit 2; }; tenant=(--tenant "$1"); shift ;;
    --tenant=*) tenant=(--tenant "${a#--tenant=}") ;;
    air-daily) cases+=(REG-001 REG-002 REG-005 REG-009 REG-006 REG-007) ;;
    sea-daily) cases+=(SEA-REG-001 SEA-REG-002 SEA-REG-003 SEA-REG-004 SEA-REG-005 SEA-REG-006 SEA-REG-007 SEA-REG-008 SEA-REG-009) ;;
    --dry-run) dry=(--dry-run) ;;
    --validate) validate=1 ;;
    --send-first) sendfirst=(--send-first) ;;
    --clear-samples) clear=(--clear-samples) ;;
    --follow-up-case) [ $# -gt 0 ] || { echo "--follow-up-case needs a case id"; exit 2; }; fucases+=("$1"); shift ;;
    --windows) [ $# -gt 0 ] || { echo "--windows needs a number"; exit 2; }; windows=(--windows "$1"); shift ;;
    india-all) cases+=(REG-001 REG-002 REG-005 REG-006 REG-007 REG-009 REG-011 SEA-REG-001 SEA-REG-002 SEA-REG-003 SEA-REG-004 SEA-REG-005 SEA-REG-006 SEA-REG-007 SEA-REG-008 SEA-REG-009) ;;
    --no-wait) wait=(--interval 0) ;;
    --no-force) force=() ;;
    --no-preflight) nopf=(--no-preflight) ;;
    REG-*|SEA-REG-*|SEA-JPN-*|JPN-AIR-*|SEA-DXB-*|DXB-*|AMF-*|MH-*|SEA-MH-*|SEA-RT-*|JRT-*|SEA-JRT-*|DBL-*|UNR-*|RT-*|TC-*|SEA-TC-*) cases+=("$a") ;;
    *) echo "unknown argument: $a"; exit 2 ;;
  esac
done
[ ${#cases[@]} -eq 0 ] && { sed -n '2,8p' "$0"; exit 2; }
# The tenant's own log folder and mailbox come from its configuration (India: runs/_logs, the forward_to of config/settings.yaml).
info=$(python - "${tenant[1]:-}" <<'PY'
import sys
from nexus_agent.config import Config, ConfigError
try:
    cfg = Config(tenant=sys.argv[1] or None)
    cfg.validate()
except ConfigError as exc:
    print(f"ERROR\t{exc}"); sys.exit(0)
print(f"{cfg.runs_dir / '_logs'}\t{cfg.settings['gmail']['forward_to']}")
PY
)
IFS=$'\t' read -r logdir recipient <<< "$info"
[ "$logdir" = "ERROR" ] && { echo "Nothing was run. $recipient"; exit 2; }
if [ ${#dry[@]} -eq 1 ]; then echo "DRY-RUN (nothing is sent): ${cases[*]}"
else echo "SENDING to $recipient: ${cases[*]}  (old pre-alerts must be deleted in Nexus first)"; fi
# One run per execution: start it here (unless a parallel runner already gave this tenant a NEXUS_RUN_ID), every command inside joins it,
# and it is finalised ONCE at the end - also on Ctrl+C / kill (INTERRUPTED, with the results collected so far).
own_run=0
if [ ${#dry[@]} -eq 0 ] && [ -z "${NEXUS_RUN_ID:-}" ]; then
  NEXUS_RUN_ID=$(python -m nexus_agent "${tenant[@]}" run-start --label "${cases[*]}" 2>/dev/null | tail -1) && export NEXUS_RUN_ID && own_run=1
  echo "Run ID: $NEXUS_RUN_ID"
  trap 'python -m nexus_agent "${tenant[@]}" run-finalise "$NEXUS_RUN_ID" --interrupted 2>/dev/null; exit 130' INT TERM HUP
fi
# Nexus code version this run is validated against (read-only git fetch of the deployed tag; never stops the run)
[ ${#dry[@]} -eq 0 ] && mkdir -p "$logdir" && { timeout 600 python -m nexus_agent "${tenant[@]}" code-sync --quiet 2>&1 | grep -v -e "^\[nexus-agent\]" -e fontTools | tee -a "$logdir/run_$(date +%Y%m%d_%H%M%S).log" || echo "code sync skipped"; }
val=(); [ $validate -eq 1 ] && val=(--validate)      # validate right after each case is sent (headed browser, buffer + polling)
[ ${#sendfirst[@]} -gt 0 ] && { val=(); validate=1; }   # send-first: the suite checks in its own windows after all sends (validate=1 keeps uat-compare)
mkdir -p "$logdir"
python -m nexus_agent "${tenant[@]}" suite "${dry[@]}" "${nopf[@]}" "${force[@]}" "${wait[@]}" "${val[@]}" "${sendfirst[@]}" "${windows[@]}" "${clear[@]}" $([ ${#fucases[@]} -gt 0 ] && echo --follow-up-cases "${fucases[@]}") --cases "${cases[@]}" 2>&1 | grep --line-buffered -v -e fontTools -e "INFO nexus_agent.nexus.session" | tee -a "$logdir/run_$(date +%Y%m%d_%H%M%S).log"
[ ${#dry[@]} -eq 0 ] && [ $validate -eq 1 ] && python -m nexus_agent "${tenant[@]}" uat-compare --quiet --cases "${cases[@]}" 2>&1 | grep --line-buffered -v -e fontTools -e "^\[nexus-agent\]" | tee -a "$logdir/run_$(date +%Y%m%d_%H%M%S).log"   # PROD tenants: every finding vs the same sample on UAT
[ ${#dry[@]} -eq 0 ] && python -m nexus_agent "${tenant[@]}" runreport 2>&1 | grep --line-buffered -v -e fontTools -e "INFO nexus_agent" | tee -a "$logdir/run_$(date +%Y%m%d_%H%M%S).log"   # observations, bugs and passed bugs of this run
[ ${#dry[@]} -eq 0 ] && python -m nexus_agent "${tenant[@]}" upload-evidence 2>&1 | grep --line-buffered -v -e fontTools | tee -a "$logdir/run_$(date +%Y%m%d_%H%M%S).log"   # screenshots + report PDF of the day to the Drive evidence folder
if [ $own_run -eq 1 ]; then                      # finalise once, then ONE dashboard of this run, opened once
  python -m nexus_agent "${tenant[@]}" run-finalise "$NEXUS_RUN_ID" --no-open 2>/dev/null | tee -a "$logdir/run_$(date +%Y%m%d_%H%M%S).log"
  python -m nexus_agent dashboard --runs "$NEXUS_RUN_ID" 2>/dev/null | tee -a "$logdir/run_$(date +%Y%m%d_%H%M%S).log"
fi
exit 0
