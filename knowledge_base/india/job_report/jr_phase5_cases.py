"""Phase 5 cases: one Job Report per mapping condition (Rule A / B / C, positive and negative), all built from the same job
(SEA, from the Job Number mapping rules; Master BCN/MAA/06983, House 1605213872, jobs CSLIN0000408 / SSLIN0001070). Pure data + an xlsx builder: no network, no browser."""
from __future__ import annotations

from pathlib import Path

import openpyxl

# the true values of the pre-alert / job (from the PDF and the pushed job)
TRUE = {"master": "BCN/MAA/06983", "house": "1605213872", "consignor_code": "TMDFRIMAD", "consignor": "TMD FRICTION ESPANA S.L",
        "consignee": "BRAKES INDIA PRIVATE LIMITED", "origin": "ESBCN", "destination": "INMAA", "invoice": "2530720", "po": ""}
WRONG = {"master": "XXX/ZZZ/00000", "house": "9999999999", "consignor": "ACME TRADING COMPANY", "consignee": "ZENITH EXPORTS PRIVATE LIMITED",
         "origin": "USLAX", "destination": "AEJEA", "invoice": "7777777"}
# Job Report column letters in the SEA template
COL = {"house_job": "B", "origin": "F", "destination": "H", "consignor_code": "J", "consignor": "K", "consignee": "M", "house": "N",
       "master_job": "BJ", "first_load": "BK", "last_discharge": "BL", "load": "BR", "discharge": "BS", "master": "BO", "po": "DR", "invoice": "DS"}
SHIPMENT_ID, CONSOL_ID = "SSLIN0001070", "CSLIN0000408"


def _case(cid, rule, title, expect, **over):
    """expect: 'mapped' (the House must get the Shipment ID, the Master the Consol ID) or 'none' (nothing may be mapped)."""
    row = {"master": "", "house": "", "consignor": TRUE["consignor"], "consignee": TRUE["consignee"], "origin": "", "destination": "", "invoice": "", "po": ""}
    blank_consol = over.pop("blank_consol", False)
    row.update(over)
    row["blank_consol"] = blank_consol
    return {"id": cid, "rule": rule, "title": title, "expect": expect, "row": row}


# ids: A = Master + House both available, B = one of them available, C = neither; each case says what is given and what is wrong (route = Origin + Destination)
def make_cases(T: dict, W: dict) -> list[dict]:
    """The Rule A / B / C cases for one job: T = its true values, W = values that are wrong for it. A PO case is added only when the job has a PO."""
    def mk(*args, **kw):
        kw.setdefault("consignor", T["consignor"])
        kw.setdefault("consignee", T["consignee"])
        return _case(*args, **kw)

    cases = [
        # --- positive: the job must be mapped
        mk("A-01", "A", "Master No. + House No. both match", "mapped", master=T["master"], house=T["house"]),
        mk("B-01", "B", "Master No. + parties + Origin/Destination", "mapped", master=T["master"], origin=T["origin"], destination=T["destination"]),
        mk("B-02", "B", "Master No. + parties + Invoice", "mapped", master=T["master"], invoice=T["invoice"]),
        mk("B-03", "B", "House No. + parties + Origin/Destination", "mapped", house=T["house"], origin=T["origin"], destination=T["destination"]),
        mk("B-04", "B", "House No. + parties + Invoice", "mapped", house=T["house"], invoice=T["invoice"]),
        mk("B-05", "B", "Master No. + parties, Origin/Destination wrong but Invoice right (OR)", "mapped", master=T["master"], origin=W["origin"], destination=W["destination"], invoice=T["invoice"]),
        mk("B-06", "B", "House No. + parties, Origin/Destination right but Invoice wrong (OR)", "mapped", house=T["house"], origin=T["origin"], destination=T["destination"], invoice=W["invoice"]),
        mk("C-01", "C", "no numbers: parties + Origin/Destination", "mapped", origin=T["origin"], destination=T["destination"]),
        mk("C-02", "C", "no numbers: parties + Invoice", "mapped", invoice=T["invoice"]),
        mk("C-03", "C", "no numbers: parties + Origin/Destination + Invoice", "mapped", origin=T["origin"], destination=T["destination"], invoice=T["invoice"]),
        mk("C-04", "C", "no numbers: parties, Origin/Destination wrong but Invoice right (OR)", "mapped", origin=W["origin"], destination=W["destination"], invoice=T["invoice"]),
        mk("C-05", "C", "no numbers: parties, Origin/Destination right but Invoice wrong (OR)", "mapped", origin=T["origin"], destination=T["destination"], invoice=W["invoice"]),
        # --- negative: nothing may be mapped
        mk("A-02", "A", "Master No. matches, House No. differs", "none", master=T["master"], house=W["house"]),
        mk("A-03", "A", "House No. matches, Master No. differs", "none", master=W["master"], house=T["house"]),
        mk("B-07", "B", "Master No. differs (parties + Invoice right)", "none", master=W["master"], invoice=T["invoice"]),
        mk("B-08", "B", "House No. differs (parties + Origin/Destination right)", "none", house=W["house"], origin=T["origin"], destination=T["destination"]),
        mk("B-09", "B", "Master No. matches, Consignor differs", "none", master=T["master"], consignor=W["consignor"], origin=T["origin"], destination=T["destination"]),
        mk("B-10", "B", "House No. matches, Consignee differs", "none", house=T["house"], consignee=W["consignee"], invoice=T["invoice"]),
        mk("B-11", "B", "House No. + parties match, Origin/Destination and Invoice both wrong", "none", house=T["house"], origin=W["origin"], destination=W["destination"], invoice=W["invoice"]),
        mk("B-12", "B", "Master No. + parties match, no Origin/Destination/Invoice/PO given", "none", master=T["master"]),
        mk("C-06", "C", "no numbers: Consignor differs", "none", consignor=W["consignor"], invoice=T["invoice"]),
        mk("C-07", "C", "no numbers: Consignee differs", "none", consignee=W["consignee"], invoice=T["invoice"]),
        mk("C-08", "C", "no numbers: parties match, Origin/Destination and Invoice both wrong", "none", origin=W["origin"], destination=W["destination"], invoice=W["invoice"]),
        mk("C-09", "C", "no numbers: parties match, no Origin/Destination/Invoice/PO given", "none"),
        mk("C-10", "C", "no numbers: parties match, Origin right but Destination wrong (no Invoice)", "none", origin=T["origin"], destination=W["destination"]),
    ]
    if T.get("po"):
        cases += [
            mk("B-13", "B", "House No. + parties + PO Number", "mapped", house=T["house"], po=T["po"]),
            mk("C-11", "C", "no numbers: parties + PO Number", "mapped", po=T["po"]),
            mk("C-12", "C", "no numbers: parties match, PO Number wrong", "none", po="PO-WRONG-000"),
        ]
    return cases


