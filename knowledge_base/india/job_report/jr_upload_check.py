#!/usr/bin/env python3
"""Job Report upload + Others-tab check (Nexus UAT). Runs on its own: no Claude, no nexus_agent package needed.

What it does, in order
  1. Sends the Job Report .xlsx by Gmail to the Nexus mailbox, with the fixed subject (it must contain "PreAlert AI Not Uploaded (Daily) Shipment Profile Report").
  2. Takes the Gmail send time (internalDate) as the "mail timestamp".
  3. Waits 2 minutes (WAIT_SECONDS).
  4. Opens Nexus UAT with the saved login (state/nexus_session.json) in a headless Chromium (Playwright), goes to the Others tab and looks
     for a row whose subject matches and whose Received time is NOT older than the mail timestamp. The newest such row is "the upload".
  5. If it is not there yet, checks again every RETRY_GAP_SECONDS, RETRIES more times, then reports NOT FOUND.
  6. Writes a screenshot, result.json and run.log to job_report/output/<timestamp>/, and REWRITES EXECUTION_REPORT.html (every run, also failed ones).

It only READS Nexus (never edits, deletes, approves or pushes anything).

Exit code: 0 = FOUND (latest upload is in Others), 1 = NOT FOUND, 2 = could not run (login expired, Gmail error, bad input).

Examples (run from the project folder, with the project's Python):
  .venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --file "<path to .xlsx>"            # asks "yes" before sending
  .venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --file "<path>" --yes                # unattended
  .venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --message-id 1a2313507c855c2e        # check only, nothing is sent
  .venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --file "<path>" --dry-run            # show the plan only
"""
from __future__ import annotations

import argparse
import base64
import json
import logging
import re
import sys
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ----------------------------------------------------------------------------------------------------------------------------------
# Settings (change here, or override on the command line)
# ----------------------------------------------------------------------------------------------------------------------------------
TO_ADDRESS = "uat.prealert.nexus@unifo.in"
SUBJECT = "LOGISTEED INDIA PRIVATE LIMITED - LOGISTEED INDIA PRIVATE LIMITED | CHENNAI - (UNI) - PreAlert AI Not Uploaded (Daily) Shipment Profile Report"
REQUIRED_PHRASE = "PreAlert AI Not Uploaded (Daily) Shipment Profile Report"       # compulsory in the subject of every Job Report xlsx upload
BODY = ""                                             # empty for now; the org code goes here later (--org-code)
WAIT_SECONDS = 120                                    # wait after the mail is sent, before the first look at the UI
RETRIES = 3                                           # extra looks if the row is not there yet
RETRY_GAP_SECONDS = 60
TOLERANCE_SECONDS = 60                                # the UI shows minutes only: accept a row up to this much before the mail time
UI_TIMEZONE = "Asia/Kolkata"                          # the zone the Nexus list shows its Received time in
EXPECTED_ORG = "UNI"                                  # India tenant; the saved session must belong to it

ROOT = Path(__file__).resolve().parents[3]            # .../sentinel-app-qa-nexus-qa-agent
HERE = Path(__file__).resolve().parent
REPORT_FILE = HERE / "EXECUTION_REPORT.html"           # rewritten after every run (see jr_report.py)
BASE_URL = "https://uat.sentinel.unifo.in"
HOME_PATH = "/sentinel-nexus/email"
SESSION_FILE = "state/nexus_session.json"
TOKEN_FILE = "secrets/gmail_token.json"
ID_TOKEN_COOKIE = "unifo-id-token"
ORG_CLAIM = "custom:organization_code"

# Environment: --env prod (or JR_ENV=prod) points every Job Report script at the PROD DEMO (https://sentinel.unifo.in, prealert.nexus@unifo.in,
# the session saved by  ./nx --tenant dubai_prod login ) and keeps its evidence and report apart from UAT. Default: uat.
ENVIRONMENTS = {
    "uat": {"base_url": "https://uat.sentinel.unifo.in", "to": "uat.prealert.nexus@unifo.in", "session": "state/nexus_session.json", "out": "output", "report": "EXECUTION_REPORT.html"},
    "prod": {"base_url": "https://sentinel.unifo.in", "to": "prealert.nexus@unifo.in", "session": "state/dubai_prod/nexus_session.json", "out": "output/prod", "report": "EXECUTION_REPORT_PROD.html"},
    # PROD, org LIN (user go 16 Dec 2026): session saved by  ./nx --tenant india_prod login ; read-only apart from the one Job Report mail; never deletes.
    "prod_lin": {"base_url": "https://sentinel.unifo.in", "to": "prealert.nexus@unifo.in", "session": "state/india_prod/nexus_session.json", "out": "output/prod_lin", "report": "EXECUTION_REPORT_PROD_LIN.html", "org": "LIN", "body": "org:LIN"},
}


