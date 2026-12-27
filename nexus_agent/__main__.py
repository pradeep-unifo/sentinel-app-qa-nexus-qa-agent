"""CLI:
  python -m nexus_agent login                 # log in once, save the Nexus session
  python -m nexus_agent run                   # Gmail -> Nexus -> checks -> push -> XML reconcile
  python -m nexus_agent run --dry-run         # read and check only: no forward, edit or push
  python -m nexus_agent run --no-gmail --refs UNF1001 UNF1002   # (re)process given references
  python -m nexus_agent forward               # only forward new Gmail pre-alerts
  python -m nexus_agent validate --cases REG-001   # check the mapping in the Nexus UI (saved session)
  python -m nexus_agent send-local [--dry-run] # screen + email knowledge_base/consolidated PDFs as-is (and individual/ files)
"""
from __future__ import annotations

# Always run with the project's own Python (.venv), whichever terminal this is started from.
import os
import re
import sys
from pathlib import Path

_venv_python = Path(__file__).resolve().parent.parent / ".venv" / "bin" / "python"
if (_venv_python.exists() and not os.environ.get("NEXUS_NO_REEXEC")
        and Path(sys.prefix).resolve() != (_venv_python.parent.parent).resolve()):
    os.environ["NEXUS_NO_REEXEC"] = "1"
    os.execv(str(_venv_python), [str(_venv_python), "-m", "nexus_agent", *sys.argv[1:]])


import argparse
import logging
import sys

from .config import Config


def _note_bugs(cfg, mapping_rows=None, groups=None) -> None:
    """Saves FAIL / REVIEW findings as bug CANDIDATES (never adds anything to the bug sheet) and prints a one-line hint.
    groups = [(title, results)] with title Master | House | Manifest | Invoice | Packing List."""
    from . import bugs as B
    from . import execution as EX
    from . import testsuite as T
    from .store import Store
    EX.record_mapping(mapping_rows or [])                # the run's result collector (never changes an outcome)
    for title, results in groups or []:
        EX.record_checks(title, results)
    try:
        cases = {c.id: c for c in T.read_cases(cfg) + T.read_sea_cases(cfg) + T.read_extra_cases(cfg)}
        cands = B.candidates_from_mapping(mapping_rows or [], cases, cfg)
        for title, results in groups or []:
            cands += B.candidates_from_results(results, title, cases, cfg)
        store = Store(cfg.state_dir / "agent.db")
        new, known = B.record(cfg, store, cands)
        line = B.summary_line(store, new, known)
        if line:
            print(line)
    except Exception as exc:                       # never let bug bookkeeping break a validation run
        print(f"(bug candidates could not be saved: {type(exc).__name__}: {exc})")


def _baseline(cfg, results=None, title="", mapping_rows=None) -> None:
    """Marks findings that are already logged (or accepted as not a bug) as KNOWN so only NEW differences fail the case, and
    prints which of them are STILL THERE (with how many pre-alerts they were seen in) and which look FIXED."""
    from . import baseline as BL
    from .store import Store
    try:
        store = Store(cfg.state_dir / "agent.db")
        n, fixed = BL.apply_checks(store, results, title) if results is not None else (0, [])
        if mapping_rows:
            n += BL.apply_mapping(store, mapping_rows)
        both = (results or []) + (mapping_rows or [])
        lines = BL.reseen_lines(store, both)
        if lines:
            print(f"(baseline) {len(lines)} already-raised issue(s) still there in {title or 'mapping'}; they do not fail the case but are NOT fixed yet:")
            print("\n".join(lines))
        for f in fixed + [f for r in both for f in r.get("fixed", [])]:
            print(f"(baseline) {f}")
    except Exception as exc:
        print(f"(baseline could not be applied: {type(exc).__name__}: {exc})")


def _run_data_check(cfg, chosen, kind, air_runner, args) -> list:
    """Air cases use the air-waybill checks, Sea cases the bill-of-lading check (sea_check)."""
    from . import sea_check as SC
    from . import testsuite as T
    air = [c for c in chosen if not T.is_sea(c.id)]
    sea = [c for c in chosen if T.is_sea(c.id)]
    results = air_runner(cfg, air, headless=args.headless, wait_seconds=args.wait) if air else []
    if sea:
        results += SC.run_sea_check(cfg, sea, kind, headless=args.headless, wait_seconds=args.wait)
    return results


