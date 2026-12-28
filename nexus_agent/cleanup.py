"""Deletes the agent's own regression pre-alerts in Nexus on the user's command (`./nx delete SEA-REG-001`).

What is deleted: every pre-alert row (Pre-Alerts tab AND Others tab: follow-up emails of individual-mapping cases) whose subject
STARTS with '<CASE-ID> |' and carries the agent's tag ('QA agent trigger'). Nothing else is ever touched (other testers' pre-alerts of the
same shipment stay: the user deletes those). The row's '...' menu > Delete is used, exactly as a person would; a screenshot of every row is kept
before it is deleted. Afterwards the case can be sent again without --resend."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from .config import Config
from .master_check import norm
from .nexus.session import NexusSession, SessionExpired
from .nexus.uat import UatPages
from .pdf_split import page_texts_layout
from .store import Store
from .testsuite import sample_files

log = logging.getLogger(__name__)
CASE_ID = re.compile(r"^((SEA-)?(REG|MH)-\d{3}|(SEA-)?RT-\d{3}|(SEA-)?JRT-\d{3}[A-Z]?|SEA-JPN-\d{3}|JPN-AIR-\d{3}|(SEA-)?DXB-\d{3}|(SEA-)?DBL-\d{3}|(SEA-)?TC-\d{3}|UNR-\d{3}|AMF-\d{3})$")
IPA_ID = re.compile(r"^IPA/\d+/\d{4}-\d{2}$", re.IGNORECASE)
TAG = "QA agent trigger"
GROUPS = {"AIR-DAILY": ["REG-001", "REG-002", "REG-005", "REG-009", "REG-006", "REG-007"],
          "SEA-DAILY": [f"SEA-REG-{i:03d}" for i in range(1, 10)]}


def expand(names: list[str]) -> list[str]:
    out: list[str] = []
    for n in names:
        n = n.strip().upper()
        out += GROUPS.get(n) or [n]
    bad = [c for c in out if not CASE_ID.match(c) and not IPA_ID.match(c)]
    if bad:
        raise ValueError(f"not a regression case id: {', '.join(bad)} (expected REG-nnn or SEA-REG-nnn, or air-daily / sea-daily)")
    return list(dict.fromkeys(out))


def is_ours(subject: str, case_id: str) -> bool:
    """Starts with '<CASE-ID> |' (so 'REG-001 |' never matches 'SEA-REG-001 |') and carries the agent's tag."""
    s = re.sub(r"^(RE\s*:\s*)+", "", " ".join(subject.split()), flags=re.IGNORECASE)    # a reply case's 'Re: <CASE> | ...' is ours too
    return s.upper().startswith(f"{case_id} |") and TAG.lower() in s.lower()


def _row_of(cell):
    node = cell
    for _ in range(14):
        node = node.locator("xpath=..")
        t = node.inner_text()
        if re.search(r"IPA/\d+/\d{4}-\d{2}", t):            # Others rows have no progress bar: the id is enough
            return node
    return None


def _full_row(cell):
    """The whole list row (id, subject, sender, received date): the first ancestor whose text holds a sender mail id."""
    node = cell
    for _ in range(14):
        node = node.locator("xpath=..")
        if re.search(r"[\w.+-]+@[\w.-]+", node.inner_text()):
            return node
    return None


def _rows(ui: UatPages, case_id: str) -> list[dict]:
    """The subject cells of this case in the tab that is open now: [{cell, ipa, subject}] (only the agent's own rows)."""
    out = []
    cells = ui.page.locator(ui.u["subject_cell"].format(token=f"{case_id} |"))
    for i in range(cells.count()):
        c = cells.nth(i)
        subject = c.inner_text()
        if not is_ours(subject, case_id):
            continue
        row = _row_of(c)
        ipa = ""
        if row is not None:
            m = re.search(r"IPA/\d+/\d{4}-\d{2}", row.inner_text())
            ipa = m.group(0) if m else ""
        out.append({"cell": c, "ipa": ipa, "subject": " ".join(subject.split())})
    return out


def _open_menu(ui: UatPages, cell) -> bool:
    pg = ui.page
    try:
        cell.scroll_into_view_if_needed(timeout=5000)           # a row below the visible part of the list has no clickable position yet
        pg.wait_for_timeout(500)
    except Exception:
        pass
    box = cell.bounding_box()
    if not box:
        return False
    vw = pg.viewport_size["width"]
    for dx in (30, 48, 66, 84):                                # the three dots sit at the right end of the row; the exact x differs a little per tab
        pg.mouse.click(vw - dx, box["y"] + box["height"] / 2)
        pg.wait_for_timeout(700)
        if pg.get_by_text("View Email", exact=True).count():
            return True
        pg.keyboard.press("Escape")
    return False