CASES = make_cases(TRUE, WRONG)
NOT_COVERED = ["PO Number as the tie-breaker: this PDF carries no PO number, so the PO branch needs another document"]


def sea_profile() -> dict:
    here = Path(__file__).resolve().parent
    return {"mot": "SEA", "true": TRUE, "wrong": WRONG, "shipment_id": SHIPMENT_ID, "consol_id": CONSOL_ID,
            "pdf": here / "sea" / "New_JR_Report_Doc" / "Sea_JR_Consolidate_Doc.pdf",
            "template": here / "sea" / "New_JR_Report_Doc" / "JR_Report_SEA_IPA-69_RuleC.xlsx",
            "reports": here / "sea" / "Phase5_JR_Rule_Reports", "cases": CASES}


AIR_JOB_FILE = Path(__file__).resolve().parent / "air" / "Phase5_AIR_job.json"
AIR_FIELDS = ("master", "house", "consignor_code", "consignor", "consignee", "origin", "destination", "invoice", "shipment_id", "consol_id", "pdf")


def air_profile(job_file: Path = AIR_JOB_FILE) -> dict:
    """The AIR job Phase 5 re-uploads. It comes from a small JSON file you fill in once the AIR pre-alert is created and pushed on the environment
    (Master AWB, House AWB, parties, origin/destination, invoice, optional po, the pushed Shipment ID / Consol ID, and the PDF path)."""
    import json
    if not job_file.is_file():
        raise SystemExit(f"AIR job file not found: {job_file}\nIt must hold: {', '.join(AIR_FIELDS)} (and optionally po, template). See Phase5_AIR_job.example.json.")
    j = json.loads(job_file.read_text())
    missing = [k for k in AIR_FIELDS if not str(j.get(k) or "").strip()]
    if missing:
        raise SystemExit(f"AIR job file {job_file} is missing: {', '.join(missing)}")
    here = Path(__file__).resolve().parent
    true = {k: str(j.get(k) or "") for k in ("master", "house", "consignor_code", "consignor", "consignee", "origin", "destination", "invoice", "po")}
    template = Path(j.get("template") or here / "air" / "JR_Report_Doc_AIR_Mutiple PO number" / "Copy of Copy of LIN   - Copy (1).xlsx")
    return {"mot": "AIR", "true": true, "wrong": WRONG, "shipment_id": j["shipment_id"], "consol_id": j["consol_id"], "pdf": Path(j["pdf"]),
            "template": template, "reports": here / "air" / "Phase5_JR_Rule_Reports", "cases": make_cases(true, WRONG)}


def get_profile(mot: str) -> dict:
    mot = mot.upper()
    if mot == "SEA":
        return sea_profile()
    if mot == "AIR":
        return air_profile()
    raise SystemExit(f"unknown MOT {mot!r}: SEA or AIR")


def build_report(case: dict, template: Path, out_dir: Path, profile: dict | None = None) -> Path:
    prof = profile or sea_profile()
    true = prof["true"]
    wb = openpyxl.load_workbook(template)
    ws = wb.active
    if ws.max_row > 2:
        ws.delete_rows(3, ws.max_row)                                # exactly one Job Report row
    r = case["row"]
    for col in COL.values():
        ws[f"{col}2"] = None
    ws[f"{COL['house_job']}2"], ws[f"{COL['master_job']}2"] = prof["shipment_id"], (None if r.get("blank_consol") else prof["consol_id"])
    ws[f"{COL['consignor_code']}2"], ws[f"{COL['consignor']}2"], ws[f"{COL['consignee']}2"] = true["consignor_code"], r["consignor"], r["consignee"]
    ws[f"{COL['master']}2"] = r["master"] or None
    ws[f"{COL['house']}2"] = r["house"] or None
    if r["origin"] and r["destination"]:
        for k in ("origin", "first_load", "load"):
            ws[f"{COL[k]}2"] = r["origin"]
        for k in ("destination", "last_discharge", "discharge"):
            ws[f"{COL[k]}2"] = r["destination"]
    ws[f"{COL['invoice']}2"] = r["invoice"] or None
    ws[f"{COL['po']}2"] = r["po"] or None
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"JR_Report_{prof['mot']}_{case['id']}.xlsx"
    wb.save(path)
    return path


def build_all(template: Path, out_dir: Path, profile: dict | None = None) -> list[Path]:
    prof = profile or sea_profile()
    return [build_report(c, template, out_dir, prof) for c in prof["cases"]]
