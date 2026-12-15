#!/usr/bin/env python3
"""The Job Report test for SEA, in the same four steps as the AIR run (jr_run_all.py). Nothing is generated: the Job Report is used as given.
  Step 1  Phase 1  send the SEA Job Report mail (the fixed Job Report subject), wait 2 minutes, find it in the Others tab
  Step 2  Phase 2  the Job Report's jobs are in the Job Number dropdown of Master and House (SEA pre-alert; --ipa picks one)
  Step 3  Phase 3  look for an earlier pre-alert of the PDF; with --delete-existing delete it (document saved first, "don't delete" / REG- rows are never deleted)
  Step 4  Phase 4  send the SEA PDF, job created, job numbers mapped to Master and House (rule A / B / C of the Job Report)
Step 3 sends nothing and builds no new job numbers; its "REVIEW" (nothing uploaded by design) is accepted. Every step rewrites EXECUTION_REPORT.html.
Exit code: 0 all PASS, 1 a step failed or needs review, 2 could not run. Sends REAL emails (Steps 1 and 4): --yes sends without asking.
Defaults: the SEA Job Report and PDF in sea/JR_Report_Doc_SEA_IPA-3368/ (change them with --report-file and --pdf)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jr_upload_check as p1  # noqa: E402
import jr_phase2 as p2  # noqa: E402
import jr_phase3 as p3  # noqa: E402
import jr_phase4 as p4  # noqa: E402

SEA_DIR = HERE / "sea" / "JR_Report_Doc_SEA_IPA-3368"
DEFAULT_REPORT_FILE = SEA_DIR / "JR_Report_SEA_IPA-3368.xlsx"
DEFAULT_PDF = SEA_DIR / "SEA - Consolidate JR Doc.pdf"
PUSHED_REPORT_FILE = SEA_DIR / "JR_Report_SEA_IPA-3413_with_pushed_numbers.xlsx"


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="SEA Job Report test: Phase 1 -> 2 -> 3 (existing pre-alert check) -> 4. Stops at the first step that does not pass.")
    p.add_argument("--report-file", default=str(DEFAULT_REPORT_FILE), help="the SEA Job Report .xlsx, used as given (e.g. the pushed-numbers file)")
    p.add_argument("--pdf", default=str(DEFAULT_PDF), help="the SEA pre-alert PDF")
    p.add_argument("--ipa", default="", help="Phase 2: use this pre-alert (IPA/....) for the dropdown check instead of a random SEA one")
    p.add_argument("--delete-existing", action="store_true", help="Step 3: delete the earlier pre-alert(s) of the PDF (saved first; never a \"don't delete\" or REG- row)")
    p.add_argument("--skip-upload", action="store_true", help="skip Step 1 (the Job Report is already uploaded; Phase 2 needs a recent Phase 1 FOUND)")
    p.add_argument("--yes", action="store_true", help="send the mails without asking")
    p.add_argument("--headed", action="store_true")
    p.add_argument("--keep-going", action="store_true", help="run the later steps even if one did not pass")
    p.add_argument("--dry-run", action="store_true", help="print the steps and their arguments, run nothing")
    return p.parse_args(argv)


def build_steps(a) -> list[tuple[str, callable, list[str]]]:
    """(name, function, argv) for every step: pure, so the plan can be shown and tested without a browser."""
    yes = ["--yes"] if a.yes else []
    headed = ["--headed"] if a.headed else []
    steps = []
    if not a.skip_upload:
        steps.append(("Step 1 - Phase 1", p1.main, ["--file", a.report_file] + yes + headed))
    steps.append(("Step 2 - Phase 2", p2.main, ["--file", a.report_file, "--mot", "SEA"] + (["--ipa", a.ipa] if a.ipa else []) + headed))
    steps.append(("Step 3 - Phase 3", p3.main, ["--file", a.report_file, "--pdf", a.pdf, "--keep-ids", "--skip-upload", "--skip-dropdown"]
                  + (["--delete-existing"] if a.delete_existing else []) + yes + headed))
    steps.append(("Step 4 - Phase 4", p4.main, ["--pdf", a.pdf, "--report-file", a.report_file, "--skip-gate"] + yes + headed))
    return steps


def passed(name: str, code: int) -> bool:
    """Step 3 builds only an identical copy and uploads nothing, so its own verdict is REVIEW (exit 1) by design: that counts as done."""
    return code == 0 or (name.startswith("Step 3") and code == 1)


def main(argv=None) -> int:
    a = parse_args(argv)
    for label, path in (("Job Report", a.report_file), ("PDF", a.pdf)):
        if not Path(path).is_file():
            print(f"{label} not found: {path}")
            return 2
    steps = build_steps(a)
    if a.dry_run:
        for name, _fn, args in steps:
            print(f"{name}: {' '.join(args)}")
        return 0
    results = []
    for name, fn, args in steps:
        print(f"\n===== {name} =====", flush=True)
        code = fn(args)
        results.append((name, code))
        print(f"===== {name} finished with exit code {code} =====", flush=True)
        if not passed(name, code) and not a.keep_going:
            print(f"Stopping: {name} did not pass. Later steps were not run (use --keep-going to run them anyway).")
            break
    print("\n===== SUMMARY =====")
    for name, code in results:
        print(f"  {name}: {'PASS/FOUND' if passed(name, code) else 'needs attention (exit ' + str(code) + ')'}")
    print("  Final report: knowledge_base/india/job_report/EXECUTION_REPORT.html")
    if len(results) == len(steps) and all(passed(n, c) for n, c in results):
        return 0
    return 2 if any(c == 2 for _, c in results) else 1


if __name__ == "__main__":
    sys.exit(main())