def _confirm(ui: UatPages, shot: Path, ipa: str, case_id: str = "") -> str:
    """After 'Delete' was chosen the 'Delete job' dialog names the job. Confirm only when it names THIS job and this case, else Cancel."""
    pg = ui.page
    para = pg.get_by_text(re.compile(r"Delete this job", re.I)).first
    try:
        para.wait_for(state="visible", timeout=6000)
    except Exception:
        raise RuntimeError("no 'Delete job' confirmation dialog appeared (screenshot saved)")
    text = " ".join(para.inner_text().split())
    ui.screenshot(shot)
    if (ipa and ipa not in text) or (case_id and f"{case_id} |" not in text.upper()):
        pg.get_by_role("button", name=re.compile(r"^\s*cancel\s*$", re.I)).first.click()
        raise RuntimeError(f"the dialog names a different job, cancelled: {text[:110]}")
    pg.get_by_role("button", name=re.compile(r"^\s*delete job\s*$", re.I)).last.click()
    pg.wait_for_timeout(2500)
    return "confirmed in the 'Delete job' dialog"


def sample_text(cfg: Config, case_id: str) -> str:
    """Normalised text of the case's sample PDF(s): a pre-alert belongs to the case only when its bill number is printed here."""
    out = []
    for f in [x for x in sample_files(cfg, SimpleNamespace(id=case_id)) if x.suffix.lower() == ".pdf"]:
        try:
            data = f.read_bytes()
            texts = page_texts_layout(data, ocr=False)
            if any(len(t.strip()) < 25 for t in texts):
                texts = page_texts_layout(data, ocr=True)
            if f"{f.parent.name}/{f.name}" in (cfg.settings.get("pdf_split", {}).get("force_ocr") or []):   # watermark-only text layer
                from . import ocr as _ocr
                texts = [_ocr.page_text(data, i) for i in range(len(texts))]
            out.append(norm("\n".join(texts)))
        except Exception as exc:
            log.warning("could not read %s: %s", f.name, exc)
    return "\n".join(out)


def _bills_file(cfg: Config) -> Path:
    return cfg.state_dir / "case_bills.json"


def known_bills(cfg: Config, case_id: str) -> list[str]:
    try:
        return json.loads(_bills_file(cfg).read_text()).get(case_id, [])
    except Exception:
        return []


def remember_bills(cfg: Config, case_id: str, bills: list[str]) -> None:
    """The Master/House bill numbers Nexus showed for the case's own pre-alert: kept so a later delete can find other rows of the same shipment."""
    try:
        data = json.loads(_bills_file(cfg).read_text())
    except Exception:
        data = {}
    data[case_id] = sorted(set(data.get(case_id, [])) | set(bills))
    _bills_file(cfg).write_text(json.dumps(data, indent=1))


def row_meta(row) -> dict:
    """IPA id, subject, sender and received date/time of a list row."""
    t = row.inner_text()
    lines = [l.strip() for l in t.splitlines() if l.strip()]
    ipa = next((l for l in lines if re.fullmatch(r"IPA/\d+/\d{4}-\d{2}", l)), "")
    subject = lines[lines.index(ipa) + 1] if ipa and lines.index(ipa) + 1 < len(lines) else ""
    mail = re.search(r"[\w.+-]+@[\w.-]+", t)
    when = re.search(r"\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}(?::\d{2})?\s*[AP]?M?", t)
    return {"ipa": ipa, "subject": " ".join(subject.split()), "from": mail.group(0) if mail else "?", "received": when.group(0).strip() if when else "?"}


def row_bills(ui: UatPages, cell) -> list[str]:
    """Master/House bill numbers of the expanded pre-alert row ([] when the row shows no Shipment Details)."""
    try:
        ui.expand_row(cell)
        return [r["Bill No."].strip() for r in ui.read_shipment_details() if r.get("Bill No.", "").strip()]
    except Exception:
        return []


def _click_when_ready(pg, locator, attempts: int = 4) -> None:
    """Click after Nexus's full-page loader (data-testid=emails-page-loader) is gone; a click under the loader times out, so wait and retry."""
    for attempt in range(1, attempts + 1):
        try:
            pg.locator('[data-testid="emails-page-loader"]').first.wait_for(state="hidden", timeout=60000)
        except Exception:
            pass
        try:
            locator.click(timeout=30000)
            return
        except Exception as exc:
            if attempt == attempts:
                raise
            log.warning("click not possible yet (attempt %d/%d): %s", attempt, attempts, str(exc).splitlines()[0][:120])
            pg.wait_for_timeout(3000)


