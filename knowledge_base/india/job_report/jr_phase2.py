#!/usr/bin/env python3
"""Phase 2: is the uploaded Job Report available in the Job Number dropdown of a pre-alert's Master and House? (Nexus UAT, READ-ONLY)

Phase 1 (jr_upload_check.py) proves the Job Report mail reached the Others tab. Phase 2 starts from there:
  1. Gate: the last Phase 1 run in output/run_history.json must be FOUND (and recent). Otherwise it stops. (--skip-gate to ignore.)
  2. Reads the uploaded Job Report .xlsx: Consol ID (the Master's job), Shipment ID (the House's job) and Mode (MOT) per row. PROVISIONAL mapping.
  3. Opens the Pre-Alerts tab and picks a RANDOM pre-alert job (not a Job Report mail) whose MOT is the MOT of the uploaded Job Report (Air job: only Air
     pre-alerts). --mot X picks that MOT instead; --any-mot allows every MOT (to test that the other MOT's job is hidden).
  4. Expands that pre-alert. In its Shipment Details table, clicks the "Job Number" control of the Master row, reads every option, closes it
     (Escape), then does the same for the House row. It NEVER selects an option, never saves, never pushes or approves anything.
  5. Compares the options with the job numbers in the uploaded Job Report that have the same MOT:
        PASS = all of them are in the dropdown, REVIEW = some, FAIL = none, NOT VERIFIABLE = the dropdown could not be read.
     Jobs of the OTHER MOT that show up are flagged (the MOT filter should hide them).
  5b. MOT filter check (JR-004/005/008 area): then a random pre-alert of the OTHER MOT is opened and the job must NOT be listed (PASS = hidden, FAIL = leaked).
  6. Writes screenshots, result.json, run.log to output/phase2_<time>/ and refreshes EXECUTION_REPORT.html (Phase 2 section).

Exit code: 0 PASS, 1 FAIL or REVIEW, 2 could not run.

Examples (from the project folder):
  .venv/bin/python knowledge_base/india/job_report/jr_phase2.py                       # random Pre-Alert job, default Job Report file
  .venv/bin/python knowledge_base/india/job_report/jr_phase2.py --seed 7              # repeatable pick (still only the Job Report's MOT)
  .venv/bin/python knowledge_base/india/job_report/jr_phase2.py --explore             # also dump the row + dropdown HTML to refine selectors
  .venv/bin/python knowledge_base/india/job_report/jr_phase2.py --ipa IPA/3050/2026-27   # a chosen pre-alert instead of a random one
  .venv/bin/python knowledge_base/india/job_report/jr_phase2.py --with-phase1 --yes   # send the mail + Phase 1 check first, then Phase 2
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jr_upload_check as p1  # noqa: E402  (Phase 1: session handling, constants, the click helper)
import jr_report  # noqa: E402

SAMPLE_DIR = HERE / "air" / "JR_Report_Doc_AIR_Mutiple PO number"          # the current sample set: a Job Report (.xlsx) and its pre-alert (.pdf), Single and Multiple House
DEFAULT_FILE = SAMPLE_DIR / "Copy of Copy of LIN   - Copy (1).xlsx"
GATE_HOURS = 24                      # the Phase 1 FOUND must be this recent
JOBREPORT_PHRASE = p1.REQUIRED_PHRASE
log = logging.getLogger("jr_phase2")

# Job Report column names we recognise (case and spacing ignored). The first header row that has a job-number column is used.
HEADERS = {
    "master_job": ["consolid", "consolno", "consolnumber", "masterjob", "masterjobnumber", "masterjobno"],      # the Master's Job Number in Nexus (assumed = Consol ID)
    "house_job": ["shipmentid", "shipmentno", "shipmentnumber", "housejob", "housejobnumber", "housejobno", "jobnumber", "jobno"],   # the House's Job Number (assumed = Shipment ID)
    "mot": ["mot", "trans", "transmode", "modeoftransport", "transportmode", "mode"],     # 'Trans' = AIR/SEA; 'Mode' can be LSE/FCL, which is not a MOT
    "master": ["master", "masterno", "masterno.", "masternumber", "mawb", "mawbno", "masterbill", "masterbillno"],
    "house": ["houseref", "houseno", "houseno.", "housenumber", "hawb", "hawbno", "housebill", "housebillno"],
    "consignor": ["consignorname", "consignor", "shipper", "shippername"],
    "consignee": ["consigneename", "consignee"],
    "origin": ["origin"],
    "destination": ["destination"],
    "po": ["ponumber", "po", "pono"],
    "invoice": ["shipperinvoicenumber", "invoicenumber", "invoiceno", "shipperinvoice"],
}


# ----------------------------------------------------------------------------------------------------------------------------------
# Pure helpers (unit-tested; no network, no browser)
# ----------------------------------------------------------------------------------------------------------------------------------
def key(text) -> str:
    return re.sub(r"[^a-z0-9.]", "", str(text or "").lower())


def norm_job(text) -> str:
    return re.sub(r"\s+", "", str(text or "")).upper()


def norm_mot(text) -> str:
    t = str(text or "").strip().upper()
    if t in ("A", "AIR", "AIR FREIGHT", "AIRFREIGHT", "AE", "AI"):
        return "AIR"
    if t in ("S", "SEA", "OCEAN", "SEA FREIGHT", "SEAFREIGHT", "FCL", "LCL"):
        return "SEA"
    return t


def detect_mot(text: str) -> str:
    """AIR / SEA found as a word in a pre-alert row's text, '' when the row does not say."""
    m = re.search(r"\b(air|sea|ocean)\b", text or "", re.I)
    return norm_mot(m.group(1)) if m else ""