def env_from_argv(argv: list[str], environ: dict | None = None) -> str:
    """The environment name from `--env X` (removed from argv) or JR_ENV, default uat."""
    import os
    env = (environ if environ is not None else os.environ).get("JR_ENV", "uat")
    if "--env" in argv:
        i = argv.index("--env")
        env = argv[i + 1] if i + 1 < len(argv) else env
        del argv[i:i + 2]
    if env not in ENVIRONMENTS:
        raise SystemExit(f"unknown --env {env!r}: use one of {', '.join(ENVIRONMENTS)}")
    return env


def apply_env(env: str) -> None:
    global ENV, TO_ADDRESS, BASE_URL, SESSION_FILE, REPORT_FILE, OUT_ROOT, EXPECTED_ORG
    e = ENVIRONMENTS[env]
    EXPECTED_ORG = e.get("org", "UNI")
    global SUBJECT, BODY
    if EXPECTED_ORG != "UNI":                                 # CHENNAI - (LIN) in the subject, 'org:LIN' in the body (user, 16 Dec 2026)
        SUBJECT = SUBJECT.replace("(UNI)", f"({EXPECTED_ORG})")
    BODY = e.get("body", BODY)
    ENV, TO_ADDRESS, BASE_URL, SESSION_FILE = env, e["to"], e["base_url"], e["session"]
    REPORT_FILE, OUT_ROOT = HERE / e["report"], HERE / e["out"].removeprefix("output/") if e["out"] != "output" else HERE / "output"
    if e["out"] != "output":
        OUT_ROOT = HERE / e["out"]


ENV = "uat"
OUT_ROOT = HERE / "output"
apply_env(env_from_argv(sys.argv))

sys.path.insert(0, str(HERE))
log = logging.getLogger("jr_upload_check")


# ----------------------------------------------------------------------------------------------------------------------------------
# Pure helpers (unit-tested in test_jr_upload_check.py; no network, no browser)
# ----------------------------------------------------------------------------------------------------------------------------------
def norm(text: str) -> str:
    return " ".join((text or "").split()).lower()


def subject_matches(row_subject: str, sent_subject: str, required: str = REQUIRED_PHRASE) -> bool:
    """The row is one of our Job Report uploads: its subject holds the compulsory phrase (Nexus may add prefixes such as 'FW:')."""
    s = norm(row_subject)
    return norm(required) in s or norm(sent_subject) in s


_DATE_RE = re.compile(r"(\d{2}-\d{2}-\d{4})\s+(\d{1,2}:\d{2}(?::\d{2})?)\s*([AaPp][Mm])?")


def parse_received(text: str) -> datetime | None:
    """'23-11-2026 02:15 PM', '23-11-2026 14:15', '23-11-2026 02:15:30 pm' -> naive datetime (the UI's own clock). None when there is no date."""
    m = _DATE_RE.search(text or "")
    if not m:
        return None
    day, clock, ampm = m.groups()
    parts = clock.split(":")
    fmt = "%d-%m-%Y %I:%M" if ampm else "%d-%m-%Y %H:%M"
    if len(parts) == 3:
        fmt += ":%S"
    if ampm:
        fmt += " %p"
    try:
        return datetime.strptime(f"{day} {clock}" + (f" {ampm.upper()}" if ampm else ""), fmt)
    except ValueError:
        return None


@dataclass
class Row:
    ipa: str
    subject: str
    sender: str
    received_text: str
    received: datetime | None


def parse_row_text(row_text: str, subject: str = "") -> Row:
    """The text of one list row -> id, subject, sender and received time (same layout rules as the agent's row_meta)."""
    lines = [l.strip() for l in (row_text or "").splitlines() if l.strip()]
    ipa = next((l for l in lines if re.fullmatch(r"IPA/\d+/\d{4}-\d{2}", l)), "")
    if not ipa:
        m = re.search(r"IPA/\d+/\d{4}-\d{2}", row_text or "")
        ipa = m.group(0) if m else ""
    subj = subject or (lines[lines.index(ipa) + 1] if ipa in lines and lines.index(ipa) + 1 < len(lines) else "")
    mail = re.search(r"[\w.+-]+@[\w.-]+", row_text or "")
    when = _DATE_RE.search(row_text or "")
    return Row(ipa, " ".join(subj.split()), mail.group(0) if mail else "?", when.group(0).strip() if when else "?", parse_received(row_text))


