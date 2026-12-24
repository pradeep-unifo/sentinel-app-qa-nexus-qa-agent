"""Phase 5: run every Job Report mapping condition (jr_phase5_cases.py) one after the other.

Per case:  1. Phase 1: send that case's Job Report and check it shows in the Others tab
           2. Phase 4: send the pre-alert PDF, wait for the job, read the Job Number of the Master and the House
           3. verdict: a 'mapped' case passes when the House shows the Shipment ID and the Master the Consol ID; a 'none' case passes when no job number is shown
           4. clean up: the new pre-alert must be deleted BEFORE the next case. The script never deletes anything itself (prod and the LIN org can never be deleted
              from here): it shows the IPA and waits until you have deleted it. The next Phase 4 preflight then refuses to send while a pre-alert of the PDF is still there.
Nothing is sent without --yes (or typing yes). Default cases: the positive ones (A-01 ... C-05).
"""
from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jr_phase5_cases as cases  # noqa: E402

PHASE4_MAX_WAIT_MINUTES = 5                                       # Phase 5 only: how long Phase 4 waits for the pre-alert (Phase 4 on its own keeps its own default)
PHASE4_SETTLE_SECONDS = 150                                       # Phase 5 only: wait 2.5 min after the pre-alert is on the screen before the job numbers are read
PROTECTED = ("IPA/69/2026-27", "IPA/72/2026-27")                 # the pre-alerts of this PDF that were there before Phase 5 (never deleted)
log = logging.getLogger("jr_phase5")


def norm(text) -> str:
    return "".join(str(text or "").split()).upper()


def judge_case(expect: str, rows: list[dict], profile: dict | None = None) -> tuple[str, str]:
    """(verdict, why) from Phase 4's mapping rows [{kind, bill, shown}]. The pre-alert's other House (no Job Report row) is ignored."""
    prof = profile or cases.sea_profile()
    shipment, consol, house_bill = prof["shipment_id"], prof["consol_id"], prof["true"]["house"]
    master = next((r for r in rows if r.get("kind") == "Master"), None)
    house = next((r for r in rows if r.get("kind") == "House" and norm(r.get("bill")) == norm(house_bill)), None)
    if master is None or house is None:
        return "ERROR", f"the Master or the House {house_bill} was not read from the pre-alert"
    m, h = norm(master.get("shown")), norm(house.get("shown"))
    m = "" if m in ("-", "JOBNUMBER") else m
    h = "" if h in ("-", "JOBNUMBER") else h
    if expect == "house_only":
        ok = h == norm(shipment) and not m
        return ("PASS", f"House {h}, no Master job (Consol ID blank)") if ok else ("FAIL", f"expected House {shipment} and no Master job, Nexus shows House '{h or 'none'}' and Master '{m or 'none'}'")
    if expect == "mapped":
        ok = h == norm(shipment) and m == norm(consol)
        return ("PASS", f"House {h}, Master {m}") if ok else ("FAIL", f"expected House {shipment} and Master {consol}, Nexus shows House '{h or 'none'}' and Master '{m or 'none'}'")
    ok = not h and not m
    return ("PASS", "no job number mapped, as required") if ok else ("FAIL", f"nothing should be mapped, Nexus shows House '{h or 'none'}' and Master '{m or 'none'}'")


def newest(out_root: Path, prefix: str) -> Path | None:
    found = sorted(out_root.glob(f"{prefix}*/result.json"))
    return found[-1] if found else None


def run(cmd: list[str]) -> int:
    log.info("$ %s", " ".join(f'"{c}"' if " " in c else c for c in cmd))
    return subprocess.call(cmd)


def d_mail_time(case_out: Path) -> datetime:
    """The mail time of this case's PDF (Phase 4 result): a row received before it is never deleted."""
    res = newest(case_out, "phase4_")
    t = json.loads(res.read_text()).get("mail_time_ui", "") if res else ""
    try:
        return datetime.strptime(t, "%d-%m-%Y %H:%M:%S").replace(second=0)
    except ValueError:
        return datetime.max                                    # unknown: the guard then refuses