def read_job_report(path: Path) -> dict:
    """The uploaded Job Report -> {'headers', 'rows': [{master_job, house_job, mot, master, house}], 'mots'}.
    The header row is the first one (in the first 15 rows) that has a Master-job (Consol ID) or House-job (Shipment ID) column."""
    from openpyxl import load_workbook
    wb = load_workbook(str(path), read_only=True, data_only=True)
    ws = wb.active
    rows_iter = list(ws.iter_rows(values_only=True))
    wb.close()
    for hi, hdr in enumerate(rows_iter[:15]):
        cols = {}
        for ci, cell in enumerate(hdr):
            for name, cands in HEADERS.items():
                if name not in cols and key(cell) in cands:
                    cols[name] = ci
        if "master_job" in cols or "house_job" in cols:
            out = []
            for r in rows_iter[hi + 1:]:
                if not r or all(c in (None, "") for c in r):
                    continue
                get = lambda n: str(r[cols[n]]).strip() if n in cols and cols[n] < len(r) and r[cols[n]] is not None else ""
                mot = norm_mot(get("mot"))
                if mot not in ("AIR", "SEA"):                              # the Mode cell is empty or not Air/Sea: take the first cell of the row that is exactly that
                    mot = next((norm_mot(c) for c in r if str(c or "").strip().upper() in ("AIR", "SEA")), mot)
                raw = lambda n: str(r[cols[n]]) if n in cols and cols[n] < len(r) and r[cols[n]] is not None else ""    # the cell exactly as typed (keeps a line break)
                row = {"master_job": norm_job(get("master_job")), "house_job": norm_job(get("house_job")), "mot": mot,
                       "master_job_raw": raw("master_job"), "house_job_raw": raw("house_job"),
                       "master": get("master"), "house": get("house"), "consignor": get("consignor"), "consignee": get("consignee"),
                       "origin": get("origin"), "destination": get("destination"), "po": get("po"), "invoice": get("invoice")}
                if row["master_job"] or row["house_job"]:
                    out.append(row)
            return {"headers": [str(c) for c in hdr if c is not None], "columns": {k: str(hdr[v]) for k, v in cols.items()}, "rows": out,
                    "mots": sorted({x["mot"] for x in out if x["mot"]})}
    seen = [[str(c) for c in r if c is not None] for r in rows_iter[:3]]
    raise ValueError(f"no Consol ID / Shipment ID (job number) column found in the Job Report. First rows: {seen}. Add the column name to HEADERS in jr_phase2.py.")


def expected_jobs(rows: list[dict], mot: str, kind: str = "Master") -> tuple[list[str], list[str]]:
    """(job numbers of this record kind with this MOT, those of the other MOTs). Master -> Consol ID, House -> Shipment ID.
    Unknown MOT on the pre-alert: every job is expected."""
    field = "master_job" if kind == "Master" else "house_job"
    rows = [r for r in rows if r.get(field)]
    if not mot:
        return sorted({r[field] for r in rows}), []
    same = sorted({r[field] for r in rows if not r["mot"] or r["mot"] == mot})
    other = sorted({r[field] for r in rows if r["mot"] and r["mot"] != mot})
    return same, other


def pick_prealert(cands: list[dict], mot: str = "", rng: random.Random | None = None, allowed: list[str] | None = None) -> dict | None:
    """A random pre-alert. `mot` restricts to that MOT; `allowed` restricts to the MOT(s) of the uploaded Job Report. Only rows whose MOT could be read are used
    when a restriction is set; with no restriction a row with an unreadable MOT may be picked."""
    rng = rng or random.Random()
    pool = [c for c in cands if not mot or c.get("mot") == mot]
    if allowed:
        pool = [c for c in pool if c.get("mot") in allowed]
    readable = [c for c in pool if c.get("mot")]
    pool = readable or ([] if (mot or allowed) else pool)
    return rng.choice(pool) if pool else None


NO_DATA = re.compile(r"no (data|results?|options?|records?|jobs?)( found)?", re.I)


