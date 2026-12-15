"""Offline tests for jr_phase2.py (no network, no browser).
Run:  .venv/bin/python -m pytest knowledge_base/india/job_report -q
"""
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jr_phase2 as p2  # noqa: E402
import jr_report  # noqa: E402


def make_xlsx(path, header, rows):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Shipment Profile Report"])            # a title line above the header
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(path)


def test_read_job_report_finds_columns_and_mot(tmp_path):
    f = tmp_path / "jr.xlsx"
    make_xlsx(f, ["Consol ID", "Shipment ID", "Mode", "Master", "House Ref"],
              [["C1", "S1", "AIR", "157-1", "H1"], ["c 2", "s2", "Sea", "M2", "H2"], [None, None, None, None, None]])
    jr = p2.read_job_report(f)
    assert [(r["master_job"], r["house_job"], r["mot"]) for r in jr["rows"]] == [("C1", "S1", "AIR"), ("C2", "S2", "SEA")]
    assert jr["mots"] == ["AIR", "SEA"] and jr["columns"]["master_job"] == "Consol ID" and jr["columns"]["house_job"] == "Shipment ID"


def test_read_job_report_without_job_column_names_the_headers(tmp_path):
    f = tmp_path / "jr.xlsx"
    make_xlsx(f, ["Foo", "Bar"], [[1, 2]])
    with pytest.raises(ValueError) as e:
        p2.read_job_report(f)
    assert "Foo" in str(e.value)


def test_mot_helpers():
    assert p2.norm_mot("a") == "AIR" and p2.norm_mot("Ocean") == "SEA" and p2.norm_mot("rail") == "RAIL"
    assert p2.detect_mot("IPA/1 pre-alert  Air  something") == "AIR" and p2.detect_mot("nothing here") == ""


def test_expected_jobs_master_uses_consol_house_uses_shipment():
    rows = [{"master_job": "C1", "house_job": "S1", "mot": "AIR"}, {"master_job": "C2", "house_job": "S2", "mot": "SEA"}, {"master_job": "", "house_job": "S3", "mot": ""}]
    assert p2.expected_jobs(rows, "AIR", "Master") == (["C1"], ["C2"])
    assert p2.expected_jobs(rows, "AIR", "House") == (["S1", "S3"], ["S2"])
    assert p2.expected_jobs(rows, "", "House") == (["S1", "S2", "S3"], [])


def test_pick_is_random_but_repeatable_and_respects_mot():
    c = [{"ipa": f"I{i}", "mot": "AIR" if i % 2 else "SEA"} for i in range(10)] + [{"ipa": "U", "mot": ""}]
    assert p2.pick_prealert(c, "AIR", random.Random(1)) == p2.pick_prealert(c, "AIR", random.Random(1))
    assert all(p2.pick_prealert(c, "SEA", random.Random(s))["mot"] == "SEA" for s in range(20))
    assert p2.pick_prealert(c, "RAIL", random.Random(1)) is None
    assert p2.pick_prealert([{"ipa": "U", "mot": ""}], "", random.Random(1))["ipa"] == "U"      # nothing readable: still picks one
    assert p2.pick_prealert([], "", random.Random(1)) is None


def test_default_pick_stays_inside_the_job_report_mot():
    c = [{"ipa": f"I{i}", "mot": "AIR" if i % 2 else "SEA"} for i in range(20)] + [{"ipa": "U", "mot": ""}]
    for seed in range(50):
        assert p2.pick_prealert(c, "", random.Random(seed), allowed=["AIR"])["mot"] == "AIR"      # a Sea job (or an unreadable one) is never picked
    assert p2.pick_prealert([{"ipa": "S", "mot": "SEA"}], "", random.Random(1), allowed=["AIR"]) is None


def test_judge_all_present_is_pass():
    j = p2.judge(["FJ0001 | Air", "FJ0002"], ["FJ0001", "FJ0002"], ["S9"])
    assert j["verdict"] == "PASS" and not j["missing"]


