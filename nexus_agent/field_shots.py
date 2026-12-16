"""Field-specific evidence captured in the run itself (standing order, 27 Nov 2026: "always capture in the run itself").

After the false-alarm guard, every row still FAIL / REVIEW gets its own screenshot while the viewer is open on that panel: the field is
scrolled into view and outlined in red, with the source document beside it. The path is stored in the row (`shot`) and becomes the bug
candidate's evidence, so a later visit to Nexus is not needed to show the failing field next to the bill's box.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)
MAX_SHOTS = 15                      # per panel: a page full of FAILs is a checker / layout problem, not 50 screenshots

_JS = """([label, section, color, keep]) => {
  const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const want = norm(label);
  let stem = norm(section).split(' ')[0].replace(/s$/, '');
  if (stem.length < 4) stem = '';
  const leaves = [...document.querySelectorAll('legend, label, span, div, p, h3, h4')].filter(e => e.children.length === 0);
  const same = leaves.filter(e => norm(e.textContent) === want);
  if (!same.length) return null;
  // the section's own box first ('Consignee' -> heading 'Consignee Name And Address'), then the first field of that label after it.
  // A numbered section ('Segment 2') needs the heading with that number ('Segments 2'), not the first 'Segments 1' (Sl 55, 14-Dec).
  const num = (norm(section).match(/[0-9]+/) || [])[0];
  const heads = stem ? leaves.filter(e => { const t = norm(e.textContent); return t.length < 45 && t !== want && t.replace(/'/g, '').startsWith(stem); }) : [];
  const head = (num && heads.find(e => norm(e.textContent).endsWith(' ' + num))) || heads[0] || null;
  const el = (head && same.find(e => head.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING)) || same[0];
  let box = el, f = null;
  for (let k = 0; k < 6 && box && !f; k++) { box = box.parentElement; f = box && box.querySelector('select, input, textarea'); }
  const target = f || el;
  target.scrollIntoView({block: 'center'});
  if (!keep) document.querySelectorAll('[data-qa-shot]').forEach(x => { x.style.outline = ''; x.removeAttribute('data-qa-shot'); });
  target.setAttribute('data-qa-shot', '1'); target.style.outline = '3px solid ' + (color || '#e11d48');
  return true;
}"""
_CLEAR = "() => document.querySelectorAll('[data-qa-shot]').forEach(x => { x.style.outline = ''; x.removeAttribute('data-qa-shot'); })"


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:60]


GREEN = "#16a34a"


def capture(ui, rows: list[dict], folder: Path, prefix: str, cfg=None) -> int:
    """Screenshots each FAIL / REVIEW row's field on the open panel, outlined red. With cfg: also the PASS fields of bugs that wait
    for QA re-test (settings retest_watch), outlined green, one picture per section. Returns how many were captured. Never raises."""
    n = capture_retest(ui, rows, folder, prefix, cfg) if cfg is not None else 0
    for r in rows:
        if r.get("result") not in ("FAIL", "REVIEW") or n >= MAX_SHOTS:
            continue
        label = (r.get("label") or str(r.get("field", "")).split("·")[-1]).strip()
        if not label or label.startswith("("):
            continue
        try:
            if not ui.page.evaluate(_JS, [label, r.get("section", "")]):
                continue
            ui.page.wait_for_timeout(500)
            path = folder / f"{prefix}_field_{_safe(r.get('section', ''))}_{_safe(label)}.png"
            ui.screenshot(path)
            r["shot"] = str(path)
            n += 1
        except Exception as exc:                    # evidence must never break a check
            log.warning("field screenshot of %s failed: %s", label, str(exc).splitlines()[0][:120])
    try:
        ui.page.evaluate(_CLEAR)
    except Exception:
        pass
    return n


def capture_retest(ui, rows: list[dict], folder: Path, prefix: str, cfg) -> int:
    """Re-test evidence: the watched PASS fields of one section outlined GREEN together, one screenshot per section. The row gets
    `retest_shot` and `retest_bug`; a line is added to <folder>/retest_evidence.json for the run report. Never raises."""
    try:
        from . import retest_watch as W
        entries = W.active(cfg)
        if not entries:
            return 0
        groups: dict[str, list[tuple[dict, str]]] = {}
        for r in rows:
            if r.get("result") != "PASS":
                continue
            bug = W.match(entries, folder.name, prefix, r)
            if bug:
                groups.setdefault(r.get("section", ""), []).append((r, bug))
    except Exception as exc:
        log.warning("re-test watch skipped: %s", str(exc).splitlines()[0][:120])
        return 0
    n = 0
    for section, items in groups.items():
        try:
            ui.page.evaluate(_CLEAR)
            hit = [r for r, _ in items
                   if (r.get("label") or str(r.get("field", "")).split("·")[-1]).strip()
                   and ui.page.evaluate(_JS, [(r.get("label") or str(r.get("field", "")).split("·")[-1]).strip(), section, GREEN, True])]
            if not hit:
                continue
            ui.page.wait_for_timeout(500)
            bug = items[0][1]
            path = folder / f"{prefix}_retest_{_safe(bug)}_{_safe(section)}.png"
            ui.screenshot(path)
            for r, b in items:
                r["retest_shot"], r["retest_bug"] = str(path), b
            _note(folder, {"bug": bug, "check": prefix, "section": section, "shot": str(path),
                           "fields": [{"field": r.get("field", ""), "document": r.get("expected_from_document", r.get("doc", "")),
                                       "nexus": r.get("shown_in_nexus", r.get("nexus", ""))} for r, _ in items]})
            log.info("RE-TEST EVIDENCE %s: %s %s, %d field(s) PASS, outlined green -> %s", bug, prefix, section, len(hit), path.name)
            n += 1
        except Exception as exc:
            log.warning("re-test screenshot of %s failed: %s", section, str(exc).splitlines()[0][:120])
    try:
        ui.page.evaluate(_CLEAR)
    except Exception:
        pass
    return n


def _note(folder: Path, item: dict) -> None:
    import json
    from datetime import datetime
    f = folder / "retest_evidence.json"
    try:
        data = json.loads(f.read_text()) if f.exists() else []
    except Exception:
        data = []
    item["time"] = datetime.now().isoformat(timespec="seconds")
    data = [x for x in data if (x.get("bug"), x.get("check"), x.get("section")) != (item["bug"], item["check"], item["section"])] + [item]
    folder.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=1))