def judge(options: list[str], expected: list[str], other: list[str]) -> dict:
    """One record's (Master or House) verdict from the dropdown's option texts."""
    opts = [" ".join(o.split()) for o in options if o and o.strip()]
    blob = [norm_job(o) for o in opts]
    present = [j for j in expected if any(j in b for b in blob)]
    missing = [j for j in expected if j not in present]
    other_seen = [j for j in other if any(j in b for b in blob)]
    if not opts:
        v, why = "NOT VERIFIABLE", "the dropdown opened but no rows could be read"
    elif all(NO_DATA.search(o) for o in opts):
        v, why = "FAIL", "the dropdown says there is no data"
    elif not expected and other and not other_seen:
        v, why = "PASS", "the Job Report has no job of this MOT, and the other MOT's job(s) are correctly not listed (MOT filter works)"
    elif not expected:
        v, why = "REVIEW", "the Job Report has no job number of this MOT to look for"
    elif not missing:
        v, why = "PASS", f"all {len(expected)} expected job number(s) are listed"
    elif present:
        v, why = "REVIEW", f"{len(present)} of {len(expected)} expected job number(s) listed; missing: {', '.join(missing)}"
    else:
        v, why = "REVIEW", (f"none of the {len(expected)} expected job number(s) is listed: it may already be assigned to another pre-alert "
                            "(a job that is chosen is not offered to any other pre-alert)")
    if other_seen:
        v, why = "FAIL", f"the other MOT's job(s) are listed although the MOT filter should hide them: {', '.join(other_seen)}"
    return {"verdict": v, "reason": why, "options_count": len(opts), "options": opts[:200], "present": present, "missing": missing, "other_mot_seen": other_seen}


def overall(records: list[dict]) -> str:
    vs = [r["verdict"] for r in records]
    if not vs:
        return "NOT VERIFIABLE"
    if "FAIL" in vs:
        return "FAIL"
    if any(v in ("REVIEW", "NOT VERIFIABLE") for v in vs):
        return "REVIEW"
    return "PASS"


def gate(history: list[dict], now: datetime | None = None, hours: int = GATE_HOURS) -> tuple[bool, str]:
    """Phase 2 may start only after a recent Phase 1 FOUND."""
    now = now or datetime.now()
    p1runs = [r for r in history if r.get("phase", 1) == 1 and r.get("status") in ("FOUND", "NOT FOUND")]
    if not p1runs:
        return False, "no Phase 1 check has been recorded: run jr_upload_check.py first (or use --with-phase1)"
    last = p1runs[-1]
    if last["status"] != "FOUND":
        return False, f"the last Phase 1 check ({last.get('started', '?')}) was NOT FOUND: the Job Report is not in the Others tab yet"
    try:
        when = datetime.strptime(last.get("started", ""), "%d-%m-%Y %H:%M:%S")
    except ValueError:
        return True, "Phase 1 FOUND (time not readable)"
    if now - when > timedelta(hours=hours):
        return False, f"the last Phase 1 FOUND is older than {hours} h ({last['started']}): run Phase 1 again (or --skip-gate)"
    return True, f"Phase 1 FOUND at {last['started']}: {(last.get('row') or {}).get('ipa', '')}"


# ----------------------------------------------------------------------------------------------------------------------------------
# Nexus UI (Playwright, read-only)
# ----------------------------------------------------------------------------------------------------------------------------------
LIST_JS = """() => {
  const out = [];
  [...document.querySelectorAll('span.truncate')].forEach((cell, idx) => {
    let n = cell;
    for (let i = 0; i < 14; i++) {
      n = n.parentElement; if (!n) break;
      const t = n.innerText;
      if (/IPA\\/\\d+\\/\\d{4}-\\d{2}/.test(t) && /[\\w.+-]+@[\\w.-]+/.test(t)) { out.push({idx, subject: cell.innerText, row: t}); return; }
    }
  });
  return out; }"""

