"""Nightly cleanup of the India UNI UAT tenant (approved by the QA owner, 15-Dec-2026).

After the day's regression it deletes, so the next morning's pre-send check is clear:
  * DEVELOPER / TEAMMATE copies of our regression samples (rows found by the samples' bill numbers, FJ references and earlier job ids);
  * the AGENT'S OWN regression rows, once that day's evidence is in Google Drive.
It never touches a row that matches none of our samples, a job named in an open bug-sheet row, or a job on `nightly_cleanup.protect_ipas`.

Independent of the regression flow: it reuses cleanup._preflight (read-only search) and cleanup.delete_ipa (one named job, dialog-checked),
changes neither, and adds no database table (logs are files under runs/_cleanup/<date>/).

Guards (all must pass before a browser opens): tenant india, org UNI, profile uat, the configured URL, safety.yaml tenant_lock = [india]
only, no regression command running, no open India run of today. Mode comes from settings `nightly_cleanup.mode` (dry_run | execute);
--dry-run always wins. A per-night cap stops the deletion entirely when more rows qualify than expected (a wrong search would otherwise
delete too much).
Exit codes: 0 done, 1 some deletes failed, 2 a guard refused / session expired, 3 cap exceeded (nothing deleted).
"""
from __future__ import annotations

import csv
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from .config import Config

log = logging.getLogger(__name__)

IPA_RX = re.compile(r"IPA\s*[/-]\s*(\d+)\s*[/-]\s*(\d{4})\s*-\s*(\d{2})", re.IGNORECASE)
CLOSED_WORDS = ("resolved", "fixed", "passed", "closed", "not an issue", "not a bug", "duplicate", "rejected", "ignore")
OPEN_WORDS = ("not resolved", "issue not resolved", "not fixed", "reopen", "repeated", "failed")
BUSY_CMDS = ("suite", "validate", "validate-run", "validate-master", "validate-house", "validate-docs", "validate-drafts",
             "validate-directbl", "validate-mhfields", "preflight", "delete", "phase", "forward", "send-local", "run")
REQUIRED = {"tenant": "india", "org": "UNI", "profile": "uat"}


def settings(cfg: Config) -> dict:
    return cfg.settings.get("nightly_cleanup") or {}


def norm_ipa(text: str) -> list[str]:
    """Every job id in a cell, as IPA/<n>/<yyyy>-<yy> ('IPA-3439-2026-27' and 'IPA/3439/2026-27' are the same job)."""
    return [f"IPA/{int(n)}/{y}-{s}" for n, y, s in IPA_RX.findall(text or "")]


# --- guards -------------------------------------------------------------------------------------------------------------------------
def tenant_problem(cfg: Config) -> str | None:
    """None when this is the India UNI UAT tenant and the safety lock allows only India; else the reason to stop."""
    org = str(cfg.settings.get("nexus", {}).get("organisation_code", ""))
    if cfg.tenant != REQUIRED["tenant"]:
        return f"tenant is '{cfg.tenant}', the nightly cleanup runs only on 'india'"
    if org != REQUIRED["org"]:
        return f"organisation is '{org}', the nightly cleanup runs only on 'UNI'"
    if (getattr(cfg, "profile", "") or "uat") != REQUIRED["profile"]:
        return f"profile is '{cfg.profile}', the nightly cleanup runs only on 'uat'"
    want = str(settings(cfg).get("base_url", "")).rstrip("/")
    if want and str(getattr(cfg, "base_url", "")).rstrip("/") != want:
        return f"Nexus URL is '{cfg.base_url}', expected '{want}'"
    allowed = [str(t).strip().lower() for t in ((cfg.safety.get("tenant_lock") or {}).get("allowed_tenants") or [])]
    if allowed != ["india"]:
        return f"config/safety.yaml tenant_lock.allowed_tenants is {allowed}; the cleanup needs it locked to [india] only"
    return None


def busy_processes(own_pid: int | None = None) -> list[str]:
    """Regression commands running right now (any tenant: a send elsewhere still shares the browser profile and the mailbox)."""
    own = {own_pid or os.getpid(), os.getppid()}
    out = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit() or int(p.name) in own:
            continue
        try:
            cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            continue
        if "nightly-cleanup" in cmd:
            continue
        if re.search(r"run_regression\.sh|run_parallel\.sh", cmd) or \
                re.search(r"-m nexus_agent\b.*\s(" + "|".join(map(re.escape, BUSY_CMDS)) + r")(\s|$)", cmd):
            out.append(f"{p.name}: {cmd[:120]}")
    return out