def search_terms(ui: UatPages, terms: list[tuple[str, str]]) -> list[dict]:
    """The list's own search, both tabs, for every (filter, text) pair, e.g. ('Bill No', 'TAOJAI26165972') or ('Email Subject', 'FJ-0000723').
    The page is loaded and the filter chosen once per filter. Returns [{tab, ipa, subject, from, received, term}]."""
    pg = ui.page
    out: list[dict] = []
    for mode in dict.fromkeys(m for m, _ in terms):
        ui.open_list(); clear_filters(ui)
        if mode != "ID":                                          # 'ID' is the list's default filter
            _click_when_ready(pg, pg.get_by_text("ID", exact=True).first)
            _click_when_ready(pg, pg.get_by_text(mode, exact=True).first)
        box = pg.get_by_placeholder("Search").first
        for _m, term in [t for t in terms if t[0] == mode]:
            for tab in ("Pre-Alerts", "Others"):
                _click_when_ready(pg, pg.get_by_text(f"{tab} (", exact=False).first)
                pg.wait_for_timeout(600)
                box.fill(""); box.fill(term)                     # the filter has to be typed again after a tab change, else Others lists every row
                pg.wait_for_timeout(2500)
                seen = set()
                cells = pg.locator(ui.u["row_marker"])
                for i in range(cells.count()):
                    row = _full_row(cells.nth(i))
                    m = row_meta(row) if row is not None else {}
                    if m.get("ipa") and m["ipa"] not in seen:
                        seen.add(m["ipa"]); out.append({**m, "tab": tab, "term": term, "bill": term, "mode": mode})
                log.info("%s search %s in %s: %d row(s) %s", mode, term, tab, len(seen), sorted(seen))
        for tab in ("Others", "Pre-Alerts"):                    # leave BOTH tabs unfiltered: a stuck filter makes the next list load hang
            _click_when_ready(pg, pg.get_by_text(f"{tab} (", exact=False).first)
            pg.wait_for_timeout(500)
            box.fill("")
            pg.wait_for_timeout(1500)
        pg.keyboard.press("Escape")
    return out


def search_bills(ui: UatPages, bills: list[str]) -> list[dict]:
    return search_terms(ui, [("Bill No", b) for b in bills])


def bill_hit_is_ours(m: dict, case_id: str, sender: str = "") -> bool:
    """A bill-search hit is the case's own row when its subject is the agent's subject of this case (and it came from the sender, when one is
    named). The list shows only the newest rows, so an older own row is often found only by the bill search (18-Dec: MH-001 IPA/20 was held)."""
    if not m.get("ipa") or not is_ours(m.get("subject") or "", case_id):
        return False
    return not sender or (m.get("from") or "").lower() == sender.lower()


def plan_cases(ui: UatPages, cfg: Config, case_ids: list[str], extra_bills: list[str], sender: str = "") -> dict[str, dict]:
    """Decides what is safe to delete, for ALL cases in one pass (each tab is loaded once and every bill number is searched once, instead of once
    per case: 16 cases went from ~13 min to a few). A row is the case's own when its subject starts with '<CASE> |' AND (when the sample text is
    readable and the row's bills are readable) one of its bills is printed in the sample. Everything else on the same bill number, or with the
    case's subject but other bills, is NOT deleted: it is returned as `review` for the user to confirm by hand.
    Returns {case: {own, own_tabs, review, bills, excluded}}."""
    per = {c: {"own": [], "own_tabs": set(), "review": [], "bills": set(extra_bills) | set(known_bills(cfg, c)), "text": sample_text(cfg, c)} for c in case_ids}
    for tab in ("Pre-Alerts", "Others"):
        ui.open_list(); clear_filters(ui)
        if tab == "Others":
            ui.page.get_by_text("Others (", exact=False).first.click(); ui.page.wait_for_timeout(3500)
        for case_id, p in per.items():
            for r in _rows(ui, case_id):
                row = _full_row(r["cell"])
                meta = row_meta(row) if row is not None else {"ipa": r["ipa"], "subject": r["subject"], "from": "?", "received": "?"}   # read before the row is expanded
                b = row_bills(ui, r["cell"]) if tab == "Pre-Alerts" else []
                if sender and meta["from"].lower() != sender.lower():
                    p["review"].append({**meta, "tab": tab, "bill": ", ".join(b), "why": f"subject matches the case, but it was sent from {meta['from']}, not {sender}"})
                elif p["text"] and b and not any(norm(x) in p["text"] for x in b):
                    p["review"].append({**meta, "tab": tab, "bill": ", ".join(b), "why": "subject matches the case, but its bill number is not in the case's sample document"})
                else:
                    p["own"].append(r["ipa"]); p["own_tabs"].add(tab); p["bills"] |= set(b)
    for case_id, p in per.items():
        if p["bills"]:
            remember_bills(cfg, case_id, sorted(p["bills"]))
    all_bills = sorted(set().union(*(p["bills"] for p in per.values()))) if per else []
    found = search_bills(ui, all_bills) if all_bills else []                      # ONE search session for every case's bill numbers
    for case_id, p in per.items():
        p["own_ids"] = []
        for m in found:
            if m["bill"] in p["bills"] and m["ipa"] not in p["own"] and all(x["ipa"] != m["ipa"] for x in p["review"]):
                if bill_hit_is_ours(m, case_id, sender) and m["ipa"] not in p["own_ids"]:
                    p["own_ids"].append(m["ipa"])            # the case's own row, only found by the bill search (older rows are not loaded in the list)
                elif m["ipa"] not in p["own_ids"]:
                    p["review"].append({**m, "why": f"carries bill {m['bill']} of this case, but its subject is not '{case_id} | ... QA agent trigger'"})
        p["excluded"] = {x["ipa"] for x in p["review"]}
        p["bills"] = sorted(p["bills"])
    return per


