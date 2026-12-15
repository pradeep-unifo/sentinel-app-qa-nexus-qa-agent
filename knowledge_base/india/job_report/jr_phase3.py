#!/usr/bin/env python3
"""Phase 3: fresh job numbers. Put unrelated Consol IDs / Shipment IDs into a COPY of the Job Report, re-upload it, check the new jobs in the dropdown.

Why: the sample Job Report's jobs were already used (pushed / assigned), so the Job Number dropdown cannot show them again and Phase 4 (pre-alert upload and
job number mapping) has nothing clean to map. This phase makes the test repeatable:
  1. Reads the Job Report and gives every Consol ID and Shipment ID a new, unrelated number (the same old number always gets the same new number, so a Master
     shared by several Houses stays shared). Everything else (Master No., House No., parties, origin, destination, PO, invoice) is left as it is.
     The original file is never changed: the copy is written to this run's evidence folder.
  2. Looks in Nexus for an earlier pre-alert of the document (its reference in the subject). If there is one it is only LISTED, unless --delete-existing is given:
     then the document is saved first, the IPA is named and (without --yes) you type yes, and it is deleted with the agent's own delete routine.
     Never touched: a subject that says "don't delete", and regression pre-alerts (REG-...).
  3. Sends the copy as the Job Report mail (Phase 1: wait, find it in the Others tab).
  4. Checks the new jobs in the Job Number dropdown of a pre-alert's Master and House (Phase 2 on the copy).
Phase 4 then uses this copy for the expected job numbers. Exit code: 0 PASS, 1 REVIEW/FAIL, 2 could not run. Sends a REAL mail (use --dry-run to only see the plan)."""
from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jr_upload_check as p1  # noqa: E402
import jr_phase2 as p2  # noqa: E402
import jr_phase4 as p4  # noqa: E402
import jr_report  # noqa: E402

log = logging.getLogger("jr_phase3")

NO_DELETE = re.compile(r"(don'?t|do\s*not|dont)\s*delete", re.I)
REGRESSION = re.compile(r"\bREG-\d|\b(AIR|SEA)-REG|REG-001", re.I)


def new_number(old: str, index: int, minute: int) -> str:
    """An unrelated number of the same shape as the old one: the old letters (SALIN, CALIN ...) and a 7-digit number starting with 9
    (the sample's own numbers are 0001xxx, so a 9xxxxxx number cannot be one of them). Unique per run minute and index."""
    prefix = re.match(r"[A-Za-z]*", old).group(0) or "J"
    return f"{prefix}{9_000_000 + (minute % 9_000) * 100 + index:07d}"


def build_id_map(rows: list[dict], minute: int | None = None) -> list[tuple[str, str, str]]:
    """[(kind, old, new)] for every distinct Consol ID (Master) and Shipment ID (House) of the Job Report."""
    minute = int(time.time() // 60) if minute is None else minute
    out, seen, n = [], set(), 0
    for kind, field in (("Master (Consol ID)", "master_job"), ("House (Shipment ID)", "house_job")):
        for r in rows:
            old = r.get(field)
            if old and old not in seen:
                seen.add(old)
                out.append((kind, old, new_number(old, n, minute)))
                n += 1
    return out


def make_fresh_copy(src: Path, dst: Path, id_map: list[tuple[str, str, str]]) -> int:
    """Writes `dst`: a copy of the Job Report where every Consol ID / Shipment ID cell found in id_map holds the new number. Returns the cells changed."""
    from openpyxl import load_workbook
    new = {p2.norm_job(o): n for _, o, n in id_map}
    wb = load_workbook(str(src))
    ws = wb.active
    cols = None
    for hi, hdr in enumerate(ws.iter_rows(min_row=1, max_row=15)):
        found = {c.column: name for c in hdr for name in ("master_job", "house_job") if p2.key(c.value) in p2.HEADERS[name]}
        if found:
            cols, first = found, hi + 2
            break
    if not cols:
        raise ValueError("no Consol ID / Shipment ID column found in the Job Report")
    changed = 0
    for row in ws.iter_rows(min_row=first):
        for c in row:
            if c.column in cols and c.value not in (None, "") and p2.norm_job(c.value) in new:
                c.value = new[p2.norm_job(c.value)]
                changed += 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(dst))
    return changed


def verify_copy(src_rows: list[dict], copy_rows: list[dict], id_map: list[tuple[str, str, str]]) -> tuple[bool, str]:
    """The copy has the same rows, every job number is a new one, nothing else changed."""
    if len(src_rows) != len(copy_rows):
        return False, f"row count changed: {len(src_rows)} -> {len(copy_rows)}"
    if not id_map:                                                        # --keep-ids: the copy must be identical
        return (src_rows == copy_rows), ("identical copy, job numbers as given" if src_rows == copy_rows else "the copy differs from the original")
    old, new = {o for _, o, _ in id_map}, {n for _, _, n in id_map}
    for a, b in zip(src_rows, copy_rows):
        for f in ("master", "house", "consignor", "consignee", "origin", "destination", "po", "invoice", "mot"):
            if a[f] != b[f]:
                return False, f"column {f} changed ({a[f]!r} -> {b[f]!r})"
        for f in ("master_job", "house_job"):
            if b[f] in old or (a[f] and b[f] not in new) or (not a[f] and b[f]):
                return False, f"{f} of the copy is {b[f]!r}: not a fresh number"
    return True, f"{len(copy_rows)} rows, {len(id_map)} job numbers replaced, nothing else changed"


