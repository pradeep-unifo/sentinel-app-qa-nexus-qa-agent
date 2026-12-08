"""XML validation, phase 1: offline checks of the CargoWise UniversalShipment XML files Nexus pushed (or generated) for a job.

Nothing is pushed and Nexus is not opened: the files are given (a folder or file paths, .xml or .txt). Each file is read as
  * the Consol / Master level  = Shipment (DataTarget ForwardingConsol), with its ShipmentType, WayBillNumber, ContainerMode ...
  * the SubShipments           = Shipment/SubShipmentCollection/SubShipment (DataTarget ForwardingShipment) = the Houses.
A job is Direct BL when a SubShipment carries the same WayBillNumber as the Consol (one bill = Master and House), or when the
Consol's ShipmentType is DRT (a consol-only push carries no SubShipment).

The rules are the tenant's own (settings.yaml `xml_rules:`), so India's Air Direct BL rule (DRT everywhere) and Japan's
Sea rule (Sl 53: SubShipment ShipmentType STD) never mix. A rule:
    - id: SL53-SUB-STD               # short id, shown in the report
      ref: "Japan sheet Sl 53"       # where the rule comes from
      label: "SubShipment ShipmentType code"
      when: direct_bl                # direct_bl | not_direct_bl | always (default always)
      scope: subshipment             # consol | subshipment
      path: ShipmentType/Code        # element path below the scope, '/'-separated, namespace ignored
      expect: STD                    # the value must equal this (case-insensitive) ...
      # expect_in: [STD, DRT]        # ... or be one of these
      # expect_absent: true          # ... or the element must not be there
      # expect_present: true         # ... or it must be there (any value)
      # expect_contains: AEDXB       # ... or contain this text (or any of a list)
      # report_only: true            # show the value as INFO, never FAIL
Built-in rule kinds (kind: ...): waybill_agree (every Direct BL SubShipment waybill = Consol waybill).
Rows use the field-row shape of the other checkers: {section, label, field, expected_from_document, shown_in_nexus, result, note}."""
from __future__ import annotations

import csv
import time
from pathlib import Path

SECTION = "CargoWise XML"
SUFFIXES = (".xml", ".txt")


def _row(label: str, expected: str, shown: str, result: str, note: str = "", file: str = "", rule: str = "", ref: str = "") -> dict:
    return {"section": SECTION, "label": label, "field": f"{SECTION} · {label}", "expected_from_document": expected,
            "shown_in_nexus": shown, "result": result, "note": note, "file": file, "rule": rule, "ref": ref}


# --- loading -----------------------------------------------------------------------------------------------------------
def load_files(paths) -> dict[str, bytes]:
    """{file name: bytes} for every .xml / .txt file given directly or inside a given folder (not recursive)."""
    out: dict[str, bytes] = {}
    for p in [Path(x) for x in (paths or [])]:
        files = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in SUFFIXES) if p.is_dir() else [p]
        for f in files:
            if f.is_file() and f.stat().st_size < 20_000_000:
                out[f.name] = f.read_bytes()
    return out


# --- reading one file ----------------------------------------------------------------------------------------------------
def _child(el, name):
    for c in el:
        if isinstance(c.tag, str) and c.tag.split("}")[-1] == name:
            return c
    return None


def _at(el, path: str):
    """The element at a '/'-separated path of direct children below el (namespace ignored), or None."""
    cur = el
    for part in [p for p in path.split("/") if p]:
        cur = _child(cur, part) if cur is not None else None
    return cur


def _text(el, path: str) -> str | None:
    e = _at(el, path)
    return None if e is None else (e.text or "").strip()


def _targets(shipment) -> list[tuple[str, str]]:
    coll = _at(shipment, "DataContext/DataTargetCollection")
    return [((_text(t, "Type") or ""), (_text(t, "Key") or "")) for t in (coll if coll is not None else []) if isinstance(t.tag, str)]


