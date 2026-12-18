#!/usr/bin/env python3
"""Party Report check, in phases. READ-ONLY: it sends nothing, uploads nothing, creates / selects / saves nothing in Nexus.

After a Party Report (CargoWise "Organisation Main Details" .xlsx) was uploaded to Nexus, did every party land in the right dropdown?
Flag -> dropdown (user, 16 Dec 2026):
    Forwarder = Y  -> Master Shipper ID   dropdown (Agent dump)
    Consignor = Y  -> House  Shipper ID   dropdown (Non-Financial Shipper dump)
    Consignee = Y  -> House  Consignee ID dropdown (Customer Master dump)
A party must be listed ONCE (no duplicate) in the dropdowns of its Y flags, and in no other one. A row repeated for the same Org. Code is an
UPDATE: the last row wins and the dropdown must show those details.

  Phase 1  Plan     reads the report, works out what every dropdown must / must not list. Offline, no login.
  Phase 2  Dropdown opens a pre-alert's Shipment Details in Nexus, types each Org. Code in the Master Shipper ID, House Shipper ID and
                    House Consignee ID dropdowns (typing only filters the list), reads the rows, closes with Escape. Never picks a row,
                    never clicks "Create Party ID".
  Phase 3  Report   verdict per Org. Code and dropdown (PASS / FAIL), result.json + REPORT.md + screenshots in output/<env>/phase2_<time>/.

The environment must be named: --env uat | prod | prod_lin  (or JR_ENV). It uses the saved login of that environment (./nx login, as the Job Report
scripts do) and refuses a login of another organisation. Exit code: 0 all PASS, 1 a check failed, 2 could not run.

  .venv/bin/python "knowledge_base/india/Party report/pr_check.py" --env prod_lin --phase 1          # plan only, offline
  .venv/bin/python "knowledge_base/india/Party report/pr_check.py" --env prod_lin                      # all phases
  .venv/bin/python "knowledge_base/india/Party report/pr_check.py" --env prod_lin --ipa IPA/20/2026-27 --headed
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
JR_DIR = HERE.parent / "job_report"

DROPDOWNS = {                                        # key: (label, flag in the report, which button on the page)
    "master_shipper": ("Master Shipper ID", "Forwarder"),
    "house_shipper": ("House Shipper ID", "Consignor"),
    "house_consignee": ("House Consignee ID", "Consignee"),
}
COMPARE = [("Org. Name", "name"), ("City", "city"), ("Address Line 1", "address1"), ("Address Line 2", "address2"), ("Post Code", "post_code"), ("UNLOCO", "unloco")]
EMPTY_TEXT = "No matching parties"
ANSWER_LAG_MS = 3500                                 # Nexus answers a search after ~2 s and shows the PREVIOUS search's rows until then (seen live)
EMPTY_SETTLE = 6                                     # reads of 0.3 s the list must then stay empty before "not listed" is believed
SEARCH_PLACEHOLDER = "Search party by name or Id"
log = logging.getLogger("pr_check")


# ----------------------------------------------------------------------------------------------------------------------------------
# Pure helpers (unit-tested in test_pr_check.py: no browser, no network)
# ----------------------------------------------------------------------------------------------------------------------------------
def norm(v) -> str:
    return " ".join(str(v if v is not None else "").split()).upper()


def is_yes(v) -> bool:
    return norm(v) == "Y"


def read_report(path: Path) -> list[dict]:
    """Every data row of the Party Report as {row, code, <header>: value ...}. Empty rows are skipped."""
    from openpyxl import load_workbook
    ws = load_workbook(str(path), read_only=True, data_only=True).active
    rows = ws.iter_rows(values_only=True)
    head = [norm(h) for h in next(rows)]
    out = []
    for i, r in enumerate(rows, start=2):
        d = {head[j]: r[j] for j in range(min(len(head), len(r)))}
        if not norm(d.get("ORG. CODE")):
            continue
        out.append({"row": i, "code": norm(d["ORG. CODE"]), **{k: d.get(norm(k)) for k in ["Org. Name", "Address Line 1", "Address Line 2", "City", "State", "Post Code", "UNLOCO",
                                                                                          "Consignor", "Consignee", "Forwarder"]}})
    return out


def build_plan(rows: list[dict]) -> list[dict]:
    """One entry per Org. Code: the details it must show (last row wins) and, per dropdown, whether it must be listed.
    {code, rows:[row numbers], update:bool, details:{...}, expect:{dropdown: True/False}}"""
    by: dict[str, dict] = {}
    for r in rows:
        e = by.setdefault(r["code"], {"code": r["code"], "rows": []})
        e["rows"].append(r["row"])
        e["last"] = r
    plan = []
    for e in by.values():
        r = e["last"]
        plan.append({
            "code": e["code"], "rows": e["rows"], "update": len(e["rows"]) > 1,
            "details": {"name": norm(r["Org. Name"]), "city": norm(r["City"]), "address1": norm(r["Address Line 1"]), "address2": norm(r["Address Line 2"]),
                        "post_code": norm(r["Post Code"]), "unloco": norm(r["UNLOCO"])},
            "expect": {k: is_yes(r[flag]) for k, (_, flag) in DROPDOWNS.items()},
            "flags": {flag: norm(r[flag]) or "(blank)" for _, flag in DROPDOWNS.values()},
        })
    return plan


def judge_one(entry: dict, dropdown: str, matches: list[dict]) -> dict:
    """Verdict for one Org. Code in one dropdown. `matches` = rows of that dropdown whose Party ID equals the code (already filtered)."""
    must = entry["expect"][dropdown]
    n = len(matches)
    if not must:
        return {"verdict": "PASS" if n == 0 else "FAIL", "reason": "not listed, as expected" if n == 0 else f"listed {n}x but its flag is not Y for this dropdown"}
    if n == 0:
        return {"verdict": "FAIL", "reason": "not found: the party was not created in this dropdown"}
    if n > 1:
        return {"verdict": "FAIL", "reason": f"listed {n} times: duplicate"}
    got, diffs = matches[0], []
    for label, key in COMPARE:
        if norm(got.get(key)) != entry["details"][key]:
            diffs.append(f"{label}: file '{entry['details'][key]}' / Nexus '{norm(got.get(key))}'")
    if diffs:
        return {"verdict": "FAIL", "reason": "listed once but details differ: " + "; ".join(diffs)}
    return {"verdict": "PASS", "reason": "listed once with the report's details" + (" (update applied)" if entry["update"] else "")}


def overall(results: list[dict]) -> str:
    if not results:
        return "NOT RUN"
    return "PASS" if all(r["verdict"] == "PASS" for r in results) else "FAIL"


def default_report() -> Path:
    found = sorted(p for p in HERE.glob("*.xlsx") if not p.name.startswith((".~lock", "~$")))
    if not found:
        raise SystemExit(f"no Party Report .xlsx in {HERE}: give one with --file")
    return found[0]


# ----------------------------------------------------------------------------------------------------------------------------------
# Phase 1: plan
# ----------------------------------------------------------------------------------------------------------------------------------
def phase1(report: Path) -> list[dict]:
    plan = build_plan(read_report(report))
    print(f"\n===== Phase 1 - plan ({report.name}) =====")
    print(f"{'Org. Code':<12}{'rows':<7}{'Forwarder':<11}{'Consignor':<11}{'Consignee':<11}-> must be listed in")
    for e in plan:
        where = [DROPDOWNS[k][0] for k, v in e["expect"].items() if v] or ["none (not captured)"]
        print(f"{e['code']:<12}{','.join(map(str, e['rows'])):<7}{e['flags']['Forwarder']:<11}{e['flags']['Consignor']:<11}{e['flags']['Consignee']:<11}-> {', '.join(where)}"
              + ("   [UPDATE: last row wins]" if e["update"] else ""))
    return plan


# ----------------------------------------------------------------------------------------------------------------------------------
# Phase 2: dropdowns in Nexus (read-only)
# ----------------------------------------------------------------------------------------------------------------------------------
READ_JS = """(ph) => {
  const inp = [...document.querySelectorAll('input')].find(i => (i.placeholder || '') === ph);
  if (!inp) return {open: false};
  const panel = inp.closest('div.flex-col');
  const cells = tr => [...tr.children].map(td => (td.textContent || '').replace(/\\s+/g, ' ').trim());
  const rows = [...panel.querySelectorAll('tr[role=option]')].map(cells);
  return {open: true, empty: /No matching parties/i.test(panel.innerText), value: inp.value, rows};
}"""


def parse_option(cells: list[str]) -> dict:
    keys = ["party_id", "nf_code", "name", "city", "country", "address1", "address2", "post_code", "unloco"]
    return dict(zip(keys, cells))


def search(page, code: str) -> list[dict]:
    """Types `code` in the open dropdown's search box and returns the rows listed for it once the list has settled. Only filters; selects nothing."""
    box = page.get_by_placeholder(SEARCH_PLACEHOLDER).first
    box.fill("")
    box.fill(code)
    page.wait_for_timeout(ANSWER_LAG_MS)                 # never read the list before the new answer can be there
    last, stable = None, 0
    for _ in range(90):                                  # up to ~27 s
        page.wait_for_timeout(300)
        got = page.evaluate(READ_JS, SEARCH_PLACEHOLDER)
        if not got.get("open") or got.get("value") != code:
            continue
        sig = json.dumps([got["empty"], got["rows"]])
        stable = stable + 1 if sig == last else 0
        last = sig
        # The list can also be empty or stale while an answer is on its way; the lag above plus a stable read covers that.
        if got["rows"] and stable >= 3:
            return [parse_option(r) for r in got["rows"]]
        if got["empty"] and stable >= EMPTY_SETTLE:
            return []
    raise RuntimeError(f"the dropdown list did not settle for '{code}'")