def to_ui_clock(sent_utc: datetime, tz_name: str = UI_TIMEZONE) -> datetime:
    """The mail's UTC time as the naive clock time the Nexus list shows."""
    from zoneinfo import ZoneInfo
    return sent_utc.astimezone(ZoneInfo(tz_name)).replace(tzinfo=None)


@dataclass
class Verdict:
    found: bool
    row: Row | None            # the latest matching row (the upload), when found
    earlier: list[Row]         # matching rows older than the mail: earlier uploads, ignored
    reason: str


def decide(rows: list[Row], sent_subject: str, sent_ui: datetime, tolerance_s: int = TOLERANCE_SECONDS) -> Verdict:
    """FOUND when the newest row with a matching subject was received at or after the mail time (minus the tolerance, because the UI shows
    minutes only). Older matching rows are earlier uploads: listed, never counted."""
    mine = [r for r in rows if subject_matches(r.subject, sent_subject)]
    if not mine:
        return Verdict(False, None, [], "no row in the Others tab has the Job Report subject")
    dated = sorted((r for r in mine if r.received), key=lambda r: r.received, reverse=True)
    if not dated:
        return Verdict(False, None, [], "matching rows were found but none shows a readable Received time")
    floor = sent_ui.replace(second=0, microsecond=0) - timedelta(seconds=tolerance_s)
    fresh = [r for r in dated if r.received >= floor]
    if fresh:
        return Verdict(True, fresh[0], [r for r in dated if r.received < floor], "latest matching row is not older than the mail")
    return Verdict(False, None, dated, f"newest matching row ({dated[0].received:%d-%m-%Y %H:%M}) is older than the mail ({sent_ui:%d-%m-%Y %H:%M})")


def org_from_cookies(cookies: list[dict]) -> str:
    """The organisation code in the session's ID-token cookie ('' when none). Only that claim is read; the token is never logged."""
    tok = next((c.get("value", "") for c in cookies if c.get("name") == ID_TOKEN_COOKIE), "")
    parts = tok.split(".")
    if len(parts) != 3:
        return ""
    try:
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (ValueError, TypeError):
        return ""
    return str(claims.get(ORG_CLAIM, "") or "")


def build_message(xlsx: Path, to_addr: str, subject: str, body: str):
    from email.message import EmailMessage
    m = EmailMessage()
    m["To"], m["Subject"] = to_addr, subject
    m.set_content(body or "")
    m.add_attachment(xlsx.read_bytes(), maintype="application", subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=xlsx.name)
    return m


# ----------------------------------------------------------------------------------------------------------------------------------
# Gmail
# ----------------------------------------------------------------------------------------------------------------------------------
def gmail_service(root: Path):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    token = root / TOKEN_FILE
    if not token.exists():
        raise SystemExit(f"Gmail token not found: {token} (run the project's Gmail authorisation first)")
    return build("gmail", "v1", credentials=Credentials.from_authorized_user_file(str(token)), cache_discovery=False)


def send_mail(svc, msg) -> dict:
    """Sends once. A timed-out send may still have gone out, so look in Sent for the subject before each retry (no duplicate upload)."""
    body = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
    subject = msg["Subject"]
    for n in range(1, 4):
        try:
            return svc.users().messages().send(userId="me", body=body).execute()
        except Exception as exc:
            log.warning("send attempt %d/3 failed: %s", n, exc)
            time.sleep(5)
            found = svc.users().messages().list(userId="me", q=f'in:sent newer_than:1h subject:"{subject}"', maxResults=1).execute().get("messages", [])
            if found:
                log.warning("the timed-out email is already in Sent: not sending again")
                return found[0]
            if n == 3:
                raise
    raise RuntimeError("unreachable")


def mail_time_utc(svc, message_id: str) -> datetime:
    """The Gmail timestamp of a message (internalDate, ms since epoch) as an aware UTC datetime."""
    m = svc.users().messages().get(userId="me", id=message_id, format="metadata", metadataHeaders=["Subject"]).execute()
    return datetime.fromtimestamp(int(m["internalDate"]) / 1000, tz=timezone.utc)


# ----------------------------------------------------------------------------------------------------------------------------------
# Nexus (Playwright, read-only)
# ----------------------------------------------------------------------------------------------------------------------------------
class SessionProblem(RuntimeError):
    pass