def open_runs_today(cfg: Config, today: str | None = None) -> list[str]:
    """India runs of today that have not finished (state not COMPLETED / FAILED / INTERRUPTED)."""
    from .execution import STATES_FINAL
    day = Path(cfg.runs_dir) / (today or datetime.now().strftime("%Y-%m-%d"))
    out = []
    for m in sorted(day.glob("IND-*/manifest.json")) if day.is_dir() else []:
        try:
            state = json.loads(m.read_text()).get("state", "")
        except (OSError, ValueError):
            continue
        if state not in STATES_FINAL:
            out.append(f"{m.parent.name} ({state})")
    return out


# --- scope --------------------------------------------------------------------------------------------------------------------------
def case_ids(cfg: Config) -> list[str]:
    """Every India regression case that has sample files (Air, Sea, extra cases): the samples whose copies are looked for."""
    from . import testsuite as T
    cases = []
    for reader in (T.read_cases, T.read_sea_cases, T.read_extra_cases):
        try:
            cases += [c.id for c in reader(cfg)]
        except Exception as exc:
            log.warning("could not read cases via %s: %s", reader.__name__, exc)
    cases += list((cfg.settings.get("air_manifest_scenarios", {}).get("cases") or {}).keys())
    skip = {str(c).upper() for c in settings(cfg).get("skip_cases") or []}
    out = []
    for cid in dict.fromkeys(c.upper() for c in cases):
        if cid in skip:
            continue
        if T.sample_files(cfg, SimpleNamespace(id=cid)):
            out.append(cid)
    return out


def protected_from_bugs(cfg: Config, sheets=None) -> dict[str, str]:
    """{IPA: why} for every job named in an OPEN row of the India bug tabs (read-only). Raises when a tab cannot be read: without this list
    nothing may be deleted."""
    tabs = settings(cfg).get("bug_tabs") or []
    if not tabs:
        return {}
    from . import bugs as B
    sheets = sheets or B.sheets_service(cfg)
    out: dict[str, str] = {}
    for t in tabs:
        rows = sheets.spreadsheets().values().get(spreadsheetId=t["spreadsheet_id"], range=f"'{t['tab']}'!A1:Q2000").execute().get("values", [])
        if not rows:
            continue
        head = [str(h).strip().lower() for h in rows[0]]
        cols = {k: next((i for i, h in enumerate(head) if h.startswith(k)), None) for k in ("job", "status", "re-test status", "sl")}
        for r in rows[1:]:
            cell = lambda k: str(r[cols[k]]).strip() if cols[k] is not None and cols[k] < len(r) else ""
            ipas = norm_ipa(cell("job"))
            if not ipas or not is_open(cell("status"), cell("re-test status")):
                continue
            for ipa in ipas:
                out.setdefault(ipa, f"named in an open bug row ({t['tab']} Sl {cell('sl') or '?'}: status '{cell('status')}', re-test '{cell('re-test status')}')")
    return out


def is_open(status: str, retest: str) -> bool:
    """A bug row is open unless its re-test says it is resolved, or its status closes it. A 'Not Resolved' re-test is always open."""
    s, r = status.lower(), retest.lower()
    if any(w in r for w in OPEN_WORDS):
        return True
    if r and any(w in r for w in CLOSED_WORDS):
        return False
    if any(w in s for w in OPEN_WORDS):
        return True
    return not (s and any(w in s for w in CLOSED_WORDS) and "development" not in s)