def open_prealert(page, p2, ipa: str | None, out_dir: Path) -> str:
    """Expands a pre-alert's Shipment Details and returns its IPA id. With no --ipa the first Pre-Alerts row that shows a Master Shipper ID, a House
    Shipper ID and a House Consignee ID button is used."""
    cands = p2.list_prealerts(page)
    if ipa:
        cands = [c for c in cands if c["ipa"] == ipa]
        if not cands:
            raise RuntimeError(f"pre-alert {ipa} is not in the Pre-Alerts tab")
    for pick in cands[:12]:
        cell = p2.locate_cell(page, pick)
        cell.scroll_into_view_if_needed(timeout=10000)
        cell.click()
        page.wait_for_timeout(3000)
        ship = page.get_by_role("button", name="Shipper ID", exact=True).count()
        cons = page.get_by_role("button", name="Consignee ID", exact=True).count()
        if ship >= 2 and cons >= 1:
            page.mouse.move(5, 5)
            page.screenshot(path=str(out_dir / "prealert_expanded.png"))
            log.info("using pre-alert %s (Shipper ID buttons: %d, Consignee ID buttons: %d)", pick["ipa"], ship, cons)
            return pick["ipa"]
        log.info("  %s has %d Shipper ID / %d Consignee ID buttons: not usable%s", pick["ipa"], ship, cons, "" if ipa else ", trying the next one")
        cell.click()                                      # collapse it again
        page.wait_for_timeout(800)
    raise RuntimeError("no pre-alert with a Master and a House row (Shipper ID / Consignee ID dropdowns) was found")