# Tags the Job Number control of the Master and House rows of the expanded pre-alert that sits just below `y` (the clicked row's bottom).
TAG_JS = r"""(y) => {
  const heads = [...document.querySelectorAll('*')].filter(e => e.children.length === 0 && (e.innerText || '').trim() === 'Record Type'
      && e.getBoundingClientRect().top >= y - 2).sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
  if (!heads.length) return {error: 'no Shipment Details table (Record Type header) under this row'};
  let node = heads[0].parentElement;
  for (let i = 0; i < 8; i++) {
    const sib = [...node.parentElement.children].filter(x => x !== node && /Master|House/.test(x.innerText));
    if (sib.length) break; node = node.parentElement; }
  const table = node.parentElement;
  const rows = [...table.children].filter(x => x !== node && /Master|House/.test(x.innerText));
  const jh = [...node.querySelectorAll('*')].find(e => e.children.length === 0 && (e.innerText || '').trim() === 'Job Number');
  const colRect = leaf => { let n = leaf; for (let i = 0; i < 3; i++) { const q = n.parentElement; if (!q || q.getBoundingClientRect().width > 400) break; n = q; } return n.getBoundingClientRect(); };
  const jb = jh ? colRect(jh) : null;
  const colText = (r, hb) => !hb ? '' : [...r.querySelectorAll('*')].filter(e => e.children.length === 0 && (e.innerText || e.value || '').trim())
      .filter(e => { const b = e.getBoundingClientRect(); const c = (b.left + b.right) / 2; return c >= hb.left - 5 && c <= hb.right + 5; })
      .map(e => (e.innerText || e.value || '').trim()).join(' ').trim();
  const hdr = t => e => e.children.length === 0 && (e.innerText || '').replace(/[\s\u00a0]+/g, ' ').trim().toLowerCase().replace(/\.$/, '') === t;
  const bh = [...node.querySelectorAll('*')].find(hdr('bill no'));
  const bb = bh ? colRect(bh) : null;
  const cellText = r => colText(r, jb);
  document.querySelectorAll('[data-jr-target]').forEach(e => e.removeAttribute('data-jr-target'));
  const pick = r => {
    const q = [...r.querySelectorAll('input,[role=combobox],button,select,div,span')];
    const lab = e => ((e.getAttribute('placeholder') || '') + ' ' + (e.getAttribute('aria-label') || '') + ' ' + (e.getAttribute('title') || '') + ' ' + (e.innerText || '')).toLowerCase();
    const isJob = e => /job\s*number/.test(lab(e)) && lab(e).length < 80;
    return q.find(e => /^(input|select)$/i.test(e.tagName) && isJob(e)) || q.find(e => e.getAttribute('role') === 'combobox' && isJob(e))
        || q.find(e => e.tagName === 'BUTTON' && isJob(e)) || q.find(e => e.children.length === 0 && isJob(e)) || null; };
  const out = [];
  for (const r of rows) {
    const kind = /^\s*House(?!\s*draft)/i.test(r.innerText) ? 'House' : (/^\s*Master/.test(r.innerText) ? 'Master' : null);   // a 'House draft' row (from a manifest) has no Job Number control
    if (!kind || out.some(o => o.kind === kind && o.found)) continue;   // one Master and one House per pre-alert
    const el = pick(r);
    if (el) el.setAttribute('data-jr-target', kind);
    out.push({kind, found: !!el, cell: cellText(r), bill: colText(r, bb), value: el ? (el.innerText || el.value || '').trim() : '', rowText: r.innerText.replace(/\s+/g, ' ').slice(0, 120), html: el ? el.outerHTML.slice(0, 400) : r.outerHTML.slice(0, 1500)});
  }
  return {records: out}; }"""

# Same as TAG_JS but returns EVERY Master / House row (a multi-house pre-alert has several Houses) and more of each row's text (it holds the shipper and consignee).
TAG_ALL_JS = TAG_JS.replace("if (!kind || out.some(o => o.kind === kind && o.found)) continue;   // one Master and one House per pre-alert", "if (!kind) continue;").replace("slice(0, 120)", "slice(0, 400)")

# The open Job Number dropdown is a table: one <tr role=option> per Job Report record (Consol ID, Shipment ID, Booking ID, Consignor ... Mode ...).
# Each row is returned as its cells joined with ' | '. Read-only.
ROWS_JS = r"""() => [...document.querySelectorAll('tr[role=option]')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2; })
  .map(tr => [...tr.children].map(td => (td.innerText || '').replace(/\s+/g, ' ').trim()).join(' | ')).filter(Boolean)"""
SEARCH_SEL = 'input[placeholder*="Consol ID"], input[placeholder*="Shipment ID"]'      # the dropdown's own search box


def list_prealerts(page) -> list[dict]:
    """The Pre-Alerts tab's rows: {idx, ipa, subject, sender, received, mot, text}. Job Report mails are left out."""
    page.goto(p1.BASE_URL + p1.HOME_PATH, wait_until="domcontentloaded", timeout=60000)
    if "/auth/logIn" in page.url:
        raise p1.SessionProblem("the saved Nexus login has expired: run  ./nx login  and log in once, then run this again")
    try:
        page.locator("span.truncate").first.wait_for(state="visible", timeout=60000)
        page.locator("text=Loading emails").first.wait_for(state="hidden", timeout=60000)
    except Exception:
        log.warning("the email list did not finish loading")
    p1._click_when_ready(page, page.get_by_text("Pre-Alerts (", exact=False).first)
    page.wait_for_timeout(3000)
    out, seen = [], set()
    for item in page.evaluate(LIST_JS):
        r = p1.parse_row_text(item["row"], item["subject"])
        if not r.ipa or r.ipa in seen or JOBREPORT_PHRASE.lower() in r.subject.lower():
            continue
        seen.add(r.ipa)
        out.append({"idx": item["idx"], "ipa": r.ipa, "subject": r.subject, "sender": r.sender, "received": r.received_text,
                    "mot": detect_mot(item["row"]), "text": " ".join(item["row"].split())[:300]})
    return out