def test_judge_some_missing_is_review_and_none_is_fail():
    assert p2.judge(["FJ0001"], ["FJ0001", "FJ0002"], [])["verdict"] == "REVIEW"
    j = p2.judge(["OTHER1", "OTHER2"], ["FJ0001"], [])
    assert j["verdict"] == "REVIEW" and j["missing"] == ["FJ0001"] and "already be assigned" in j["reason"]      # not a defect: a chosen job is not offered elsewhere


def test_judge_other_mot_job_shown_is_fail():
    j = p2.judge(["FJ0001", "S9"], ["FJ0001"], ["S9"])
    assert j["verdict"] == "FAIL" and j["other_mot_seen"] == ["S9"]


def test_judge_nothing_expected_and_other_mot_hidden_is_pass():
    assert p2.judge(["CALIN1 | SALIN1 | SEA"], [], ["AUT1"])["verdict"] == "PASS"       # an Air-only report, a Sea pre-alert: the Air job must not show
    assert p2.judge(["AUT1 | AIR"], [], ["AUT1"])["verdict"] == "FAIL"


def test_report_mode_falls_back_to_a_cell_that_says_air(tmp_path):
    f = tmp_path / "jr.xlsx"
    make_xlsx(f, ["Consol ID", "Shipment ID", "Mode", "Load"], [["C1", "S1", None, "AIR"]])
    assert p2.read_job_report(f)["rows"][0]["mot"] == "AIR"


def test_judge_empty_and_no_data_and_no_expected():
    assert p2.judge([], ["FJ1"], [])["verdict"] == "NOT VERIFIABLE"
    assert p2.judge(["No data found"], ["FJ1"], [])["verdict"] == "FAIL"
    assert p2.judge(["FJ1"], [], [])["verdict"] == "REVIEW"


def test_overall():
    assert p2.overall([{"verdict": "PASS"}, {"verdict": "PASS"}]) == "PASS"
    assert p2.overall([{"verdict": "PASS"}, {"verdict": "REVIEW"}]) == "REVIEW"
    assert p2.overall([{"verdict": "FAIL"}, {"verdict": "PASS"}]) == "FAIL"
    assert p2.overall([]) == "NOT VERIFIABLE"


def test_gate():
    now = datetime(2026, 12, 2, 12, 0, 0)
    fmt = lambda d: d.strftime("%d-%m-%Y %H:%M:%S")
    assert not p2.gate([], now)[0]
    assert not p2.gate([{"status": "NOT FOUND", "started": fmt(now)}], now)[0]
    assert p2.gate([{"status": "FOUND", "started": fmt(now - timedelta(hours=1)), "row": {"ipa": "IPA/1"}}], now)[0]
    assert not p2.gate([{"status": "FOUND", "started": fmt(now - timedelta(hours=30))}], now)[0]
    assert not p2.gate([{"phase": 2, "status": "PASS", "started": fmt(now)}], now)[0]        # a Phase 2 record is not a Phase 1 FOUND


def test_phase2_run_stops_at_the_gate_and_is_reported(tmp_path):
    rc = p2.main(["--file", str(tmp_path / "none.xlsx"), "--out-root", str(tmp_path / "out"), "--report", str(tmp_path / "r.html"), "--root", str(tmp_path)])
    assert rc == 2
    html = (tmp_path / "r.html").read_text()
    assert "Phase 2" in html and "no Phase 1 check has been recorded" in html


