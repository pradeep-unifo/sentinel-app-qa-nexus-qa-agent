"""Consolidated daily QA report (24-Dec-2026) - offline tests on a temporary folder."""
import json
from pathlib import Path

from nexus_agent import daily_report as DR


def _run(root: Path, tenant_dir: str, day: str, rid: str, tenant: str, scen):
    d = root / tenant_dir / day / rid
    d.mkdir(parents=True)
    (d / "data.json").write_text(json.dumps({"run": {"run_id": rid, "tenant": tenant}, "scenarios": scen}))


def test_root_class():
    assert DR.root_class("Nanonets (HITL) x -> Technical team (Nanonets)") == "Nanonets extraction issue"
    assert DR.root_class("-> Development team (Nexus)") == "Development logic issue"
    assert DR.root_class("", "Document", "Document mapping") == "Mapping issue"
    assert DR.root_class("the Party Master pincode is blank") == "Business-rule / configuration issue"
    assert DR.root_class("scanned page read with OCR") == "Review required"


def test_india_and_japan_never_mix_and_latest_result_wins(tmp_path):
    day = "2026-12-30"
    _run(tmp_path, "runs", day, "IND-20261230-001", "india", [
        {"case_id": "REG-001", "status": "FAILED", "ended": f"{day}T10:00:00", "module": "Air"},
        {"case_id": "REG-002", "status": "PASSED", "ended": f"{day}T10:05:00", "module": "Air", "needs_a_look": 2}])
    _run(tmp_path, "runs", day, "IND-20261230-002", "india", [
        {"case_id": "REG-001", "status": "PASSED", "ended": f"{day}T12:00:00", "module": "Air"}])
    _run(tmp_path, "runs/japan_uni", day, "JUN-20261230-001", "japan_uni", [
        {"case_id": "SEA-JPN-001", "status": "BLOCKED", "ended": f"{day}T11:00:00", "module": "Sea"}])
    (tmp_path / "runs/_daily" / day).mkdir(parents=True)
    (tmp_path / "runs/_daily" / day / "retests_india.json").write_text(json.dumps([
        {"tab": "India", "sl": 61, "verdict": "RESOLVED"}, {"tab": "LIN", "sl": 22, "verdict": "NOT RESOLVED", "note": "dropdown editable"}]))
    (tmp_path / "runs/_daily" / day / "lin_autoforward.json").write_text(json.dumps({
        "jobs": {"scope": 10, "checked": 8, "carried": 2}, "guard": {"get": 900, "blocked": 3},
        "findings": [{"ipa": "IPA/1", "field": "Shipper · Name", "note": "-> Technical team (Nanonets)"}]}))
    data = DR.build(tmp_path, day)
    ind, jpn = data["sections"][0], data["sections"][1]
    assert set(ind["regression"]["cases"]) == {"REG-001", "REG-002"} and set(jpn["regression"]["cases"]) == {"SEA-JPN-001"}
    assert ind["regression"]["counts"] == {"Passed": 2, "Failed": 0, "Review": 1, "Blocked": 0, "Error": 0}
    assert jpn["regression"]["counts"]["Blocked"] == 1 and jpn["regression"]["completion"] == 0.0     # blocked is never PASS
    assert data["sections"][3]["lin"]["by_class"]["Nanonets extraction issue"] == 1
    html = DR.render(data, tmp_path / "runs/_daily" / day)
    assert "Pending developer actions (1)" in html and "LIN PROD" in html and "writes 0" in html