def received_day(received: str) -> str:
    m = re.match(r"(\d{2})-(\d{2})-(\d{4})", received or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def classify(found: dict[str, list[dict]], protect: dict[str, str], evidence_days: set[str]) -> list[dict]:
    """One decision per job (a job matched by several cases is listed once, with every case). action = delete | skip."""
    jobs: dict[str, dict] = {}
    for case_id, rows in found.items():
        for r in rows:
            j = jobs.setdefault(r["ipa"], {"ipa": r["ipa"], "tab": r.get("tab", ""), "subject": r.get("subject", ""), "from": r.get("from", ""),
                                           "received": r.get("received", ""), "cases": [], "own": False, "matched": []})
            j["cases"].append(case_id)
            j["own"] |= bool(r.get("own"))
            j["matched"] += [t for t in r.get("terms", []) if t not in j["matched"]]
    out = []
    for ipa, j in sorted(jobs.items(), key=lambda kv: int(re.search(r"/(\d+)/", kv[0]).group(1)) if re.search(r"/(\d+)/", kv[0]) else 0):
        j["owner"] = "agent" if j["own"] else "developer/teammate"
        if ipa in protect:
            j.update(action="skip", reason=protect[ipa])
        elif j["own"] and received_day(j["received"]) not in evidence_days:
            j.update(action="skip", reason=f"agent's own row of {received_day(j['received']) or 'an unknown day'}: that day's evidence is not in Drive yet")
        else:
            j.update(action="delete", reason="agent's own regression row (evidence in Drive)" if j["own"] else "developer/teammate copy of a regression sample")
        out.append(j)
    return out


# --- run ----------------------------------------------------------------------------------------------------------------------------
class Logger:
    def __init__(self, folder: Path, out=print):
        self.folder, self.out = folder, out
        folder.mkdir(parents=True, exist_ok=True)
        self.fh = open(folder / "cleanup.log", "a", encoding="utf-8")

    def __call__(self, msg: str) -> None:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
        self.fh.write(line + "\n"); self.fh.flush()
        self.out(msg)


def write_outputs(folder: Path, jobs: list[dict], meta: dict) -> None:
    fields = ["ipa", "action", "result", "owner", "tab", "from", "received", "cases", "subject", "reason", "matched"]
    with open(folder / "cleanup.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for j in jobs:
            w.writerow({**j, "cases": " ".join(j["cases"]), "matched": ", ".join(j["matched"])})
    (folder / "cleanup.json").write_text(json.dumps({**meta, "jobs": jobs}, indent=1, default=str))


def outside_window(st: dict, now: datetime, manual: bool = False) -> str:
    """'' when the cleanup may run now. The timer can fire late (a laptop that slept through the 17:00 timer runs it on wake-up, e.g. 08:29):
    outside nightly_cleanup.window (default 19:00-23:59) it refuses, so it never runs into the morning regression. A confirmed manual run
    (--execute / --only) is not limited."""
    if manual:
        return ""
    start, end = str(st.get("window", "19:00-23:59")).split("-")
    t = now.strftime("%H:%M")
    return "" if start <= t <= end else f"outside the evening window {start}-{end} (now {t}); the cleanup waits for the next evening"


def run(cfg: Config, dry_run: bool | None = None, headless: bool = False, out=print, today: str | None = None,
        execute: bool = False, only: list[str] | None = None) -> int:
    """execute=True overrides a settings mode of dry_run (a one-off, confirmed run); only = the confirmed job list: any other job found
    is skipped, never deleted."""
    st = settings(cfg)
    stamp = datetime.now().strftime("%H%M%S")
    folder = Path(cfg.runs_dir) / "_cleanup" / (today or datetime.now().strftime("%Y-%m-%d")) / stamp
    say = Logger(folder, out)
    mode = "dry_run" if dry_run or (not execute and str(st.get("mode", "dry_run")).lower() != "execute") else "execute"
    allow = {n for x in (only or []) for n in norm_ipa(str(x))} if only else None
    say(f"nightly cleanup start: tenant={cfg.tenant} org={cfg.settings.get('nexus', {}).get('organisation_code')} mode={mode}")
    meta = {"started": datetime.now().isoformat(timespec="seconds"), "mode": mode, "tenant": cfg.tenant}

    if not st.get("enabled", False):
        say("REFUSED: nightly_cleanup.enabled is false in settings"); return 2
    win = outside_window(st, datetime.now(), manual=execute or bool(only))
    if win:
        say(f"REFUSED: {win}"); return 2
    problem = tenant_problem(cfg)
    if problem:
        say(f"REFUSED: {problem}"); return 2
    busy = busy_processes()
    if busy:
        say("REFUSED: a regression command is running, the cleanup waits for the next evening:\n  " + "\n  ".join(busy)); return 2
    still = open_runs_today(cfg, today)
    if still:
        say(f"REFUSED: today's India run is not finished: {', '.join(still)}"); return 2

    cases = case_ids(cfg)
    say(f"scope: {len(cases)} cases with samples: {' '.join(cases)}")
    try:
        protect = protected_from_bugs(cfg)
    except Exception as exc:
        say(f"REFUSED: the bug sheets could not be read, so open-bug jobs cannot be protected ({type(exc).__name__}: {str(exc)[:160]})"); return 2
    for ipa in settings(cfg).get("protect_ipas") or []:
        for n in norm_ipa(str(ipa)):
            protect.setdefault(n, "on nightly_cleanup.protect_ipas")
    say(f"protected jobs: {len(protect)} (open bug rows + protect_ipas)")
    from .drive_evidence import _state as drive_state
    try:
        evidence_days = set(json.loads(drive_state(cfg).read_text()).keys())
    except (OSError, ValueError):
        evidence_days = set()

    from . import cleanup as CL
    from .nexus.session import NexusSession, SessionExpired
    from .nexus.uat import UatPages
    failed = False
    try:
        with NexusSession(cfg, headless=headless) as sess:                         # read-only: write guard on, no writes allowed
            sess.ensure_logged_in()
            ui0 = UatPages(sess.page, cfg)
            try:
                ui0.open_list()
            except Exception:
                pass
            body = sess.page.locator("body").inner_text()
            if "permission to view" in body.lower():
                say("REFUSED: Nexus says this account has no permission to view Pre-Alerts and Others (role/permission change); nothing searched or deleted")
                return 2
            found = CL._preflight(cfg, cases, UatPages(sess.page, cfg), lambda m: say("  " + m.splitlines()[0][:200]))
    except SessionExpired as exc:
        say(f"REFUSED: {exc}"); return 2
    except Exception as exc:                                                         # a search failure: nothing is deleted, the log says why
        import traceback
        say(f"STOPPED: the search failed, nothing deleted ({type(exc).__name__}: {str(exc).splitlines()[0][:160] if str(exc) else ''})")
        say(traceback.format_exc()[-1500:])
        return 2
    jobs = classify(found, protect, evidence_days)
    if allow is not None:
        say(f"confirmed list (--only): {len(allow)} job(s); any other job found is skipped")
        for j in jobs:
            if j["action"] == "delete" and j["ipa"] not in allow:
                j["action"], j["reason"] = "skip", "not on the confirmed list (--only)"
        seen = {j["ipa"] for j in jobs}
        for ipa in sorted(allow - seen):
            say(f"  note: {ipa} is on the confirmed list but the search did not find it (not deleted)")
    todo = [j for j in jobs if j["action"] == "delete"]
    say(f"identified {len(jobs)} job(s): {len(todo)} to delete, {len(jobs) - len(todo)} skipped")
    for j in jobs:
        say(f"  {j['action'].upper():6} {j['ipa']:18} {j['owner']:18} {j['from']:32} {j['received']:22} [{' '.join(j['cases'])}] {j['reason']}")
        j["result"] = "skipped" if j["action"] == "skip" else ("would delete (dry run)" if mode == "dry_run" else "")

    cap = int(st.get("max_deletes", 40))
    if mode == "execute" and len(todo) > cap:
        say(f"STOPPED: {len(todo)} jobs qualify, more than the cap of {cap}; nothing deleted (check the list, raise nightly_cleanup.max_deletes if right)")
        for j in todo:
            j["result"] = "not deleted (cap exceeded)"
        write_outputs(folder, jobs, {**meta, "outcome": "cap exceeded"}); return 3

    if mode == "execute" and todo:
        streak = 0
        ev = folder / "screens"; ev.mkdir(exist_ok=True)
        try:
            with NexusSession(cfg, headless=headless, allow_writes={"delete_job"}) as sess:    # the only write: the pre-alert delete
                sess.ensure_logged_in()
                ui = UatPages(sess.page, cfg)
                for j in todo:
                    try:
                        res = CL.delete_ipa(ui, j["ipa"], ev)[0]["result"]
                    except Exception as exc:
                        res = f"FAILED: {type(exc).__name__}: {str(exc)[:140]}"
                    if res.startswith("not found"):
                        res = "already gone (removed with its thread or by someone else)"
                    j["result"] = res
                    bad = res.startswith("FAILED")
                    failed |= bad
                    streak = streak + 1 if bad else 0
                    say(f"  {'FAILED' if bad else 'done  '} {j['ipa']:18} {res}")
                    if streak >= 3:
                        say("STOPPED: 3 deletes failed in a row; the rest is left for the next run")
                        for k in todo:
                            if not k.get("result"):
                                k["result"] = "not attempted (stopped after 3 failures)"
                        break
                touched = sorted({c for j in todo for c in j["cases"]})
                if touched:
                    say("verify: pre-send check of the touched cases")
                    after = CL._preflight(cfg, touched, ui, lambda m: say("  " + m.splitlines()[0][:200]))
                    clear = [c for c, rows in after.items() if not rows]
                    say(f"verify: {len(clear)}/{len(touched)} cases CLEAR; still blocked: {', '.join(c for c in touched if c not in clear) or 'none'}")
                    meta["clear_after"] = clear
        except SessionExpired as exc:
            say(f"STOPPED: {exc}"); failed = True

    counts = {k: sum(1 for j in jobs if (j.get("result") or "").startswith(k)) for k in ("deleted", "already gone", "skipped", "FAILED", "would delete")}
    summary = (f"nightly cleanup ({mode}): identified {len(jobs)}, deleted {counts['deleted']}, already gone {counts['already gone']}, "
               f"skipped {counts['skipped']}, failed {counts['FAILED']}" + (f", would delete {counts['would delete']}" if mode == "dry_run" else ""))
    say(summary)
    write_outputs(folder, jobs, {**meta, "outcome": summary, "finished": datetime.now().isoformat(timespec="seconds")})
    say(f"log: {folder}")
    try:
        from .devlog import append_log
        append_log(cfg.path("docs/PROGRESS_LOG.md"), f"{summary}. Log {folder.relative_to(cfg.runs_dir.parent) if cfg.runs_dir.parent in folder.parents else folder}")
    except Exception as exc:
        log.warning("could not add the progress-log line: %s", exc)
    return 1 if failed else 0
