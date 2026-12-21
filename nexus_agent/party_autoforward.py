"""Party Master validation for an Auto-forwarding run (./nx party-check-autoforward <fw_validation folder>).

Offline and read-only: it reads the run's framework_validation_rows.json (the Party Master values Nexus showed, captured by the run)
and the PDFs the run downloaded, finds each party's block on the document and applies party_check.py (Pincode High, Party Name
Medium, Address Low). Nothing in Nexus or Quadance is opened, and nothing is written inside the Auto-forwarding folder: the report
goes to runs/_party_check/autoforward/<run>/ (or --out)."""
from __future__ import annotations

import csv
import html
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from . import docextract
from . import party_check as PC

SECTIONS = {"Shippers Name And Address": "Shipper", "Consignee Name And Address": "Consignee"}
LABELS = ("Name", "Address", "Postal Code")


def _lines(pdf: str, page, cache: dict) -> list[str]:
    key = (pdf, page)
    if key not in cache:
        src = {"pdf": Path(pdf), "pages": [int(page)] if page else None}
        cache[key] = docextract._layout_lines(src) if pdf and Path(pdf).exists() else []
    return cache[key]


def check_rows(rows: list[dict]) -> list[dict]:
    """Party Master rows for every job / document / party of the run."""
    groups: dict[tuple, dict] = defaultdict(dict)
    meta: dict[tuple, dict] = {}
    for r in rows:
        sec, _, lab = (r.get("field") or "").partition(" / ")
        if sec in SECTIONS and lab in LABELS:
            k = (r["job"], r["document"], SECTIONS[sec])
            groups[k][lab] = " ".join((r.get("nexus") or "").split())
            meta[k] = {"pdf": r.get("pdf") or "", "page": r.get("page"), "shots": r.get("shots") or [], "old": meta.get(k, {}).get("old", {})}
            meta[k]["old"][lab] = r.get("verdict", "")
    cache: dict = {}
    out = []
    for (job, doc, party), vals in sorted(groups.items()):
        m = meta[(job, doc, party)]
        lines = _lines(m["pdf"], m["page"], cache)
        blk, sure = PC.locate_block(lines, vals.get("Name", "")) if vals.get("Name") and lines else ([], 0.0)
        for lab in LABELS:
            if lab not in vals:
                continue
            if blk:
                r = PC.validate(lab, blk, vals[lab], located=True, reliable=sure >= 0.75)
            elif not lines:
                r = PC._row(lab, "", vals[lab], "NOT_VERIFIABLE", "the document text could not be read (no PDF / scanned page)")
            else:
                r = PC._row(lab, "", vals[lab], "NOT_VERIFIABLE",
                            "the party block was not found on the document under the Nexus party name: check by eye")
            out.append({"job": job, "document": doc, "party": party, "field": PC.FIELD_NAME[lab], "priority": PC.PRIORITY[lab],
                        "doc": r["expected_from_document"], "nexus": r["shown_in_nexus"], "result": r["result"],
                        "why": r["note"].split(": ", 1)[-1], "old_verdict": m["old"].get(lab, ""),
                        "pdf": m["pdf"], "page": m["page"] or "", "evidence": " ".join(m["shots"])})
    return out


def run(run_dir: Path, out_dir: Path | None = None, out=print) -> Path:
    run_dir = Path(run_dir)
    src = run_dir / "framework_validation_rows.json"
    if not src.exists():
        raise SystemExit(f"no framework_validation_rows.json in {run_dir}")
    rows = json.loads(src.read_text(encoding="utf-8"))
    res = check_rows(rows)
    dest = Path(out_dir) if out_dir else Path(__file__).resolve().parent.parent / "runs" / "_party_check" / "autoforward" / run_dir.name
    dest.mkdir(parents=True, exist_ok=True)
    cols = ["job", "document", "party", "field", "priority", "doc", "nexus", "result", "why", "old_verdict", "pdf", "page", "evidence"]
    with (dest / "party_master.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(res)
    cnt = defaultdict(Counter)
    for x in res:
        cnt[x["field"]][x["result"]] += 1
    bad = [x for x in res if x["result"] in ("FAIL", "REVIEW")]
    order = {"High": 0, "Medium": 1, "Low": 2}
    bad.sort(key=lambda x: (order[x["priority"]], x["job"], x["document"]))
    changed = sum(1 for x in res if x["old_verdict"] == "PASS" and x["result"] in ("FAIL", "REVIEW"))
    md = [f"# Party Master validation: Auto-forwarding run {run_dir.name} ({datetime.now():%Y-%m-%d %H:%M})", "",
          "Offline re-check of the run's saved Nexus values against the downloaded documents (party_check.py). "
          "The original document is the source of truth.", "", "No data was modified in Nexus or Quadance.", "",
          "| Field (priority) | " + " | ".join(("PASS", "FAIL", "REVIEW", "INFO", "NOT_VERIFIABLE")) + " |", "|---" * 6 + "|"]
    for f, pr in (("Pincode", "High"), ("Party Name", "Medium"), ("Address", "Low")):
        md.append(f"| {f} ({pr}) | " + " | ".join(str(cnt[f].get(k, 0)) for k in ("PASS", "FAIL", "REVIEW", "INFO", "NOT_VERIFIABLE")) + " |")
    md += ["", f"Party fields the run's own check passed that this check reports as a mismatch: {changed}.", "",
           "## Mismatches (High first)", ""]
    md += [f"- [{x['priority']}] {x['result']} {x['job']} · {x['document'][:40]} · {x['party']} · {x['field']}: document "
           f"'{x['doc'][:60]}' | Party Master in Nexus '{x['nexus'][:60]}' — {x['why'][:120]} (PDF page {x['page']})" for x in bad] or ["- none"]
    (dest / "party_master.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    esc = html.escape
    trs = "".join("<tr>" + "".join(f"<td>{esc(str(x[c])[:200])}</td>" for c in ("priority", "result", "job", "document", "party", "field", "doc", "nexus", "why"))
                  + "<td>" + " ".join(f'<a href="file://{esc(p)}">shot</a>' for p in x["evidence"].split() if p)
                  + (f' <a href="file://{esc(x["pdf"])}">pdf p{esc(str(x["page"]))}</a>' if x["pdf"] else "") + "</td></tr>" for x in bad)
    (dest / "party_master.html").write_text(
        "<!DOCTYPE html><meta charset='utf-8'><title>Party Master validation</title><style>body{font-family:sans-serif;margin:24px}"
        "h1{color:#0f766e}table{border-collapse:collapse;font-size:12px}td,th{border:1px solid #cbd5e1;padding:4px;vertical-align:top}"
        "th{background:#ccfbf1}</style>" + f"<h1>Party Master validation · {esc(run_dir.name)}</h1><p>No data was modified in Nexus or Quadance.</p>"
        + "<pre>" + esc("\n".join(md[6:10])) + "</pre><table><tr>" + "".join(f"<th>{h}</th>" for h in (
            "Priority", "Result", "Job", "Document", "Party", "Field", "Document value", "Party Master value (Nexus UI)", "Why", "Evidence"))
        + f"</tr>{trs}</table>", encoding="utf-8")
    out("\n".join(md[:12]))
    out(f"mismatches: {len(bad)}; written: {dest}")
    return dest