def delete_case_prealert(env: str, ipa: str, not_before: datetime, case_out: Path) -> dict:
    import os
    os.environ["JR_ENV"] = env
    import jr_phase4 as p4
    import jr_phase5_delete as dele
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser, page = p4.new_page(pw, p4.p1.ROOT, True)
        try:
            return dele.delete_prealert(page, env, ipa, ipa, not_before, case_out / "delete_evidence", protected=PROTECTED)
        finally:
            browser.close()


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Phase 5: every Job Report mapping condition, one case after the other.")
    p.add_argument("--env", default="prod_lin", help="uat | prod_lin | ... (the same names as the other phases)")
    p.add_argument("--cases", default="", help="comma list, e.g. A-01,B-03 (default: all positive cases; the negative ones, e.g. A-02, must be named)")
    p.add_argument("--mot", default="SEA", help="SEA (default) or AIR: the job, PDF and Job Report set to use (AIR reads air/Phase5_AIR_job.json)")
    p.add_argument("--pdf", default="", help="default: the profile's PDF")
    p.add_argument("--shipment-id", default="", help="Shipment ID to put in the Job Reports (default: the profile's; set it for a tenant other than LIN)")
    p.add_argument("--consol-id", default="", help="Consol ID to put in the Job Reports (default: the profile's)")
    p.add_argument("--reports", default="", help="folder with the case Job Reports (default: the profile's folder; built from jr_phase5_cases.py when missing)")
    p.add_argument("--allow-existing", action="store_true", help="send the PDF even if a pre-alert of it already exists (needed for the first case when one is there)")
    p.add_argument("--delete", action="store_true", help="after each case delete the pre-alert THAT case created (guarded: jr_phase5_delete.may_delete; prod_lin and uat only), then go on; stops if a delete fails")
    p.add_argument("--no-pause", action="store_true", help="do not wait for you to delete the pre-alert between cases (the Phase 4 preflight then needs --allow-existing)")
    p.add_argument("--yes", action="store_true", help="send without asking")
    p.add_argument("--dry-run", action="store_true", help="print the plan, send nothing")
    return p.parse_args(argv)


