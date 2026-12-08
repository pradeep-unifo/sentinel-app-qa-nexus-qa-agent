"""XML validation, phase 1: capture the XML Nexus pushed to CargoWise, straight from the job list (view-only).

The required approach (user, 01-12-2026): after a job is pushed, hover the row's Push icon to open its push history and click
'Pushed Job XML' and 'Pushed Doc XML'. Each button copies the exact XML Nexus sent to CargoWise. The XML is stored as text
files for validation and comparison (./nx validate-xml).

The agent never pushes here. Hovering and the copy buttons only read what was already sent. The text is taken from what Nexus
hands to the clipboard on the click (a hook on navigator.clipboard), so a stale clipboard can never be saved as the job's XML.
Files: runs/<tenant>/<date>/<CASE>/xml/<IPA>_<Master|House>_<bill>_<job|doc>.txt + push_history.log + a screenshot per row."""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

log = logging.getLogger(__name__)

HOOK = """() => { if (window.__xmlcap) return; window.__xmlcap = []; const C = navigator.clipboard;
  if (C && C.writeText) { const o = C.writeText.bind(C); C.writeText = (t) => { window.__xmlcap.push(String(t)); return o(t).catch(() => {}); }; }
  if (C && C.write) { const ow = C.write.bind(C); C.write = async (items) => { for (const it of items) for (const ty of it.types) {
      window.__xmlcap.push(await (await it.getType(ty)).text()); } return ow(items).catch(() => {}); }; }
  document.addEventListener('copy', () => { const s = String(window.getSelection()); if (s) window.__xmlcap.push(s); }, true); }"""

BUTTONS = (("Pushed Job XML", "job"), ("Pushed Doc XML", "doc"))


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s or "").strip("-") or "x"


def _row_push_button(page, record_type: str, index: int):
    """The Push button (aria-label starting 'Push ') on the index-th row of that record type in the expanded Shipment Details."""
    rows = [b for b in page.get_by_text(record_type, exact=True).all() if (bb := b.bounding_box()) and bb["x"] < 200]
    if index >= len(rows):
        return None
    ry = rows[index].bounding_box()["y"]
    sel = "button[aria-label^='Push '], button[aria-label*='no further push']"      # an approved (locked) leg keeps its history on the disabled button
    cands = [b for b in page.locator(sel).all() if (bb := b.bounding_box()) and abs(bb["y"] - ry) < 22]
    return cands[0] if cands else None


def _history(page) -> str:
    return page.evaluate("""() => [...document.querySelectorAll('[role=dialog],[data-radix-popper-content-wrapper]')]
        .filter(d => d.getBoundingClientRect().width > 0).map(d => d.innerText.trim()).join('\\n---\\n')""")


def capture_case(ui, token: str, out_dir: Path) -> list[dict]:
    """For the case's newest pre-alert: every Master / House row with a push history gets its Job and Doc XML saved.
    Returns one dict per row: {record, bill, pushed, files: {job|doc: path}, history}."""
    page = ui.page
    cell, info = ui.wait_for_case(token, 60, 10, need_progress=False)
    if cell is None:
        return [{"record": "-", "bill": "", "pushed": False, "files": {}, "history": f"no pre-alert found for {token}"}]
    ipa = _safe(info.get("ipa", ""))
    ui.expand_row(cell)
    page.wait_for_timeout(2500)
    try:
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=ui.cfg.base_url)
    except Exception:
        pass
    page.evaluate(HOOK)
    details = ui.read_shipment_details()
    out_dir.mkdir(parents=True, exist_ok=True)
    results, seen = [], {}
    for d in details:
        rec = d.get("Record Type", "") or "Row"
        idx = seen.get(rec, 0); seen[rec] = idx + 1
        bill = d.get("Bill No.", "")
        res = {"record": rec, "bill": bill, "job_number": d.get("Job Number", ""), "status": d.get("Status", ""), "pushed": False, "files": {}, "history": ""}
        btn = _row_push_button(page, rec, idx)
        if btn is None:
            res["history"] = "no Push button on this row"
            results.append(res); continue
        btn.hover(); page.wait_for_timeout(1500)
        res["history"] = _history(page)
        when = re.search(r"(\d{2})-(\d{2})-(\d{4}) (\d{2}):(\d{2}):(\d{2}) ([AP]M)", res["history"])
        stamp = ""
        if when:
            d, m, y, hh, mm, ss, ap = when.groups(); h = int(hh) % 12 + (12 if ap == "PM" else 0)
            stamp = f"_pushed-{h:02d}{mm}{ss}"
        stem = f"{ipa}_{rec}{'' if idx == 0 else idx + 1}_{_safe(bill)}{stamp}"
        ui.screenshot(out_dir / f"{stem}_push_history.png")
        if re.search(r"No pushes yet|Not pushed yet", res["history"], re.I):
            results.append(res); continue
        for name, kind in BUTTONS:
            btn.hover(); page.wait_for_timeout(1200)
            b = page.get_by_role("button", name=name)
            if not b.count():
                continue
            if not b.last.is_enabled():
                res.setdefault("disabled", []).append(name)
                log.warning("%s %s: '%s' is disabled (nothing pushed for it)", ipa, rec, name)
                continue
            n0 = page.evaluate("window.__xmlcap.length")
            b.last.click(); page.wait_for_timeout(1500)
            xs = [c for c in page.evaluate(f"window.__xmlcap.slice({n0})") if c.lstrip().startswith("<")]
            if xs:
                f = out_dir / f"{stem}_{kind}.txt"
                f.write_text(xs[-1], encoding="utf-8")
                res["files"][kind] = f
                res["pushed"] = True
            else:
                log.warning("%s %s: '%s' gave no XML", ipa, rec, name)
        (out_dir / f"{stem}_push_history.log").write_text(res["history"], encoding="utf-8")
        page.mouse.move(5, 5); page.wait_for_timeout(400)
        results.append(res)
    return results


def run(cfg, cases: list[str], headless: bool = False) -> dict[str, tuple[Path, list[dict]]]:
    from .nexus.session import NexusSession
    from .nexus.uat import UatPages
    out: dict[str, tuple[Path, list[dict]]] = {}
    with NexusSession(cfg, headless=headless) as s:
        s.ensure_logged_in()
        ui = UatPages(s.page, cfg)
        s.page.set_default_timeout(15000)
        for case in cases:
            token = f"{case} |"
            xdir = ui.case_evidence_dir(token) / "xml"
            out[case] = (xdir, capture_case(ui, token, xdir))
    return out


def format_results(case: str, xdir: Path, rows: list[dict]) -> str:
    lines = [f"{case}  ({xdir})"]
    for r in rows:
        files = ", ".join(f"{k}: {p.name}" for k, p in r["files"].items()) or "no XML captured"
        if r.get("disabled"):
            files += f" | disabled: {', '.join(r['disabled'])}"
        first = (r["history"].splitlines() or ["-"])
        lines.append(f"  {r['record']:7} {r['bill'] or '-':18} {('pushed' if r['pushed'] else 'not pushed'):10} {files}")
        lines.append(f"          history: {' / '.join(x for x in first[:6] if x.strip())[:200]}")
    return "\n".join(lines)