def read_dropdown(page, kind: str, out_dir: Path, explore: bool, terms: list[str]) -> tuple[list[str], str]:
    """Clicks the tagged Job Number control and reads the Job Report rows it lists: the first page as it opens, then, for every job number in
    `terms`, what the dropdown's own search box returns for it (typing in that box only filters the list; no row is ever chosen).
    Takes a screenshot and closes with Escape. Returns (rows as text, note)."""
    target = page.locator(f'[data-jr-target="{kind}"]').first
    target.scroll_into_view_if_needed(timeout=10000)
    target.click(timeout=15000)
    page.wait_for_timeout(1800)
    rows = list(page.evaluate(ROWS_JS))
    note, shot_done = "", False
    box = page.locator(SEARCH_SEL).first
    try:
        box.wait_for(state="visible", timeout=5000)
    except Exception:
        box = None
        note = "the dropdown's search box was not found, so only the rows shown on opening were read"
    if box is not None:
        for term in terms[:10]:
            box.fill("")
            box.fill(term)
            page.wait_for_timeout(1500)
            found = page.evaluate(ROWS_JS)
            log.info("    %s search '%s': %d row(s)", kind, term, len(found))
            rows += [r for r in found if r not in rows]
            if not shot_done:
                page.mouse.move(5, 5)
                page.screenshot(path=str(out_dir / f"{kind.lower()}_job_number_dropdown.png"))
                shot_done = True
        box.fill("")                                         # leave the list unfiltered
        page.wait_for_timeout(500)
    if not shot_done:
        page.mouse.move(5, 5)
        page.screenshot(path=str(out_dir / f"{kind.lower()}_job_number_dropdown.png"))
    if explore:
        try:
            (out_dir / f"{kind.lower()}_dropdown_rows.txt").write_text("\n".join(rows[:100]), encoding="utf-8")
        except OSError:
            pass
    page.keyboard.press("Escape")                         # close without choosing anything
    page.wait_for_timeout(500)
    return rows, note


def _shown(rec: dict) -> str:
    """The job number a row's Job Number column shows ('' when empty: the placeholder text 'Job Number' or a lone dash counts as empty)."""
    v = " ".join(str(rec.get("cell") or rec.get("value") or "").split())
    return "" if v.lower() == "job number" or v in ("-", "\u2013", "\u2014") else v


FIND_ROW_JS = """(ipa) => {
  document.querySelectorAll('[data-jr-row]').forEach(e => e.removeAttribute('data-jr-row'));
  for (const cell of document.querySelectorAll('span.truncate')) {
    let n = cell;
    for (let i = 0; i < 14; i++) {
      n = n.parentElement; if (!n) break;
      const t = n.innerText;
      if (/IPA\\/\\d+\\/\\d{4}-\\d{2}/.test(t) && /[\\w.+-]+@[\\w.-]+/.test(t)) {
        if (t.split('\\n').map(x => x.trim()).includes(ipa) && !/Shipment Profile Report/i.test(cell.innerText)) { cell.setAttribute('data-jr-row', '1'); return true; }
        break; } } }
  return false; }"""


def locate_cell(page, pick: dict):
    """The subject cell of this pre-alert, found by its IPA id on the page as it is NOW (a position taken from an earlier look goes stale after a reload)."""
    for _ in range(3):
        if page.evaluate(FIND_ROW_JS, pick["ipa"]):
            return page.locator('[data-jr-row="1"]').first
        page.wait_for_timeout(2000)
    return page.locator("span.truncate").nth(pick["idx"])      # last resort: the position from the list read


def assigned_values(records: list[dict]) -> dict:
    """{'Master': 'AUT...', ...} for the rows whose Job Number column already shows a job number (a control with a chosen job, or locked text after a push)."""
    return {r["kind"]: _shown(r) for r in records if _shown(r)}


def screen_prealert(records: list[dict]) -> dict:
    """The screening of one pre-alert BEFORE any dropdown is clicked. Usable only when it has a Master row AND a real House row (a 'House draft' does not count)
    and neither Job Number column already holds a job number (a chosen or pushed job cannot be clicked, so its list cannot be viewed)."""
    by = {r["kind"]: r for r in records}
    state = {}
    for kind in ("Master", "House"):
        r = by.get(kind)
        if r is None:
            state[kind] = f"no {kind} row"
        elif _shown(r):
            state[kind] = f"already has Job Number {_shown(r)}"
        elif not r.get("found"):
            state[kind] = "no Job Number control"
        else:
            state[kind] = "free"
    usable = all(v == "free" for v in state.values())
    why = "both Master and House exist and have no Job Number" if usable else "; ".join(f"{k}: {v}" for k, v in state.items() if v != "free")
    return {"master": state["Master"], "house": state["House"], "usable": usable, "why": why}


