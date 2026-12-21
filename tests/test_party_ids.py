"""Party ID rule (17-Dec-2026): LIN PROD Master Consignee ID was 'Select Branch' on all 20 Masters (UAT: LIN_IN<branch>) and the checker
had graded it INFO. These tests pin the new grading and the PROD-vs-UAT comparison."""
import csv

from nexus_agent import party_ids as PI


def rows(consignee, cid, branch, result="INFO"):
    return [{"field": "Shipment Details · Consignee", "shown_in_nexus": consignee, "result": "PASS"},
            {"field": "Shipment Details · Consignee ID", "shown_in_nexus": cid, "result": result, "note": "party-master ID, not printed on the document"},
            {"field": "Shipment Details · Branch", "shown_in_nexus": branch, "result": "PASS"}]


def grade(*a, **k):
    return {r["field"]: r for r in PI.apply_master_rule(rows(*a, **k))}["Shipment Details · Consignee ID"]


def test_logisteed_consignee_without_branch_party_fails():
    r = grade("LOGISTEED INDIA PVT . LTD .", "Select Branch", "MAA", "NOT_VERIFIABLE")
    assert r["result"] == "FAIL" and "LIN_INMAA" in r["note"] and r["expected_from_document"] == "LIN_INMAA"
    assert grade("LOGISTEED INDIA", "", "BOM")["result"] == "FAIL"
    assert grade("FLYJAC LOGISTICS PVT LTD", "Select", "Select Branch")["result"] == "FAIL"


def test_branch_party_passes_and_wrong_branch_fails():
    assert grade("LOGISTEED INDIA PRIVATE LIMITED", "LIN_INBOM", "BOM")["result"] == "PASS"
    assert grade("LOGISTEED INDIA PRIVATE LIMITED", "LIN_BOM", "BOM")["result"] == "PASS"          # city convention (#898)
    assert grade("LOGISTEED INDIA PRIVATE LIMITED", "LIN_INKAT", "MAA")["result"] == "FAIL"       # India Sl 40 pattern
    assert grade("LOGISTEED INDIA PRIVATE LIMITED", "ANMSOLNDA", "DEL")["result"] == "FAIL"       # not a branch party


def test_other_consignees_unchanged():
    r = grade("OCEAN GULF AGENCIES LLC", "", "Select Branch")          # third country: no rule
    assert r["result"] == "INFO"
    r = grade("ANMAY SOLUTIONS PRIVATE LIMITED", "ANMSOLNDA", "DEL")   # Direct BL consignee
    assert r["result"] == "INFO"


def test_no_consignee_id_row_is_a_no_op():
    rs = [{"field": "Shipment Details · Consignee", "shown_in_nexus": "LOGISTEED"}]
    assert PI.apply_master_rule(rs) == rs


def _report(path, rows_):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["case_id", "ipa", "field", "shown_in_nexus"]); w.writeheader(); w.writerows(rows_)


def test_compare_with_uat(tmp_path):
    prod, uat = tmp_path / "prod", tmp_path / "uat"
    prod.mkdir(); uat.mkdir()
    _report(prod / "master_data_20261216_100000.csv", [
        {"case_id": "REG-007", "ipa": "IPA/10", "field": "Shipment Details · Consignee ID", "shown_in_nexus": "Select Branch"},
        {"case_id": "REG-007", "ipa": "IPA/10", "field": "Shipment Details · Shipper ID", "shown_in_nexus": ""},
        {"case_id": "REG-001", "ipa": "IPA/1", "field": "Shipment Details · Shipper ID", "shown_in_nexus": "QUADIMNIC"}])
    _report(uat / "master_data_20261215_100000.csv", [
        {"case_id": "REG-007", "ipa": "IPA/3595", "field": "Shipment Details · Consignee ID", "shown_in_nexus": "LIN_INBOM"},
        {"case_id": "REG-007", "ipa": "IPA/3595", "field": "Shipment Details · Shipper ID", "shown_in_nexus": ""},
        {"case_id": "REG-001", "ipa": "IPA/3584", "field": "Shipment Details · Shipper ID", "shown_in_nexus": "QUADIMNIC"}])
    got = {(r["case"], r["field"].split("· ")[1]): r["result"] for r in PI.compare_with_uat(PI.latest_party_ids(prod), PI.latest_party_ids(uat))}
    assert got == {("REG-007", "Consignee ID"): "FAIL", ("REG-007", "Shipper ID"): "INFO", ("REG-001", "Shipper ID"): "PASS"}


def test_latest_report_wins(tmp_path):
    import os, time
    _report(tmp_path / "master_data_1.csv", [{"case_id": "A", "ipa": "1", "field": "Shipment Details · Consignee ID", "shown_in_nexus": "old"}])
    time.sleep(0.01)
    _report(tmp_path / "master_data_2.csv", [{"case_id": "A", "ipa": "2", "field": "Shipment Details · Consignee ID", "shown_in_nexus": "new"}])
    os.utime(tmp_path / "master_data_2.csv", None)
    assert PI.latest_party_ids(tmp_path)[("A", "master", "Shipment Details · Consignee ID")] == ("new", "2")