def phase2(plan: list[dict], env: str, ipa: str | None, headless: bool, out_dir: Path) -> dict:
    sys.path.insert(0, str(JR_DIR))
    import jr_upload_check as p1                          # session file, environment, org check, click helper (shared with the Job Report scripts)
    import jr_phase2 as p2                                # pre-alert list and row location
    from playwright.sync_api import sync_playwright
    state = ROOT / p1.SESSION_FILE
    if not state.exists():
        raise p1.SessionProblem(f"no saved Nexus login at {state}: run  ./nx login  for this environment first")
    out_dir.mkdir(parents=True, exist_ok=True)
    found: dict[str, dict[str, list[dict]]] = {}          # code -> dropdown -> rows listed
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        try:
            ctx = browser.new_context(storage_state=str(state), viewport={"width": 1800, "height": 1000})
            ctx.set_default_timeout(30000)
            have = p1.org_from_cookies(ctx.cookies())
            if p1.EXPECTED_ORG and have.upper() != p1.EXPECTED_ORG.upper():
                raise p1.SessionProblem(f"the saved Nexus login is for organisation '{have or '(unknown)'}', not '{p1.EXPECTED_ORG}': nothing was read")
            page = ctx.new_page()
            used = open_prealert(page, p2, ipa, out_dir)
            buttons = {"master_shipper": ("Shipper ID", 0), "house_shipper": ("Shipper ID", 1), "house_consignee": ("Consignee ID", 0)}
            for key, (name, nth) in buttons.items():
                label = DROPDOWNS[key][0]
                log.info("%s: opening the dropdown", label)
                btn = page.get_by_role("button", name=name, exact=True).nth(nth)
                btn.scroll_into_view_if_needed(timeout=10000)
                btn.click(timeout=15000)
                page.get_by_placeholder(SEARCH_PLACEHOLDER).first.wait_for(state="visible", timeout=10000)
                shot_done = False
                for e in plan:
                    rows = search(page, e["code"])
                    found.setdefault(e["code"], {})[key] = [r for r in rows if norm(r.get("party_id")) == e["code"]]
                    log.info("  %-11s %-18s -> %d exact match(es) (%d row(s) listed)", e["code"], label, len(found[e["code"]][key]), len(rows))
                    if rows and not shot_done:
                        page.screenshot(path=str(out_dir / f"{key}_dropdown.png"))
                        shot_done = True
                page.get_by_placeholder(SEARCH_PLACEHOLDER).first.fill("")
                page.keyboard.press("Escape")             # close without choosing anything
                page.wait_for_timeout(700)
        finally:
            browser.close()
    return {"ipa": used, "found": found}