def check_job(page, pick: dict, rows: list[dict], out_dir: Path, explore: bool, only_unassigned: bool = False, need_both: bool = False, screen: list | None = None) -> list[dict] | None:
    """Expands the chosen pre-alert and reads the Job Number dropdown of its Master and House rows.
    Returns None (nothing clicked) when only_unassigned and a Job Number is already chosen here (Nexus offers a chosen job to no other pre-alert), or when need_both
    and the pre-alert has no readable Master AND House row."""
    cell = locate_cell(page, pick)
    cell.scroll_into_view_if_needed(timeout=10000)
    box = cell.bounding_box() or {"y": 0, "height": 0}
    cell.click()
    page.wait_for_timeout(2500)
    tagged = page.evaluate(TAG_JS, box["y"] + box["height"])
    if tagged.get("error"):                               # the table can be slow to render: wait and look again BEFORE clicking (a second click would collapse the row)
        page.wait_for_timeout(4500)
        tagged = page.evaluate(TAG_JS, (cell.bounding_box() or box)["y"] + box["height"])
    if tagged.get("error") and not need_both:             # still nothing: the row may have been toggled closed, click once more
        cell.click()
        page.wait_for_timeout(3000)
        tagged = page.evaluate(TAG_JS, (cell.bounding_box() or box)["y"] + box["height"])
    if tagged.get("error") and need_both:
        return None
    page.mouse.move(5, 5)
    page.screenshot(path=str(out_dir / "prealert_expanded.png"))
    if tagged.get("error"):
        return [{"kind": k, "verdict": "NOT VERIFIABLE", "reason": tagged["error"], "options_count": 0, "options": [], "present": [], "missing": [], "other_mot_seen": []}
                for k in ("Master", "House")]
    taken = assigned_values(tagged["records"])
    sc = screen_prealert(tagged["records"])
    if screen is not None:
        screen.append({"ipa": pick["ipa"], "mot": pick.get("mot", ""), **sc})
    log.info("  screening %s: Master %s | House %s -> %s", pick["ipa"], sc["master"], sc["house"], "usable" if sc["usable"] else "not used")
    if (only_unassigned and not sc["usable"]) or (need_both and {r["kind"] for r in tagged["records"]} != {"Master", "House"}):
        return None                                       # not a full, clickable test: pick another pre-alert
    results = []
    for rec in tagged["records"]:
        kind = rec["kind"]
        if explore:
            (out_dir / f"{kind.lower()}_row.html.txt").write_text(f"{rec['rowText']}\n\n{rec['html']}", encoding="utf-8")
        if not rec["found"]:
            results.append({"kind": kind, "verdict": "NOT VERIFIABLE", "reason": "no Job Number control on this row", "options_count": 0, "options": [],
                            "present": [], "missing": [], "other_mot_seen": []})
            continue
        same, other = expected_jobs(rows, pick["mot"], kind)
        try:
            options, note = read_dropdown(page, kind, out_dir, explore, same + other)
        except Exception as exc:
            results.append({"kind": kind, "verdict": "NOT VERIFIABLE", "reason": f"could not open the dropdown: {type(exc).__name__}", "options_count": 0, "options": [],
                            "present": [], "missing": [], "other_mot_seen": []})
            continue
        j = judge(options, same, other)
        if note:
            j["reason"] = f"{note}; {j['reason']}"
        results.append({"kind": kind, **j, "assigned_value": taken.get(kind, "")})
        log.info("  %s: %s (%d options) %s", kind, j["verdict"], j["options_count"], j["reason"])
    return results


def mot_filter_check(page, cands: list[dict], jr: dict, rng: random.Random, out_dir: Path, explore: bool) -> dict:
    """The MOT-based filter: on a random pre-alert of ANOTHER MOT than the Job Report's, the Job Report's job must NOT be listed in the Job Number dropdown."""
    others = [c for c in cands if c.get("mot") and c["mot"] not in jr["mots"]]
    if not others:
        return {"status": "NOT VERIFIABLE", "reason": "no pre-alert of another MOT in the Pre-Alerts tab", "picked": None, "records": []}
    sub = out_dir / "mot_filter"
    sub.mkdir(parents=True, exist_ok=True)
    skipped = []
    for pick in rng.sample(others, len(others))[:6]:
        fresh = list_prealerts(page)                          # the list is loaded again, so the row positions are current
        pk = next((c for c in fresh if c["ipa"] == pick["ipa"]), None)
        if pk is None:
            continue
        log.info("MOT filter check: trying %s | %s | MOT %s (the Job Report's job must NOT be listed)", pk["ipa"], pk["subject"], pk["mot"])
        recs = check_job(page, pk, jr["rows"], sub, explore, need_both=True)
        if recs is None:
            log.info("  skipped %s: no Master and House row to test", pk["ipa"])
            skipped.append(pk["ipa"])
            continue
        return {"status": overall(recs), "reason": "; ".join(f"{r['kind']}: {r['verdict']}" for r in recs), "records": recs,
                "picked": {k: pk[k] for k in ("ipa", "subject", "sender", "received", "mot", "text")}, "skipped": skipped}
    return {"status": "NOT VERIFIABLE", "reason": f"no pre-alert of another MOT with both a Master and a House row was usable (tried: {', '.join(skipped) or 'none'})",
            "picked": None, "records": [], "skipped": skipped}


