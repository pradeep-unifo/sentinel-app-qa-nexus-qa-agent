#!/usr/bin/env python3
"""Phase 4: upload the pre-alert PDF, check the job is created, and check the Job Report's job numbers are mapped to the Master and House (Nexus UAT).

Phases 1 and 2 put the Job Report in Nexus and showed its job in the Job Number dropdown. Phase 4 sends the matching pre-alert and checks the result:
  1. Gate: the last Phase 3 run must be PASS and recent (--skip-gate to ignore).
  2. Preflight (read-only): no pre-alert for the same reference may already exist in the Pre-Alerts tab, otherwise the new mail would only become a duplicate
     (the run stops: BLOCKED). Rows in the Others tab are listed for information.
  3. Sends the PDF by Gmail the way the regression agent does: to the shared pre-alert mailbox, first body line 'Org:UNI' (Nexus routes by it), priority high.
  4. Waits for the pre-alert to appear in the Pre-Alerts tab (received at or after the mail time) and for its Job Progress to reach 100%.
  5. JOB CREATED check: the row exists, progress is 100%, and its Shipment Details has a Master row and a House row.
  6. MAPPING check: it reads the Job Number and Bill No. of the Master and of the House, finds the Job Report row with the same Master / House bill numbers and
     compares: Master Job Number must be that row's Consol ID, House Job Number its Shipment ID. Nothing is selected or changed (read-only).
  7. Writes screenshots, result.json, run.log to output/phase4_<time>/ and refreshes EXECUTION_REPORT.html.

Exit code: 0 PASS, 1 FAIL / REVIEW / NOT FOUND, 2 could not run or BLOCKED.
"""
from __future__ import annotations

import os
import argparse
import json
import logging
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jr_upload_check as p1  # noqa: E402
import jr_phase2 as p2  # noqa: E402
import jr_report  # noqa: E402
import jr_rules  # noqa: E402

DEFAULT_PDF = p2.SAMPLE_DIR / "doc10926720261113153240.pdf"      # the sample set's pre-alert: 1 Master, 6 Houses (scanned PDF)
PREALERT_TO = "uat.prealert.nexus@unifo.in"          # the mailbox the tester named for the Job Report sample set (the regression agent uses test.prealert.nexus@unifo.in)
SUBJECT_TEMPLATE = os.environ.get("JR_P4_SUBJECT") or "Job Report automation | Pre-Alert {ref} | CONSOLIDATED"     # JR_P4_SUBJECT: test another subject, {ref} stays in it
GATE_HOURS = 24
WAIT_FIRST_SECONDS = 90
POLL_SECONDS = 45
SETTLE_LOOKS = 4                                     # extra looks when a matched House still has no job number at 100% (Nexus fills it in a little later)
SETTLE_SECONDS = 45
MAX_WAIT_MINUTES = 12                                # the agent's experience: usually ~3 min, sometimes 12
log = logging.getLogger("jr_phase4")


# ----------------------------------------------------------------------------------------------------------------------------------
# Pure helpers (unit-tested)
# ----------------------------------------------------------------------------------------------------------------------------------
def ref_from_name(name: str) -> str:
    m = re.search(r"FJ-?\d+", name, re.I)
    if m:
        return m.group(0).upper().replace("FJ", "FJ-", 1) if "-" not in m.group(0) else m.group(0).upper()
    return re.sub(r"\.pdf$", "", name, flags=re.I).strip()               # no FJ number in the name: the file name itself is the reference


