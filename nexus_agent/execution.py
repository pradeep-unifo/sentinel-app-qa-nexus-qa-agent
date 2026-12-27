"""One execution = one Run: a run ID, a lifecycle, every scenario's steps collected in one place, finalised ONCE.

Stage 1 of the reporting redesign (approved 27 Nov 2026). Nothing here changes a check's outcome: the collector only records what the
existing commands already decided (send rows, mapping rows, field-check results) and maps their verdicts to the standard statuses.

Run ID      <TEN>-<yyyymmdd>-<nnn> (IND / JPN / DXB), folder <runs_dir>/<yyyy-mm-dd>/<RUN-ID>/
Lifecycle   INITIALISED -> RUNNING -> FINALISING -> COMPLETED | FAILED (the run itself crashed) | INTERRUPTED (Ctrl+C / SIGTERM / kill)
Sharing     a shell runner (run_regression.sh, run_parallel.sh) starts the run (`nx run-start`) and exports NEXUS_RUN_ID; every ./nx command
            of that tenant inside it ATTACHES to the run instead of making its own; the runner finalises once (`nx run-finalise`).
            A command started on its own owns a fresh run and finalises it when it ends.
Storage     results.jsonl (append-only, one line per step event, file-locked: safe for several processes) + manifest.json.
Finalise    data.json, report/summary.csv (one row per scenario), report/details.csv (one row per step). Same input -> same files, no
            duplicates; a report error is recorded in the manifest and never touches results.jsonl or the scenario outcomes.
Statuses    PASSED, FAILED, BLOCKED, SKIPPED, ERROR (+ NOT_EXECUTED for steps after a stop). REVIEW / NOT_VERIFIABLE rows do not change a
            status: they are counted as 'needs a look'. Pass % = PASSED / (scenarios - SKIPPED).
"""
from __future__ import annotations

import csv
import fcntl
import hashlib
import json
import os
import re
import signal
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

PREFIX = {"india": "IND", "japan": "JPN", "japan_uni": "JUN", "dubai": "DXB", "dubai_prod": "DUB", "lin_prod": "LNP"}   # every tenant needs one: tenant_of() maps a run ID back
STATES_FINAL = ("COMPLETED", "FAILED", "INTERRUPTED")
STATUSES = ("PASSED", "FAILED", "BLOCKED", "SKIPPED", "ERROR")
STEPS = ("Pre-send check", "Email sent", "Pre-alert in Nexus", "Document mapping", "Master fields", "House fields", "Manifest fields",
         "Invoice fields", "Packing List fields", "Debit Note fields", "Shipper Document fields")
CHECK_STEP = {"Master": "Master fields", "House": "House fields", "Manifest": "Manifest fields", "Invoice": "Invoice fields",
              "Packing List": "Packing List fields", "Debit Note": "Debit Note fields", "Shipper Document": "Shipper Document fields"}
SEND_STATUS = {"SENT": "PASSED", "DRY_RUN": "SKIPPED", "ALREADY_SENT": "SKIPPED", "SEND_FAILED": "ERROR", "SCREENING_FAILED": "BLOCKED"}
VERDICT = {"PASS": "PASSED", "KNOWN": "PASSED", "FAIL": "FAILED", "ERROR": "ERROR"}
ENV_RUN = "NEXUS_RUN_ID"

_current: "Run | None" = None


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def tenant_of(run_id: str) -> str:
    p = run_id.split("-")[0]
    return next((t for t, x in PREFIX.items() if x == p), "")