def test_report_shows_both_phases(tmp_path):
    hist, rep = tmp_path / "h.json", tmp_path / "r.html"
    p1rec = {"started": "02-12-2026 11:56:20", "status": "FOUND", "reason": "ok", "mode": "Send + check", "message_id": "m1", "subject": "S",
             "row": {"ipa": "IPA/3279/2026-27", "subject": "S", "sender": "a@b.com", "received_text": "02-12-2026 11:56:21 AM"}, "looks": [], "mail_time_ui": "02-12-2026 11:56:21"}
    p2rec = {"phase": 2, "started": "02-12-2026 12:30:00", "status": "REVIEW", "reason": "Master: PASS; House: REVIEW", "file": "x.xlsx", "evidence": str(tmp_path),
             "picked": {"ipa": "IPA/3100/2026-27", "subject": "Air pre-alert", "mot": "AIR"}, "expected_jobs": ["FJ1"], "other_mot_jobs": ["S1"],
             "records": [{"kind": "Master", "verdict": "PASS", "options_count": 3, "present": ["FJ1"], "missing": [], "other_mot_seen": [], "reason": "ok"},
                         {"kind": "House", "verdict": "REVIEW", "options_count": 3, "present": [], "missing": ["FJ1"], "other_mot_seen": ["S1"], "reason": "x"}]}
    jr_report.write_report(hist, rep, p1rec, "t")
    jr_report.write_report(hist, rep, p2rec, "t")
    html = rep.read_text()
    assert "IPA/3279/2026-27" in html                       # Phase 1 tiles still describe Phase 1, not the Phase 2 record
    assert "IPA/3100/2026-27" in html and "Job Number dropdown" in html and "Other-MOT" in html


def test_mot_filter_leak_makes_the_run_fail():
    main_ok = [{"verdict": "PASS"}, {"verdict": "PASS"}]
    assert p2.overall([{"verdict": p2.overall(main_ok)}, {"verdict": "PASS"}]) == "PASS"
    leak = p2.judge(["AUT1 | AIR"], [], ["AUT1"])                   # an Air job listed on a Sea pre-alert
    assert leak["verdict"] == "FAIL" and p2.overall([{"verdict": p2.overall(main_ok)}, {"verdict": leak["verdict"]}]) == "FAIL"


def test_report_shows_the_mot_filter_block(tmp_path):
    rec = {"phase": 2, "started": "x", "status": "PASS", "reason": "r", "file": "f", "evidence": str(tmp_path), "picked": {"ipa": "IPA/1", "subject": "s", "mot": "AIR"},
           "expected_jobs": [], "other_mot_jobs": [], "records": [],
           "mot_filter": {"status": "PASS", "reason": "Master: PASS; House: PASS", "picked": {"ipa": "IPA/2", "subject": "sea", "mot": "SEA"},
                          "records": [{"kind": "Master", "verdict": "PASS", "other_mot_seen": [], "reason": "hidden"}]}}
    jr_report.write_report(tmp_path / "h.json", tmp_path / "r.html", rec, "now")
    html = (tmp_path / "r.html").read_text()
    assert "MOT filter check" in html and "IPA/2" in html


def test_assigned_values_ignores_the_placeholder():
    recs = [{"kind": "Master", "value": "AUT1212121212"}, {"kind": "House", "value": "Job Number"}, {"kind": "X", "value": ""}]
    assert p2.assigned_values(recs) == {"Master": "AUT1212121212"}


def test_screening_uses_a_pre_alert_only_when_both_rows_are_free():
    free = [{"kind": "Master", "found": True, "cell": "Job Number"}, {"kind": "House", "found": True, "cell": "Job Number"}]
    assert p2.screen_prealert(free)["usable"]
    pushed = [{"kind": "Master", "found": False, "cell": "CALIN0001242"}, {"kind": "House", "found": True, "cell": "Job Number"}]
    sc = p2.screen_prealert(pushed)
    assert not sc["usable"] and "already has Job Number CALIN0001242" in sc["master"]          # a locked row with a number shown as plain text
    assert not p2.screen_prealert([free[0]])["usable"]                                          # no House row
    assert "no House row" in p2.screen_prealert([free[0]])["house"]
    draft_only = [free[0], {"kind": "House", "found": False, "cell": ""}]
    assert p2.screen_prealert(draft_only)["house"] == "no Job Number control" and not p2.screen_prealert(draft_only)["usable"]
    either = [{"kind": "Master", "found": True, "cell": "Job Number"}, {"kind": "House", "found": True, "cell": "SALIN1"}]
    assert not p2.screen_prealert(either)["usable"]                                             # one row with a job number is enough to skip