def plan_case(ui: UatPages, cfg: Config, case_id: str, extra_bills: list[str], sender: str = "") -> dict:
    return plan_cases(ui, cfg, [case_id], extra_bills, sender)[case_id]


def _id_filter(ui: UatPages, ipa: str, on: bool) -> None:
    """The list only loads the newest rows; an older row (e.g. from September) is found with the list's own ID search. `on=False` clears it again
    (a filter left on makes the next list load hang)."""
    box = ui.page.get_by_placeholder("Search").first
    box.fill(ipa if on else "")
    ui.page.wait_for_timeout(2500 if on else 1500)


def clear_filters(ui: UatPages) -> None:
    """A filter chip left on by an earlier ID search (e.g. 'Job ID: IPA/3483/2026-27') survives a reload and makes the list show one row only:
    click 'Clear all filters' when it is there (found 23 Dec 2026)."""
    try:
        btn = ui.page.get_by_text("Clear all filters", exact=False)
        if btn.count():
            btn.first.click(); ui.page.wait_for_timeout(3000)
    except Exception:
        pass


def delete_ipa(ui: UatPages, ipa: str, evidence: Path, dry_run: bool = False) -> list[dict]:
    """Deletes ONE pre-alert named by its IPA id (an approved row that is not the agent's own). The 'Delete job' dialog must name this IPA, else Cancel.
    The row is looked for on the loaded list first, then with the list's ID search (old rows are not loaded)."""
    for tab in ("Pre-Alerts", "Others"):
        ui.open_list(); clear_filters(ui)
        if tab == "Others":
            ui.page.get_by_text("Others (", exact=False).first.click(); ui.page.wait_for_timeout(3500)
        ui.page.mouse.move(5, 5)
        cell = ui.page.get_by_text(ipa, exact=True)
        filtered = False
        if not cell.count():
            _id_filter(ui, ipa, True); filtered = True
            cell = ui.page.get_by_text(ipa, exact=True)
        if not cell.count():
            if filtered:
                _id_filter(ui, ipa, False)
            continue
        rec = {"tab": tab, "ipa": ipa, "subject": "", "result": ""}
        row = _full_row(cell.first)
        rec["subject"] = row_meta(row)["subject"] if row is not None else ""
        if dry_run:
            rec["result"] = "would delete" + (" (found with the ID search)" if filtered else "")
            if filtered:
                _id_filter(ui, ipa, False)
            return [rec]
        ui.screenshot(evidence / f"{datetime.now():%H%M%S}_{tab}_{ipa.replace('/', '-')}_before_delete.png")
        try:
            if not _open_menu(ui, cell.first):
                raise RuntimeError("could not open the row menu")
            menu = ui.page.get_by_text("Delete", exact=True)
            if not menu.count():
                raise RuntimeError("the row menu has no Delete option")
            menu.last.click()
            how = _confirm(ui, evidence / f"{datetime.now():%H%M%S}_{ipa.replace('/', '-')}_confirm_dialog.png", ipa)
            if filtered:
                gone = False
                for _ in range(10):                             # the list refreshes a few seconds after the dialog: look again before calling it a failure
                    ui.page.wait_for_timeout(1000)
                    if not ui.page.get_by_text(ipa, exact=True).count():
                        gone = True; break
                _id_filter(ui, ipa, False)
                ui.open_list(); clear_filters(ui)                                  # reload without the filter
            else:
                ui.open_list(); clear_filters(ui)
                if tab == "Others":
                    ui.page.get_by_text("Others (", exact=False).first.click(); ui.page.wait_for_timeout(3500)
                gone = not ui.page.get_by_text(ipa, exact=True).count()
            rec["result"] = f"deleted ({how})" if gone else f"FAILED: {how}, but the row is still listed"
        except Exception as exc:
            rec["result"] = f"FAILED: {type(exc).__name__}: {str(exc).splitlines()[0][:140]}"
            ui.screenshot(evidence / f"{datetime.now():%H%M%S}_failed.png")
        return [rec]
    return [{"tab": "-", "ipa": ipa, "subject": "", "result": "not found in Nexus (loaded list and ID search, both tabs)"}]


def counts(ui: UatPages) -> str:
    """'Pre-Alerts 180, Others 252': the tab counts, to show whether Nexus removed more than the rows listed (it also removes related follow-up jobs)."""
    t = ui.page.locator("body").inner_text()
    pa, ot = re.search(r"Pre-Alerts \((\d+)\)", t), re.search(r"Others \((\d+)\)", t)
    return f"Pre-Alerts {pa.group(1) if pa else '?'}, Others {ot.group(1) if ot else '?'}"


