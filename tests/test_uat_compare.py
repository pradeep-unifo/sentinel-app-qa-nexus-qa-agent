import csv
from pathlib import Path
from nexus_agent import uat_compare as UC

COLS = ["case_id", "ipa", "source", "section", "field", "expected_from_document", "shown_in_nexus", "result", "note"]

def _w(d: Path, name: str, rows):
    (d / "_reports").mkdir(parents=True, exist_ok=True)
    with (d / "_reports" / name).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(COLS); w.writerows(rows)

def test_classes(tmp_path):
    prod, uat = tmp_path / "prod", tmp_path / "uat"
    _w(prod, "house_data_1.csv", [["C1", "IPA/1", "", "", "Airport", "MXP", "MXF", "FAIL", ""],
                                  ["C1", "IPA/1", "", "", "Name", "A", "B", "REVIEW", ""],
                                  ["C1", "IPA/1", "", "", "Delivery", "X", "", "FAIL", ""],
                                  ["C1", "IPA/1", "", "", "BillNo", "N1", "N1", "PASS", ""]])
    _w(uat, "house_data_1.csv", [["C1", "IPA/9", "", "", "Airport", "MXP", "MXP", "PASS", ""],
                                 ["C1", "IPA/9", "", "", "Name", "A", "B", "FAIL", ""],
                                 ["C1", "IPA/9", "", "", "BillNo", "N1", "MTO", "FAIL", ""]])
    rows, uonly = UC.compare(prod, uat, ["C1"])
    cls = {r["field"]: r["class"] for r in rows}
    assert cls == {"Airport": "PROD only", "Name": "Both", "Delivery": "UAT not compared"}
    assert [r["field"] for r in uonly] == ["BillNo"]
    assert UC.write_csv(prod, rows, uonly).exists()

def test_newest_row_wins(tmp_path):
    import os, time
    prod, uat = tmp_path / "prod", tmp_path / "uat"
    _w(prod, "house_data_1.csv", [["C1", "IPA/1", "", "", "F", "x", "y", "FAIL", ""]])
    time.sleep(0.01)
    _w(prod, "house_data_2.csv", [["C1", "IPA/1", "", "", "F", "x", "x", "PASS", ""]])
    os.utime(prod / "_reports" / "house_data_2.csv", None)
    rows, _ = UC.compare(prod, uat, ["C1"])
    assert rows == []