def deletable(subject: str) -> tuple[bool, str]:
    if NO_DELETE.search(subject or ""):
        return False, "the subject says don't delete"
    if REGRESSION.search(subject or ""):
        return False, "a regression (REG-...) pre-alert"
    return True, ""


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Phase 3: fresh Consol ID / Shipment ID in a copy of the Job Report, re-upload it, check it in the dropdown.")
    p.add_argument("--file", default=str(p2.DEFAULT_FILE), help="the Job Report to copy (never changed)")
    p.add_argument("--pdf", default=str(p4.DEFAULT_PDF), help="the pre-alert document (its reference is looked for in Nexus; it is saved before any delete)")
    p.add_argument("--keep-ids", action="store_true", help="do NOT make fresh numbers: upload the Job Report exactly as it is (e.g. one that already holds the job numbers Nexus returned after a push)")
    p.add_argument("--delete-existing", action="store_true", help="delete the earlier pre-alert(s) of the document (asks you to type yes unless --yes)")
    p.add_argument("--skip-upload", action="store_true", help="only build the copy (and look for earlier pre-alerts); send nothing")
    p.add_argument("--skip-dropdown", action="store_true", help="do not run the dropdown check after the upload")
    p.add_argument("--yes", action="store_true", help="do not ask before sending / deleting")
    p.add_argument("--dry-run", action="store_true", help="print the plan and the new numbers; write, send and open nothing")
    p.add_argument("--headed", action="store_true")
    p.add_argument("--root", default=str(p1.ROOT))
    p.add_argument("--out-root", default=str(p1.OUT_ROOT))
    p.add_argument("--report", default=str(p1.REPORT_FILE))
    return p.parse_args(argv)


def _confirm(a, question: str) -> bool:
    if a.yes:
        return True
    if not sys.stdin.isatty():
        log.error("not a terminal: add --yes to go on without asking (%s)", question)
        return False
    return input(question + " Type yes: ").strip().lower() == "yes"


def _find_existing(a, ref: str) -> list:
    from playwright.sync_api import sync_playwright
    rows = []
    with sync_playwright() as pw:
        for tab in ("Pre-Alerts", "Others"):
            browser, page = p4.new_page(pw, Path(a.root), not a.headed)
            try:
                rows += [(tab, r) for r in p1.read_others_rows(page, ref, None, tab=tab)]
            finally:
                browser.close()
    return rows