def parse(name: str, data: bytes) -> dict:
    """A summary of one XML file: its Consol level and SubShipments, or {'error': ...} when it cannot be read."""
    from lxml import etree
    try:
        root = etree.fromstring(data if isinstance(data, bytes) else data.encode("utf-8"))
    except Exception as exc:
        return {"file": name, "error": f"{type(exc).__name__}: {exc}"}
    shipment = _child(root, "Shipment")
    if shipment is None:
        return {"file": name, "error": "no <Shipment> element (not a UniversalShipment)"}
    subs = []
    coll = _child(shipment, "SubShipmentCollection")
    for i, s in enumerate([s for s in (coll if coll is not None else []) if isinstance(s.tag, str) and s.tag.endswith("SubShipment")], 1):
        subs.append({"index": i, "el": s, "targets": _targets(s), "trigger": _text(s, "DataContext/TriggerDescription") or "",
                     "waybill": _text(s, "WayBillNumber") or "", "shipment_type": _text(s, "ShipmentType/Code")})
    waybill = _text(shipment, "WayBillNumber") or ""
    stype = _text(shipment, "ShipmentType/Code")
    direct = (bool(waybill) and any(s["waybill"] == waybill for s in subs)) or (stype or "").upper() == "DRT"
    return {"file": name, "el": shipment, "targets": _targets(shipment), "trigger": _text(shipment, "DataContext/TriggerDescription") or "",
            "waybill": waybill, "shipment_type": _text(shipment, "ShipmentType/Code"), "subs": subs, "direct_bl": direct,
            "documents": len(list(root.iter("{*}AttachedDocument")))}


def describe(s: dict) -> str:
    if s.get("error"):
        return f"{s['file']}: cannot be read ({s['error']})"
    tg = ", ".join(f"{t}{' ' + k if k else ''}" for t, k in s["targets"]) or "-"
    subs = "; ".join(f"#{x['index']} {x['waybill'] or '-'} type {x['shipment_type'] or '-'} ({x['trigger'] or '-'})" for x in s["subs"]) or "none"
    return (f"{s['file']}: {s['trigger'] or '-'} | target {tg} | waybill {s['waybill'] or '-'} | type {s['shipment_type'] or '-'} | "
            f"{'Direct BL' if s['direct_bl'] else 'not Direct BL'} | SubShipments: {subs}" + (f" | {s['documents']} document(s)" if s["documents"] else ""))


# --- rules -----------------------------------------------------------------------------------------------------------------
def _applies(rule: dict, s: dict) -> bool:
    when = str(rule.get("when") or "always").lower()
    return when == "always" or (when == "direct_bl" and s["direct_bl"]) or (when == "not_direct_bl" and not s["direct_bl"])


def _judge(rule: dict, value: str | None) -> tuple[str, str]:
    """(expected text, result) for one value against one rule."""
    if rule.get("expect_absent"):
        return "absent", "PASS" if value is None else "FAIL"
    if rule.get("expect_present"):
        return "present", "PASS" if value is not None else "FAIL"
    if rule.get("expect_contains"):                    # e.g. a branch code 'LAE_AEDXB' must contain 'AEDXB' (Dubai Sl 5, 03 Dec 2026)
        want = [str(v).upper() for v in (rule["expect_contains"] if isinstance(rule["expect_contains"], list) else [rule["expect_contains"]])]
        return "contains " + " or ".join(want), "PASS" if value and any(w in value.upper() for w in want) else "FAIL"
    if rule.get("expect_in"):
        ok = [str(v).upper() for v in rule["expect_in"]]
        return " or ".join(ok), "PASS" if (value or "").upper() in ok else "FAIL"
    exp = str(rule.get("expect", ""))
    return exp, "PASS" if (value or "").upper() == exp.upper() else "FAIL"