_ROWS_JS = """(phrase) => {
  const out = [];
  document.querySelectorAll('span.truncate').forEach(cell => {
    if (!cell.innerText.toLowerCase().includes(phrase.toLowerCase())) return;
    let n = cell;
    for (let i = 0; i < 14; i++) {
      n = n.parentElement; if (!n) break;
      const t = n.innerText;
      if (/IPA\\/\\d+\\/\\d{4}-\\d{2}/.test(t) && /[\\w.+-]+@[\\w.-]+/.test(t)) { out.push({subject: cell.innerText, row: t}); return; }
    }
  });
  return out;
}"""


def _click_when_ready(page, locator, attempts: int = 4) -> None:
    """Click after Nexus's full-page loader is gone (a click under the loader times out)."""
    for i in range(1, attempts + 1):
        try:
            page.locator('[data-testid="emails-page-loader"]').first.wait_for(state="hidden", timeout=60000)
        except Exception:
            pass
        try:
            locator.click(timeout=30000)
            return
        except Exception:
            if i == attempts:
                raise
            page.wait_for_timeout(2000)


def read_others_rows(page, phrase: str, shot: Path | None, tab: str = "Others") -> list[Row]:
    """Opens the pre-alert list, the Others tab (or `tab`), filters the list by Email Subject (falls back to the unfiltered list) and returns the
    matching rows. Leaves the filter cleared."""
    page.goto(BASE_URL + HOME_PATH, wait_until="domcontentloaded", timeout=60000)
    if "/auth/logIn" in page.url:
        raise SessionProblem("the saved Nexus login has expired: run  ./nx login  and log in once, then run this again")
    try:
        page.locator("span.truncate").first.wait_for(state="visible", timeout=60000)
        page.locator("text=Loading emails").first.wait_for(state="hidden", timeout=60000)
    except Exception:
        log.warning("the email list did not finish loading")
    _click_when_ready(page, page.get_by_text(f"{tab} (", exact=False).first)
    page.wait_for_timeout(3500)
    box = page.get_by_placeholder("Search").first
    filtered = False
    try:                                                   # narrow the list: the Others tab can hold many rows
        _click_when_ready(page, page.get_by_text("ID", exact=True).first)
        _click_when_ready(page, page.get_by_text("Email Subject", exact=True).first)
        box.fill("")
        box.fill(phrase)
        page.wait_for_timeout(3000)
        filtered = True
    except Exception as exc:
        log.warning("could not use the Email Subject filter (%s): reading the unfiltered Others list", type(exc).__name__)
    page.mouse.move(5, 5)
    raw = page.evaluate(_ROWS_JS, phrase)
    if shot:
        shot.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(shot), full_page=False)
    rows, seen = [], set()
    for item in raw:
        r = parse_row_text(item["row"], item["subject"])
        if r.ipa and r.ipa not in seen:
            seen.add(r.ipa)
            rows.append(r)
    if filtered:
        try:
            box.fill("")                                   # leave the list unfiltered: a stuck filter makes the next load hang
            page.wait_for_timeout(1000)
        except Exception:
            pass
    return rows


def check_nexus(root: Path, phrase: str, sent_subject: str, sent_ui: datetime, out_dir: Path, headless: bool, tolerance_s: int,
                attempts: int, gap_s: int, looks: list | None = None) -> Verdict:
    """Looks at the Others tab up to `attempts` times. Every look is appended to `looks` (for the HTML report), even if a later look fails."""
    from playwright.sync_api import sync_playwright
    looks = looks if looks is not None else []
    state = root / SESSION_FILE
    if not state.exists():
        raise SessionProblem(f"no saved Nexus login at {state}: run  ./nx login  first")
    verdict = Verdict(False, None, [], "not checked")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        try:
            ctx = browser.new_context(storage_state=str(state), viewport={"width": 1800, "height": 1000})
            ctx.set_default_timeout(30000)
            have = org_from_cookies(ctx.cookies())
            if EXPECTED_ORG and have.upper() != EXPECTED_ORG.upper():
                raise SessionProblem(f"the saved Nexus login is for organisation '{have or '(unknown)'}', not '{EXPECTED_ORG}': nothing was read")
            page = ctx.new_page()
            for n in range(1, attempts + 1):
                log.info("Looking in the Others tab (look %d of %d)", n, attempts)
                shot = out_dir / f"others_tab_look{n}.png"
                rows = read_others_rows(page, phrase, shot)
                verdict = decide(rows, sent_subject, sent_ui, tolerance_s)
                if verdict.row:                                # only the latest upload is shown; older Job Report rows are just counted
                    r = verdict.row
                    log.info("  latest row %s | %s | %s | received %s", r.ipa, r.subject, r.sender, r.received_text)
                log.info("  %d older Job Report row(s) ignored", len(verdict.earlier) if verdict.found else max(len(rows) - (1 if verdict.row else 0), 0))
                looks.append({"n": n, "at": datetime.now().strftime("%d-%m-%Y %H:%M:%S"), "rows": [asdict(r) for r in rows], "found": verdict.found,
                              "reason": verdict.reason, "screenshot": str(shot) if shot.exists() else ""})
                log.info("  -> %s: %s", "FOUND" if verdict.found else "not found yet", verdict.reason)
                if verdict.found or n == attempts:
                    break
                log.info("  waiting %ds before the next look", gap_s)
                time.sleep(gap_s)
        finally:
            browser.close()
    return verdict


