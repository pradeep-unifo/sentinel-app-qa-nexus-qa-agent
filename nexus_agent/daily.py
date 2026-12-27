"""`./nx daily <step>`: the daily morning E2E run (user spec + decisions of 24-Dec-2026).

Steps, in the spec's order:
  morning  read-only: health of every section, bug rows waiting for a re-test (all tabs, PROD first), today's scope per section, and
           (unless --dry-run) the delete dry-run of our own agent-tagged pre-alerts per tenant. Writes the morning brief.
  go       the QA lead's ONE go for today: covers today's deletes of our own agent-tagged pre-alerts and every send. Valid today only.
  india    India UNI: re-test rows listed first, then delete our own pre-alerts of the scope, then send-first regression (2 windows).
  japan    Japan suite on UNI (profile japan_uni), both halves every day in two waves: delete -> wave A -> delete A (except keep)
           -> wave B (follow-up cases skip the 'already in Nexus' stop).
  dubai    Dubai UAT (org LAE; also the Dubai PROD bug rows): delete our own pre-alerts of the scope, then send-first regression.
  lin      OFFLINE import of the LIN PROD Auto-forwarding round (run with its own read-only tools in the Auto-forwarding folder).
  report   the consolidated daily QA report (./nx daily-report).
  status   what each step did today and what is waiting for the QA lead.
  retest-report  the simple re-test report from runs/_daily/<date>/retest_results.json (after the re-test pass).
  run      (27-Dec) the start command is the day's go; then india -> japan -> dubai -> lin -> report without stopping.

Gates (never skipped): india / japan / dubai need today's go; bug-sheet writes, new bugs and Cliq posts are never done here (they wait
for the QA lead's yes per row / go). A step that finished today is not repeated unless --force. --dry-run prints every command and gate
and opens nothing. Each step writes runs/_daily/<date>/<step>.json."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

STEPS = ("morning", "go", "india", "japan", "dubai", "lin", "retest-report", "report", "run", "status")
GATED = ("india", "japan", "dubai")
SECTIONS = {"india": "india", "japan": "japan_uni", "dubai": "dubai"}


def day_dir(root: Path, day: str | None = None) -> Path:
    d = Path(root) / "runs" / "_daily" / (day or date.today().isoformat())
    d.mkdir(parents=True, exist_ok=True)
    return d


def go_given(root: Path, day: str | None = None) -> bool:
    return (day_dir(root, day) / "go.json").exists()


def _write(root: Path, step: str, data: dict) -> Path:
    p = day_dir(root) / f"{step}.json"
    p.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return p


def _read(root: Path, step: str) -> dict:
    try:
        return json.loads((day_dir(root) / f"{step}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _nx(tenant: str, *args: str) -> list[str]:
    t = [] if tenant == "india" else ["--tenant", tenant]
    return [sys.executable, "-m", "nexus_agent", *t, *args]


def _rr(tenant: str, cases: list[str], follow_up: list[str] = ()) -> list[str]:
    t = [] if tenant == "india" else ["--tenant", tenant]
    fu = [x for c in follow_up for x in ("--follow-up-case", c)]
    return ["./run_regression.sh", *t, "--send-first", "--clear-samples", *fu, *cases]     # RULE 27-Dec: never stop for an existing sample


def plan(cfg_for, step: str) -> list[dict]:
    """The commands a step runs, in order: [{"what", "cmd"}]. cfg_for(tenant) -> Config. Pure apart from reading settings."""
    if step == "india":
        sc = list(cfg_for("india").settings.get("daily_scope") or [])
        return [{"what": "delete every pre-alert holding our samples (any sender, UAT rule)", "cmd": _nx("india", "delete", "--any-sender", *sc)},
                {"what": "send-first regression, 2 check windows", "cmd": _rr("india", sc)}]
    if step == "dubai":
        sc = list(cfg_for("dubai").settings.get("daily_scope") or [])
        return [{"what": "delete every pre-alert holding our samples (any sender, UAT rule)", "cmd": _nx("dubai", "delete", "--any-sender", *sc)},
                {"what": "send-first regression, 2 check windows", "cmd": _rr("dubai", sc)}]
    if step == "japan":
        waves = cfg_for("japan_uni").settings.get("daily_waves") or []
        every = [c for w in waves for c in w["cases"]]
        out = [{"what": "delete every pre-alert holding the Japan samples (any sender) of both waves", "cmd": _nx("japan_uni", "delete", "--any-sender", *every)}]
        for i, w in enumerate(waves):
            out.append({"what": f"wave {w['name']}: send-first, 2 check windows", "cmd": _rr("japan_uni", w["cases"], w.get("follow_up") or [])})
            if i < len(waves) - 1 and w.get("delete_after"):
                out.append({"what": f"delete wave {w['name']}'s pre-alerts, any sender (keep {', '.join(w.get('keep') or []) or '-'})",
                            "cmd": _nx("japan_uni", "delete", "--any-sender", *w["delete_after"])})
        return out
    return []


def _cases_of(cmd: list[str]) -> list[str]:
    """The case ids of a planned command (after 'delete', or the run_regression.sh arguments that are not flags)."""
    if "delete" in cmd:
        return [a for a in cmd[cmd.index("delete") + 1:] if not a.startswith("--")]
    fu = {cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a == "--follow-up-case"}
    out, skip = [], False
    for a in cmd[1:]:
        if skip:
            skip = False
            continue
        if a in ("--tenant", "--follow-up-case", "--windows"):
            skip = True
            continue
        if not a.startswith("--"):
            out.append(f"{a} (follow-up)" if a in fu else a)
    return out


def _run(cmd: list[str], root: Path, env: dict) -> dict:
    t0 = time.monotonic()
    print("  $ " + " ".join(cmd), flush=True)
    code = subprocess.run(cmd, cwd=root, env=env).returncode
    return {"cmd": " ".join(cmd), "exit": code, "minutes": round((time.monotonic() - t0) / 60, 1)}


def morning(cfg_for, root: Path, dry_run: bool = False) -> dict:
    from . import retest_list as RL
    out = {"step": "morning", "at": datetime.now().isoformat(timespec="seconds"), "health": {}, "retests": {}, "scope": {}, "deletes": {}}
    for sec, tenant in SECTIONS.items():
        c = cfg_for(tenant)
        try:
            c.validate()
            ok = "ok"
        except Exception as exc:                                    # a broken config is reported, never fatal for the brief
            ok = f"config problem: {exc}"[:200]
        sess = c.path(c.settings["nexus"]["session_file"])
        out["health"][sec] = {"tenant": tenant, "org": (c.settings.get("nexus") or {}).get("organisation_code"), "config": ok,
                              "session_saved": sess.exists(),
                              "session_age_h": round((time.time() - sess.stat().st_mtime) / 3600, 1) if sess.exists() else None,
                              "lock_outside_daily": c.tenant_lock_problem() or "allowed"}
    out["health"]["lin"] = {"tenant": "lin_prod", "state": "frozen; read-only Auto-forwarding comparison not built yet"}
    try:
        rows = RL.read_all(cfg_for("india"))
        out["health"]["sheets"] = "ok"
    except Exception as exc:
        rows, out["health"]["sheets"] = [], f"not reachable: {exc}"[:200]
    for key in ("india", "japan_uni", "dubai"):
        sel = [r for r in rows if r["section"] == key]
        out["retests"][key] = sel
        (day_dir(root) / f"retests_{key}.json").write_text(json.dumps(sel, indent=1, ensure_ascii=False), encoding="utf-8")
    for step in GATED:
        out["scope"][step] = [p["what"] + ": " + " ".join(_cases_of(p["cmd"])) for p in plan(cfg_for, step)]
    if not dry_run:                                                 # read-only: what the go would delete (our own rows only)
        env = {**os.environ, "NEXUS_DAILY_GO": date.today().isoformat()}
        for step in GATED:
            first = plan(cfg_for, step)[0]["cmd"]
            r = subprocess.run(first + ["--dry-run"], cwd=root, env=env, capture_output=True, text=True)
            out["deletes"][step] = [ln for ln in (r.stdout or "").splitlines() if "would delete" in ln or "BLOCKED" in ln or "Nothing" in ln][:60]
    out["waiting_for_you"] = ["go (./nx daily go): covers today's deletes of our own agent-tagged pre-alerts and all sends"]
    return out


def brief_md(m: dict) -> str:
    L = [f"# Morning brief {m['at'][:10]}", "", "## Health"]
    for k, v in m["health"].items():
        if isinstance(v, dict) and "config" in v:
            sess = f"session saved {v['session_age_h']} h ago" if v.get("session_saved") else "no saved session (log in first)"
            lock = "allowed" if v["lock_outside_daily"] == "allowed" else "locked outside the daily run (opens inside it)"
            L.append(f"- **{k}** ({v['tenant']}, org {v['org']}): config {v['config']}; {sess}; tenant lock {lock}")
        else:
            L.append(f"- **{k}**: {v.get('state') if isinstance(v, dict) else v}")
    L += ["", "## Bug rows waiting for a re-test (PROD rows first; verdicts need the QA check, sheet writes need a yes per row)"]
    for k, rows in m["retests"].items():
        L.append(f"- **{k}**: {len(rows)}" + ("" if not rows else ": " + "; ".join(f"{r['tab']} Sl {r['sl']}" for r in rows[:20])))
    L += ["", "## Today's plan"]
    for k, v in m["scope"].items():
        L += [f"- **{k}**"] + [f"  - {x}" for x in v]
    if m.get("deletes"):
        L += ["", "## What the go would delete (our own agent-tagged pre-alerts only)"]
        for k, v in m["deletes"].items():
            L += [f"- **{k}**: {len(v)} line(s)"] + [f"  - {x.strip()[:160]}" for x in v]
    L += ["", "## Waiting for you"] + [f"- {x}" for x in m["waiting_for_you"]]
    return "\n".join(L) + "\n"


LIN_ROUNDS = "Auto-forwarding_Pre-alerts_LIN_India_Tenant/runs/{day}/lin_prod_round*/lin_autoforward.json"


def lin_import(root: Path, day: str | None = None) -> int:
    """The LIN PROD Auto-forwarding round runs with its OWN read-only tools in the Auto-forwarding folder (that project's rule: no
    nexus_agent code runs against Nexus for it). This step only READS the round's lin_autoforward.json and its trace log, and writes
    the summary for the consolidated report (runs/_daily/<date>/lin_autoforward.json). Nothing in Nexus is opened."""
    import csv
    day = day or date.today().isoformat()
    files = sorted(Path(root).glob(LIN_ROUNDS.format(day=day)))
    if not files:
        _write(root, "lin", {"step": "lin", "status": "NO RESULTS", "at": datetime.now().isoformat(timespec="seconds"),
                             "note": f"no LIN PROD round results for {day} (run the round in the Auto-forwarding folder)"})
        print(f"lin: no LIN PROD round results for {day} yet ({LIN_ROUNDS.format(day=day)}).")
        return 3
    src = json.loads(files[-1].read_text(encoding="utf-8"))
    get = blocked = 0
    tl = files[-1].parent / "trace_log.csv"
    if tl.exists():
        for r in csv.DictReader(tl.open(encoding="utf-8")):
            a = (r.get("action") or "").upper()
            get += a.startswith("GET")
            blocked += "BLOCKED" in a
    findings = [{"ipa": f.get("ipa"), "document": f.get("document"), "field": " / ".join(x for x in (f.get("block"), f.get("label")) if x),
                 "doc_value": f.get("doc_value"), "ui": f.get("ui"), "api": f.get("api"),
                 "nanonets": f.get("nanonets") if f.get("nanonets") is not None else "not available", "class": f.get("class")}
                for f in src.get("findings") or []]
    out = {"source": str(files[-1]), "jobs": {"scope": src.get("jobs", {}).get("scope", "-"), "checked": src.get("jobs", {}).get("checked"),
                                              "carried": src.get("jobs", {}).get("carried", "-")},
           "guard": {"get": get, "blocked": blocked}, "findings": findings}
    (day_dir(root, day) / "lin_autoforward.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    _write(root, "lin", {"step": "lin", "status": "DONE", "at": datetime.now().isoformat(timespec="seconds"),
                         "note": f"{len(findings)} finding(s) from {files[-1].parent.name}"})
    print(f"lin: {len(findings)} finding(s) imported from {files[-1]}")
    return 0


CHAIN = ("india", "japan", "dubai", "lin", "report")


def run_chain(cfg_for, root: Path, dry_run: bool = False, force: bool = False) -> int:
    """`./nx daily run` (user 27-Dec-2026): the start command is the day's go; then India -> Japan (2 waves) -> Dubai -> LIN import ->
    consolidated report, one after another, never stopping: a failed or waiting step is recorded and the next one starts.
    The re-test pass (row by row, by the agent) and `daily retest-report` come BEFORE this chain."""
    if dry_run:
        print("daily run (dry run): records today's go, then: " + " -> ".join(CHAIN))
        for st in CHAIN:
            if st in GATED:
                run_step(st, cfg_for, root, dry_run=True)
        return 0
    if not go_given(root):
        run_step("go", cfg_for, root)
    if not _read(root, "morning"):
        run_step("morning", cfg_for, root)
    if not _read(root, "retest-report"):
        run_step("retest-report", cfg_for, root)
    results = {}
    for st in CHAIN:
        try:
            results[st] = run_step(st, cfg_for, root, force=force)
        except Exception as exc:                          # never stop the chain: record it and go on
            results[st] = f"error: {type(exc).__name__}: {str(exc)[:160]}"
            _write(root, st, {"step": st, "status": "ERROR", "at": datetime.now().isoformat(timespec="seconds"), "note": results[st]})
        print(f"daily run: {st} -> {results[st]}", flush=True)
    _write(root, "run", {"step": "run", "status": "DONE", "at": datetime.now().isoformat(timespec="seconds"),
                         "note": ", ".join(f"{k} {v}" for k, v in results.items())})
    print("\ndaily run finished. Next: triage, then the findings report goes to the QA lead for confirmation "
          "(nothing is written to the bug sheet or posted before that).")
    return 0


def run_step(step: str, cfg_for, root: Path, dry_run: bool = False, force: bool = False) -> int:
    if step not in STEPS:
        print(f"unknown step '{step}': use one of {', '.join(STEPS)}")
        return 2
    if step == "status":
        d = day_dir(root)
        print(f"Daily run {d.name}: go {'GIVEN' if go_given(root) else 'NOT given'}")
        for s in [x for x in STEPS if x != "status"]:
            x = _read(root, s)
            print(f"  {s:8} {x.get('status', '-'):14} {x.get('at', '')}  {x.get('note', '')}")
        return 0
    if step == "go":
        if dry_run:
            print("Dry run: would record today's go (deletes of our own agent-tagged pre-alerts + all sends, today only).")
            return 0
        _write(root, "go", {"step": "go", "status": "GIVEN", "at": datetime.now().isoformat(timespec="seconds"),
                            "covers": "today's deletes of our own agent-tagged pre-alerts and all sends (india, japan, dubai)"})
        print("Today's go is recorded (valid until midnight).")
        return 0
    if step == "morning":
        m = morning(cfg_for, root, dry_run)
        m["status"] = "DONE (dry run)" if dry_run else "DONE"
        _write(root, "morning", m)
        p = day_dir(root) / "morning_brief.md"
        p.write_text(brief_md(m), encoding="utf-8")
        print(f"Morning brief: {p}")
        return 0
    if step == "retest-report":
        from . import retest_report as RR
        p = RR.write(day_dir(root))
        rows = RR.load(day_dir(root))
        _write(root, "retest-report", {"step": "retest-report", "status": "DONE", "at": datetime.now().isoformat(timespec="seconds"),
                                        "note": RR.summary(rows), "file": str(p)})
        print(f"{RR.summary(rows)}\nRe-test report: {p}")
        return 0
    if step == "run":                                    # the whole regression chain, never stopping (user 27-Dec-2026)
        return run_chain(cfg_for, root, dry_run, force)
    if step == "report":
        from . import daily_report as DR
        p = DR.write(root)
        _write(root, "report", {"step": "report", "status": "DONE", "at": datetime.now().isoformat(timespec="seconds"), "file": str(p)})
        print(f"Daily QA report: {p}")
        return 0
    if step == "lin":                                    # OFFLINE: read the Auto-forwarding round's results (never opens Nexus)
        return lin_import(root)
    # gated steps
    prev = _read(root, step)
    if prev.get("status") == "DONE" and not force and not dry_run:
        print(f"{step}: already done today ({prev.get('at')}); use --force to run it again.")
        return 0
    steps = plan(cfg_for, step)
    rows = [r for r in json.loads((day_dir(root) / f"retests_{SECTIONS[step]}.json").read_text(encoding="utf-8"))] \
        if (day_dir(root) / f"retests_{SECTIONS[step]}.json").exists() else []
    print(f"{step}: {len(rows)} bug row(s) waiting for a re-test (listed first; verdicts by the QA check, sheet only after a yes per row)")
    for r in rows:
        print(f"  - {r['tab']} Sl {r['sl']} ({r['dev_status']}): {r['issue'][:100]}")
    if dry_run:
        print(f"{step} (dry run): gate = today's go ({'given' if go_given(root) else 'NOT given'}); would run:")
        for s in steps:
            print(f"  - {s['what']}\n    $ {' '.join(s['cmd'])}")
        return 0
    if not go_given(root):
        print(f"{step}: waiting for you - today's go is not given (./nx daily go). Nothing was deleted or sent.")
        _write(root, step, {"step": step, "status": "WAITING (go)", "at": datetime.now().isoformat(timespec="seconds")})
        return 3
    env = {**os.environ, "NEXUS_DAILY_GO": date.today().isoformat()}
    env.pop("NEXUS_RUN_ID", None)
    t0, done = datetime.now(), []
    _write(root, step, {"step": step, "status": "RUNNING", "at": t0.isoformat(timespec="seconds")})
    for s in steps:
        print(f"\n{step}: {s['what']}", flush=True)
        done.append({"what": s["what"], **_run(s["cmd"], root, env)})
    mins = round((datetime.now() - t0).total_seconds() / 60, 1)
    _write(root, step, {"step": step, "status": "DONE", "at": t0.isoformat(timespec="seconds"), "minutes": mins, "commands": done,
                        "note": f"{mins} min"})
    print(f"\n{step}: done in {mins} min")
    return 0
