#!/usr/bin/env python3
"""Runs the four steps in order and stops at the first one that fails:
  Step 1  Phase 1  send the Job Report mail, wait 2 minutes, find it in the Others tab        (jr_upload_check.py)
  Step 2  Phase 2  the Job Report's job is in the Job Number dropdown of Master and House     (jr_phase2.py)
  Step 3  Phase 3  fresh Consol ID / Shipment ID in a copy of the Job Report, re-upload, dropdown   (jr_phase3.py)
  Step 4  Phase 4  upload the pre-alert PDF, job created, job numbers mapped to Master/House  (jr_phase4.py)
Each step rewrites EXECUTION_REPORT.html, so the report is the final report. Exit code: 0 all PASS, 1 a step failed or needs review, 2 could not run.
Sends REAL emails (Steps 1, 3 and 4); --delete-existing lets Step 3 delete the earlier pre-alert of the document. Use --yes to send without asking."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jr_upload_check as p1  # noqa: E402
import jr_phase2 as p2  # noqa: E402
import jr_phase3 as p3  # noqa: E402
import jr_phase4 as p4  # noqa: E402


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    yes = ["--yes"] if "--yes" in argv else []
    headed = ["--headed"] if "--headed" in argv else []
    keep_going = "--keep-going" in argv
    pdf = ["--pdf", argv[argv.index("--pdf") + 1]] if "--pdf" in argv else []
    rows = [("Step 1 - Phase 1", lambda: p1.main(["--file", str(p2.DEFAULT_FILE)] + yes + headed)),
            ("Step 2 - Phase 2", lambda: p2.main(headed)),
            ("Step 3 - Phase 3", lambda: p3.main(yes + headed + pdf + (["--delete-existing"] if "--delete-existing" in argv else []))),
            ("Step 4 - Phase 4", lambda: p4.main(yes + headed + pdf))]
    results = []
    for name, fn in rows:
        print(f"\n===== {name} =====", flush=True)
        code = fn()
        results.append((name, code))
        print(f"===== {name} finished with exit code {code} =====", flush=True)
        if code != 0 and not keep_going:
            print(f"Stopping: {name} did not pass. Later steps were not run (use --keep-going to run them anyway).")
            break
    print("\n===== SUMMARY =====")
    for name, code in results:
        print(f"  {name}: {'PASS/FOUND' if code == 0 else 'needs attention (exit ' + str(code) + ')'}")
    print("  Final report: knowledge_base/india/job_report/EXECUTION_REPORT.html")
    return 0 if len(results) == len(rows) and all(c == 0 for _, c in results) else (2 if any(c == 2 for _, c in results) else 1)


if __name__ == "__main__":
    sys.exit(main())
