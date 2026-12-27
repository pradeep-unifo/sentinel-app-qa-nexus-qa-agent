"""Send-first pipeline (user go 24-Dec-2026, daily morning E2E plan): send ALL of a tenant's cases first, then check them in N read-only
browser windows in parallel.

Why: in the case-by-case run each case waits ~4 min for Nexus before the next one is sent (India 16 cases = 2 h 28 m on 15-Dec). Here
Nexus processes the earlier cases while the later ones are sent, and the checks are split over N windows.

What does NOT change:
- emails are still sent strictly one by one, >= email_gap_seconds apart (Nexus groups emails that arrive together wrongly);
- every case is checked by the same `validate-run` code (mapping, Master, House, documents, checker steps 1-4), read-only;
- the windows join the suite's run (NEXUS_RUN_ID), so the run report is one run;
- only cases that were actually SENT are checked (a case held by the pre-send check is not waited for)."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time

log = logging.getLogger(__name__)


def sent_cases(rows: list[dict]) -> list[str]:
    """Case ids with at least one SENT email, in send order."""
    out: list[str] = []
    for r in rows:
        if r.get("status") == "SENT" and r["case_id"] not in out:
            out.append(r["case_id"])
    return out


def split(cases: list[str], n: int) -> list[list[str]]:
    """Interleaved split in send order: window i gets cases i, i+n, i+2n ... (each window starts on an early case, the load is even).
    Every case is in exactly one window; empty windows are dropped."""
    n = max(1, int(n))
    return [w for w in (cases[i::n] for i in range(n)) if w]


def run_windows(tenant: str, cases: list[str], n: int, run_id: str | None, stagger_s: float = 20,
                popen=subprocess.Popen, sleep=time.sleep) -> int:
    """Starts one `validate-run` process per window (headed browsers, `stagger_s` apart so they do not log in at the same moment) and
    waits for all. Returns 0 when every window finished cleanly, else the highest exit code."""
    groups = split(cases, n)
    env = {**os.environ}
    if run_id:
        env["NEXUS_RUN_ID"] = run_id
    env["NEXUS_LIVE_NO_OPEN"] = "1"
    procs = []
    for i, g in enumerate(groups):
        if i:
            sleep(stagger_s)
        cmd = [sys.executable, "-m", "nexus_agent", "--tenant", tenant, "validate-run", "--cases", *g]
        print(f"check window {i + 1}/{len(groups)}: {' '.join(g)}", flush=True)
        procs.append(popen(cmd, env=env))
    rc = 0
    for i, p in enumerate(procs):
        code = p.wait()
        print(f"check window {i + 1} finished (exit {code})", flush=True)
        rc = max(rc, code or 0)
    return rc