# ----------------------------------------------------------------------------------------------------------------------------------
# Phase 3: report
# ----------------------------------------------------------------------------------------------------------------------------------
def phase3(plan: list[dict], seen: dict, env: str, report: Path, out_dir: Path) -> int:
    results = []
    for e in plan:
        for key, (label, _) in DROPDOWNS.items():
            j = judge_one(e, key, seen["found"].get(e["code"], {}).get(key, []))
            results.append({"code": e["code"], "dropdown": label, "expected": "listed" if e["expect"][key] else "not listed", **j})
    verdict = overall(results)
    (out_dir / "result.json").write_text(json.dumps({"env": env, "report": report.name, "prealert": seen["ipa"], "verdict": verdict, "results": results,
                                                     "at": datetime.now().isoformat(timespec="seconds")}, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [f"# Party Report check - {verdict}", "", f"- Environment: {env}", f"- Report: {report.name}", f"- Pre-alert used: {seen['ipa']}",
             f"- Run: {datetime.now():%d-%m-%Y %H:%M}", "", "| Org. Code | Dropdown | Expected | Verdict | Detail |", "|---|---|---|---|---|"]
    lines += [f"| {r['code']} | {r['dropdown']} | {r['expected']} | {r['verdict']} | {r['reason']} |" for r in results]
    (out_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n===== Phase 3 - report: {verdict} =====")
    for r in results:
        print(f"  {r['verdict']:<5} {r['code']:<11} {r['dropdown']:<18} {r['reason']}")
    print(f"  Evidence: {out_dir}")
    return 0 if verdict == "PASS" else 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(description="Check a Party Report in the Nexus party dropdowns (read-only, in phases).")
    ap.add_argument("--file", help="the Party Report .xlsx (default: the one in this folder)")
    ap.add_argument("--phase", choices=["1", "2", "3", "all"], default="all", help="1 = plan only (offline); 2 and 3 run the Nexus check; default all")
    ap.add_argument("--ipa", help="a chosen pre-alert, for example IPA/20/2026-27 (default: the first usable one)")
    ap.add_argument("--headed", action="store_true", help="show the browser")
    a, _ = ap.parse_known_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    report = Path(a.file) if a.file else default_report()
    plan = phase1(report)
    if a.phase == "1":
        return 0
    if "--env" not in sys.argv and not os.environ.get("JR_ENV"):
        print("\nWhich environment? Name it with --env uat | prod | prod_lin (nothing was opened).")
        return 2
    sys.path.insert(0, str(JR_DIR))
    import jr_upload_check as p1                          # applies --env / JR_ENV (and removes --env from sys.argv)
    out_dir = ROOT / "knowledge_base" / "india" / "Party report" / "output" / p1.ENV / f"phase2_{datetime.now():%Y%m%d_%H%M%S}"
    try:
        seen = phase2(plan, p1.ENV, a.ipa, not a.headed, out_dir)
    except p1.SessionProblem as exc:
        print(f"\nCould not run: {exc}")
        return 2
    except Exception as exc:
        print(f"\nCould not run: {type(exc).__name__}: {exc}")
        return 2
    return phase3(plan, seen, p1.ENV, report, out_dir)


if __name__ == "__main__":
    sys.exit(main())