# ----------------------------------------------------------------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------------------------------------------------------------
def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Phase 2: check the uploaded Job Report is in the Job Number dropdown of a random pre-alert's Master and House (read-only).")
    p.add_argument("--file", default=str(DEFAULT_FILE), help="the uploaded Job Report .xlsx (to know its job numbers and MOT)")
    p.add_argument("--mot", default="", help="pick only pre-alerts of this MOT (AIR or SEA). Default: the MOT of the uploaded Job Report")
    p.add_argument("--include-assigned", action="store_true", help="also test pre-alerts that already have a job chosen or lack a Master/House row (default: skip them)")
    p.add_argument("--max-tries", type=int, default=8, help="how many random pre-alerts to try before giving up")
    p.add_argument("--skip-mot-filter", action="store_true", help="skip the second check: the job must be hidden on a pre-alert of the other MOT")
    p.add_argument("--any-mot", action="store_true", help="also allow pre-alerts of other MOTs (to test that the MOT filter hides the Job Report's job)")
    p.add_argument("--ipa", default="", help="use this pre-alert (IPA/....) instead of a random one")
    p.add_argument("--seed", type=int, help="repeatable random pick")
    p.add_argument("--explore", action="store_true", help="also save the row and dropdown HTML (to refine selectors)")
    p.add_argument("--skip-gate", action="store_true", help="do not require a recent Phase 1 FOUND")
    p.add_argument("--with-phase1", action="store_true", help="run Phase 1 first (sends the mail! needs --yes or typing yes)")
    p.add_argument("--yes", action="store_true", help="with --with-phase1: do not ask before sending")
    p.add_argument("--headed", action="store_true")
    p.add_argument("--root", default=str(p1.ROOT))
    p.add_argument("--out-root", default=str(p1.OUT_ROOT))
    p.add_argument("--report", default=str(p1.REPORT_FILE))
    return p.parse_args(argv)