class Run:
    def __init__(self, cfg, run_id: str, owned: bool):
        self.cfg, self.run_id, self.owned = cfg, run_id, owned
        day = datetime.strptime(run_id.split("-")[1], "%Y%m%d").strftime("%Y-%m-%d")
        self.dir = Path(cfg.runs_dir) / day / run_id
        self.results = self.dir / "results.jsonl"
        self.manifest_path = self.dir / "manifest.json"

    # --- creation -------------------------------------------------------------------------------------------------------------
    @classmethod
    def new_id(cls, cfg) -> str:
        """Next free <TEN>-<yyyymmdd>-<nnn> of this tenant today (file-locked: parallel starts get different numbers)."""
        prefix = f"{PREFIX.get(cfg.tenant, cfg.tenant[:3].upper())}-{datetime.now():%Y%m%d}-"
        day_dir = Path(cfg.runs_dir) / f"{datetime.now():%Y-%m-%d}"
        with _locked(day_dir / ".run_id.lock"):
            used = [int(m.group(1)) for p in (day_dir.iterdir() if day_dir.is_dir() else [])
                    for m in [re.fullmatch(re.escape(prefix) + r"(\d{3})", p.name)] if m]
            run_id = f"{prefix}{(max(used) + 1 if used else 1):03d}"
            (day_dir / run_id).mkdir(parents=True)
        return run_id

    @classmethod
    def start(cls, cfg, label: str = "", owned: bool = True) -> "Run":
        run = cls(cfg, cls.new_id(cfg), owned)
        run._write_manifest({"run_id": run.run_id, "tenant": cfg.tenant, "organisation": str(cfg.settings["nexus"].get("organisation_code", "")),
                             "environment": getattr(cfg, "profile", "") or "uat", "nexus": getattr(cfg, "base_url", ""),
                             "label": label, "state": "INITIALISED", "created_at": now(), "commands": [], "interrupted": False})
        run._update(state="RUNNING", started_at=now())
        return run

    @classmethod
    def open(cls, cfg, cmd: str, label: str = "") -> "Run":
        """Attach to NEXUS_RUN_ID when it is a run of THIS tenant that is still open; else start (and own) a new run."""
        rid = os.getenv(ENV_RUN, "")
        if rid and tenant_of(rid) == cfg.tenant:
            run = cls(cfg, rid, owned=False)
            if run.manifest_path.exists() and run.manifest().get("state") not in STATES_FINAL:
                run._update(commands=run.manifest().get("commands", []) + [{"cmd": cmd, "label": label, "at": now()}])
                return run
        run = cls.start(cfg, label or cmd, owned=True)
        run._update(commands=[{"cmd": cmd, "label": label, "at": now()}])
        return run

    # --- manifest -------------------------------------------------------------------------------------------------------------
    def manifest(self) -> dict:
        try:
            return json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _write_manifest(self, data: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.manifest_path)

    def _update(self, **kw) -> None:
        with _locked(self.dir / ".manifest.lock"):
            m = self.manifest()
            m.update(kw)
            self._write_manifest(m)

    # --- recording ------------------------------------------------------------------------------------------------------------
    def step(self, case_id: str, step: str, status: str, *, expected: str = "", actual: str = "", reason: str = "",
             evidence: list[str] | None = None, started: str | None = None, ended: str | None = None, review: int = 0,
             source: str = "") -> None:
        """Appends one step event. Several events of the same (case, step) are merged at finalise (latest outcome wins)."""
        rec = {"case_id": case_id, "step": step, "status": status, "expected": expected, "actual": actual, "reason": reason,
               "evidence": [str(e) for e in (evidence or []) if e], "started": started, "ended": ended or now(), "review": review,
               "source": source, "at": now()}
        with _locked(self.dir / ".results.lock"):
            with open(self.results, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def events(self) -> list[dict]:
        if not self.results.exists():
            return []
        out = []
        for line in self.results.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except Exception:
                continue                                   # a half-written line of a killed process: skipped, the rest is kept
        return out

    # --- finalise -------------------------------------------------------------------------------------------------------------
    def finalise(self, state: str | None = None) -> dict:
        """Builds data.json + report/summary.csv + report/details.csv ONCE per input. Calling it again with the same results changes
        nothing; results added later (a late command) re-finalise into the same files. Returns the manifest."""
        with _locked(self.dir / ".finalise.lock"):
            m = self.manifest()
            raw = self.results.read_bytes() if self.results.exists() else b""
            digest = hashlib.sha256(raw).hexdigest()
            final = state or ("INTERRUPTED" if m.get("interrupted") else "COMPLETED")
            if m.get("state") in STATES_FINAL and m.get("results_sha256") == digest and m.get("state") == final:
                return m                                   # idempotent: same results, already finalised
            self._update(state="FINALISING")
            data = build(self)
            data["final_state"] = final                      # the report shows the state the run ends in, not FINALISING
            report_error = ""
            try:
                write_outputs(self, data)
            except Exception as exc:                       # the results stay as they are; the error is recorded apart
                report_error = f"{type(exc).__name__}: {exc}"
            self._update(state=final, finalised_at=now(), results_sha256=digest, report_error=report_error,
                         counts=data["counts"], outcome=data["outcome"])
            return self.manifest()


# --- building the scenarios -------------------------------------------------------------------------------------------------------
def _merge(events: list[dict]) -> dict[tuple[str, str], dict]:
    merged: dict[tuple[str, str], dict] = {}
    for e in events:
        k = (e["case_id"], e["step"])
        old = merged.get(k)
        if old is None:
            merged[k] = dict(e)
            continue
        new = dict(old)
        for f in ("status", "expected", "actual", "reason", "source", "review"):
            if e.get(f) not in (None, "", 0):
                new[f] = e[f]
        new["evidence"] = list(dict.fromkeys(old.get("evidence", []) + e.get("evidence", [])))
        starts = [x for x in (old.get("started"), e.get("started")) if x]
        new["started"] = min(starts) if starts else None
        if old.get("started") and not e.get("started"):     # a later untimed copy of a timed step keeps the step's own end time
            new["ended"] = old.get("ended")
        elif e.get("started") and not old.get("started"):
            new["ended"] = e.get("ended")
        else:
            new["ended"] = max(x for x in (old.get("ended"), e.get("ended")) if x)
        merged[k] = new
    return merged


CHECKS = STEPS[STEPS.index("Pre-alert in Nexus"):]          # the steps that verify something in Nexus


def scenario_status(steps: list[dict]) -> str:
    """FAILED > ERROR > BLOCKED; PASSED only when at least one check in Nexus ran and passed (sending alone is not a pass);
    anything else (not sent, sent but not validated in this run) is SKIPPED."""
    st = {s["status"] for s in steps}
    for s in ("FAILED", "ERROR", "BLOCKED"):
        if s in st:
            return s
    if any(s["status"] == "PASSED" and s["step"] in CHECKS for s in steps) and \
            not any(s["status"] == "SKIPPED" and s["step"] == "Email sent" for s in steps):
        return "PASSED"
    return "SKIPPED"


def skip_reason(steps: list[dict]) -> str:
    sent = next((s for s in steps if s["step"] == "Email sent"), None)
    if sent and sent["status"] == "SKIPPED":
        return f"Email sent: {sent['reason'] or sent['actual']}"
    if not any(s["step"] in CHECKS for s in steps):
        return "sent, but not checked in Nexus in this run"
    return ""


def _module(case_id: str) -> str:
    return "Sea" if case_id.upper().startswith("SEA-") else "Air"


def _dur(a: str | None, b: str | None) -> float | None:
    try:
        return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds(), 1)
    except Exception:
        return None


