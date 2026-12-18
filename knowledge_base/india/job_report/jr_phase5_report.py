"""One combined HTML report for a Phase 5 run, built from its summary.json (no network, no browser).
    python jr_phase5_report.py <phase5 output folder> [--mot SEA|AIR] [--env prod_lin]
Writes <folder>/phase5_report.html (every case: condition, expected, verdict, pre-alert, what Nexus showed, delete result, link to the case evidence)."""
from __future__ import annotations

import argparse
import html
import json
from datetime import datetime
from pathlib import Path

COLORS = {"PASS": "#1a7f37", "FAIL": "#cf222e", "ERROR": "#9a6700"}


def build_html(results: list[dict], title: str, meta: str) -> str:
    n = {k: sum(1 for r in results if r["verdict"] == k) for k in ("PASS", "FAIL", "ERROR")}
    rows = []
    for r in results:
        v = r.get("verdict", "")
        dele = (r.get("delete") or {}).get("result", "-")
        rows.append(
            f"<tr><td><b>{html.escape(r['case'])}</b></td><td>{html.escape(r.get('rule', ''))}</td><td>{html.escape(r.get('title', ''))}</td>"
            f"<td>{html.escape(r.get('expect', ''))}</td><td style='color:{COLORS.get(v, '#333')};font-weight:700'>{html.escape(v)}</td>"
            f"<td>{html.escape(r.get('ipa') or '-')}</td><td>{html.escape(r.get('why', ''))}</td><td>{html.escape(dele)}</td>"
            f"<td><a href='{html.escape(r['case'])}/report.html'>evidence</a></td></tr>")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#1f2328}}h1{{font-size:20px;margin:0 0 4px}}.meta{{color:#656d76;margin-bottom:16px}}
.cards{{display:flex;gap:12px;margin-bottom:18px}}.card{{border:1px solid #d0d7de;border-radius:8px;padding:10px 18px}}.card b{{font-size:22px;display:block}}
table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #d0d7de;padding:6px 9px;text-align:left;vertical-align:top}}th{{background:#f6f8fa}}</style></head><body>
<h1>{html.escape(title)}</h1><div class="meta">{html.escape(meta)}</div>
<div class="cards"><div class="card"><b>{len(results)}</b>cases</div><div class="card" style="color:{COLORS['PASS']}"><b>{n['PASS']}</b>pass</div>
<div class="card" style="color:{COLORS['FAIL']}"><b>{n['FAIL']}</b>fail</div><div class="card" style="color:{COLORS['ERROR']}"><b>{n['ERROR']}</b>error</div></div>
<table><tr><th>Case</th><th>Rule</th><th>Condition</th><th>Expected</th><th>Verdict</th><th>Pre-alert</th><th>What Nexus showed / why</th><th>Delete</th><th>Evidence</th></tr>
{''.join(rows)}</table>
<p class="meta">Verdict = job numbers read from the Master and House of the pre-alert this case created: a 'mapped' case passes when the House shows the Shipment ID and the Master the Consol ID.
The pre-alert is deleted after each case so the next one can re-upload. Origin/Destination, invoice and PO cannot be read from Nexus by the script.</p></body></html>"""


def write_report(folder: Path, mot: str = "", env: str = "") -> Path:
    results = json.loads((folder / "summary.json").read_text())
    title = f"Job Report - Phase 5 mapping conditions{' - ' + mot if mot else ''}"
    meta = f"{env + ' | ' if env else ''}{folder.name} | built {datetime.now():%d-%m-%Y %H:%M}"
    out = folder / "phase5_report.html"
    out.write_text(build_html(results, title, meta))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--mot", default="")
    ap.add_argument("--env", default="")
    a = ap.parse_args()
    print(write_report(Path(a.folder).resolve(), a.mot, a.env))
