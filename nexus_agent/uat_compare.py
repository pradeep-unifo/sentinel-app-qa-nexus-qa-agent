"""PROD vs UAT comparison of field results (user rule, 02 Dec 2026): every PROD bug candidate is checked against the same
sample on UAT before it is reported. Read-only: it joins the field CSVs both tenants already wrote (runs/<tenant>/_reports/
*_data_*.csv, newest row per case + field). `--refresh` first re-reads the UAT pre-alerts with validate-run (view only).

A PROD row that FAILs / needs REVIEW is classified:
  PROD only        - the same field PASSes on UAT (regression / configuration on PROD)
  Both             - the same field also FAILs / needs REVIEW on UAT
  UAT not compared - no UAT result for that case and field
UAT-only issues (UAT FAIL where PROD PASSes) are listed separately."""
from __future__ import annotations

import csv
import time
from pathlib import Path

BAD = {"FAIL", "REVIEW"}


def latest_rows(runs_dir: Path, cases: set[str]) -> dict[tuple[str, str, str], dict]:
    """{(case, kind, field): newest row} from runs_dir/_reports/<kind>_data_*.csv (files read oldest first, newer rows win)."""
    out: dict[tuple[str, str, str], dict] = {}
    rep = runs_dir / "_reports"
    if not rep.is_dir():
        return out
    for f in sorted(rep.glob("*_data_*.csv"), key=lambda p: p.stat().st_mtime):
        kind = f.name.split("_data_")[0]
        try:
            with f.open(encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    if r.get("case_id") in cases and r.get("field") and r.get("result"):
                        out[(r["case_id"], kind, r["field"])] = dict(r, kind=kind, file=f.name)
        except Exception:
            continue
    return out


def compare(prod_dir: Path, uat_dir: Path, cases: list[str]) -> tuple[list[dict], list[dict]]:
    """(rows for every PROD FAIL/REVIEW field with its UAT twin, UAT-only issues)."""
    want = set(cases)
    prod, uat = latest_rows(prod_dir, want), latest_rows(uat_dir, want)
    rows, uat_only = [], []
    for key, p in sorted(prod.items()):
        u = uat.get(key)
        if p["result"] in BAD:
            cls = "UAT not compared" if not u else ("PROD only" if u["result"] == "PASS" else ("Both" if u["result"] in BAD else f"UAT {u['result']}"))
            rows.append({"case": key[0], "kind": key[1], "field": key[2], "document": p.get("expected_from_document", ""),
                         "prod_ipa": p.get("ipa", ""), "prod_value": p.get("shown_in_nexus", ""), "prod_result": p["result"],
                         "uat_ipa": (u or {}).get("ipa", ""), "uat_value": (u or {}).get("shown_in_nexus", ""),
                         "uat_result": (u or {}).get("result", ""), "class": cls})
        elif u and p["result"] == "PASS" and u["result"] in BAD:
            uat_only.append({"case": key[0], "kind": key[1], "field": key[2], "uat_ipa": u.get("ipa", ""),
                             "uat_value": u.get("shown_in_nexus", ""), "uat_result": u["result"], "prod_value": p.get("shown_in_nexus", "")})
    return rows, uat_only


def write_csv(prod_dir: Path, rows: list[dict], uat_only: list[dict]) -> Path:
    out = prod_dir / "_reports" / f"uat_compare_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = ["case", "kind", "field", "document", "prod_ipa", "prod_value", "prod_result", "uat_ipa", "uat_value", "uat_result", "class"]
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)
        for r in uat_only:
            w.writerow(dict(r, prod_result="PASS", **{"class": "UAT only"}))
    return out


def format_table(rows: list[dict], uat_only: list[dict]) -> str:
    if not rows and not uat_only:
        return "PROD vs UAT: no FAIL / REVIEW field on PROD for these cases."
    cut = lambda s, n: (s or "-")[:n]
    lines = [f"PROD vs UAT - {len(rows)} PROD finding(s): "
             + ", ".join(f"{c} {sum(1 for r in rows if r['class'] == c)}" for c in ("PROD only", "Both", "UAT not compared") if any(r["class"] == c for r in rows))]
    for r in rows:
        lines.append(f"  {r['class']:16} {r['case']:11} {cut(r['field'], 40):40} PROD {r['prod_result']:6} {cut(r['prod_value'], 30):30} | UAT {cut(r['uat_ipa'], 15):15} {cut(r['uat_result'], 6):6} {cut(r['uat_value'], 30)}")
    if uat_only:
        lines.append(f"UAT-only issues ({len(uat_only)}):")
        for r in uat_only:
            lines.append(f"  {r['case']:11} {cut(r['field'], 40):40} UAT {r['uat_ipa']} {r['uat_result']} {cut(r['uat_value'], 30)} | PROD {cut(r['prod_value'], 30)}")
    return "\n".join(lines)