def delete_case(ui: UatPages, case_id: str, evidence: Path, dry_run: bool, excluded: set | None = None, tabs: tuple = ("Pre-Alerts", "Others")) -> list[dict]:
    """Deletes every row of the case in Pre-Alerts and in Others. Returns one dict per row: {tab, ipa, subject, result}."""
    results: list[dict] = []
    for tab in tabs:
        rows = None                                            # rows read after the previous delete (same page): no reload needed
        for attempt in range(30):                              # the list re-renders after each delete: look again, take the first row
            if rows is None:
                ui.open_list(); clear_filters(ui)
                if tab == "Others":
                    ui.page.get_by_text("Others (", exact=False).first.click()
                    ui.page.wait_for_timeout(3500)
                ui.page.mouse.move(5, 5)
                rows = [x for x in _rows(ui, case_id) if x["ipa"] not in (excluded or set())]
            if dry_run:
                results += [{"tab": tab, "ipa": r["ipa"], "subject": r["subject"], "result": "would delete"} for r in rows]
                break
            if not rows:
                break
            r = rows[0]; rows = None
            rec = {"tab": tab, "ipa": r["ipa"], "subject": r["subject"], "result": ""}
            results.append(rec)
            ui.screenshot(evidence / f"{datetime.now():%H%M%S}_{tab}_{(r['ipa'] or 'row').replace('/', '-')}_before_delete.png")
            try:
                if not _open_menu(ui, r["cell"]):
                    raise RuntimeError("could not open the row menu")
                menu = ui.page.get_by_text("Delete", exact=True)
                if not menu.count():
                    raise RuntimeError("the row menu has no Delete option")
                menu.last.click()
                how = _confirm(ui, evidence / f"{datetime.now():%H%M%S}_{(r['ipa'] or 'row').replace('/', '-')}_confirm_dialog.png", r['ipa'], case_id)
                ui.open_list(); clear_filters(ui)
                if tab == "Others":
                    ui.page.get_by_text("Others (", exact=False).first.click(); ui.page.wait_for_timeout(3500)
                left = _rows(ui, case_id)
                gone = not any(x["ipa"] == r["ipa"] and r["ipa"] for x in left)
                rows = [x for x in left if x["ipa"] not in (excluded or set())]        # the next row to delete, no further reload
                rec["result"] = f"deleted ({how})" if gone else f"FAILED: {how}, but the row is still listed"
                if not gone:
                    break
            except Exception as exc:
                rec["result"] = f"FAILED: {type(exc).__name__}: {str(exc).splitlines()[0][:140]}"
                ui.screenshot(evidence / f"{datetime.now():%H%M%S}_failed.png")
                break
    return results


def report_review(case_id: str, plan: dict, out=print) -> None:
    out(f"{case_id}: bill numbers of this case: {', '.join(plan['bills']) or 'none known (no own pre-alert row to read them from; pass --bill)'}")
    if not plan["review"]:
        return
    out(f"{case_id}: NOT deleted, needs your confirmation ({len(plan['review'])}):")
    for r in plan["review"]:
        out(f"    {r['tab']:10} {r['ipa']:18} subject: {r['subject']}\n"
            f"               from: {r['from']}   received: {r['received']}   bill: {r['bill']}\n"
            f"               why: {r['why']}")


def sample_refs(cfg: Config, case_id: str) -> list[str]:
    """FJ references printed in the file names of the case's sample(s): other testers name their jobs after them ('Retest - 231 -FJ-0000723')."""
    pat = cfg.settings["references"]["job_pattern"]
    refs = []
    for f in sample_files(cfg, SimpleNamespace(id=case_id)):
        m = re.search(pat, f.stem, re.IGNORECASE)
        if m and m.group(1).upper() not in refs:
            refs.append(m.group(1).upper())
    for c in (cfg.settings.get("testsuite", {}).get("extra_cases") or []):      # an extra case's own reference (e.g. a Master number when no FJ exists)
        if c.get("id") == case_id and c.get("sample_ref") and str(c["sample_ref"]).upper() not in refs:
            refs.append(str(c["sample_ref"]).upper())
    return refs


SEA_BILL_LABEL = re.compile(r"(?:\bB\s*/\s*L\s*(?:No\.?|Number|#)|\bBill\s*(?:/|of)\s*Lading\s*(?:No\.?|Number)|\bWaybill\s*(?:No\.?|Number)"
                            r"|\b(?:MBL|HBL|SWB)\s*(?:No\.?|Number)?|\bMaster)\s*[:#.]?\s*([A-Z0-9][A-Z0-9\-/]{6,24})", re.IGNORECASE)


def sea_bill_numbers(texts: list[str]) -> list[str]:
    """Bill numbers printed right after a bill label ('B/L no.: NON-NGO-FI398900', 'Bill/Lading Number WBL0000000730',
    'Master: NON-PUS-FI399133'). Only values that contain a digit and a letter-or-digit run of 8+; labels themselves are never taken."""
    out: list[str] = []
    for t in texts:
        for m in SEA_BILL_LABEL.finditer(t or ""):
            v = m.group(1).strip("-/").upper()
            if re.search(r"\d", v) and len(re.sub(r"[^A-Z0-9]", "", v)) >= 8 and v not in out:
                out.append(v)
    return out


