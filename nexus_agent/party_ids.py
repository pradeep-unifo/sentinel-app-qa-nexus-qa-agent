"""Party ID checks that have no document value (user rule 17-Dec-2026, after the LIN PROD Master Consignee ID was 'Select Branch' on all
20 Masters while UAT showed LIN_IN<branch>: "consignee ID is missing for most of the pre-alerts, how we missed this?").

1. Master Consignee rule: when the Master consignee is LOGISTEED / FLYJAC, the Consignee ID must be the branch party (LIN_IN<branch> or
   LIN_<branch>, Enhancement 'Master Consignee - list of branches of Logisteed / Flyjac'). Empty / 'Select...' is a FAIL; a branch party of
   another branch than the row's Branch is a FAIL. Other consignees (third country) are left as they are.
2. PROD vs UAT twin: every Shipper ID / Consignee ID of a case is compared with the same case's latest UAT field report; PROD empty while
   UAT has a value is a finding (a value is never 'INFO only' just because the document does not print it).
Offline and read-only: works on the checker's result rows and on the field-report CSVs."""
from __future__ import annotations

import csv
import glob
import os
import re
from pathlib import Path

GROUP = re.compile(r"\b(LOGISTEED|FLYJAC)\b", re.IGNORECASE)
EMPTY = re.compile(r"^\s*(|-|select( branch)?|select \w+|shipper id|consignee id)\s*$", re.IGNORECASE)
CONSIGNEE_ID = "Shipment Details · Consignee ID"


def is_empty(v: str | None) -> bool:
    return bool(EMPTY.match(str(v or "")))


def branch_of(code: str) -> str:
    """'LIN_INBOM' / 'LIN_BOM' -> 'BOM' (the city part of a LOGISTEED branch party code)."""
    m = re.match(r"^[A-Z]{2,4}_(?:IN)?([A-Z]{3})\d*$", (code or "").strip().upper())
    return m.group(1) if m else ""


def master_consignee_check(consignee: str, consignee_id: str, branch: str) -> tuple[str, str] | None:
    """(result, note) for the Master Shipment Details Consignee ID, or None when the rule does not apply (consignee not LOGISTEED / FLYJAC)."""
    if not GROUP.search(consignee or ""):
        return None
    b = "" if is_empty(branch) else (branch or "").strip().upper()
    want = f"LIN_IN{b}" if b else "LIN_IN<branch>"
    if is_empty(consignee_id):
        return "FAIL", f"MISSING: the Master consignee is {GROUP.search(consignee).group(1).upper()}, so the Consignee ID should be the branch party {want}; Nexus shows it empty (receiving agent in the XML comes from it)"
    got = branch_of(consignee_id)
    if not got:
        return "FAIL", f"the Master consignee is a LOGISTEED / FLYJAC branch, expected a branch party {want}, Nexus has {consignee_id}"
    if b and got != b:
        return "FAIL", f"branch party {consignee_id} is not the row's branch {b} (expected {want})"
    return "PASS", f"branch party {consignee_id} for the LOGISTEED / FLYJAC consignee" + (f", matches the branch {b}" if b else "")


def apply_master_rule(rows: list[dict]) -> list[dict]:
    """Re-grades the Master 'Shipment Details · Consignee ID' row in place (INFO / NOT_VERIFIABLE -> PASS / FAIL) and returns the rows."""
    by = {r.get("field"): r for r in rows}
    r = by.get(CONSIGNEE_ID)
    if r is None:
        return rows
    con = (by.get("Shipment Details · Consignee") or {}).get("shown_in_nexus", "")
    br = (by.get("Shipment Details · Branch") or {}).get("shown_in_nexus", "")
    res = master_consignee_check(con, r.get("shown_in_nexus", ""), br)
    if res:
        r["result"], r["note"] = res
        r["expected_from_document"] = f"LIN_IN{br.strip().upper()}" if br and not is_empty(br) else "LIN_IN<branch> (branch party of the LOGISTEED / FLYJAC consignee)"
        r["party_id_rule"] = True
    return rows


# ---------- PROD vs UAT twin ----------
FIELDS = ("Shipment Details · Shipper ID", "Shipment Details · Consignee ID")
KINDS = ("master", "house", "directbl")


def latest_party_ids(reports_dir: Path) -> dict[tuple[str, str, str], tuple[str, str]]:
    """{(case, kind, field): (value shown in Nexus, ipa)} from the newest field report of each case."""
    out: dict[tuple[str, str, str], tuple[str, str]] = {}
    files = []
    for k in KINDS:
        files += [(f, k) for f in glob.glob(str(Path(reports_dir) / f"{k}_data_*.csv"))]
    for f, k in sorted(files, key=lambda x: os.path.getmtime(x[0])):
        kind = "master" if k == "directbl" else k
        with open(f, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                fld = (r.get("field") or "").replace("Other Master detail · ", "")
                if fld in FIELDS:
                    out[(r.get("case_id", ""), kind, fld)] = ((r.get("shown_in_nexus") or "").strip(), r.get("ipa", ""))
    return out


def compare_with_uat(prod: dict, uat: dict) -> list[dict]:
    """One row per (case, record, field) present in both: PROD empty + UAT filled = FAIL (PROD only), both empty = INFO (same on both),
    both filled and different = REVIEW (different party masters), equal = PASS."""
    rows = []
    for key in sorted(set(prod) & set(uat)):
        (p, pipa), (u, uipa) = prod[key], uat[key]
        pe, ue = is_empty(p), is_empty(u)
        if pe and not ue:
            res, note = "FAIL", "PROD empty, UAT has the party (PROD only)"
        elif pe and ue:
            res, note = "INFO", "empty on PROD and UAT"
        elif not pe and ue:
            res, note = "REVIEW", "PROD has a party, UAT is empty"
        elif p.upper() == u.upper():
            res, note = "PASS", "same party on PROD and UAT"
        else:
            res, note = "REVIEW", "different party on PROD and UAT (party masters differ)"
        case, kind, fld = key
        rows.append({"case": case, "record": kind, "field": fld, "prod": p or "(empty)", "prod_ipa": pipa, "uat": u or "(empty)",
                     "uat_ipa": uipa, "result": res, "note": note})
    return rows