def build(run: Run) -> dict:
    m = run.manifest()
    merged = _merge(run.events())
    cases_meta = {}
    try:
        from . import testsuite as T
        ids = {c for c, _ in merged}
        cases_meta = {c.id: c for c in T.read_cases_for(run.cfg, ids)} if ids else {}
    except Exception:
        pass
    scenarios = []
    for cid in dict.fromkeys(c for c, _ in merged):
        steps = sorted((v for (c, _), v in merged.items() if c == cid),
                       key=lambda s: STEPS.index(s["step"]) if s["step"] in STEPS else len(STEPS))
        ran = {s["step"] for s in steps}
        early = ("Pre-send check", "Email sent", "Pre-alert in Nexus")
        stop = next((s for s in steps if s["step"] in early and s["status"] != "PASSED"), None)
        if stop is not None:                         # the core checks that could not run after an early stop (never invented as results)
            for name in ("Pre-alert in Nexus", "Document mapping", "Master fields", "House fields"):
                if name not in ran and STEPS.index(name) > STEPS.index(stop["step"]):
                    steps.append({"case_id": cid, "step": name, "status": "NOT_EXECUTED", "expected": "", "actual": "",
                                  "reason": f"not run: '{stop['step']}' was {stop['status']}", "evidence": [], "started": None,
                                  "ended": None, "review": 0, "source": ""})
        counted = [s for s in steps if s["status"] != "NOT_EXECUTED"]
        status = scenario_status(counted)
        c = cases_meta.get(cid)
        starts = [s["started"] or s["ended"] for s in counted if s.get("started") or s.get("ended")]
        ends = [s["ended"] for s in counted if s.get("ended")]
        bad = next((s for s in counted if s["status"] == status and status != "PASSED"), None)
        scenarios.append({
            "case_id": cid, "tenant": run.cfg.tenant, "run_id": run.run_id, "module": _module(cid),
            "scenario": c.scenario if c else "", "documents": c.docs if c else "", "expected_mapping": c.expected_mapping if c else "",
            "expected_result": c.expected_result if c else "", "task_id": (c.nexus_job if c else "") or "",
            "status": status, "started": min(starts) if starts else None, "ended": max(ends) if ends else None,
            "duration_s": _dur(min(starts), max(ends)) if starts and ends else None,
            "failure_reason": (skip_reason(counted) if status == "SKIPPED" else f"{bad['step']}: {bad['reason'] or bad['actual']}" if bad else ""),
            "needs_a_look": sum(int(s.get("review") or 0) for s in counted), "steps": steps})
    counts = {s: sum(1 for x in scenarios if x["status"] == s) for s in STATUSES}
    counts["total"] = len(scenarios)
    denom = counts["total"] - counts["SKIPPED"]
    counts["pass_rate"] = round(100 * counts["PASSED"] / denom, 1) if denom else None
    counts["pass_rate_basis"] = "PASSED / (scenarios - SKIPPED)"
    outcome = ("INTERRUPTED" if m.get("interrupted") else "NO SCENARIOS EXECUTED" if not scenarios
               else "FAILED" if counts["FAILED"] else "AUTOMATION ERROR" if counts["ERROR"]       # never a business failure
               else "BLOCKED" if counts["BLOCKED"] and not counts["PASSED"]
               else "PASSED")
    return {"run": {k: m.get(k) for k in ("run_id", "tenant", "organisation", "environment", "nexus", "label", "created_at",
                                          "started_at", "commands")}, "generated_at": now(), "outcome": outcome,
            "counts": counts, "scenarios": scenarios}