# ----------------------------------------------------------------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------------------------------------------------------------
def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Send a Job Report xlsx to Nexus and check that it shows in the Others tab (read-only check).")
    p.add_argument("--file", help="the Job Report .xlsx to send (not needed with --message-id / --sent-at)")
    p.add_argument("--to", default=TO_ADDRESS)
    p.add_argument("--subject", default=SUBJECT, help=f'must contain "{REQUIRED_PHRASE}"')
    p.add_argument("--org-code", default="", help="put in the mail body (empty for now)")
    p.add_argument("--wait", type=int, default=WAIT_SECONDS, help="seconds to wait after the mail is sent (default 120)")
    p.add_argument("--retries", type=int, default=RETRIES, help="extra looks if the row is not there yet")
    p.add_argument("--retry-gap", type=int, default=RETRY_GAP_SECONDS)
    p.add_argument("--tolerance", type=int, default=TOLERANCE_SECONDS)
    p.add_argument("--ui-tz", default=UI_TIMEZONE)
    p.add_argument("--message-id", help="check only: an already-sent Gmail message id (its timestamp is used); nothing is sent")
    p.add_argument("--sent-at", help="check only: the mail time, ISO format, e.g. 2026-12-01T11:50:00+05:30; nothing is sent")
    p.add_argument("--yes", action="store_true", help="do not ask before sending (unattended runs)")
    p.add_argument("--dry-run", action="store_true", help="print what would happen; send and open nothing")
    p.add_argument("--headed", action="store_true", help="show the browser window (default: headless, background)")
    p.add_argument("--root", default=str(ROOT), help="project folder that holds state/ and secrets/")
    p.add_argument("--out-root", default=str(OUT_ROOT), help="where each run's evidence and run_history.json go")
    p.add_argument("--report", default=str(REPORT_FILE), help="the HTML report that is rewritten after every run")
    return p.parse_args(argv)