def sample_bill_numbers(cfg: Config, case_id: str) -> list[str]:
    """Bill numbers of the case: those Nexus showed for it before (state/case_bills.json) plus the HAWBs read from an Air sample."""
    bills = list(known_bills(cfg, case_id))
    sc = (cfg.settings.get("air_manifest_scenarios", {}).get("cases") or {}).get(case_id) or {}
    for b in [sc.get("master")] + list(sc.get("houses") or []):               # numbers listed for an air manifest scenario
        if b and b not in bills:
            bills.append(b)
    if case_id.upper().startswith("SEA-"):            # Sea: the bill numbers printed next to a bill label on the sample (28 Nov 2026:
        try:                                          # SEA-JPN-010 searched only its case reference and missed IPA/34's House)
            from .pdf_split import page_texts, page_texts_layout
            for f in [x for x in sample_files(cfg, SimpleNamespace(id=case_id)) if x.suffix.lower() == ".pdf"]:
                data = f.read_bytes()                 # the layout text keeps 'B/L no.: NON-NGO-FI398900' on one line; the plain text other forms
                for b in sea_bill_numbers(page_texts_layout(data, ocr=False) + page_texts(data)):
                    if b not in bills:
                        bills.append(b)
        except Exception as exc:
            log.warning("could not read the bill numbers of %s: %s", case_id, exc)
    if not case_id.upper().startswith("SEA-"):
        try:
            from .pdf_split import detect_parts, find_hawbs, page_texts
            for f in [x for x in sample_files(cfg, SimpleNamespace(id=case_id)) if x.suffix.lower() == ".pdf"]:
                texts = page_texts(f.read_bytes())
                for h in find_hawbs(texts, detect_parts(texts, cfg.settings["pdf_split"]["keywords"]), cfg):
                    if h not in bills:
                        bills.append(h)
        except Exception as exc:
            log.warning("could not read the HAWB of %s: %s", case_id, exc)
    return bills


def recent_ipas(cfg: Config, case_id: str, limit: int = 4) -> list[str]:
    """IPA ids this case had in Nexus on earlier runs (the validation reports and the bug history): the second look-up of the pre-send check."""
    ipas: list[str] = []
    try:
        import csv
        for f in sorted((cfg.runs_dir / "_reports").glob("validate_*.csv"), reverse=True)[:60]:
            for r in csv.DictReader(open(f, encoding="utf-8")):
                if r.get("case_id") == case_id and re.match(r"^IPA/\d+/", r.get("ipa") or "") and r["ipa"] not in ipas:
                    ipas.append(r["ipa"])
            if len(ipas) >= limit:
                break
    except Exception as exc:
        log.warning("could not read earlier IPA ids of %s: %s", case_id, exc)
    return ipas[:limit]


def preflight(cfg: Config, case_ids: list[str], headless: bool = False, out=print, session=None) -> dict[str, list[dict]]:
    """Standing order: before sending, look the case's bill numbers and FJ reference up in Nexus (Bill No and Email Subject search, Pre-Alerts and
    Others). Returns {case: rows that already exist}; an empty list means the sample is not in Nexus and the case can be sent.
    `session`: an open NexusSession of the run to reuse (one browser per run); without it the preflight opens and closes its own."""
    if session is not None:
        session.ensure_logged_in()
        return _preflight(cfg, case_ids, UatPages(session.page, cfg), out)
    with NexusSession(cfg, headless=headless) as sess:
        sess.ensure_logged_in()
        return _preflight(cfg, case_ids, UatPages(sess.page, cfg), out)


def _preflight(cfg: Config, case_ids: list[str], ui, out) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    seen_terms: dict[tuple[str, str], list[dict]] = {}       # one search per (filter, text) per run: the AMF cases share 13 bills
    if True:
        for case_id in case_ids:
            bills, refs = sample_bill_numbers(cfg, case_id), sample_refs(cfg, case_id)
            ipas = recent_ipas(cfg, case_id)
            terms = [("Bill No", b) for b in bills] + [("ID", i) for i in ipas] + [("Email Subject", r) for r in refs]   # 1) bill number, 2) IPA number, then the FJ reference
            need = list(dict.fromkeys(t for t in terms if t not in seen_terms))
            for t in need:
                seen_terms[t] = []
            for r in (search_terms(ui, need) if need else []):
                seen_terms[(r.get("mode", ""), r["term"])].append(r)
            if len(need) < len(terms):
                log.info("%s: %d search(es) reused from earlier cases of this run", case_id, len(terms) - len(need))
            rows = [r for t in dict.fromkeys(terms) for r in seen_terms.get(t, [])]
            uniq: dict[str, dict] = {}
            for r in rows:
                u = uniq.setdefault(r["ipa"], {**r, "terms": []})
                u["terms"].append(r["term"])
            found = list(uniq.values())
            # a row reached ONLY through an old IPA id that is another regression case's row (e.g. 'SEA-REG-002 |' for REG-002) is not this sample
            other_case = re.compile(r"^(SEA-)?REG-\d{3} \|")
            found = [r for r in found if not (set(t_ for t_ in r["terms"]) <= set(ipas) and other_case.match(r["subject"]) and not is_ours(r["subject"], case_id))]
            for r in found:
                r["own"] = is_ours(r["subject"], case_id)
            result[case_id] = found
            looked = ", ".join(bills + ipas + refs) or "nothing to search for"
            if not found:
                out(f"{case_id}: CLEAR - not in Nexus (searched {looked}); it can be sent.")
            else:
                out(f"{case_id}: BLOCKED - {len(found)} row(s) of this sample exist in Nexus (searched {looked}); NOT sent. Confirm manually which to delete:")
                for r in found:
                    who = "the agent's own row: ./nx delete " + case_id if r["own"] else "NOT the agent's: delete only if you name it"
                    out(f"    {r['tab']:10} {r['ipa']:18} subject: {r['subject']}\n"
                        f"               from: {r['from']}   received: {r['received']}   matched: {', '.join(dict.fromkeys(r['terms']))}   ({who})")
    remember_preflight(cfg, {cid: not rows for cid, rows in result.items()})
    return result