def _run(a, out_dir: Path, rec: dict) -> int:
    root, out_root = Path(a.root), Path(a.out_root)
    if a.with_phase1:
        log.info("Phase 1 first ...")
        argv = ["--file", a.file, "--out-root", a.out_root, "--report", a.report, "--root", a.root] + (["--yes"] if a.yes else [])
        code1 = p1.main(argv)
        if code1 != 0:
            rec["reason"] = f"Phase 1 did not finish with FOUND (exit {code1}): Phase 2 not started"
            log.error(rec["reason"])
            return 2
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
                            handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(out_dir / "run.log", encoding="utf-8")], force=True)
    if not a.skip_gate:
        ok, why = gate(jr_report.load_history(out_root / "run_history.json"))
        log.info("Gate: %s", why)
        if not ok:
            rec["reason"] = why
            return 2
    xlsx = Path(a.file).expanduser()
    if not xlsx.is_file():
        rec["reason"] = f"the Job Report file does not exist: {xlsx}"
        log.error(rec["reason"])
        return 2
    try:
        jr = read_job_report(xlsx)
    except ValueError as exc:
        rec["reason"] = str(exc)
        log.error("%s", exc)
        return 2
    rec["file"] = f"{xlsx.name} ({len(jr['rows'])} job row(s), MOT {', '.join(jr['mots']) or 'not in the file'}; columns used: {jr['columns']})"
    log.info("Job Report: %s", rec["file"])

    from playwright.sync_api import sync_playwright
    state = root / p1.SESSION_FILE
    if not state.exists():
        rec["reason"] = f"no saved Nexus login at {state}: run  ./nx login  first"
        log.error(rec["reason"])
        return 2
    rng = random.Random(a.seed)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not a.headed)
        try:
            ctx = browser.new_context(storage_state=str(state), viewport={"width": 1800, "height": 1000})
            ctx.set_default_timeout(30000)
            have = p1.org_from_cookies(ctx.cookies())
            if p1.EXPECTED_ORG and have.upper() != p1.EXPECTED_ORG.upper():
                raise p1.SessionProblem(f"the saved Nexus login is for organisation '{have or '(unknown)'}', not '{p1.EXPECTED_ORG}': nothing was read")
            page = ctx.new_page()
            cands = list_prealerts(page)
            log.info("Pre-Alerts tab: %d job(s) listed (%d with a readable MOT)", len(cands), sum(1 for c in cands if c["mot"]))
            allowed = [] if (a.any_mot or a.mot) else list(jr["mots"])            # default: only the Job Report's own MOT
            rec["pick_rule"] = (f"only pre-alerts of MOT {a.mot.upper()} (--mot)" if a.mot else "any MOT (--any-mot)" if a.any_mot else
                                f"only pre-alerts of the Job Report's MOT: {', '.join(allowed)}" if allowed else "any MOT (the Job Report file has no MOT)")
            log.info("Pick rule: %s", rec["pick_rule"])
            if a.ipa:
                order = [c for c in cands if c["ipa"].upper() == a.ipa.upper()]
            else:
                pool = [c for c in cands if (not a.mot or c.get("mot") == norm_mot(a.mot)) and (not allowed or c.get("mot") in allowed) and (c.get("mot") or not (a.mot or allowed))]
                order = rng.sample(pool, len(pool))
            if not order:
                rec["reason"] = "no pre-alert to pick" + (f" for {a.ipa}" if a.ipa else f" with MOT {a.mot}" if a.mot else " (the Pre-Alerts tab is empty)")
                log.error(rec["reason"])
                return 2
            only_free = not (a.ipa or a.include_assigned)
            rec["skipped_assigned"] = []
            rec["screening"] = []
            result = None
            for pick in order[:a.max_tries]:
                if rec["skipped_assigned"]:                                   # the list is loaded again, so the row positions are current
                    fresh = list_prealerts(page)
                    pick = next((c for c in fresh if c["ipa"] == pick["ipa"]), pick)
                rec["picked"] = {k: pick[k] for k in ("ipa", "subject", "sender", "received", "mot", "text")}
                ms, mo = expected_jobs(jr["rows"], pick["mot"], "Master")
                hs, ho = expected_jobs(jr["rows"], pick["mot"], "House")
                rec["expected_jobs"] = [f"Master (Consol ID): {', '.join(ms) or 'none'}", f"House (Shipment ID): {', '.join(hs) or 'none'}"]
                rec["other_mot_jobs"] = [f"Master: {', '.join(mo) or 'none'}", f"House: {', '.join(ho) or 'none'}"]
                log.info("Picked %s | %s | MOT %s | expecting Master %s, House %s", pick["ipa"], pick["subject"], pick["mot"] or "not shown on the row", ms, hs)
                page.screenshot(path=str(out_dir / "prealerts_list.png"))
                result = check_job(page, pick, jr["rows"], out_dir, a.explore, only_unassigned=only_free, need_both=only_free, screen=rec["screening"])
                if result is not None:
                    break
                log.info("  skipped %s (see the screening line above); trying another", pick["ipa"])
                rec["skipped_assigned"].append(pick["ipa"])
            if result is None:
                rec["picked"] = None
                rec["status"], rec["reason"] = "REVIEW", f"every pre-alert tried ({', '.join(rec['skipped_assigned'])}) already had a job chosen or lacked a Master or House row; none was usable"
                log.info("RESULT: REVIEW - %s", rec["reason"])
                return 1
            rec["records"] = result
            if not a.skip_mot_filter and jr["mots"] and not a.ipa:
                rec["mot_filter"] = mot_filter_check(page, cands, jr, rng, out_dir, a.explore)
        except p1.SessionProblem as exc:
            rec["reason"] = str(exc)
            log.error("%s", exc)
            return 2
        finally:
            browser.close()
    mf = rec.get("mot_filter")
    rec["status"] = overall([{"verdict": overall(rec["records"])}] + ([{"verdict": mf["status"]}] if mf else []))
    rec["reason"] = "Same MOT: " + "; ".join(f"{r['kind']} {r['verdict']}" for r in rec["records"]) + (f" | MOT filter (other MOT): {mf['status']}" if mf else "")
    rec["evidence"] = str(out_dir)
    log.info("RESULT: %s (%s)", rec["status"], rec["reason"])
    return 0 if rec["status"] == "PASS" else 1


def main(argv=None) -> int:
    a = parse_args(argv)
    started = datetime.now()
    out_root, report_file = Path(a.out_root), Path(a.report)
    out_dir = out_root / ("phase2_" + started.strftime("%Y%m%d_%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(out_dir / "run.log", encoding="utf-8")], force=True)
    rec = {"phase": 2, "started": started.strftime("%d-%m-%Y %H:%M:%S"), "status": "ERROR", "reason": "", "mode": "Phase 2: Job Number dropdown", "file": "",
           "picked": None, "expected_jobs": [], "other_mot_jobs": [], "records": [], "evidence": str(out_dir)}
    try:
        code = _run(a, out_dir, rec)
    except Exception as exc:
        rec["reason"] = f"unexpected error: {type(exc).__name__}: {exc}"
        log.exception("unexpected error")
        code = 2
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