def write_outputs(run: Run, data: dict) -> None:
    rep = run.dir / "report"
    rep.mkdir(parents=True, exist_ok=True)
    (run.dir / "data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(rep / "summary.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["run_id", "tenant", "case_id", "module", "scenario", "status", "duration_s", "needs_a_look", "failure_reason",
                    "started", "ended"])
        for s in data["scenarios"]:
            w.writerow([s["run_id"], s["tenant"], s["case_id"], s["module"], s["scenario"], s["status"], s["duration_s"],
                        s["needs_a_look"], s["failure_reason"], s["started"], s["ended"]])
    from .run_package import render                       # report/index.html: the run's one HTML report (summary first)
    (rep / "index.html").write_text(render(run, json.loads(json.dumps(data))), encoding="utf-8")
    with open(rep / "details.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["run_id", "case_id", "step_no", "step", "status", "expected", "actual", "reason", "needs_a_look", "started", "ended",
                    "evidence"])
        for s in data["scenarios"]:
            for n, st in enumerate(s["steps"], 1):
                w.writerow([s["run_id"], s["case_id"], n, st["step"], st["status"], st["expected"], st["actual"], st["reason"],
                            st.get("review") or 0, st.get("started"), st.get("ended"), " | ".join(st.get("evidence") or [])])


# --- the current process's run --------------------------------------------------------------------------------------------------
def current() -> Run | None:
    return _current


def activate(cfg, cmd: str, label: str = "") -> Run | None:
    """Opens (or attaches to) the run of this command and installs the interrupt handlers. Never stops a command."""
    global _current
    try:
        _current = Run.open(cfg, cmd, label)
        _install_signals()
        return _current
    except Exception:
        _current = None
        return None


def _install_signals() -> None:
    def _term(signum, frame):                       # SIGTERM / SIGHUP behave like Ctrl+C: context managers close the browser,
        raise KeyboardInterrupt(f"signal {signum}")  # the run is marked INTERRUPTED and finalised with what was collected
    for sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            signal.signal(sig, _term)
        except Exception:
            pass


def end(outcome: str) -> None:
    """Called once when the command ends: 'ok' | 'interrupted' | 'crashed'. An owned run is finalised; an attached run is only flagged."""
    run = _current
    if run is None:
        return
    try:
        if outcome == "interrupted":
            run._update(interrupted=True)
        if run.owned:
            run.finalise({"ok": "COMPLETED", "interrupted": "INTERRUPTED", "crashed": "FAILED"}[outcome])
    except Exception:
        pass