def _check_case(cfg, ui, store, case, vrows, mrows, hrows, drows) -> None:
    """One case, in the run's open browser: pre-alert + mapping, then Master and House fields (Air or Sea checkers), then the other
    documents. Each step is recorded in the run (execution.py) with its timing; nothing here changes a check's outcome."""
    from . import bugs as _B
    from . import docs_check as DC
    from . import execution as EX
    from . import house_check as HC
    from . import master_check as MC
    from . import sea_check as SC
    from . import testsuite as T
    from . import validate as V
    sea = T.is_sea(case.id)
    t0 = EX.now()
    try:
        vrows.append(V.validate_case(cfg, ui, store, case))
        _baseline(cfg, mapping_rows=[vrows[-1]])
    except Exception as exc:
        vrows.append({"case_id": case.id, "ref": "", "ipa": "", "nexus_status": "ERROR", "verdict": "ERROR",
                      "appeared_after_s": "", "details": f"{type(exc).__name__}: {exc}"[:300], "evidence": ""})
    r = vrows[-1]
    EX.record_mapping([r], started=t0)
    print(f"{case.id}: {r['verdict']} {r['nexus_status']} {r['ipa']} (seen {r['appeared_after_s']}s after sending)", flush=True)
    if r["nexus_status"] != "CREATED_IN_NEXUS":          # no pre-alert: the field checks cannot run (shown as NOT_EXECUTED)
        return

    def _one(title, fn):
        t = EX.now()
        try:
            res = fn()
        except Exception as exc:
            res = {"case_id": case.id, "ipa": "", "source": "", "verdict": "ERROR", "rows": [],
                   "message": f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"}
        _baseline(cfg, [res], title)
        EX.record_checks(title, [res], started=t)
        return res

    print(f"{case.id}: checking the Master data against the document ...", flush=True)
    mres = _one("Master", (lambda: SC.check_sea_one(cfg, ui, store, case, "MBL", 60)) if sea else (lambda: MC._check_one(cfg, ui, store, case, 60)))
    mrows.append(mres)
    print(MC.format_report([mres]), flush=True)
    print(f"{case.id}: checking the House data against the document ...", flush=True)
    hres = _one("House", (lambda: SC.check_sea_one(cfg, ui, store, case, "HBL", 60)) if sea else (lambda: HC.check_house_one(cfg, ui, store, case, 60)))
    hrows.append(hres)
    print(MC.format_report([hres], "HOUSE DATA"), flush=True)
    print(f"{case.id}: checking the Manifest, Invoice and Packing List data against the documents ...", flush=True)
    t3 = EX.now()
    try:
        dres = DC.check_docs_one(cfg, ui, store, case, 60, DC.kinds_for(cfg, case))
    except Exception as exc:
        dres = [{"case_id": case.id, "kind": k, "ipa": "", "source": "", "verdict": "ERROR", "rows": [],
                 "message": f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"} for k in ("MANIFEST", "INVOICE", "PACKING")]
    for k in {x["kind"] for x in dres}:
        _baseline(cfg, [x for x in dres if x["kind"] == k], _B.DOC_TITLES[k])
        EX.record_checks(_B.DOC_TITLES[k], [x for x in dres if x["kind"] == k], started=t3)
    drows.extend(dres)
    for x in dres:
        print(MC.format_report([x], DC.TITLES[x["kind"]]), flush=True)


def _write_check_reports(cfg, vrows, mrows, hrows, drows) -> None:
    """The per-kind CSVs and bug candidates of a set of checked cases (same files as before)."""
    from . import bugs as B
    from . import docs_check as DC
    from . import master_check as MC
    from . import validate as V
    if vrows:
        print("\nUI VALIDATION")
        for r in vrows:
            print(f"{r['case_id']:8} {r['verdict']:8} {r['nexus_status']:17} {r['ipa']}")
            for part in r["details"].split(" | "):
                print(f"           {part}")
        print(f"Validation report: {V.write_report(cfg, vrows)}")
    if mrows:
        print(f"Master data report: {MC.write_report(cfg, mrows)}")
    if hrows:
        print(f"House data report: {MC.write_report(cfg, hrows, 'house_data')}")
    if vrows or mrows or hrows or drows:
        _note_bugs(cfg, mapping_rows=vrows, groups=[("Master", mrows), ("House", hrows)]
                   + [(B.DOC_TITLES[k], [r for r in drows if r["kind"] == k]) for k in ("MANIFEST", "INVOICE", "PACKING", "DEBITNOTE", "SHIPPERDOC")])
    for k in ("MANIFEST", "INVOICE", "PACKING", "DEBITNOTE", "SHIPPERDOC"):
        part = [r for r in drows if r["kind"] == k]
        if part:
            print(f"{DC.TITLES[k].title()} report: {MC.write_report(cfg, part, k.lower() + '_data')}")


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="nexus_agent")
    ap.add_argument("--config", help="config directory (default: ./config)")
    ap.add_argument("--tenant", help="india (default: today's config/, state/, runs/) or a tenant with its own config/<tenant>/")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--profile", help="selector profile: uat (default, the real Nexus) or mock")
    sub = ap.add_subparsers(dest="cmd", required=True)

    lg = sub.add_parser("login", help="log in to Nexus in a browser window and save the session")
    lg.add_argument("--wait", type=int, default=300)

    rn = sub.add_parser("run", help="process pre-alerts end to end")
    rn.add_argument("--refs", nargs="*", help="HAWB/MAWB references to process")
    rn.add_argument("--no-gmail", action="store_true", help="skip Gmail forwarding")
    rn.add_argument("--dry-run", action="store_true")
    rn.add_argument("--headed", action="store_true", help="show the browser")

    fw = sub.add_parser("forward", help="only forward new Gmail pre-alerts")
    fw.add_argument("--dry-run", action="store_true")

    sl = sub.add_parser("send-local", help="screen and email knowledge_base documents to the Nexus mailbox")
    sl.add_argument("--dry-run", action="store_true")
    sl.add_argument("--refs", nargs="*", help="only these references")
    sl.add_argument("--force", action="store_true", help="resend even if already sent / send despite a failed screening")

    va = sub.add_parser("validate", help="check in the Nexus UI that a sent test case was classified and mapped correctly")
    va.add_argument("--cases", nargs="+", default=["REG-001"], help="test case ids (default: REG-001)")
    va.add_argument("--ref", help="HAWB/FJ to look for (default: the reference of the last email sent for the case)")
    va.add_argument("--wait", type=int, help="seconds to wait for the pre-alert to appear (default timing.prealert_wait_seconds)")
    va.add_argument("--headless", action="store_true", help="hide the browser (default: the browser window is shown)")
    va.add_argument("--headed", action="store_true", help=argparse.SUPPRESS)      # kept for old commands: headed is the default

    vm = sub.add_parser("validate-master", help="compare the Master data Nexus extracted with what the source PDF says")
    vm.add_argument("--cases", nargs="+", default=["REG-001"], help="test case ids (default: REG-001)")
    vm.add_argument("--wait", type=int, help="seconds to wait for the pre-alert (default: buffer + polling from the send time)")
    vm.add_argument("--headless", action="store_true", help="hide the browser (default: shown)")
    vm.add_argument("--ipa", nargs="+", default=[], metavar="CASE=IPA", help="CASE=IPA/nnn/yyyy-yy: check that job when it is not among the newest rows (found with the list's ID search; view only)")

    vh = sub.add_parser("validate-house", help="compare the House data Nexus extracted with what the source PDF says")
    vh.add_argument("--cases", nargs="+", default=["REG-001"], help="test case ids (default: REG-001)")
    vh.add_argument("--wait", type=int, help="seconds to wait for the pre-alert (default: buffer + polling from the send time)")
    vh.add_argument("--headless", action="store_true", help="hide the browser (default: shown)")
    vh.add_argument("--ipa", nargs="+", default=[], metavar="CASE=IPA", help="CASE=IPA/nnn/yyyy-yy: check that job when it is not among the newest rows (found with the list's ID search; view only)")

    vf = sub.add_parser("validate-mhfields", help="field-by-field check of the Master and every House of a multi-house job (MH-002..004), each against its own page")
    vf.add_argument("--cases", nargs="+", default=["MH-003"], help="multi-house case ids")
    vf.add_argument("--headless", action="store_true", help="hide the browser (default: shown)")

    vd = sub.add_parser("validate-docs", help="compare the Manifest, Invoice and Packing List data Nexus extracted with the documents")
    vd.add_argument("--cases", nargs="+", default=["REG-001"], help="test case ids (default: REG-001)")
    vd.add_argument("--only", nargs="+", choices=["manifest", "invoice", "packing"], help="check only these documents")
    vd.add_argument("--wait", type=int, help="seconds to wait for the pre-alert (default: buffer + polling from the send time)")
    vd.add_argument("--headless", action="store_true", help="hide the browser (default: shown)")

    cp = sub.add_parser("compare", help="compare a day's runs with the previous run of each case (mapping, new / fixed / still-there findings); needs no Nexus")
    cp.add_argument("--date", default=None, help="yyyy-mm-dd (default: the newest day with data)")
    cp.add_argument("--cases", nargs="+", default=None)
    gd = sub.add_parser("golden", help="Golden Regression gate: compare a run's reports with the frozen baseline (runs/golden); needs no Nexus. "
                                       "Exit 0 PASS, 1 FAIL (regression / not checked / missing), 3 INCOMPLETE (environment only)")
    gd.add_argument("--day", action="append", default=None, help="yyyy-mm-dd of the run (repeatable: the newest day with the case is used; default: today)")
    gd.add_argument("--cases", nargs="+", default=None, help="only these Golden cases (default: all of them)")
    sub.add_parser("patterns", help="learn which kinds of findings turn out to be real bugs (bug sheet statuses + your decisions); feeds the bug likelihood in the reports")
    rr = sub.add_parser("runreport", help="today's run only: observations, bugs found, and earlier raised bugs that passed (no history)")
    rr.add_argument("--date", help="yyyy-mm-dd (default: today)")
    sub.add_parser("history", help="internal bug history: bugs found, how often each repeats, status")
    cd = sub.add_parser("casedoc", help="write every validation of the given cases into the test-case workbook (new tab, backup first)")
    cd.add_argument("--cases", nargs="+", default=["REG-001", "REG-002"], help="Air ids (REG-001 ...) or Sea ids (SEA-REG-001 ...), not mixed")
    dl = sub.add_parser("delete", help="delete the agent's own regression pre-alerts of these cases in Nexus (Pre-Alerts and Others tabs), then the cases can be sent again")
    dl.add_argument("cases", nargs="+", help="REG-001 SEA-REG-001 ..., or air-daily / sea-daily")
    dl.add_argument("--dry-run", action="store_true", help="only list what would be deleted")
    dl.add_argument("--sender", default="", help="only rows sent from this mail id are deleted; others are listed for your confirmation")
    dl.add_argument("--bill", action="append", default=[], help="a bill number of the case to also look for (when it has no pre-alert of its own to read it from); repeatable")
    dl.add_argument("--any-sender", action="store_true",
                    help="RULE 27-Dec (UAT only: india / japan_uni / dubai): also delete OTHER senders' pre-alerts of the case's sample, without "
                         "asking (protect_ipas stay); logged in runs/<date>/_cleared_samples.csv")
    dl.add_argument("--headless", action="store_true", help="hide the browser (default: shown)")
    nc = sub.add_parser("nightly-cleanup", help="India UNI only: delete developer copies of our regression samples and the agent's own rows of finished days "
                                                 "(mode from settings nightly_cleanup.mode; logs in runs/_cleanup/<date>/)")
    nc.add_argument("--dry-run", action="store_true", help="only list what would be deleted (always wins over the settings mode)")
    nc.add_argument("--headless", action="store_true", help="hide the browser (default: shown)")
    nc.add_argument("--execute", action="store_true", help="delete now even if the settings mode is dry_run (use after the QA owner confirmed the list)")
    nc.add_argument("--only", default="", help="comma-separated confirmed jobs (IPA/n/yyyy-yy); every other job found is skipped")
    cs = sub.add_parser("code-sync", help="read-only: fetch the Nexus source, pin the DEPLOYED tag (v.uat.* / v.prod.*), report what changed "
                                          "and which checks it affects (runs/_code_sync/latest.md)")
    cs.add_argument("--env", choices=["uat", "prod"], help="default: from the profile (uat)")
    cs.add_argument("--no-fetch", action="store_true", help="use the tags already on this machine (offline)")
    cs.add_argument("--quiet", action="store_true", help="short output (used at the start of every run)")
    ct = sub.add_parser("checker-baseline", help="read-only: checker golden set + baseline accuracy (flag precision, missed bugs, "
                                                 "false-alarm causes) from the saved CSVs and the bug store (runs/_checker_golden/)")
    ct.add_argument("--replay", action="store_true", help="also re-score every saved row with the step-2 three-source verdict (verdict3)")
    pa = sub.add_parser("party-check-autoforward", help="read-only, offline: Party Master validation (Pincode High / Name Medium / "
                                                         "Address Low) of an Auto-forwarding run's saved results against its downloaded PDFs")
    pa.add_argument("run_dir", help="the run's fw_validation_<date> folder (holds framework_validation_rows.json)")
    pa.add_argument("--out", help="output folder (default runs/_party_check/autoforward/<run>)")
    pu = sub.add_parser("post-update", help="draft today's update, show it, and post it to Zoho Cliq / Sprints after your answer")
    pu.add_argument("--date", help="yyyy-mm-dd (default: today)")
    pu.add_argument("--file", help="post this text file instead of the automatic draft (e.g. state/zoho_update.md)")
    pu.add_argument("--dry-run", action="store_true", help="only show the drafts, post nothing")
    lg2 = sub.add_parser("log", help="add a note to today's entry in docs/PROGRESS_LOG.md")
    lg2.add_argument("text", nargs="+", help="what changed / what was decided")

    bg = sub.add_parser("bugs", help="review the bug candidates found by the checks; nothing is logged without your y")
    bg.add_argument("--list", action="store_true", help="only list them (also what happens when there is no keyboard)")
    bg.add_argument("--check-sheet", action="store_true", help="connect to the bug sheet READ-ONLY: find the tab, read the header, map the columns (writes nothing)")

    cs = sub.add_parser("cases", help="list the in-scope test cases and whether their samples are available")

    ig = sub.add_parser("ingest", help="file downloads from samples/_inbox/ under their test case")

    ue = sub.add_parser("upload-evidence", help="upload a day's screenshots and the report (PDF) to the Google Drive evidence folder")
    ue.add_argument("--date", help="yyyy-mm-dd (default today)")
    ue.add_argument("--dry-run", action="store_true", help="only count what would be uploaded")
    ue.add_argument("--auto", action="store_true", help="upload today + the days not in Drive yet, retrying; never fails (used after every run)")

    pf = sub.add_parser("preflight", help="before sending: look the cases' bill numbers and FJ references up in Nexus; exit 3 if a sample already exists")
    pf.add_argument("cases", nargs="+", help="test case ids, e.g. REG-001 SEA-REG-002")
    pf.add_argument("--headless", action="store_true")

    ph = sub.add_parser("phase", help="air manifest scenarios: load ONE phase of a sample's documents into samples/<CASE>/ in sending order (sends nothing)")
    ph.add_argument("cases", nargs="+", help="scenario case ids, e.g. AMF-001 AMF-002")
    ph.add_argument("--phase", required=True, choices=["manifest", "house-master", "master-house"],
                    help="manifest = only the Manifest; house-master = House(s) then Master; master-house = Master, House(s), Manifest, Invoice, Packing List, Certificate of Origin")

    mp = sub.add_parser("mh-phase", help="air multi-house individual sends (MH-002..004): split the MH-001 sample and load ONE phase into samples/<CASE>/ (sends nothing)")
    mp.add_argument("case", help="MH-002 (Houses first, then Master + Manifest), MH-003 (Master + 2 Houses, then the third House), MH-004 (third House never sent)")
    mp.add_argument("--phase", default="1", help="1 = first sending, 2 = the later one (MH-002, MH-003)")

    dbl = sub.add_parser("validate-directbl", help="air Direct BL (DBL-nnn): check every point of the Direct BL requirement on the pre-alert in Nexus and write a pass / fail report")
    dbl.add_argument("--cases", nargs="+", default=["DBL-001"], help="test case ids (default: DBL-001)")
    dbl.add_argument("--wait", type=int, help="seconds to wait for the pre-alert")
    dbl.add_argument("--xml", help="folder with the XML files Nexus pushed (Job XMLs 'NEXUS PUSH CONSOL' / 'NEXUS PUSH HOUSE'); default samples/<case>/xml if it exists")
    dbl.add_argument("--headless", action="store_true", help="hide the browser (default: shown)")

    dx = sub.add_parser("check-doc-xml", help="Japan bug sheet Sl 19: no Debit Note in the Master Document XML Nexus pushed to CargoWise ('NEXUS PUSH DOC', ForwardingConsol); reads the PDFs inside the XML")
    dx.add_argument("--cases", nargs="+", required=True, help="case ids whose samples/<case>/xml folder holds the pushed XML files")
    dx.add_argument("--xml", help="folder with the pushed XML files instead of samples/<case>/xml (one case)")

    vx = sub.add_parser("validate-xml", help="XML validation phase 1 (offline): check the CargoWise XML files Nexus pushed against the tenant's xml_rules (settings.yaml); nothing is pushed or opened")
    vx.add_argument("--xml", nargs="+", required=True, help="XML files (.xml / .txt) or folders holding them")
    vx.add_argument("--label", default="", help="what the files belong to, e.g. 'IPA/122 Sl 53' (report title and file name)")

    cx = sub.add_parser("capture-xml", help="XML phase 1: after a push, hover each row's Push icon and copy 'Pushed Job XML' + 'Pushed Doc XML' into text files (view-only, nothing is pushed)")
    cx.add_argument("--cases", nargs="+", required=True, help="case ids, e.g. SEA-JPN-007 (the newest pre-alert of each)")
    cx.add_argument("--validate", action="store_true", help="run validate-xml on the captured files")
    cx.add_argument("--headless", action="store_true", help="hide the browser (default: shown)")

    vd = sub.add_parser("validate-drafts", help="air manifest scenarios: after ONLY the Manifest was sent, check the Master draft and House draft numbers in the Nexus UI")
    vd.add_argument("--cases", nargs="+", required=True, help="scenario case ids, e.g. AMF-001 AMF-002")

    su = sub.add_parser("suite", help="stage, screen and send the sample documents of the test cases")
    su.add_argument("--cases", nargs="*", help="test case ids, e.g. REG-001 REG-006 (default: all in scope)")
    su.add_argument("--dry-run", action="store_true")
    su.add_argument("--force", action="store_true", help="send even if screening fails")
    su.add_argument("--validate", action="store_true",
                    help="after each case is sent, wait a buffer, poll until Nexus shows the pre-alert and validate its mapping (headed browser)")
    su.add_argument("--interval", type=int, help="seconds to wait between cases (default: testsuite.case_interval_seconds; 0 = none)")
    su.add_argument("--send-first", action="store_true",
                    help="send ALL cases first (emails still one by one, email gap kept; testsuite.send_first_case_gap_seconds between cases), "
                         "then check the sent cases in --windows read-only browsers in parallel (validate-run); same run ID")
    su.add_argument("--windows", type=int, help="check windows for --send-first (default: testsuite.check_windows, 2)")
    su.add_argument("--resend", action="store_true", help="send again even if the file was sent before")
    su.add_argument("--follow-up", action="store_true",
                    help="the named cases are a follow-up send to a job that is meant to exist (e.g. HBL after its MBL): skip the 'sample already in Nexus' stop for them only")
    su.add_argument("--follow-up-cases", nargs="*", default=[],
                    help="only these cases are follow-up sends to a job meant to exist (e.g. JPN-AIR-002 after JPN-AIR-001): they skip the "
                         "'sample already in Nexus' stop; every other case keeps its pre-send check (daily Japan wave B, 24-Dec)")
    su.add_argument("--clear-samples", action="store_true",
                    help="RULE 27-Dec (UAT only): a case whose sample is already in Nexus is NOT held: its pre-alerts are deleted whoever sent "
                         "them (delete --any-sender), the case is checked again and sent; no permission asked")
    su.add_argument("--no-preflight", action="store_true",
                    help="skip the pre-send bill look-up (only when the user says so, e.g. an empty tenant: PROD demo 01 Dec 2026)")

    ra = sub.add_parser("report-artifact", help="build the run report page WITH evidence (field shots, Nanonets proof, root cause, full traces) "
                                              "into runs/<tenant>/_reports/artifact_<date>/, ready to publish as a Claude artifact (offline)")
    ra.add_argument("--date", help="run day (default today)")
    ra.add_argument("--findings", help="curated findings JSON (default runs/<date>/_report/findings.json; none = every FAIL/REVIEW, unverified)")
    ra.add_argument("--cases", nargs="*", default=[], help="cases for the unverified list (default: every case folder of the day)")
    pv = sub.add_parser("party-ids-vs-uat", help="compare every Shipper ID / Consignee ID of the tenant's field reports with the UAT twin's latest "
                                                 "reports (PROD empty + UAT filled = FAIL); writes runs/<tenant>/_reports/party_ids_vs_uat_<date>.csv (offline)")
    pv.add_argument("--uat-reports", help="UAT field-report folder (default: the uat_twin tenant's runs/_reports)")
    uc = sub.add_parser("uat-compare", help="PROD tenant: compare every FAIL / REVIEW field with the same sample on the UAT twin (settings uat_twin)")
    uc.add_argument("--cases", nargs="+", required=True)
    uc.add_argument("--refresh", action="store_true", help="first re-read the UAT pre-alerts with validate-run (view only)")
    uc.add_argument("--quiet", action="store_true", help="say nothing when the tenant has no uat_twin (used by run_regression.sh)")

    vr = sub.add_parser("validate-run", help="check already-sent cases in ONE browser: mapping, Master, House and document fields (Air and Sea)")
    vr.add_argument("--cases", nargs="+", required=True)
    vr.add_argument("--headless", action="store_true")
    db_ = sub.add_parser("dashboard", help="the unified India / Dubai / Japan dashboard of a day (or of given run IDs), opened once")
    db_.add_argument("--date", help="yyyy-mm-dd (default today)")
    db_.add_argument("--runs", nargs="*", help="run IDs to show instead of a day, e.g. DXB-20261128-001 JPN-20261128-001")
    db_.add_argument("--tenants", nargs="*", default=["india", "dubai", "japan"])
    db_.add_argument("--no-open", action="store_true")
    dy = sub.add_parser("daily", help="daily morning E2E run: morning | go | india | japan | dubai | lin | report | status "
                                      "(india/japan/dubai need today's go; --dry-run opens nothing)")
    dy.add_argument("step")
    dy.add_argument("--dry-run", action="store_true")
    dy.add_argument("--force", action="store_true", help="run a step again that already finished today")
    dr = sub.add_parser("daily-report", help="consolidated daily QA report: India UNI, Japan UNI, Dubai UAT, LIN PROD Auto-forwarding "
                                             "(offline; runs/_daily/<date>/daily_report.html)")
    dr.add_argument("--date", help="yyyy-mm-dd (default today)")
    rs = sub.add_parser("run-start", help="start a run (prints its run ID; export it as NEXUS_RUN_ID so the commands of a runner share it)")
    rs.add_argument("--label", default="")
    rf = sub.add_parser("run-finalise", help="finalise a run once: data.json, report/summary.csv, report/details.csv, manifest.json")
    rf.add_argument("run_id")
    rf.add_argument("--interrupted", action="store_true")
    rf.add_argument("--no-open", action="store_true", help="do not open the run report in the browser")

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import os
    profile = args.profile or (None if os.getenv("NEXUS_MOCK") else "uat")
    from .config import ConfigError
    try:                                          # a wrong or partial config stops here, before Nexus, Gmail or the database
        cfg = Config(args.config, profile=None if profile == "mock" else profile, tenant=args.tenant)
        cfg.validate()
        for pin in getattr(args, "ipa", None) or []:               # --ipa REG-007=IPA/3595/2026-27: this process only, settings untouched
            case_id, _, ipa = pin.partition("=")
            if not re.match(r"^IPA/\d+/\d{4}-\d{2}$", ipa.strip(), re.IGNORECASE):
                raise ConfigError(f"--ipa expects CASE=IPA/nnn/yyyy-yy, got '{pin}'")
            cfg.settings.setdefault("validation", {}).setdefault("case_ipa", {})[case_id.strip().upper()] = ipa.strip().upper()
    except ConfigError as exc:
        print(f"Nothing was run. {exc}", file=sys.stderr)
        return 2
    print(cfg.banner(), file=sys.stderr)          # stderr: stdout stays exactly as before for anything that reads it
    _CTX.update(cfg=cfg, cmd=args.cmd, dry=bool(getattr(args, "dry_run", False)) or bool(getattr(args, "auto", False)))

    if args.cmd == "dashboard":
        from . import dashboard as DB
        page = DB.build(args.date, args.runs, tuple(args.tenants))
        print(f"Dashboard: {page}")
        if not args.no_open and not os.getenv("NEXUS_NO_LIVE"):
            import webbrowser
            webbrowser.open(page.resolve().as_uri())
        return 0
    if args.cmd == "run-start":
        from . import execution as EX
        print(EX.Run.start(cfg, args.label, owned=False).run_id)
        return 0
    if args.cmd == "run-finalise":
        from . import execution as EX
        if EX.tenant_of(args.run_id) != cfg.tenant:
            print(f"{args.run_id} is not a run of tenant {cfg.tenant}: nothing was finalised", file=sys.stderr)
            return 2
        run = EX.Run(cfg, args.run_id, owned=True)
        if not run.manifest_path.exists():
            print(f"no run {args.run_id} under {run.dir}", file=sys.stderr)
            return 2
        if args.interrupted:
            run._update(interrupted=True)
        m = run.finalise("INTERRUPTED" if args.interrupted or run.manifest().get("interrupted") else "COMPLETED")
        c = m.get("counts") or {}
        print(f"Run {args.run_id}: {m.get('state')} - outcome {m.get('outcome')} | scenarios {c.get('total', 0)}: "
              f"passed {c.get('PASSED', 0)}, failed {c.get('FAILED', 0)}, blocked {c.get('BLOCKED', 0)}, skipped {c.get('SKIPPED', 0)}, "
              f"error {c.get('ERROR', 0)} | pass rate {c.get('pass_rate')}% ({c.get('pass_rate_basis', '')})"
              + (f" | REPORT ERROR: {m['report_error']}" if m.get("report_error") else ""))
        print(f"Run folder: {run.dir}")
        page = run.dir / "report" / "index.html"
        if page.exists():
            print(f"Run report: {page}")
            if not os.getenv("NEXUS_NO_LIVE") and not args.no_open:
                import webbrowser
                webbrowser.open(page.resolve().as_uri())   # the one report of this run, opened once at its end
        return 0

    run_cmds = ("suite", "validate", "validate-run", "validate-master", "validate-house", "validate-docs", "preflight", "delete")
    if args.cmd in run_cmds and not getattr(args, "dry_run", False):
        from . import execution as EX                 # one run per execution: a command inside a runner joins its NEXUS_RUN_ID
        EX.activate(cfg, args.cmd, " ".join(getattr(args, "cases", None) or []))

    report_cmds = ("suite", "validate", "validate-run", "validate-master", "validate-house", "validate-docs", "validate-drafts", "validate-directbl")   # each rewrites today's HTML report
    live_cmds = report_cmds + ("preflight", "delete", "validate-drafts", "validate-directbl", "validate-mhfields")   # every long Nexus job shows its live page
    if args.cmd in live_cmds and not getattr(args, "dry_run", False) and not os.getenv("NEXUS_NO_LIVE"):
        from . import live                        # live status page in the browser (runs/_live/index.html), refreshes by itself
        from . import execution as EX
        live.install(cfg.runs_dir, f"{args.cmd} {' '.join(getattr(args, 'cases', None) or [])}".strip(),
                     open_browser=EX.claim_live_page())     # the live page opens ONCE per run, not once per command    # standing rule: the live status page opens in the browser as soon as a run starts

    if args.cmd in report_cmds and not getattr(args, "dry_run", False) and not os.getenv("NEXUS_NO_LIVE"):
        def _report_after_run():                  # the daily report of today's cases, refreshed ONCE per run
            from . import execution as EX
            run = EX.current()
            if run is not None and not run.owned:  # inside a runner: the runner builds the daily report once at its end
                return
            try:
                import webbrowser
                from . import runreport as RR
                from .store import Store
                hp = RR.write_html(cfg, Store(cfg.state_dir / "agent.db"), with_sheet=False)
                print(f"HTML run report: {hp}   (opened once at the end of the run by ./nx runreport)")
            except Exception as exc:
                print(f"(HTML run report not written: {type(exc).__name__}: {exc})")
        import atexit
        atexit.register(_report_after_run)

    if args.cmd == "validate-drafts":
        from . import drafts_check as DC
        rows = DC.run(cfg, args.cases)
        print(DC.report(rows))
        print("Drafts report:", DC.write_report(cfg, rows))
        return 0

    if args.cmd == "phase":
        from . import phases as PH
        for cid in args.cases:
            files, problem = PH.fill(cfg, cid, args.phase)
            print(f"{cid}  phase {args.phase}: " + (problem if problem else f"{len(files)} file(s) in samples/{cid}/ (sent in this order)"))
            for f in files:
                print(f"    {f.name}")
        return 0

    if args.cmd == "mh-phase":
        from . import mhphase as MP
        try:
            files = MP.fill(cfg, args.case.upper(), args.phase)
        except (ValueError, FileNotFoundError) as exc:
            print(f"{args.case}: {exc}")
            return 2
        print(f"{args.case.upper()}  phase {args.phase}: {len(files)} file(s) in samples/{args.case.upper()}/ (sent in this order; nothing sent)")
        for f in files:
            print(f"    {f.name}")
        return 0

    if args.cmd == "login":
        from .nexus.session import NexusSession
        with NexusSession(cfg, headless=False) as s:
            s.interactive_login(args.wait)
        return 0

    if args.cmd == "forward":
        from .gmail_forwarder import GmailForwarder
        from .store import Store
        fwd = GmailForwarder(cfg, Store(cfg.state_dir / "agent.db")).forward_new(args.dry_run)
        print(f"{len(fwd)} pre-alert(s) {'would be ' if args.dry_run else ''}forwarded")
        return 0

    if args.cmd == "compare":
        from . import daycompare as DC
        reports = cfg.runs_dir / "_reports"
        day = (args.date or "").replace("-", "") or (DC.days_available(reports) or [""])[-1]
        print(f"Run of {DC._pretty(day)} compared with the previous run of each case\n")
        print("\n".join(DC.render(DC.compare(reports, day, args.cases))))
        return 0

    if args.cmd == "golden":
        from datetime import datetime
        from . import golden as GD
        days = args.day or [datetime.now().strftime("%Y-%m-%d")]
        try:
            result = GD.run(cfg.runs_dir, days, args.cases)
        except GD.GoldenError as exc:
            print(f"Golden gate not run: {exc}")
            return 2
        print("\n".join(GD.render(result)))
        print(f"\nGolden report: {GD.write_report(cfg.runs_dir, result)}")
        return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 3}[result["verdict"]]

    if args.cmd == "patterns":
        from . import bugprob
        from .store import Store
        d = bugprob.refresh(cfg, Store(cfg.state_dir / "agent.db"))
        rec = d["records"]
        real = sum(1 for r in rec if r[3])
        print(f"Learned from {len(rec)} decided findings ({real} real = {100 * real // max(len(rec), 1)}%); bug sheet rows read: {d['sheet_rows']}; saved {bugprob.cache_file(cfg)}")
        P = bugprob.Patterns(rec)
        for nat in ("missing", "mismatch"):
            r_, n_ = P._group(lambda r, nat=nat: r[2] == nat)
            print(f"  {nat.upper():9} real {r_} of {n_}  (about {100 * (r_ + 1) // (n_ + 2)}%)")
        docs = sorted({r[0] for r in rec})
        for doc in docs:
            r_, n_ = P._group(lambda r, doc=doc: r[0] == doc)
            print(f"  {doc:14} real {r_} of {n_}")
        return 0

    if args.cmd == "runreport":
        from . import runreport as RR
        from .store import Store
        text, path = RR.write(cfg.runs_dir / "_reports", Store(cfg.state_dir / "agent.db"), args.date, cfg)
        print(text)
        print(f"\nSaved: {path}")
        hp = RR.write_html(cfg, Store(cfg.state_dir / "agent.db"), args.date, with_sheet=False)
        print(f"HTML report: {hp}")
        if not os.getenv("NEXUS_NO_LIVE") and not os.getenv("NEXUS_RUN_ID"):   # inside a runner the run report opens once instead
            import webbrowser
            webbrowser.open(hp.resolve().as_uri())
        return 0

    if args.cmd == "history":
        from . import history as H
        from .store import Store
        print(H.report(Store(cfg.state_dir / "agent.db")))
        return 0

    if args.cmd == "casedoc":
        from . import casedoc as CD
        path, backup, n = CD.write(cfg, [c.upper() for c in args.cases])
        print(f"{n} validations written to the tab '{CD.TAB_SEA if path.name.startswith('Sea') else CD.TAB}' in {path}\nBackup of the workbook before the change: {backup}")
        return 0

    if args.cmd == "upload-evidence":
        from . import drive_evidence as DE
        if getattr(args, "auto", False):
            DE.auto_upload(cfg)
            return 0
        DE.upload_day(cfg, args.date, dry_run=args.dry_run)
        return 0

    if args.cmd == "preflight":
        from . import cleanup as CL
        from .nexus.session import SessionExpired
        try:
            res = CL.preflight(cfg, [c.upper() for c in args.cases], headless=args.headless)
        except SessionExpired as exc:
            print(exc); return 2
        return 3 if any(res.values()) else 0

    if args.cmd == "delete":
        from . import cleanup as CL
        try:
            return CL.run(cfg, args.cases, dry_run=args.dry_run, headless=args.headless, bills=args.bill, sender=args.sender,
                          any_sender=getattr(args, "any_sender", False))
        except ValueError as exc:
            print(exc); return 2

    if args.cmd == "nightly-cleanup":
        from . import nightly_cleanup as NC
        only = [x.strip() for x in args.only.split(",") if x.strip()] or None
        return NC.run(cfg, dry_run=args.dry_run or None, headless=args.headless, execute=args.execute, only=only)

    if args.cmd == "checker-baseline":
        from . import checker_truth as CT
        CT.run(cfg, do_replay=args.replay)
        return 0

    if args.cmd == "party-check-autoforward":
        from . import party_autoforward as PA
        PA.run(Path(args.run_dir), Path(args.out) if args.out else None)
        return 0

    if args.cmd == "code-sync":
        from . import code_sync as CS
        return CS.run(cfg, env=args.env, fetch=not args.no_fetch, quiet=args.quiet)

    if args.cmd == "post-update":
        from . import zoho_post as Z
        from .store import Store
        return Z.run(cfg, Store(cfg.state_dir / "agent.db"), args.date, dry_run=args.dry_run, text_file=args.file)

    if args.cmd == "log":
        from .devlog import append_log
        print(f"added under {append_log(cfg.path('docs/PROGRESS_LOG.md'), ' '.join(args.text))} in docs/PROGRESS_LOG.md")
        return 0

    if args.cmd == "bugs":
        from . import bugs as B
        from .store import Store
        if args.check_sheet:
            try:
                state = B.check_sheet(cfg)
            except Exception as exc:
                print(f"Could not read the bug sheet: {type(exc).__name__}: {str(exc).splitlines()[0][:300]}")
                print("Check: Google Sheets API enabled, scope .../auth/spreadsheets added, and your Google account can edit the sheet.")
                return 2
            print(f"Connected (read-only) to: {state['spreadsheet_title']}  ·  tab: {state['tab_name']}")
            print("Header row and how each column will be filled:")
            for h, field in state["mapping"]:
                print(f"   {h or '(blank)':32} -> {field or '(left empty: not recognised)'}")
            try:
                tail = B.read_sheet_tail(cfg)
                print(f"\nThe sheet has {tail['data_rows']} bug rows (header in row {tail['header_row']}, last used row {tail['last_row']}).")
                print("Last rows, to copy the way bugs are recorded:")
                for rn, r in tail["tail"]:
                    print(f"  row {rn}:")
                    for h, v in zip(state["header"], list(r) + [""] * len(state["header"])):
                        if str(v).strip():
                            print(f"      {h or '(blank)':26}: {' '.join(str(v).split())[:150]}")
            except Exception as exc:
                print(f"(could not read the last rows: {type(exc).__name__})")
            try:
                cur = cfg.settings["bugsheet"].get("evidence_folder_id")
                if cur:
                    meta = B.drive_service(cfg).files().get(fileId=cur, fields="name,mimeType,capabilities(canAddChildren)", supportsAllDrives=True).execute()
                    ok = meta.get("capabilities", {}).get("canAddChildren")
                    print(f"\nEvidence folder set in settings: '{meta.get('name')}'  ->  " + ("you can add files to it" if ok else "NO permission to add files to it"))
                folders = B.discover_evidence_folder(cfg)
                if folders:
                    print("\nDrive folder(s) holding the evidence already linked in the sheet:")
                    for pid, name, n in folders:
                        print(f"   {name or '(name hidden)'}   id: {pid}   ({n} of the recent files){'   <- the one set in settings' if pid == cur else ''}")
                    if not cur:
                        print("   evidence_folder_id is not set yet: tell the agent which folder to use (it is never guessed).")
                else:
                    print("\n(no evidence folder found from the existing chips)")
            except Exception as exc:
                print(f"\n(Drive folder not checked: {type(exc).__name__}: {str(exc).splitlines()[0][:160]})")
            print("\nNothing was written to the sheet. Bugs are added only when you answer y in  ./nx bugs.")
            return 0
        store = Store(cfg.state_dir / "agent.db")
        st = {k: len(store.bugs_by_status(k)) for k in ("PENDING", "APPROVED", "LOGGED", "NOT_A_BUG")}
        print("Bug candidates: " + ", ".join(f"{k.lower().replace('_', ' ')} {v}" for k, v in st.items()))
        if args.list or not sys.stdin.isatty():
            import json
            for n, rec in enumerate(store.bugs_by_status("PENDING"), 1):
                c = json.loads(rec["data"])
                print(f"\n{n}. [{c['result']}] {c['case_id']} · {c['document']} · {c['field']}\n   " + B.two_lines(c).replace("\n", "\n   "))
            if st["PENDING"]:
                print("\nTo decide on them (y / n / skip) run  ./nx bugs  in a terminal. Nothing has been added to the bug sheet.")
            return 0
        print(f"Where a confirmed bug goes: {'the Google sheet' if B.effective_backend(cfg) == 'sheets' else 'a paste file (run ./nx bugs --check-sheet to connect the sheet)'}")
        B.review(cfg, store)
        return 0

    if args.cmd == "validate-docs":
        from . import docs_check as DC
        from . import master_check as MC
        from . import testsuite as T
        wanted = {c.upper() for c in args.cases}
        chosen = [c for c in T.read_cases_for(cfg, wanted) if c.id in wanted]
        kinds = tuple(k.upper() for k in args.only) if args.only else None
        shown_kinds = kinds or ("MANIFEST", "INVOICE", "PACKING", "DEBITNOTE", "SHIPPERDOC")
        results = DC.run_docs_check(cfg, chosen, headless=args.headless, wait_seconds=args.wait, kinds=kinds)
        from . import bugs as _B
        for k in shown_kinds:
            _baseline(cfg, [r for r in results if r["kind"] == k], _B.DOC_TITLES[k])
        for r in results:
            print(MC.format_report([r], DC.TITLES[r["kind"]]))
        for k in shown_kinds:
            part = [r for r in results if r["kind"] == k]
            if part:
                print(f"\n{DC.TITLES[k].title()} report: {MC.write_report(cfg, part, k.lower() + '_data')}")
        from . import bugs as B
        _note_bugs(cfg, groups=[(B.DOC_TITLES[k], [r for r in results if r["kind"] == k]) for k in shown_kinds])
        return 0 if all(r["verdict"] == "PASS" for r in results) else 2

    if args.cmd == "check-doc-xml":
        from . import doc_xml_check as DX
        sea = cfg.settings.get("pdf_split_sea") or {}
        bad = 0
        for case in args.cases:
            xdir = Path(args.xml) if args.xml else cfg.path(cfg.settings["testsuite"]["samples_dir"]) / case / "xml"
            files = {f.name: f.read_bytes() for f in sorted(xdir.glob("*.xml"))} if xdir.is_dir() else {}
            rows = DX.check_master_doc_xml(files, sea.get("agent_bill_to") or ["LOGISTEED"], sea.get("agent_bill_starts") or ["LOGISTEED"])
            print(f"\n{case}  ({xdir})")
            for r in rows:
                print(f"  {r['result']:8} {r['label']}\n           Nexus: {r['shown_in_nexus']}\n           {r['note']}")
            bad += sum(r["result"] == "FAIL" for r in rows)
        return 2 if bad else 0

    if args.cmd == "capture-xml":
        from . import xml_capture as XC
        from . import xml_validate as XV
        got = XC.run(cfg, [c.upper() for c in args.cases], headless=args.headless)
        worst = 0
        for case, (xdir, rows) in got.items():
            print(XC.format_results(case, xdir, rows))
            if args.validate and any(r["files"] for r in rows):
                summaries, vrows = XV.run_for(cfg, XV.load_files([xdir]))
                print("\n" + XV.format_report(case, summaries, vrows))
                print(f"Report (csv): {XV.write_csv(cfg, case, vrows)}")
                worst = max(worst, 0 if XV.verdict(vrows) == "PASS" else 2)
        return worst

    if args.cmd == "validate-xml":
        from . import xml_validate as XV
        if not cfg.settings.get("xml_rules"):
            print(f"tenant {cfg.tenant}: no xml_rules in settings.yaml - nothing to check"); return 2
        summaries, rows = XV.run_for(cfg, XV.load_files(args.xml))
        print(XV.format_report(args.label, summaries, rows))
        print(f"\nReport (csv): {XV.write_csv(cfg, args.label, rows)}")
        return 0 if XV.verdict(rows) == "PASS" else 2

    if args.cmd == "validate-directbl":
        from . import directbl as DB
        from . import master_check as MC
        from . import testsuite as T
        wanted = {c.upper() for c in args.cases}
        chosen = [c for c in T.read_cases_for(cfg, wanted) if c.id in wanted]
        results = DB.run_directbl_check(cfg, chosen, headless=args.headless, wait_seconds=args.wait)
        for r in results:                                       # XML point: from the files of the Push, when given
            xdir = Path(args.xml) if args.xml else cfg.path(cfg.settings["testsuite"]["samples_dir"]) / r["case_id"].split(" ")[0] / "xml"
            if r.get("rows") and xdir.is_dir():
                files = {f.name: f.read_bytes() for f in sorted(xdir.glob("*.xml")) if f.stat().st_size < 5_000_000}
                r["rows"] = DB.apply_xml(r["rows"], DB.check_xml(files))
                r["verdict"] = DB.verdict(r["rows"])
        print(DB.format_report(results))
        print(f"\nReport (csv): {MC.write_report(cfg, results, 'directbl_data')}")
        print(f"Report (pass / fail by requirement point): {DB.write_markdown(cfg, results)}")
        return 0 if results and all(r["verdict"] == "PASS" for r in results) else 2

    if args.cmd == "validate-mhfields":
        from . import master_check as MC
        from . import mhfields as MF
        results = MF.run_mh_fields(cfg, [c.upper() for c in args.cases], headless=args.headless)
        print(MC.format_report(results, "FIELDS"))
        print("\n" + MF.triage_text(results))
        print(f"\nReport: {MF.write_csv(cfg, results)}")
        return 0 if results and all(r["verdict"] == "PASS" for r in results) else 2

    if args.cmd == "validate-house":
        from . import house_check as HC
        from . import master_check as MC
        from . import testsuite as T
        wanted = {c.upper() for c in args.cases}
        chosen = [c for c in T.read_cases_for(cfg, wanted) if c.id in wanted]
        results = _run_data_check(cfg, chosen, "HBL", HC.run_house_check, args)
        _baseline(cfg, results, "House")
        print(MC.format_report(results, "HOUSE DATA"))
        print(f"\nReport: {MC.write_report(cfg, results, 'house_data')}")
        _note_bugs(cfg, groups=[("House", results)])
        return 0 if all(r["verdict"] == "PASS" for r in results) else 2

    if args.cmd == "party-ids-vs-uat":
        import csv as _csv
        from datetime import datetime as _dt
        from . import party_ids as PI
        twin = cfg.settings.get("uat_twin") or "india"
        uat_dir = Path(args.uat_reports) if args.uat_reports else Config(profile=cfg.profile, tenant=twin).runs_dir / "_reports"
        rows = PI.compare_with_uat(PI.latest_party_ids(cfg.runs_dir / "_reports"), PI.latest_party_ids(uat_dir))
        out = cfg.runs_dir / "_reports" / f"party_ids_vs_uat_{_dt.now():%Y%m%d_%H%M%S}.csv"
        if rows:
            with open(out, "w", newline="", encoding="utf-8") as fh:
                w = _csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
        from collections import Counter as _C
        print(f"{len(rows)} party IDs compared with UAT ({twin}): {dict(_C(r['result'] for r in rows))}" + (f" -> {out}" if rows else ""))
        for r in rows:
            if r["result"] in ("FAIL", "REVIEW"):
                print(f"  {r['result']:6} {r['case']:13} {r['record']:6} {r['field'].split('· ')[1]:13} PROD {r['prod']:14} UAT {r['uat']:14} {r['note']}")
        return 1 if any(r["result"] == "FAIL" for r in rows) else 0
    if args.cmd == "report-artifact":
        from datetime import datetime as _dt
        from . import report_artifact as RA
        day = args.date or _dt.now().strftime("%Y-%m-%d")
        day_dir = cfg.runs_dir / day
        fpath = Path(args.findings) if args.findings else day_dir / "_report" / "findings.json"
        cases = args.cases or sorted(p.name for p in day_dir.iterdir() if p.is_dir() and not p.name.startswith(("_", "LNP-", "IND-", "HOLD"))) if day_dir.is_dir() else []
        findings = RA.load(fpath) if fpath.exists() else RA.raw_findings(cfg.runs_dir, cases)
        logo = (cfg.root / "assets" / "nexus_logo.svg").read_text(encoding="utf-8").replace('style="width: 100%; height: 100%;"', 'style="width:100%;height:100%"')
        out = cfg.runs_dir / "_reports" / f"artifact_{day}"
        st = RA.build(day_dir, findings, out, logo)
        print(f"{'curated' if fpath.exists() else 'UNVERIFIED (no findings.json)'} report: {out}/index.html - {st['files']} files, {st['mb']} MB, "
              f"{st['traces']} traces, {st['shots']} evidence shots; publish batches: {[len(b) for b in RA.batches(out)]}")
        return 0

    if args.cmd == "uat-compare":
        twin = cfg.settings.get("uat_twin")
        if not twin:
            if not args.quiet:
                print("no uat_twin in this tenant's settings: nothing to compare")
            return 0
        from . import uat_compare as UC
        from .config import Config as _C
        ucfg = _C(tenant=twin, profile=getattr(args, "profile", None))
        cases = [c.upper() for c in args.cases]
        if args.refresh:
            import subprocess, sys as _s
            subprocess.run([_s.executable, "-m", "nexus_agent", "--tenant", twin, "validate-run", "--cases", *cases])
        rows, uonly = UC.compare(cfg.runs_dir, ucfg.runs_dir, cases)
        print(UC.format_table(rows, uonly))
        print(f"CSV: {UC.write_csv(cfg.runs_dir, rows, uonly)}")
        return 0

    if args.cmd == "daily":
        from . import daily as DY
        from .config import Config as _C
        return DY.run_step(args.step, lambda t: cfg if t == cfg.tenant else _C(None, profile="uat", tenant=t), cfg.root,
                           args.dry_run, args.force)

    if args.cmd == "daily-report":
        from . import daily_report as DR
        print(f"Daily QA report: {DR.write(cfg.root, args.date)}")
        return 0

    if args.cmd == "validate-run":
        from contextlib import ExitStack
        from . import testsuite as T
        from .nexus.session import NexusSession, SessionExpired
        from .nexus.uat import UatPages
        from .store import Store
        wanted = {c.upper() for c in args.cases}
        chosen = [c for c in T.read_cases_for(cfg, wanted) if c.id in wanted]
        missing = wanted - {c.id for c in chosen}
        if missing:
            print(f"unknown or out-of-scope case(s): {', '.join(sorted(missing))}")
            return 2
        stack = ExitStack()
        _CTX["stack"] = stack
        sess = stack.enter_context(NexusSession(cfg, headless=args.headless))
        try:
            sess.ensure_logged_in()
        except SessionExpired as exc:
            print(f"Nothing was checked. {exc}")
            return 2
        ui, store = UatPages(sess.page, cfg), Store(cfg.state_dir / "agent.db")
        vrows, mrows, hrows, drows = [], [], [], []
        for case in chosen:
            print(f"\n{case.id}: checking in Nexus ...", flush=True)
            _check_case(cfg, ui, store, case, vrows, mrows, hrows, drows)
        _write_check_reports(cfg, vrows, mrows, hrows, drows)
        return 0 if vrows and all(r["verdict"] == "PASS" for r in vrows) and all(r["verdict"] in ("PASS", "KNOWN") for r in mrows + hrows + drows) else 2

    if args.cmd == "validate-master":
        from . import master_check as MC
        from . import testsuite as T
        wanted = {c.upper() for c in args.cases}
        chosen = [c for c in T.read_cases_for(cfg, wanted) if c.id in wanted]
        results = _run_data_check(cfg, chosen, "MBL", MC.run_master_check, args)
        _baseline(cfg, results, "Master")
        print(MC.format_report(results))
        print(f"\nReport: {MC.write_report(cfg, results)}")
        _note_bugs(cfg, groups=[("Master", results)])
        return 0 if all(r["verdict"] == "PASS" for r in results) else 2

    if args.cmd == "validate":
        from . import testsuite as T
        from . import validate as V
        wanted = {c.upper() for c in args.cases}
        chosen = [c for c in T.read_cases_for(cfg, wanted) if c.id in wanted]
        missing = wanted - {c.id for c in chosen}
        if missing:
            print(f"unknown or out-of-scope case(s): {', '.join(sorted(missing))}")
            return 2
        rows = V.run_validate(cfg, chosen, headless=args.headless and not args.headed, ref=args.ref, wait_seconds=args.wait)
        _baseline(cfg, mapping_rows=rows)
        for r in rows:
            print(f"{r['case_id']:8} {r['verdict']:6} {r['nexus_status']:17} {r['ref']} {r.get('ipa', '')}")
            for part in r["details"].split(" | "):
                print(f"           {part}")
        print(f"\nReport: {V.write_report(cfg, rows)}")
        _note_bugs(cfg, mapping_rows=rows)
        return 0 if all(r["verdict"] == "PASS" for r in rows) else 2

    if args.cmd in ("cases", "ingest", "suite"):
        from . import testsuite as T
        wanted = {c.upper() for c in args.cases} if getattr(args, "cases", None) else None
        cases = T.read_cases_for(cfg, wanted)
        if args.cmd == "cases":
            cases = cases + T.read_sea_cases(cfg)
            for c in cases:
                n = len(T.sample_files(cfg, c))
                print(f"{c.id:8} {c.mode:12} {c.sample_ref or '-':12} samples: {n or 'none':<5} {c.docs[:70]}")
            return 0
        if args.cmd == "ingest":
            filed, unmatched = T.ingest(cfg, cases)
            for cid, names in filed.items():
                print(f"{cid}: {', '.join(names)}")
            for n in unmatched:
                print(f"UNMATCHED (name has no case id or FJ of an in-scope case): {n}")
            print(f"{sum(map(len, filed.values()))} file(s) filed, {len(unmatched)} unmatched")
            return 0
        from .local_sender import LocalSender
        from .store import Store
        chosen = [c for c in cases if not wanted or c.id in wanted]
        sess = None
        if args.validate and not args.dry_run:           # ONE browser for the whole run: preflight, then every case's checks
            from contextlib import ExitStack
            from .nexus.session import NexusSession, SessionExpired
            stack = ExitStack()
            _CTX["stack"] = stack                         # closed in main() on every exit path (also Ctrl+C / SIGTERM)
            sess = stack.enter_context(NexusSession(cfg, headless=False))
            try:
                sess.ensure_logged_in()                   # fail BEFORE sending anything
            except SessionExpired as exc:
                print(f"Nothing was sent. {exc}")
                return 2
        if not args.dry_run and not getattr(args, "follow_up", False) and not getattr(args, "no_preflight", False):                  # standing order: never send a sample that already exists in Nexus
            from . import cleanup as CL
            from .nexus.session import SessionExpired
            try:
                reuse = CL.fresh_clear(cfg, [c.id for c in chosen], Store(cfg.state_dir / "agent.db"))   # CLEAR in a preflight minutes ago, nothing sent since
                if reuse:
                    print(f"Pre-send check reused from the preflight just run (CLEAR, nothing sent since): {', '.join(reuse)}")
                fu = {x.upper() for x in (getattr(args, "follow_up_cases", None) or [])}
                rest = [c.id for c in chosen if c.id not in reuse and c.id not in fu]
                existing = {**{cid: [] for cid in reuse}, **(CL.preflight(cfg, rest, session=sess) if rest else {})}
            except SessionExpired as exc:
                print(f"Nothing was sent. {exc}")
                return 2
            from . import execution as EX
            EX.record_preflight(existing)
            blocked = [cid for cid, rows in existing.items() if rows]
            if blocked and getattr(args, "clear_samples", False):      # UAT sample rule (27-Dec): clear them, check again, send
                from . import cleanup as _CL
                if cfg.tenant in _CL.ANY_SENDER_TENANTS:
                    import subprocess as _sp
                    print(f"Sample already in Nexus for {', '.join(blocked)}: deleting those pre-alerts (any sender, UAT sample rule) ...", flush=True)
                    _t = [] if cfg.tenant == "india" else ["--tenant", cfg.tenant]
                    _sp.run([sys.executable, "-m", "nexus_agent", *_t, "delete", "--any-sender", *blocked], cwd=cfg.root)
                    again = CL.preflight(cfg, blocked, session=sess)
                    EX.record_preflight(again)
                    existing.update(again)
                    blocked = [cid for cid, rows in again.items() if rows]
                    if blocked:
                        print(f"Still in Nexus after the clear (kept: protected / not our document / delete failed): {', '.join(blocked)}")
                else:
                    print(f"--clear-samples ignored: tenant '{cfg.tenant}' is not a UAT tenant of the sample rule")
            if blocked:                       # only the cases whose sample exists wait for your delete confirmation; the clear ones go on
                chosen = [c for c in chosen if c.id not in blocked]
                print(f"NOT sent (sample already in Nexus, confirm which rows to delete): {', '.join(blocked)}")
                import json as _json
                (cfg.state_dir / "pending_approval.json").write_text(_json.dumps({cid: [{k: r.get(k) for k in ("tab", "ipa", "subject", "from", "received", "own")} for r in existing[cid]]
                                                                                   for cid in blocked}, indent=1))      # waiting for the user's yes; the run carries on
                if not chosen:
                    print("Nothing was sent.")
                    return 3
                print(f"Sending the cases that are clear: {', '.join(c.id for c in chosen)}")
        store = Store(cfg.state_dir / "agent.db")
        sender = LocalSender(cfg, store)
        interval = cfg.settings["testsuite"].get("case_interval_seconds", 0) if args.interval is None else args.interval
        vrows: list[dict] = []
        mrows: list[dict] = []
        hrows: list[dict] = []
        drows: list[dict] = []
        if getattr(args, "send_first", False):
            if args.interval is None:
                interval = cfg.settings["testsuite"].get("send_first_case_gap_seconds", 30)
            rows = T.run_suite(cfg, sender, chosen, args.dry_run, args.force, args.resend, interval_seconds=interval)
            from . import execution as EX
            from . import pipeline as PL
            EX.record_send(rows)
            for r in rows:
                print(f"{r['case_id']:8} {r['status']:17} {r['subject'] or r['warnings']}")
            print(f"\nReport: {T.write_report(cfg, rows)}")
            todo = PL.sent_cases(rows)
            if args.dry_run or not todo:
                print("Send-first: nothing was sent, so nothing to check." if not args.dry_run else
                      f"Send-first (dry run): would check in {args.windows or cfg.settings['testsuite'].get('check_windows', 2)} windows: "
                      + " | ".join(" ".join(g) for g in PL.split([c.id for c in chosen], args.windows or cfg.settings["testsuite"].get("check_windows", 2))))
                return 0
            run = EX.current()
            n = args.windows or cfg.settings["testsuite"].get("check_windows", 2)
            print(f"\nAll sends done. Checking {len(todo)} case(s) in {n} read-only window(s) ...", flush=True)
            return PL.run_windows(cfg.tenant, todo, n, run.run_id if run else os.getenv("NEXUS_RUN_ID"))
        if args.validate and not args.dry_run:
            from .nexus.pages import NexusPages
            from .nexus.uat import UatPages
            if args.interval is None:
                interval = 0                  # the validation wait replaces the fixed gap between cases
            ui = UatPages(sess.page, cfg) if "uat" in cfg.selectors else NexusPages(sess.page, cfg)

            def after(case, case_rows):
                if not any(r["status"] == "SENT" for r in case_rows):
                    return
                print(f"\n{case.id}: sent, now validating in Nexus ...", flush=True)
                _check_case(cfg, ui, store, case, vrows, mrows, hrows, drows)

            rows = T.run_suite(cfg, sender, chosen, args.dry_run, args.force, args.resend,
                               interval_seconds=interval, after_case=after)
        else:
            rows = T.run_suite(cfg, sender, chosen, args.dry_run, args.force, args.resend, interval_seconds=interval)
        from . import execution as EX
        EX.record_send(rows)
        for r in rows:
            print(f"{r['case_id']:8} {r['status']:17} {r['subject'] or r['warnings']}")
        print(f"\nReport: {T.write_report(cfg, rows)}")
        _write_check_reports(cfg, vrows, mrows, hrows, drows)
        return 0

    if args.cmd == "send-local":
        from .local_sender import LocalSender
        from .store import Store
        done = LocalSender(cfg, Store(cfg.state_dir / "agent.db")).send_all(
            args.dry_run, args.refs, args.force)
        for pa in done:
            print(f"  {'WOULD SEND' if args.dry_run else 'SENT'}: {pa.subject}")
        print(f"{len(done)} email(s) {'would be ' if args.dry_run else ''}sent")
        return 0

    from .agent import Agent
    from .models import Status
    results, report = Agent(cfg, dry_run=args.dry_run, headless=not args.headed).run(
        refs=args.refs, use_gmail=not args.no_gmail)
    for r in results:
        print(f"{r.ref:<16} {r.status.value:<20} {'; '.join(r.messages)}")
    print(f"\nReport: {report / 'summary.html'}")
    ok = {Status.PASS, Status.DRY_RUN_OK, Status.APPROVAL_PENDING, Status.NOT_RECEIVED}
    return 0 if all(r.status in ok for r in results) else 2


_CTX: dict = {}


def main(argv: list[str] | None = None) -> int:
    """Every command that produces evidence ends by starting the Drive upload in the background (daily evidence, never stops the run)."""
    from . import execution as EX
    try:
        rc = _main(argv)
        EX.end("ok")
        return rc
    except KeyboardInterrupt:
        EX.end("interrupted")                  # Ctrl+C / SIGTERM / SIGHUP: browsers were closed by their context managers on the way out
        print("\nInterrupted: the results collected so far are kept and the run is marked INTERRUPTED.", file=sys.stderr)
        return 130
    except BaseException:
        EX.end("crashed")
        raise
    finally:
        st = _CTX.pop("stack", None)
        if st is not None:
            try:
                st.close()                     # the run's browser: closed on success, failure, Ctrl+C and SIGTERM alike
            except Exception:
                pass
        try:
            from . import drive_evidence as DE
            if _CTX.get("cmd") in DE.AUTO_CMDS and not _CTX.get("dry") and os.getenv("NEXUS_NO_AUTO_UPLOAD") is None:
                DE.start_background(_CTX["cfg"])
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