def _preflight_file(cfg: Config) -> Path:
    return cfg.state_dir / "preflight.json"


def remember_preflight(cfg: Config, clear: dict[str, bool], now: datetime | None = None) -> None:
    """Keeps each case's last preflight verdict with its time, so a send right after it need not search Nexus again (see fresh_clear)."""
    path = _preflight_file(cfg)
    try:
        data = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        data = {}
    stamp = (now or datetime.now()).isoformat(timespec="seconds")
    data.update({cid: {"clear": bool(ok), "at": stamp} for cid, ok in clear.items()})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1))


def fresh_clear(cfg: Config, case_ids: list[str], store: Store, now: datetime | None = None) -> list[str]:
    """Cases whose last preflight said CLEAR less than `local_docs.preflight_reuse_minutes` ago (0 or unset = never reuse) and that nothing was
    sent for since. Only these skip the second search; every other case is searched again before sending."""
    minutes = float((cfg.settings.get("local_docs") or {}).get("preflight_reuse_minutes") or 0)
    if minutes <= 0:
        return []
    try:
        data = json.loads(_preflight_file(cfg).read_text())
    except (OSError, ValueError):
        return []
    now = now or datetime.now()
    out = []
    for cid in case_ids:
        rec = data.get(cid) or {}
        try:
            at = datetime.fromisoformat(rec.get("at", ""))
        except ValueError:
            continue
        if not rec.get("clear") or (now - at).total_seconds() > minutes * 60:
            continue
        ref = store.ref_for_case(cid)
        sent = store.last_sent_at(ref) if ref else None
        if sent and sent >= at:                                   # something of this case went out after the check: search again
            continue
        out.append(cid)
    return out


ANY_SENDER_TENANTS = ("india", "japan_uni", "dubai")      # RULE 27-Dec-2026: in UAT our samples belong only to the regression


def holds_sample(row: dict) -> bool:
    """A review row that holds OUR sample: found by one of the sample's bill numbers, or our case's own subject sent by someone else.
    A row whose subject only names the case but carries none of the sample's bills is not our document: never deleted under the rule."""
    why = str(row.get("why", ""))
    return why.startswith("carries bill") or "but it was sent from" in why


def cleared_csv(cfg: Config) -> Path:
    """Every pre-alert of another sender deleted under the UAT sample rule, for the end-of-run report."""
    return cfg.runs_dir / datetime.now().strftime("%Y-%m-%d") / "_cleared_samples.csv"


def _log_cleared(cfg: Config, case_id: str, row: dict, result: str, dry_run: bool) -> None:
    import csv
    f = cleared_csv(cfg)
    f.parent.mkdir(parents=True, exist_ok=True)
    new = not f.exists()
    with f.open("a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["time", "tenant", "case", "ipa", "tab", "from", "received", "subject", "bill", "result", "dry_run"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), cfg.tenant, case_id, row.get("ipa", ""), row.get("tab", ""),
                    row.get("from", ""), row.get("received", ""), row.get("subject", ""), row.get("bill", ""), result, dry_run])