def claim_live_page() -> bool:
    """True the first time a run asks (that command opens the live page in the browser), False for every later command of the run."""
    run = _current
    if run is None:
        return True
    try:
        with _locked(run.dir / ".manifest.lock"):
            m = run.manifest()
            if m.get("live_opened"):
                return False
            m["live_opened"] = True
            run._write_manifest(m)
        return True
    except Exception:
        return True


# --- feeding the collector from the existing results (no outcome is changed) ----------------------------------------------------
def _safe(fn):
    def wrap(*a, **kw):
        try:
            if _current is not None:
                fn(*a, **kw)
        except Exception:
            pass                                    # bookkeeping never breaks a run
    return wrap


@_safe
def record_preflight(existing: dict[str, list[dict]]) -> None:
    for cid, rows in existing.items():
        if rows:
            _current.step(cid, "Pre-send check", "BLOCKED", expected="the sample is not in Nexus yet",
                          actual=", ".join(f"{r.get('tab', '')} {r.get('ipa', '')}".strip() for r in rows),
                          reason="sample already in Nexus: waiting for the delete decision (state/pending_approval.json)", source="preflight")
        else:
            _current.step(cid, "Pre-send check", "PASSED", expected="the sample is not in Nexus yet", actual="not in Nexus", source="preflight")


@_safe
def record_send(rows: list[dict]) -> None:
    for r in rows:
        st = SEND_STATUS.get(r.get("status", ""), "SKIPPED")
        _current.step(r["case_id"], "Email sent", st, expected="email sent to the pre-alert mailbox",
                      actual=f"{r.get('status', '')}: {r.get('subject') or ''}".strip(": "),
                      reason="" if st == "PASSED" else (r.get("warnings") or r.get("status", "")), ended=r.get("sent_at") or None,
                      source="suite")


@_safe
def record_mapping(rows: list[dict], started: str | None = None) -> None:
    for r in rows:
        cid, ns = r.get("case_id", ""), r.get("nexus_status", "")
        created = ns == "CREATED_IN_NEXUS"
        _current.step(cid, "Pre-alert in Nexus", "PASSED" if created else "ERROR" if ns == "ERROR" or r.get("verdict") == "ERROR" else "FAILED",
                      expected="Nexus creates a pre-alert for the email", actual=f"{ns} {r.get('ipa', '')}".strip()
                      + (f" (after {r.get('appeared_after_s')} s)" if r.get("appeared_after_s") not in (None, "") else ""),
                      reason="" if created else (r.get("details") or ns)[:300], evidence=[r.get("evidence", "")], started=started,
                      source="validate")
        if created:
            _current.step(cid, "Document mapping", VERDICT.get(r.get("verdict", ""), "ERROR"), expected="each document under its parent",
                          actual=(r.get("details") or "")[:500], reason="" if r.get("verdict") == "PASS" else (r.get("details") or "")[:300],
                          evidence=[r.get("evidence", "")], started=started, source="validate")


@_safe
def record_checks(title: str, results: list[dict], started: str | None = None) -> None:
    step = CHECK_STEP.get(title, f"{title} fields")
    for r in results:
        cid = str(r.get("case_id", "")).split(" ")[0]
        if not cid or cid == "-":
            continue
        rows = r.get("rows") or []
        n = {k: sum(1 for x in rows if x.get("result") == k) for k in ("PASS", "FAIL", "REVIEW", "NOT_VERIFIABLE", "KNOWN", "INFO")}
        fails = [x for x in rows if x.get("result") == "FAIL"]
        shots = [x.get("shot") for x in rows if x.get("shot")]
        _current.step(cid, step, VERDICT.get(r.get("verdict", ""), "ERROR"), expected="every field matches the document",
                      actual=f"PASS {n['PASS']}, FAIL {n['FAIL']}, REVIEW {n['REVIEW']}, NOT_VERIFIABLE {n['NOT_VERIFIABLE']}, KNOWN {n['KNOWN']}",
                      reason="; ".join(f"{x.get('field', '')}: document '{str(x.get('expected_from_document', ''))[:60]}' vs Nexus "
                                       f"'{str(x.get('shown_in_nexus', ''))[:60]}'" for x in fails[:5]) or (r.get("message") or ""),
                      evidence=shots, review=n["REVIEW"] + n["NOT_VERIFIABLE"], started=started, source=title)