def _run(a: argparse.Namespace, out_dir: Path, rec: dict) -> int:
    """One run. Fills `rec` (the report record) as it goes and returns the exit code."""
    root = Path(a.root)
    check_only = bool(a.message_id or a.sent_at)
    rec["mode"] = "Check only (nothing sent)" if check_only else "Send + check"
    rec["subject"] = a.subject
    if REQUIRED_PHRASE.lower() not in a.subject.lower():
        rec["reason"] = f'the subject must contain "{REQUIRED_PHRASE}"'
        log.error(rec["reason"])
        return 2
    xlsx = Path(a.file).expanduser() if a.file else None
    if not check_only:
        if not xlsx or not xlsx.is_file() or xlsx.suffix.lower() != ".xlsx":
            rec["reason"] = "--file must be an existing .xlsx (or use --message-id / --sent-at to check without sending)"
            log.error(rec["reason"])
            return 2
        rec["file"] = f"{xlsx.name} ({xlsx.stat().st_size:,} bytes)"

    log.info("Plan: %s", "CHECK ONLY (nothing is sent)" if check_only else f"send {xlsx.name} ({xlsx.stat().st_size} bytes) to {a.to}")
    log.info("      subject: %s", a.subject)
    log.info("      then wait %ds and look in the Others tab (up to %d looks, %ds apart)", a.wait, a.retries + 1, a.retry_gap)
    if a.dry_run:
        log.info("Dry run: nothing sent, Nexus not opened.")
        return 0

    try:
        svc = None
        if a.sent_at:
            sent_utc = datetime.fromisoformat(a.sent_at)
            if sent_utc.tzinfo is None:
                rec["reason"] = "--sent-at needs a time zone, e.g. +05:30"
                log.error(rec["reason"])
                return 2
            sent_utc = sent_utc.astimezone(timezone.utc)
        else:
            svc = gmail_service(root)
            if a.message_id:
                rec["message_id"] = a.message_id
            else:
                if not a.yes:
                    if not sys.stdin.isatty():
                        rec["reason"] = "not a terminal: add --yes to send without asking"
                        log.error(rec["reason"])
                        return 2
                    if input(f'Send "{xlsx.name}" to {a.to} with subject "{a.subject}"? Type yes: ').strip().lower() != "yes":
                        rec["status"], rec["reason"] = "CANCELLED", "you did not type yes: nothing was sent"
                        log.info("Cancelled: nothing sent.")
                        return 2
                sent = send_mail(svc, build_message(xlsx, a.to, a.subject, a.org_code or BODY))
                rec["message_id"] = sent["id"]
                log.info("Mail sent (Gmail message id %s)", sent["id"])
            sent_utc = mail_time_utc(svc, rec["message_id"])
        sent_ui = to_ui_clock(sent_utc, a.ui_tz)
        rec["mail_time_utc"], rec["mail_time_ui"] = sent_utc.strftime("%d-%m-%Y %H:%M:%S"), sent_ui.strftime("%d-%m-%Y %H:%M:%S")
        log.info("Mail timestamp: %s UTC = %s %s on the Nexus clock", rec["mail_time_utc"], rec["mail_time_ui"], a.ui_tz)

        elapsed = (datetime.now(timezone.utc) - sent_utc).total_seconds()
        remaining = a.wait - elapsed if check_only else a.wait
        if remaining > 0:
            log.info("Waiting %ds for Nexus to process the upload ...", int(remaining))
            time.sleep(remaining)

        verdict = check_nexus(root, REQUIRED_PHRASE, a.subject, sent_ui, out_dir, not a.headed, a.tolerance, a.retries + 1, a.retry_gap, rec["looks"])
    except SessionProblem as exc:
        rec["reason"] = str(exc)
        log.error("%s", exc)
        return 2
    except Exception as exc:                               # Gmail / browser trouble: report it, do not crash silently
        rec["reason"] = f"the run could not finish: {type(exc).__name__}: {exc}"
        log.exception("the run could not finish: %s", exc)
        return 2

    rec["status"] = "FOUND" if verdict.found else "NOT FOUND"
    rec["reason"] = verdict.reason
    rec["row"] = asdict(verdict.row) if verdict.row else None
    rec["earlier_uploads_ignored"] = [asdict(r) for r in verdict.earlier]
    if verdict.found:
        r = verdict.row
        log.info("RESULT: FOUND - %s | %s | from %s | received %s (mail sent %s)", r.ipa, r.subject, r.sender, r.received_text, sent_ui.strftime("%d-%m-%Y %H:%M"))
    else:
        log.info("RESULT: NOT FOUND - %s", verdict.reason)
    return 0 if verdict.found else 1


def main(argv=None) -> int:
    a = parse_args(argv)
    started = datetime.now()
    out_root, report_file = Path(a.out_root), Path(a.report)
    out_dir = out_root / started.strftime("%Y%m%d_%H%M%S")
    handlers = [logging.StreamHandler(sys.stdout)]
    if not a.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(out_dir / "run.log", encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", handlers=handlers, force=True)

    rec = {"started": started.strftime("%d-%m-%Y %H:%M:%S"), "status": "ERROR", "reason": "", "mode": "", "subject": a.subject, "file": "", "message_id": "",
           "mail_time_utc": "", "mail_time_ui": "", "row": None, "earlier_uploads_ignored": [], "looks": [], "evidence": str(out_dir)}
    try:
        code = _run(a, out_dir, rec)
    except SystemExit as exc:                              # e.g. the Gmail token is missing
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
    try:                                                   # the report is refreshed after EVERY run, success or not; it never changes the exit code
        (out_dir / "result.json").write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
        import jr_report
        jr_report.write_report(out_root / "run_history.json", report_file, rec, finished.strftime("%d-%m-%Y %H:%M:%S"))
        log.info("HTML report refreshed: %s", report_file)
    except Exception as exc:
        log.warning("could not refresh the HTML report: %s", exc)
    log.info("Evidence: %s", out_dir)
    return code


if __name__ == "__main__":
    sys.exit(main())