def _run(a, out_dir: Path, rec: dict) -> int:
    src, pdf = Path(a.file).expanduser(), Path(a.pdf).expanduser()
    ref = p4.ref_from_name(pdf.name)
    rec.update({"mode": "Phase 3: fresh job numbers, re-upload, dropdown check", "file": src.name, "steps": [], "existing": [], "deleted": []})
    try:
        jr = p2.read_job_report(src)
    except (ValueError, OSError) as exc:
        rec["reason"] = f"cannot read the Job Report: {exc}"
        log.error(rec["reason"])
        return 2
    id_map = [] if a.keep_ids else build_id_map(jr["rows"])
    rec["id_map"] = id_map
    log.info("Plan: new numbers for %d job number(s) of %d row(s) in %s; look for earlier pre-alerts of '%s'%s; send the copy; check the dropdown",
             len(id_map), len(jr["rows"]), src.name, ref, " and delete them" if a.delete_existing else " (list only)")
    for kind, o, n in id_map:
        log.info("  %-20s %s -> %s", kind, o, n)
    if a.dry_run:
        log.info("Dry run: nothing written, sent or deleted; Nexus not opened.")
        return 0
    copy = out_dir / (f"{src.stem} (as given).xlsx" if a.keep_ids else f"{src.stem} (fresh IDs).xlsx")
    changed = make_fresh_copy(src, copy, id_map)
    ok, why = verify_copy(jr["rows"], p2.read_job_report(copy)["rows"], id_map)
    rec["fresh_file"] = str(copy)
    rec["steps"].append(("kept the job numbers as given: " if a.keep_ids else "") + f"copy written ({changed} cells): {why}")
    log.info("Copy: %s (%s)", copy, why)
    if not ok:
        rec["reason"] = f"the copy is not as planned: {why}"
        return 2
    # 2. an earlier pre-alert of the document
    if ref:
        found = _find_existing(a, ref)
        rec["existing"] = [f"{r.ipa} ({tab})" for tab, r in found]
        rec["steps"].append(f"earlier pre-alerts of {ref}: {', '.join(rec['existing']) or 'none'}")
        log.info("Earlier pre-alerts of '%s': %s", ref, ", ".join(f"{r.ipa} [{tab}] {r.subject[:60]}" for tab, r in found) or "none")
        if found and a.delete_existing:
            keep = out_dir / "document_before_delete"
            keep.mkdir(exist_ok=True)
            if pdf.is_file():
                shutil.copy2(pdf, keep / pdf.name)
                log.info("Document saved for re-use before the delete: %s", keep / pdf.name)
            import subprocess
            for tab, r in found:
                allowed, why_not = deletable(r.subject)
                if not allowed:
                    log.warning("NOT deleting %s: %s", r.ipa, why_not)
                    rec["steps"].append(f"{r.ipa} left alone: {why_not}")
                    continue
                if not _confirm(a, f"Delete {r.ipa} ({tab}, subject '{r.subject[:70]}') from Nexus UAT?"):
                    rec["reason"] = f"you did not confirm the delete of {r.ipa}: nothing was deleted or sent"
                    rec["status"] = "CANCELLED"
                    return 2
                proc = subprocess.run([str(Path(p1.ROOT) / "nx"), "delete", r.ipa] + ([] if a.headed else ["--headless"]), capture_output=True, text=True, timeout=600)
                for line in (proc.stdout + proc.stderr).splitlines()[-6:]:
                    log.info("  nx delete: %s", line)
                if proc.returncode or "FAILED" in proc.stdout:
                    rec["reason"] = f"the delete of {r.ipa} did not finish cleanly"
                    return 2
                rec["deleted"].append(r.ipa)
        elif found:
            rec["steps"].append("earlier pre-alert(s) kept (use --delete-existing to remove them)")
    if a.skip_upload:
        rec["status"], rec["reason"] = "REVIEW", "the copy was built; nothing was uploaded (--skip-upload)"
        return 1
    # 3. upload the copy
    if not _confirm(a, f'Send "{copy.name}" as the Job Report mail to {p1.TO_ADDRESS}?'):
        rec["status"], rec["reason"] = "CANCELLED", "you did not type yes: nothing was sent"
        return 2
    code1 = p1.main(["--file", str(copy), "--yes", "--root", a.root, "--out-root", a.out_root, "--report", a.report] + (["--headed"] if a.headed else []))
    rec["steps"].append("upload: " + ("FOUND in the Others tab" if code1 == 0 else f"not confirmed (exit {code1})"))
    if code1 != 0:
        rec["status"], rec["reason"] = ("NOT FOUND" if code1 == 1 else "ERROR"), "the fresh Job Report was not found in the Others tab"
        return code1
    if a.skip_dropdown:
        rec["status"], rec["reason"] = "REVIEW", "uploaded; the dropdown check was skipped (--skip-dropdown)"
        return 1
    # 4. the new jobs in the dropdown
    code2 = p2.main(["--file", str(copy), "--out-root", a.out_root, "--report", a.report, "--root", a.root] + (["--headed"] if a.headed else []))
    rec["steps"].append("dropdown: " + ("the fresh jobs are listed" if code2 == 0 else f"not all listed (exit {code2})"))
    rec["status"] = "PASS" if code2 == 0 else ("REVIEW" if code2 == 1 else "ERROR")
    rec["reason"] = "fresh job numbers uploaded and listed in the Job Number dropdown" if code2 == 0 else "uploaded, but the dropdown check needs attention (see Phase 2 above)"
    return 0 if code2 == 0 else 1


def main(argv=None) -> int:
    a = parse_args(argv)
    started = datetime.now()
    out_root, report_file = Path(a.out_root), Path(a.report)
    out_dir = out_root / ("phase3_" + started.strftime("%Y%m%d_%H%M%S"))
    handlers = [logging.StreamHandler(sys.stdout)]
    if not a.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(out_dir / "run.log", encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", handlers=handlers, force=True)
    rec = {"phase": 3, "started": started.strftime("%d-%m-%Y %H:%M:%S"), "status": "ERROR", "reason": "", "mode": "", "subject": "", "file": "", "message_id": "",
           "steps": [], "existing": [], "deleted": [], "id_map": [], "fresh_file": "", "evidence": str(out_dir)}
    try:
        code = _run(a, out_dir, rec)
    except p1.SessionProblem as exc:
        rec["reason"] = str(exc)
        log.error("%s", exc)
        code = 2
    except Exception as exc:
        rec["reason"] = f"unexpected error: {type(exc).__name__}: {exc}"
        log.exception("unexpected error")
        code = 2
    if a.dry_run:
        return code
    finished = datetime.now()
    rec["finished"], rec["seconds"] = finished.strftime("%d-%m-%Y %H:%M:%S"), int((finished - started).total_seconds())
    try:
        (out_dir / "result.json").write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
        jr_report.write_report(out_root / "run_history.json", report_file, rec, finished.strftime("%d-%m-%Y %H:%M:%S"))
        log.info("HTML report refreshed: %s", report_file)
    except Exception as exc:
        log.warning("could not refresh the HTML report: %s", exc)
    log.info("RESULT: %s (%s)", rec["status"], rec["reason"])
    log.info("Evidence: %s", out_dir)
    return code


if __name__ == "__main__":
    sys.exit(main())
