"""Phase 5 delete step: deletes ONLY the pre-alert that this Phase 5 case just created (Air or Sea), so the next case can be re-uploaded.

Granted by the tester on 2026-12-17 for the Job Report Phase 5 re-upload loop only. It is NOT a general delete tool. Before anything is clicked the row must pass may_delete():
  - the IPA is the one Phase 4 of this case reported (never another);
  - the subject is the Job Report automation pre-alert subject ("Job Report automation | Pre-Alert <ref> | CONSOLIDATED");
  - the subject does not say "don't delete" and does not hold a regression id (REG-, JRT-, RT-...);
  - it was received at or after this case's PDF mail (a row that existed before the run is never touched);
  - it is not in the protected list.
The 'Delete job' dialog must also name that IPA, else it is cancelled. Environments: prod_lin and uat (UNI) only (never the LIN org on UAT, never Dubai).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path

import jr_phase2 as p2
import jr_upload_check as p1

log = logging.getLogger("jr_phase5_delete")
ALLOWED_ENVS = ("prod_lin", "uat")
SUBJECT_PREFIX = "job report automation | pre-alert "
BLOCKED_WORDS = ("don't delete", "dont delete", "do not delete", "reg-", "jrt-", "rt-", "regression")


def may_delete(env: str, ipa: str, expected_ipa: str, subject: str, received: datetime | None, not_before: datetime, protected=(), extra_prefixes=(), allow_words=()) -> tuple[bool, str]:
    """(ok, why not). Pure: the guard every delete must pass."""
    if env not in ALLOWED_ENVS:
        return False, f"deleting is not allowed on '{env}' (only {', '.join(ALLOWED_ENVS)})"
    if not ipa or ipa != expected_ipa:
        return False, f"{ipa or 'no IPA'} is not the pre-alert this case created ({expected_ipa or 'none'})"
    if ipa in set(protected):
        return False, f"{ipa} is protected"
    s = " ".join((subject or "").split()).lower()
    if not s.startswith((SUBJECT_PREFIX, *[x.lower() for x in extra_prefixes])):
        return False, "the subject is not a 'Job Report automation | Pre-Alert ...' subject"
    if any(w in s for w in BLOCKED_WORDS if w not in allow_words):
        return False, "the subject carries a don't-delete / regression marker"
    if received is None or received < not_before:
        return False, "the row was received before this case's PDF mail"
    return True, ""


def _open_menu(page, cell, offsets=(48, 30, 66, 84)) -> bool:
    try:
        cell.scroll_into_view_if_needed(timeout=5000)
        page.wait_for_timeout(500)
    except Exception:
        pass
    box = cell.bounding_box()
    if not box:
        return False
    vw = page.viewport_size["width"]
    for dx in offsets:                                # the three dots sit at the right end of the row
        page.mouse.click(vw - dx, box["y"] + box["height"] / 2)
        page.wait_for_timeout(700)
        if page.get_by_text("View Email", exact=True).count():
            return True
        page.keyboard.press("Escape")
    return False


def delete_prealert(page, env: str, ipa: str, expected_ipa: str, not_before: datetime, evidence: Path, protected=(), dry_run: bool = False, tab: str = "Pre-Alerts", extra_prefixes=(), allow_words=()) -> dict:
    """Opens the list, finds `ipa` with the ID search, checks may_delete(), then deletes it. dry_run: stops after opening the menu and seeing the Delete option."""
    rec = {"ipa": ipa, "result": "", "subject": ""}
    evidence.mkdir(parents=True, exist_ok=True)
    p2.list_prealerts(page)
    if tab != "Pre-Alerts":                                     # e.g. "Others": a PDF mail Nexus filed as a follow-up of an existing pre-alert
        p1._click_when_ready(page, page.get_by_text(f"{tab} (", exact=False).first)
        page.wait_for_timeout(3000)
    box = page.get_by_placeholder("Search").first
    box.fill(ipa)
    page.wait_for_timeout(4000)
    row = None
    for item in page.evaluate(p2.LIST_JS):
        r = p1.parse_row_text(item["row"], item["subject"])
        if r.ipa == ipa:
            row = r
            break
    if row is None:
        rec["result"] = "NOT FOUND: the row is not listed (already deleted?)"
        return rec
    rec["subject"] = row.subject
    ok, why = may_delete(env, row.ipa, expected_ipa, row.subject, row.received or p1.parse_received(row.received_text), not_before, protected, extra_prefixes, allow_words)
    if not ok:
        rec["result"] = f"REFUSED: {why}"
        return rec
    cell = page.get_by_text(ipa, exact=True).first
    page.screenshot(path=str(evidence / f"{datetime.now():%H%M%S}_{ipa.replace('/', '-')}_before_delete.png"))
    try:
        if not _open_menu(page, cell, (30, 20, 12) if tab != "Pre-Alerts" else (48, 30, 66, 84)):
            raise RuntimeError("could not open the row menu")
        menu = page.get_by_text("Delete", exact=True)
        if not menu.count():
            raise RuntimeError("the row menu has no Delete option")
        if dry_run:
            page.keyboard.press("Escape")
            rec["result"] = "DRY RUN: the guard passed and the row menu has a Delete option; nothing clicked"
            return rec
        menu.last.click()
        para = page.get_by_text(re.compile(r"Delete this job", re.I)).first
        para.wait_for(state="visible", timeout=6000)
        text = " ".join(para.inner_text().split())
        page.screenshot(path=str(evidence / f"{datetime.now():%H%M%S}_{ipa.replace('/', '-')}_confirm.png"))
        if ipa not in text:
            page.get_by_role("button", name=re.compile(r"^\s*cancel\s*$", re.I)).first.click()
            raise RuntimeError(f"the dialog names a different job, cancelled: {text[:110]}")
        page.get_by_role("button", name=re.compile(r"^\s*delete job\s*$", re.I)).last.click()
        page.wait_for_timeout(2500)
        gone = False
        for _ in range(12):                                     # the list refreshes a few seconds after the dialog
            page.wait_for_timeout(1000)
            if not page.get_by_text(ipa, exact=True).count():
                gone = True
                break
        box.fill("")
        rec["result"] = "deleted" if gone else "FAILED: confirmed in the dialog, but the row is still listed"
    except Exception as exc:
        rec["result"] = f"FAILED: {type(exc).__name__}: {str(exc).splitlines()[0][:140]}"
        page.screenshot(path=str(evidence / f"{datetime.now():%H%M%S}_failed.png"))
    return rec