def select(spec: str, profile: dict | None = None) -> list[dict]:
    all_cases = (profile or cases.sea_profile())["cases"]
    if not spec:
        return [c for c in all_cases if c["expect"] != "none"]
    want = [s.strip().upper() for s in spec.split(",") if s.strip()]
    unknown = [w for w in want if w not in {c["id"] for c in all_cases}]
    if unknown:
        raise SystemExit(f"unknown case(s): {', '.join(unknown)}")
    return [c for c in all_cases if c["id"] in want]


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    a = parse_args(argv)
    prof = cases.get_profile(a.mot)
    if a.shipment_id or a.consol_id:
        prof["shipment_id"] = a.shipment_id or prof["shipment_id"]
        prof["consol_id"] = a.consol_id or prof["consol_id"]
        prof["reports"] = prof["reports"].parent / f"{prof['reports'].name}_{a.env}"      # keep the LIN reports untouched
    chosen = select(a.cases, prof)
    pdf = Path(a.pdf or prof["pdf"]).expanduser().resolve()
    reports = Path(a.reports or prof["reports"]).expanduser().resolve()
    if not pdf.is_file():
        log.error("pre-alert PDF not found: %s", pdf)
        return 2
    if not reports.is_dir() or not all((reports / f"JR_Report_{prof['mot']}_{c['id']}.xlsx").is_file() for c in chosen):
        cases.build_all(prof["template"], reports, prof)
        log.info("built the case Job Reports in %s", reports)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = HERE / "output" / f"phase5_{prof['mot'].lower()}_{a.env}_{stamp}"
    log.info("Phase 5 %s on %s: %d case(s): %s", prof["mot"], a.env, len(chosen), ", ".join(c["id"] for c in chosen))
    for c in chosen:
        log.info("  %s  %s  -> expect %s", c["id"], c["title"], c["expect"])
    log.info("each case sends a Job Report mail (Phase 1) and the PDF (Phase 4) to the %s mailbox; the pre-alert is deleted only with --delete", a.env)
    if a.dry_run:
        log.info("Dry run: nothing sent.")
        return 0
    if not a.yes and (not sys.stdin.isatty() or input("Send these mails? Type yes: ").strip().lower() != "yes"):
        log.error("not confirmed: nothing sent (use --yes to run unattended)")
        return 2
    results = []
    for i, c in enumerate(chosen):
        report, case_out = reports / f"JR_Report_{prof['mot']}_{c['id']}.xlsx", out / c["id"]
        common = ["--env", a.env, "--out-root", str(case_out), "--report", str(case_out / "report.html")]
        log.info("=== %s: %s", c["id"], c["title"])
        rec = {"case": c["id"], "title": c["title"], "rule": c["rule"], "expect": c["expect"], "phase1": "", "ipa": "", "verdict": "ERROR", "why": ""}
        rc1 = run([str(HERE / "run_phase1.sh"), *common, "--file", str(report), "--yes"])
        res1 = next(iter(sorted(p for p in case_out.glob("*/result.json") if not p.parent.name.startswith("phase"))), None)
        rec["phase1"] = json.loads(res1.read_text()).get("status", "") if res1 else ""
        if rc1 != 0 or rec["phase1"] != "FOUND":
            rec["why"] = f"Phase 1 did not find the Job Report in the Others tab ({rec['phase1'] or 'no result'}); Phase 4 not run"
        else:
            cmd4 = [str(HERE / "run_phase4.sh"), *common, "--pdf", str(pdf), "--report-file", str(report), "--skip-gate", "--yes", "--max-wait", str(PHASE4_MAX_WAIT_MINUTES), "--settle-wait", str(PHASE4_SETTLE_SECONDS)]
            if a.allow_existing or a.no_pause:
                cmd4.append("--allow-existing")
            run(cmd4)
            res4 = newest(case_out, "phase4_")
            if res4 is None:
                rec["why"] = "Phase 4 produced no result"
            else:
                d = json.loads(res4.read_text())
                rec["ipa"] = (d.get("prealert") or {}).get("ipa", "")
                rec["verdict"], rec["why"] = judge_case(c["expect"], (d.get("mapping") or {}).get("rows", []), prof)
        results.append(rec)
        log.info("%s -> %s (%s) %s", c["id"], rec["verdict"], rec["why"], rec["ipa"])
        (out).mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(results, indent=2))
        if a.delete and rec["ipa"]:
            rec["delete"] = delete_case_prealert(a.env, rec["ipa"], d_mail_time(case_out), case_out)
            log.info("delete %s -> %s", rec["ipa"], rec["delete"]["result"])
            (out / "summary.json").write_text(json.dumps(results, indent=2))
            if rec["delete"]["result"] != "deleted":
                log.error("the pre-alert was not deleted: stopping so the next case does not run on top of it")
                break
        elif a.delete and i < len(chosen) - 1:
            log.error("no pre-alert was created in this case, so there is nothing to delete; stopping")
            break
        elif i < len(chosen) - 1 and not a.no_pause:
            log.info("DELETE %s in Nexus now (this script never deletes). The next case starts when you press Enter.", rec["ipa"] or "the new pre-alert")
            if sys.stdin.isatty():
                input("Press Enter once it is deleted: ")
            else:
                log.error("no terminal to wait on: stopping after this case (use --no-pause to run without waiting)")
                break
    print("\nPhase 5 summary")
    for r in results:
        print(f"  {r['case']}  {r['verdict']:<6} expect {r['expect']:<6} {r['ipa'] or '-':<18} {r['why']}")
    print(f"  evidence: {out}")
    return 0 if results and all(r["verdict"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