def norm_bill(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


def progress_of(text: str) -> int | None:
    m = re.search(r"(\d{1,3})\s*%", text or "")
    return int(m.group(1)) if m else None


def gate(history: list[dict], now: datetime | None = None, hours: int = GATE_HOURS) -> tuple[bool, str]:
    now = now or datetime.now()
    runs = [r for r in history if r.get("phase") == 3]
    if not runs:
        return False, "no Phase 3 run has been recorded: run Phase 3 first"
    last = runs[-1]
    if last.get("status") != "PASS":
        return False, f"the last Phase 3 run ({last.get('started', '?')}) was {last.get('status')}, not PASS"
    try:
        if now - datetime.strptime(last.get("started", ""), "%d-%m-%Y %H:%M:%S") > timedelta(hours=hours):
            return False, f"the last Phase 3 PASS is older than {hours} h ({last['started']}): run Phase 3 again (or --skip-gate)"
    except ValueError:
        pass
    return True, f"Phase 3 PASS at {last.get('started', '?')}"


def latest_fresh_file(history: list[dict]) -> str:
    """The fresh-ID Job Report that the last Phase 3 run uploaded ('' when there is none or the file is gone)."""
    for r in reversed([r for r in history if r.get("phase") == 3 and r.get("fresh_file")]):
        return r["fresh_file"] if Path(r["fresh_file"]).is_file() else ""
    return ""


def match_report_row(rows: list[dict], master_bill: str, house_bill: str) -> tuple[dict | None, str]:
    """The Job Report row for these bill numbers: Master bill = the row's Master column, House bill = its House Ref column."""
    mb, hb = norm_bill(master_bill), norm_bill(house_bill)
    both = [r for r in rows if mb and hb and norm_bill(r.get("master")) == mb and norm_bill(r.get("house")) == hb]
    if both:
        return both[0], "Master and House bill numbers both match"
    one = [r for r in rows if (mb and norm_bill(r.get("master")) == mb) or (hb and norm_bill(r.get("house")) == hb)]
    if one:
        return one[0], "only one of the Master / House bill numbers matches"
    if len(rows) == 1:
        return rows[0], "no bill number matches; the Job Report has one row, so it is compared anyway"
    return None, "no Job Report row has these Master / House bill numbers"


def compare_job(shown: str, expected: str, raw: str = "", accept_line_break: bool = False) -> tuple[bool, str]:
    """Is the Job Number Nexus shows the one the Job Report has? A line break typed after the number in the Job Report shows in Nexus as '&#10;' and is accepted
    (when the Job Report cell has it, or the tester declares it with --accept-line-break); any other extra text is a mismatch."""
    src_break = accept_line_break or bool(re.search(r"[\r\n]", raw))
    clean = re.sub(r"(&#10;|&#13;|&#x0?a;|&#x0?d;)+$", "", shown, flags=re.I)
    stray = shown[len(expected):] if expected and shown.startswith(expected) and shown != expected else ""
    ok = bool(shown) and (shown == expected or (src_break and clean == expected))
    if ok and shown != expected:
        return True, (f"matches the Job Report (its cell ends with a line break, which Nexus shows as '{shown[len(clean):]}'"
                      + ("; declared by the tester: the saved file has no line break" if accept_line_break and not re.search(r"[\r\n]", raw) else "") + ")")
    return ok, ("matches the Job Report" if ok else "no job number is shown" if not shown else
                f"the job number is right but Nexus shows extra text after it ('{stray}') and the Job Report cell has no line break" if stray else
                "differs from the Job Report" if expected else "no expected job number (no Job Report row matched)")


def judge_mapping(records: list[dict], rows: list[dict], accept_line_break: bool = False) -> dict:
    """records = Shipment Details rows read from the pre-alert [{kind, cell, bill}]. Returns {status, reason, rows: [...], matched_by, report_row}."""
    by = {}
    for r in records:
        if r["kind"] not in by or (p2._shown(r) and not p2._shown(by[r["kind"]])):
            by[r["kind"]] = r
    m, h = by.get("Master"), by.get("House")
    if not m or not h:
        return {"status": "FAIL", "reason": f"the pre-alert has no {'Master' if not m else 'House'} row", "rows": [], "matched_by": "", "report_row": None}
    row, how = match_report_row(rows, m.get("bill", ""), h.get("bill", ""))
    out = []
    exp = {"Master": (row or {}).get("master_job", ""), "House": (row or {}).get("house_job", "")}
    ok_all = True
    for kind, rec in (("Master", m), ("House", h)):
        shown = p2.norm_job(p2._shown(rec))
        raw = (row or {}).get("master_job_raw" if kind == "Master" else "house_job_raw", "")
        ok, note = compare_job(shown, exp[kind], raw, accept_line_break)
        ok_all &= ok
        out.append({"kind": kind, "bill": rec.get("bill", ""), "shown": shown, "expected": exp[kind], "ok": ok, "note": note})
    swapped = out[0]["shown"] and out[0]["shown"] == exp["House"] and out[1]["shown"] == exp["Master"]
    if ok_all and how.startswith("Master and House bill numbers both"):
        status, why = "PASS", f"Master {out[0]['shown']} and House {out[1]['shown']} are the Job Report's Consol ID and Shipment ID ({how})"
    elif ok_all:
        status, why = "REVIEW", f"the job numbers match the Job Report row, but: {how}"
    elif not any(o["shown"] for o in out):
        status, why = "FAIL", "no job number was filled on the Master or the House"
    elif swapped:
        status, why = "FAIL", "the Master and House job numbers are swapped"
    else:
        status, why = "FAIL", "; ".join(f"{o['kind']}: {o['note']}" + (f" (shown {o['shown'] or 'none'}, expected {o['expected'] or 'none'})" if not o["ok"] else "") for o in out if not o["ok"])
    return {"status": status, "reason": why, "rows": out, "matched_by": how, "report_row": row}


def judge_multi(records: list[dict], rows: list[dict], facts: dict | None = None, accept_line_break: bool = False) -> dict:
    """Single or Multiple House: every House of the pre-alert is matched to a Job Report row with the A / B / C rules (jr_rules) and its Job Number must be that row's
    Shipment ID; the Master's Job Number must be the Consol ID of the matched rows. A House that no rule matches must stay without a job number.
    facts = {house bill: {"origin", "destination", "invoice", "po"}} read from Nexus (a missing fact makes the House 'could not be verified', never a pass)."""
    facts = facts or {}
    masters = [r for r in records if r["kind"] == "Master"]
    houses = [r for r in records if r["kind"] == "House"]
    if not masters or not houses:
        return {"status": "FAIL", "reason": f"the pre-alert has no {'Master' if not masters else 'House'} row", "rows": [], "matched_by": "", "report_row": None}
    mrec = next((r for r in masters if p2._shown(r)), masters[0])
    out, bad, unsure, consols, first_row = [], 0, 0, set(), None
    for h in houses:
        pre = {"master": mrec.get("bill", ""), "house": h.get("bill", ""), "text": h.get("rowText", ""), "facts": facts.get(norm_bill(h.get("bill", "")))}
        ex = jr_rules.expected_row(pre, rows)
        shown = p2.norm_job(p2._shown(h))
        row = ex["row"]
        if ex["status"] == "matched":
            ok, note = compare_job(shown, row.get("house_job", ""), row.get("house_job_raw", ""), accept_line_break)
            note = f"{note}; {ex['how']}"
            first_row = first_row or row
            if row.get("master_job"):
                consols.add(row["master_job"])
            bad += not ok
        elif ex["status"] == "none":
            ok = not shown
            note = ("correctly left without a job number: " if ok else f"a job number is shown although no rule matches: ") + ex["how"]
            bad += not ok
        else:                                                              # ambiguous / unverified: reported, never counted as a pass
            ok, unsure = None, unsure + 1
            note = f"{ex['status']}: {ex['how']}"
        out.append({"kind": "House", "bill": h.get("bill", ""), "shown": shown, "expected": (row or {}).get("house_job", ""), "ok": ok, "note": note, "rule": ex["rule"]})
    mshown = p2.norm_job(p2._shown(mrec))
    mexp = next(iter(consols)) if len(consols) == 1 else ""
    if len(consols) > 1:
        mok, mnote, unsure = None, f"the matched rows carry different Consol IDs ({', '.join(sorted(consols))}); one Master cannot have both", unsure + 1
    elif mexp:
        mok, mnote = compare_job(mshown, mexp, (first_row or {}).get("master_job_raw", ""), accept_line_break)
        bad += not mok
    elif unsure:
        mok, mnote, unsure = None, "the Master's expected job number depends on a House that could not be verified", unsure + 1
    else:
        mok, mnote = (not mshown), ("no matched Job Report row has a Consol ID, so the Master stays without a job number" if not mshown else "a Master job number is shown but no matched row carries a Consol ID")
        bad += not mok
    out.insert(0, {"kind": "Master", "bill": mrec.get("bill", ""), "shown": mshown, "expected": mexp, "ok": mok, "note": mnote, "rule": ""})
    n = len(houses)
    if bad:
        status = "FAIL"
        why = "; ".join(f"{o['kind']} {o['bill'] or '?'}: {o['note']}" for o in out if o["ok"] is False)
    elif unsure:
        status = "REVIEW"
        why = "; ".join(f"{o['kind']} {o['bill'] or '?'}: {o['note']}" for o in out if o["ok"] is None)
    else:
        status, why = "PASS", f"Master and {n} House(s) are mapped as the rules say (" + ", ".join(f"{o['bill']}: {o['rule'] or 'no match'}" for o in out[1:]) + ")"
    return {"status": status, "reason": why, "rows": out, "matched_by": f"{n} House(s) matched by the A / B / C rules", "report_row": first_row}


def judge_created(row: dict | None, records: list[dict]) -> dict:
    """The JOB CREATED check from the pre-alert's list row and its Shipment Details."""
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
    add("Pre-alert row is in the Pre-Alerts tab", row is not None, row["ipa"] if row else "not found")
    prog = progress_of((row or {}).get("text", ""))
    add("Job Progress is 100%", prog == 100, f"{prog}%" if prog is not None else "not shown")
    kinds = {r["kind"] for r in records}
    add("Master row exists in Shipment Details", "Master" in kinds)
    add("House row exists in Shipment Details", "House" in kinds)
    ok = all(c["ok"] for c in checks)
    return {"status": "PASS" if ok else "FAIL", "checks": checks,
            "reason": "the job was created: row, 100% progress, Master and House rows" if ok else "; ".join(f"{c['check']}: {c['detail'] or 'no'}" for c in checks if not c["ok"])}


def overall(created: dict, mapping: dict) -> str:
    if created["status"] != "PASS":
        return "FAIL"
    return mapping["status"]


# ----------------------------------------------------------------------------------------------------------------------------------
# Nexus + Gmail
# ----------------------------------------------------------------------------------------------------------------------------------
def build_prealert(pdf: Path, to: str, subject: str, ref: str, org: str):
    from email.message import EmailMessage
    m = EmailMessage()
    m["To"], m["Subject"] = to, subject
    m["X-Priority"], m["Importance"] = "1 (Highest)", "High"
    m.set_content((f"{'org' if p1.ENV == 'prod_lin' else 'Org'}:{org}\n\n" if org else "") + f"Pre-alert {ref}\n\nAttached document: {pdf.name}\n")
    m.add_attachment(pdf.read_bytes(), maintype="application", subtype="pdf", filename=pdf.name)
    return m


FOLLOWUP_JS = r"""(ref) => [...document.querySelectorAll('tr')].map(e => (e.innerText || '').replace(/\s+/g, ' ').trim()).filter(t => t.includes(ref) && /IPA\//.test(t))"""


def others_followup(page, ref: str) -> str:
    """Read-only. When the PDF mail never became a pre-alert, Nexus has usually filed it in the Others tab as 'Follow up of IPA/X' (a pre-alert
    with the same documents already exists). Returns a sentence saying so, or '' when nothing is found there."""
    try:
        page.goto(p1.BASE_URL + p1.HOME_PATH, wait_until="domcontentloaded", timeout=60000)
        page.locator("span.truncate").first.wait_for(state="visible", timeout=60000)
        p1._click_when_ready(page, page.get_by_text("Others (", exact=False).first)
        page.wait_for_timeout(3000)
        box = page.get_by_placeholder("Search").first
        p1._click_when_ready(page, page.get_by_text("ID", exact=True).first)
        p1._click_when_ready(page, page.get_by_text("Email Subject", exact=True).first)
        box.fill(ref)
        page.wait_for_timeout(4000)
        hits = page.evaluate(FOLLOWUP_JS, ref)
        box.fill("")
    except Exception as exc:
        log.warning("could not look in the Others tab: %s", type(exc).__name__)
        return ""
    for t in hits:
        m = re.search(r"(IPA/\d+/\d{4}-\d{2}).*?Follow up of (IPA/\d+/\d{4}-\d{2})", t)
        if m:
            return f"it is in the Others tab as {m.group(1)}, filed as a 'Follow up of {m.group(2)}': a pre-alert with the same documents already exists, so Nexus does not create a new one"
    return f"it is in the Others tab ({len(hits)} row(s)) but not as a follow-up" if hits else ""


def with_retry(fn, tries: int = 3, pause: int = 20):
    """UAT's list sometimes does not load (a 30 s timeout): try again a few times before giving up."""
    for n in range(1, tries + 1):
        try:
            return fn()
        except Exception as exc:
            if n == tries:
                raise
            log.warning("  the list did not load (%s): trying again in %ds (%d of %d)", type(exc).__name__, pause, n, tries)
            time.sleep(pause)


def new_page(pw, root: Path, headless: bool):
    browser = pw.chromium.launch(headless=headless)
    ctx = browser.new_context(storage_state=str(root / p1.SESSION_FILE), viewport={"width": 1800, "height": 1000})
    ctx.set_default_timeout(30000)
    have = p1.org_from_cookies(ctx.cookies())
    if p1.EXPECTED_ORG and have.upper() != p1.EXPECTED_ORG.upper():
        browser.close()
        raise p1.SessionProblem(f"the saved Nexus login is for organisation '{have or '(unknown)'}', not '{p1.EXPECTED_ORG}': nothing was read")
    return browser, ctx.new_page()


def read_records(page, pick: dict, out_dir: Path) -> list[dict]:
    """Expands the pre-alert and returns its Shipment Details rows (Master / House) with their Job Number and Bill No. Read-only: only the row is clicked."""
    cell = p2.locate_cell(page, pick)
    cell.scroll_into_view_if_needed(timeout=10000)
    box = cell.bounding_box() or {"y": 0, "height": 0}
    cell.click()
    page.wait_for_timeout(2500)
    tagged = page.evaluate(p2.TAG_ALL_JS, box["y"] + box["height"])
    if tagged.get("error"):
        page.wait_for_timeout(4500)
        tagged = page.evaluate(p2.TAG_ALL_JS, (cell.bounding_box() or box)["y"] + box["height"])
    page.mouse.move(5, 5)
    page.screenshot(path=str(out_dir / "prealert_expanded.png"))
    return tagged.get("records", [])


# ----------------------------------------------------------------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------------------------------------------------------------
def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Phase 4: upload the pre-alert PDF, check the job is created and the Job Report's job numbers are mapped to Master and House.")
    p.add_argument("--pdf", default=str(DEFAULT_PDF))
    p.add_argument("--report-file", default="", help="the uploaded Job Report .xlsx (to know the expected job numbers). Default: the fresh copy Phase 3 uploaded, else the sample")
    p.add_argument("--to", default=p1.TO_ADDRESS)
    p.add_argument("--yes", action="store_true", help="do not ask before sending")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--skip-gate", action="store_true")
    p.add_argument("--accept-line-break", action="store_true", help="the tester says the uploaded Job Report had a line break after the job number: Nexus then shows '&#10;' and that is correct")
    p.add_argument("--allow-existing", action="store_true", help="send even if a pre-alert for this reference already exists")
    p.add_argument("--settle-wait", type=int, default=0, help="seconds to wait after the pre-alert shows at 100 percent before the job numbers are read (Nexus fills them in a little later)")
    p.add_argument("--max-wait", type=int, default=MAX_WAIT_MINUTES, help="minutes to wait for the pre-alert to appear and finish")
    p.add_argument("--message-id", help="check only: an already-sent Gmail message id; nothing is sent")
    p.add_argument("--headed", action="store_true")
    p.add_argument("--root", default=str(p1.ROOT))
    p.add_argument("--out-root", default=str(p1.OUT_ROOT))
    p.add_argument("--report", default=str(p1.REPORT_FILE))
    return p.parse_args(argv)


def _run(a, out_dir: Path, rec: dict) -> int:
    root, out_root = Path(a.root), Path(a.out_root)
    pdf = Path(a.pdf).expanduser()
    ref = ref_from_name(pdf.name)
    subject = SUBJECT_TEMPLATE.format(ref=ref)
    rec.update({"subject": subject, "mode": "Phase 4: upload pre-alert, job created + job number mapping", "file": f"{pdf.name} ({pdf.stat().st_size:,} bytes)" if pdf.is_file() else pdf.name})
    if not pdf.is_file() or pdf.suffix.lower() != ".pdf" or not ref:
        rec["reason"] = f"the pre-alert must be an existing .pdf with an FJ-number in its name: {pdf}"
        log.error(rec["reason"])
        return 2
    log.info("Plan: send %s to %s | subject: %s | body first line: Org:%s", pdf.name, a.to, subject, p1.EXPECTED_ORG)
    log.info("      then wait for the pre-alert in the Pre-Alerts tab (up to %d min), check the job is created and the Job Report's job numbers are on Master and House", a.max_wait)
    if a.dry_run:
        log.info("Dry run: nothing sent, Nexus not opened.")
        return 0
    if not a.skip_gate:
        ok, why = gate(jr_report.load_history(out_root / "run_history.json"))
        log.info("Gate: %s", why)
        if not ok:
            rec["reason"] = why
            return 2
    report_file = a.report_file or latest_fresh_file(jr_report.load_history(out_root / "run_history.json")) or str(p2.DEFAULT_FILE)
    log.info("Job Report used for the expected job numbers: %s", report_file)
    try:
        jr = p2.read_job_report(Path(report_file).expanduser())
    except (ValueError, OSError) as exc:
        rec["reason"] = f"cannot read the Job Report file: {exc}"
        log.error(rec["reason"])
        return 2
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        # 2. preflight
        browser, page = new_page(pw, root, not a.headed)
        try:
            existing = p1.read_others_rows(page, ref, None, tab="Pre-Alerts")
            others = p1.read_others_rows(page, ref, None, tab="Others")
        finally:
            browser.close()
        rec["preflight"] = {"pre_alerts": [r.ipa for r in existing], "others": [r.ipa for r in others]}
        log.info("Preflight: %d pre-alert(s) and %d Others row(s) already have '%s'", len(existing), len(others), ref)
        if existing and not (a.allow_existing or a.message_id):
            rec["status"] = "BLOCKED"
            rec["reason"] = f"a pre-alert for {ref} already exists ({', '.join(r.ipa for r in existing)}): a new mail would only become a duplicate. Delete it in Nexus or use --allow-existing"
            log.error(rec["reason"])
            return 2
        # 3. send
        svc = p1.gmail_service(root)
        if a.message_id:
            rec["message_id"] = a.message_id
        else:
            if not a.yes:
                if not sys.stdin.isatty():
                    rec["reason"] = "not a terminal: add --yes to send without asking"
                    log.error(rec["reason"])
                    return 2
                if input(f'Send "{pdf.name}" to {a.to} (subject "{subject}", body Org:{p1.EXPECTED_ORG})? Type yes: ').strip().lower() != "yes":
                    rec["status"], rec["reason"] = "CANCELLED", "you did not type yes: nothing was sent"
                    return 2
            sent = p1.send_mail(svc, build_prealert(pdf, a.to, subject, ref, p1.EXPECTED_ORG))
            rec["message_id"] = sent["id"]
            log.info("Mail sent (Gmail message id %s)", sent["id"])
        sent_utc = p1.mail_time_utc(svc, rec["message_id"])
        sent_ui = p1.to_ui_clock(sent_utc)
        rec["mail_time_utc"], rec["mail_time_ui"] = sent_utc.strftime("%d-%m-%Y %H:%M:%S"), sent_ui.strftime("%d-%m-%Y %H:%M:%S")
        log.info("Mail timestamp: %s on the Nexus clock", rec["mail_time_ui"])
        floor = sent_ui.replace(second=0, microsecond=0) - timedelta(seconds=60)
        # 4. wait for the pre-alert
        deadline = time.monotonic() + a.max_wait * 60
        time.sleep(max(0, WAIT_FIRST_SECONDS - (datetime.now(sent_utc.tzinfo) - sent_utc).total_seconds()))
        pick, looks = None, 0
        while True:
            looks += 1
            browser, page = new_page(pw, root, not a.headed)
            try:
                cands = p2.list_prealerts(page)
                hit = [c for c in cands if ref in c["subject"] and (p1.parse_received(c["received"]) or datetime.min) >= floor]
                prog = progress_of(hit[0]["text"]) if hit else None
                log.info("Look %d: %d pre-alert(s) listed, %s", looks, len(cands), f"{hit[0]['ipa']} at {prog}%" if hit else "ours not there yet")
                if hit and (prog == 100 or time.monotonic() >= deadline):
                    pick = hit[0]
                    rec["prealert"] = {k: pick[k] for k in ("ipa", "subject", "sender", "received", "mot", "text")}      # kept even if a later step crashes, so it can be deleted
                    page.screenshot(path=str(out_dir / "prealerts_list.png"))
                    if a.settle_wait > 0:
                        log.info("  pre-alert %s is on the screen: waiting %ds before the job numbers are read", pick["ipa"], a.settle_wait)
                        time.sleep(a.settle_wait)
                        with_retry(lambda: p2.list_prealerts(page))
                    records = with_retry(lambda: (p2.list_prealerts(page), read_records(page, pick, out_dir))[1]) if a.settle_wait > 0 else read_records(page, pick, out_dir)
                    break
            finally:
                browser.close()
            if time.monotonic() >= deadline:
                break
            time.sleep(POLL_SECONDS)
        if pick is not None:
            for settle in range(1, SETTLE_LOOKS + 1):
                pending = [o for o in judge_multi(records, jr["rows"], {}, a.accept_line_break)["rows"] if o["expected"] and not o["shown"]]
                if not pending:
                    break
                log.info("  %d row(s) expect a job number but show none yet; looking again in %ds (%d of %d)", len(pending), SETTLE_SECONDS, settle, SETTLE_LOOKS)
                time.sleep(SETTLE_SECONDS)
                browser, page = new_page(pw, root, not a.headed)
                try:
                    records = with_retry(lambda: (p2.list_prealerts(page), read_records(page, pick, out_dir))[1])
                finally:
                    browser.close()
    rec["looks"] = looks
    if pick is None:
        note = ""
        with sync_playwright() as pw:
            browser, page = new_page(pw, root, True)
            try:
                note = others_followup(page, ref)
            finally:
                browser.close()
        rec["status"], rec["reason"] = "NOT FOUND", f"no pre-alert for {ref} appeared in the Pre-Alerts tab within {a.max_wait} minutes; " + (note or "check the Others tab, the mailbox and the Org line")
        log.info("RESULT: NOT FOUND - %s", rec["reason"])
        return 1
    rec["prealert"] = {k: pick[k] for k in ("ipa", "subject", "sender", "received", "mot", "text")}
    created = judge_created(pick, records)
    mapping = judge_multi(records, jr["rows"], {}, a.accept_line_break)
    rec["created"], rec["mapping"] = created, {k: v for k, v in mapping.items()}
    rec["status"] = overall(created, mapping)
    rec["reason"] = f"Job created: {created['status']}. Job numbers on Master and House: {mapping['status']}" + (" (line break after the job number declared by the tester)" if a.accept_line_break else "")
    for c in created["checks"]:
        log.info("  created? %s: %s %s", c["check"], "yes" if c["ok"] else "NO", c["detail"])
    for o in mapping["rows"]:
        log.info("  %s: bill %s | Job Number shown %s | expected %s -> %s", o["kind"], o["bill"] or "?", o["shown"] or "none", o["expected"] or "none", "OK" if o["ok"] else o["note"])
    log.info("  mapping: %s (%s)", mapping["status"], mapping["reason"])
    log.info("RESULT: %s (%s)", rec["status"], rec["reason"])
    return 0 if rec["status"] == "PASS" else 1


def main(argv=None) -> int:
    a = parse_args(argv)
    started = datetime.now()
    out_root, report_file = Path(a.out_root), Path(a.report)
    out_dir = out_root / ("phase4_" + started.strftime("%Y%m%d_%H%M%S"))
    handlers = [logging.StreamHandler(sys.stdout)]
    if not a.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(out_dir / "run.log", encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", handlers=handlers, force=True)
    rec = {"phase": 4, "started": started.strftime("%d-%m-%Y %H:%M:%S"), "status": "ERROR", "reason": "", "mode": "", "subject": "", "file": "", "message_id": "",
           "mail_time_ui": "", "prealert": None, "created": None, "mapping": None, "preflight": None, "evidence": str(out_dir)}
    try:
        code = _run(a, out_dir, rec)
    except p1.SessionProblem as exc:
        rec["reason"] = str(exc)
        log.error("%s", exc)
        code = 2
    except SystemExit as exc:
        rec["reason"] = str(exc) or "stopped"
        log.error("%s", rec["reason"])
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
    log.info("Evidence: %s", out_dir)
    return code


if __name__ == "__main__":
    sys.exit(main())