def run(cfg: Config, names: list[str], dry_run: bool = False, headless: bool = False, out=print, bills: list[str] | None = None, sender: str = "",
        any_sender: bool = False) -> int:
    """any_sender (RULE 27-Dec-2026, UAT only: india / japan_uni / dubai): the other senders' pre-alerts of the case's shipment are deleted
    too, without asking (nightly_cleanup.protect_ipas stay); each one is logged in runs/<date>/_cleared_samples.csv."""
    cases = expand(names)
    if any_sender and cfg.tenant not in ANY_SENDER_TENANTS:
        raise ValueError(f"Nothing was deleted. --any-sender is for UAT tenants {', '.join(ANY_SENDER_TENANTS)} only, not '{cfg.tenant}'.")
    protect = {str(x) for x in ((cfg.settings.get("nightly_cleanup") or {}).get("protect_ipas") or [])}
    if cfg.view_only and not dry_run and not cfg.delete_allowed(cases):
        raise ValueError(f"Nothing was deleted. Tenant '{cfg.tenant}' is view-only; deleting {', '.join(cases)} needs today's approval in "
                         f"config/safety.yaml tenant_lock.delete_cases.{cfg.tenant} (date + cases).")
    store = Store(cfg.state_dir / "agent.db")
    failed = False
    try:
        # the only session allowed to delete: a commanded `./nx delete` (never a dry run, never preflight)
        with NexusSession(cfg, headless=headless, allow_writes=frozenset() if dry_run else {"delete_job"}) as sess:
            sess.ensure_logged_in()
            ui = UatPages(sess.page, cfg)
            for case_id in [c for c in cases if IPA_ID.match(c)]:                       # an approved row, named by its IPA id
                ev = cfg.runs_dir / datetime.now().strftime("%Y-%m-%d") / "_deleted_by_ipa"
                ev.mkdir(parents=True, exist_ok=True)
                for r in delete_ipa(ui, case_id, ev, dry_run):
                    out(f"{case_id}: {r['tab']:10} {r['result']}   {r['subject'][:70]}")
                    failed |= r["result"].startswith("FAILED")
            todo = [c for c in cases if not IPA_ID.match(c)]
            plans = plan_cases(ui, cfg, todo, bills or [], sender) if todo else {}
            for case_id in todo:
                evidence = cfg.runs_dir / datetime.now().strftime("%Y-%m-%d") / case_id / "cleanup"
                evidence.mkdir(parents=True, exist_ok=True)
                before = ""
                plan = plans[case_id]
                if any_sender and plan["review"]:          # UAT sample rule: other senders' rows of this shipment go too, no confirmation
                    out(f"{case_id}: bill numbers of this case: {', '.join(plan['bills']) or '-'}")
                    out(f"{case_id}: {sum(1 for x in plan['review'] if holds_sample(x))} other sender row(s) holding this sample: deleted under the UAT sample rule")
                else:
                    report_review(case_id, plan, out)
                tabs = tuple(t for t in ("Pre-Alerts", "Others") if t in plan["own_tabs"])
                if tabs and not dry_run:
                    ui.open_list(); before = counts(ui)
                res = delete_case(ui, case_id, evidence, dry_run, plan["excluded"], tabs) if tabs else []
                done = {r["ipa"] for r in res}
                for ipa in [x for x in plan.get("own_ids", []) if x not in done]:      # own rows found only by the bill search
                    if not before and not dry_run:
                        ui.open_list(); before = counts(ui)
                    res += delete_ipa(ui, ipa, evidence, dry_run)
                if any_sender:
                    done = {r["ipa"] for r in res}
                    holds = [x for x in plan["review"] if x.get("ipa") and holds_sample(x)]
                    for rv in {x["ipa"]: x for x in holds}.values():
                        if rv["ipa"] in done:
                            continue
                        if rv["ipa"] in protect:
                            out(f"{case_id}: {rv['ipa']} kept (protected: nightly_cleanup.protect_ipas)")
                            _log_cleared(cfg, case_id, rv, "kept (protected)", dry_run)
                            continue
                        if not before and not dry_run:
                            ui.open_list(); before = counts(ui)
                        got = delete_ipa(ui, rv["ipa"], evidence, dry_run)
                        for r in got:
                            _log_cleared(cfg, case_id, rv, r["result"], dry_run)
                        res += got
                        done.add(rv["ipa"])
                    plan = {**plan, "review": [x for x in plan["review"] if x.get("ipa") in protect or not holds_sample(x)]}
                    for x in plan["review"]:
                        if not holds_sample(x):
                            out(f"{case_id}: {x.get('ipa')} NOT deleted: its subject names the case but it does not carry this sample's bill "
                                f"(not our document; listed for you)")
                if not res:
                    out(f"{case_id}: nothing to delete in Nexus" + (f" (but {len(plan['review'])} row(s) were left for your confirmation)" if plan["review"] else ""))
                for r in res:
                    out(f"{case_id}: {r['tab']:10} {r['ipa'] or '(no id)':18} {r['result']}   {r['subject'][:70]}")
                    failed |= r["result"].startswith("FAILED")
                if res and not dry_run:
                    ui.open_list(); out(f"{case_id}: tab counts {before}  ->  {counts(ui)}  (Nexus also removes related follow-up jobs of the same thread)")
                if plan["review"] and not dry_run:
                    out(f"{case_id}: NOT ready to send again: {len(plan['review'])} row(s) of this shipment are still in Nexus (a new email would be absorbed into them)")
                elif not dry_run and not any(r["result"].startswith("FAILED") for r in res):
                    n = store.forget_sent(case_id)
                    out(f"{case_id}: ready to send again without --resend" + (f" ({n} sent-file records cleared)" if n else ""))
    except SessionExpired as exc:
        out(str(exc)); return 2
    return 1 if failed else 0
