"""Quick check of the MAWB / HAWB / MBL / HBL number standardisation (see checks/docnumber.py) on pre-alerts already in Nexus.

Per job (one browser per job, jobs run in parallel): reads the bill number of every Master and House from the viewer, then
  1. FORMAT  : the stored number is already in standard form (standardising it changes nothing),
  2. SOURCE  : when the number can be found in the document text, standardise what the document prints and compare it exactly with the stored value.
Read-only. Usage: python -m nexus_agent.docnumber_check TOKEN:MOT[:DOCFOLDER] ...   (TOKEN = a text of the pre-alert's email subject, MOT = air|sea)
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .checks.docnumber import expected, is_standard

_JS = """()=>{const out=[];const rx=/^(house airway bill number|bill of lading number|air waybill number|house bill of lading number)$/i;
document.querySelectorAll('legend,label,span,div').forEach(e=>{const t=(e.innerText||'').trim();if(e.children.length<=1&&t.length<40&&rx.test(t)){
let n=e.parentElement;for(let k=0;k<4&&n;k++,n=n.parentElement){const i=n.querySelector('input,textarea');if(i){out.push([t,i.value]);break}}}});return out}"""


def _pdf_text(folder: Path) -> str:
    txt = []
    for f in sorted(folder.glob("*")):
        if f.suffix.lower() == ".pdf":
            try:
                txt.append(subprocess.run(["pdftotext", "-layout", str(f), "-"], capture_output=True, text=True, timeout=60).stdout)
            except Exception:
                pass
    return "\n".join(txt)


def find_raw(text: str, stored: str) -> str | None:
    """The number as the document prints it: the stored characters in order, with any spaces / separators allowed between them."""
    core = re.sub(r"[^A-Za-z0-9]", "", stored or "")
    if len(core) < 5:
        return None
    pat = r"[\s\-/.]*".join(re.escape(c) for c in core)
    m = re.search(pat, text, re.I)
    return m.group(0) if m else None


def check_job(arg: str) -> dict:
    from .config import Config
    from .nexus.session import NexusSession
    from .nexus.uat import UatPages
    token, mot, *rest = arg.split(":")
    folder = Path(rest[0]).expanduser() if rest else None
    cfg = Config(profile="uat", tenant=None); cfg.validate()
    assert cfg.settings["nexus"]["organisation_code"] == "UNI" and "uat." in cfg.base_url
    text = _pdf_text(folder) if folder and folder.exists() else ""
    res = {"job": token, "mot": mot, "ipa": "", "rows": [], "error": ""}
    try:
        with NexusSession(cfg, headless=True) as s:
            ui = UatPages(s.page, cfg)
            cell, info = ui.wait_for_case(token, 600, 20)
            if cell is None:
                res["error"] = "pre-alert not found in Pre-Alerts"; return res
            res["ipa"] = info.get("ipa", "")
            ui.expand_row(cell); ui.open_viewer(cell, expanded=True); s.page.wait_for_timeout(3000)
            for opt in [o for o in ui.parent_options() if "manifest" not in o.lower()]:
                kind = "mawb" if "master" in opt.lower() and mot == "air" else "mbl" if "master" in opt.lower() else "hawb" if mot == "air" else "hbl"
                ui.select_parent(opt); s.page.wait_for_timeout(2500)
                shown = re.search(r"\((.*)\)\s*$", opt)
                vals = [v for _, v in s.page.evaluate(_JS) if v]
                stored = vals[0] if vals else (shown.group(1) if shown else "")
                raw = find_raw(text, stored) if text else None
                row = {"parent": opt, "kind": kind, "stored": stored, "format_ok": is_standard(stored, kind), "expected_of_stored": expected(stored, kind)}
                if raw is not None:
                    row["raw_in_document"] = raw
                    row["expected_from_document"] = expected(raw, kind)
                    row["source_ok"] = stored == expected(raw, kind)
                res["rows"].append(row)
    except Exception as e:
        res["error"] = str(e).splitlines()[0][:160]
    return res


def main(argv: list[str]) -> int:
    with ProcessPoolExecutor(max_workers=len(argv)) as ex:
        results = list(ex.map(check_job, argv))
    bad = 0
    for r in results:
        print(f"\n== {r['job']} ({r['mot']}) {r['ipa']} {('ERROR: ' + r['error']) if r['error'] else ''}")
        for x in r["rows"]:
            ok = x["format_ok"] and x.get("source_ok", True)
            bad += not ok
            print(f"  {'PASS' if ok else 'FAIL'} {x['kind']:5} stored={x['stored']!r}" + (f" | document prints {x['raw_in_document']!r} -> expected {x['expected_from_document']!r}" if "raw_in_document" in x else " | not found in document text (format check only)"))
    Path("runs").mkdir(exist_ok=True)
    (Path("runs") / "docnumber_check_last.json").write_text(json.dumps(results, indent=1, ensure_ascii=False))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