def check_file(s: dict, rules: list[dict]) -> list[dict]:
    f = s["file"]
    if s.get("error"):
        return [_row("XML is well-formed", "a readable UniversalShipment", s["error"], "FAIL", "the file could not be read", f)]
    rows: list[dict] = []
    for rule in rules:
        rid, ref, label = rule.get("id", ""), rule.get("ref", ""), rule.get("label") or rule.get("path") or rule.get("kind", "")
        if not _applies(rule, s):
            continue
        if str(rule.get("xml") or "").lower() == "job" and "_doc" in f.lower():   # Job-XML rule: a pushed Doc XML carries no job data
            continue
        if rule.get("kind") == "waybill_agree":
            if not s["subs"]:
                rows.append(_row(label, "a SubShipment", "no SubShipment in the file", "NOT_RUN", "nothing to compare", f, rid, ref))
            for x in s["subs"]:
                res = "PASS" if x["waybill"] == s["waybill"] else "FAIL"
                rows.append(_row(f"{label} (SubShipment #{x['index']})", s["waybill"] or "-", x["waybill"] or "(absent)", res, "", f, rid, ref))
            continue
        scope = str(rule.get("scope") or "consol").lower()
        places = [("Consol", s["el"])] if scope == "consol" else [(f"SubShipment #{x['index']}", x["el"]) for x in s["subs"]]
        if not places:
            rows.append(_row(f"{label}", "a SubShipment", "no SubShipment in the file", "NOT_RUN",
                             "this file carries no SubShipment (e.g. a consol-only push): judge it on the House / CONSOL+HOUSES XML", f, rid, ref))
        for where, el in places:
            value = _text(el, rule.get("path", ""))
            expected, res = _judge(rule, value)
            if rule.get("report_only"):
                res, expected = "INFO", "reference only"
            rows.append(_row(f"{where}: {label}", expected, "(absent)" if value is None else (value or "(empty)"), res,
                             rule.get("note", ""), f, rid, ref))
    return rows


def run(files: dict[str, bytes], rules: list[dict]) -> tuple[list[dict], list[dict]]:
    """(file summaries, rows) for all given files."""
    summaries = [parse(n, d) for n, d in sorted(files.items())]
    rows = [r for s in summaries for r in check_file(s, rules)]
    if not files:
        rows.append(_row("XML files given", "at least one .xml / .txt file", "none", "NOT_RUN", "pass the files or a folder with --xml"))
    return summaries, rows


def run_for(cfg, files: dict[str, bytes]) -> tuple[list[dict], list[dict]]:
    """run() with the tenant's xml_rules, plus the Sl 19 Debit Note check when a Master Document XML ('NEXUS PUSH DOC') is given."""
    from . import doc_xml_check as DX
    summaries, rows = run(files, cfg.settings.get("xml_rules") or [])
    sea = cfg.settings.get("pdf_split_sea") or {}
    dn = DX.check_master_doc_xml(files, sea.get("agent_bill_to") or ["LOGISTEED"], sea.get("agent_bill_starts") or ["LOGISTEED"])
    if any(r["result"] != "NOT_RUN" for r in dn):
        rows += [dict(r, file="", rule="SL19-NO-DN", ref="Japan sheet Sl 19") for r in dn]
    return summaries, rows


def verdict(rows: list[dict]) -> str:
    """FAIL beats everything; only NOT_RUN / INFO = NOT_RUN; a PASS next to a NOT_RUN = INCOMPLETE (a rule could not be judged)."""
    res = {r["result"] for r in rows}
    if "FAIL" in res:
        return "FAIL"
    if res <= {"NOT_RUN", "INFO"}:
        return "NOT_RUN"
    return "INCOMPLETE" if "NOT_RUN" in res else "PASS"


def format_report(label: str, summaries: list[dict], rows: list[dict]) -> str:
    out = [f"XML validation{' · ' + label if label else ''}: {verdict(rows)}", ""]
    out += [f"  {describe(s)}" for s in summaries]
    out.append("")
    for r in rows:
        tag = f" [{r['rule']}{' · ' + r['ref'] if r['ref'] else ''}]" if r["rule"] else ""
        out.append(f"  {r['result']:8} {r['file']} · {r['label']}{tag}\n           expected {r['expected_from_document']} | XML {r['shown_in_nexus']}"
                   + (f"\n           {r['note']}" if r["note"] else ""))
    return "\n".join(out)


def write_csv(cfg, label: str, rows: list[dict]) -> Path:
    day = time.strftime("%Y-%m-%d")
    out = cfg.runs_dir / day / "XML"
    out.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in (label or "xml")).strip("-") or "xml"
    path = out / f"xml_validation_{safe}_{time.strftime('%H%M%S')}.csv"
    cols = ["file", "rule", "ref", "label", "expected_from_document", "shown_in_nexus", "result", "note"]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path
