"""Offline tests for jr_phase4.py (no network, no browser, nothing is sent)."""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jr_phase4 as p3  # noqa: E402
import jr_report  # noqa: E402

ROW = {"master_job": "AUT1212121212", "house_job": "AUT32223232", "mot": "AIR", "master": "157-39465392", "house": "HYT552523223"}


def recs(m_job="AUT1212121212", h_job="AUT32223232", m_bill="157-39465392", h_bill="HYT552523223"):
    return [{"kind": "Master", "cell": m_job, "bill": m_bill}, {"kind": "House", "cell": h_job, "bill": h_bill}]


def test_ref_and_helpers():
    assert p3.ref_from_name("FJ-0002594 - JR_Single_Consolidated.pdf") == "FJ-0002594" and p3.ref_from_name("x.pdf") == "x"
    assert p3.progress_of("IPA/1 ... 100% Pending") == 100 and p3.progress_of("no bar") is None


def test_mapping_pass_when_both_jobs_match_by_bill():
    m = p3.judge_mapping(recs(), [ROW])
    assert m["status"] == "PASS" and all(o["ok"] for o in m["rows"]) and m["report_row"] is ROW


def test_mapping_fail_when_wrong_swapped_or_empty():
    assert p3.judge_mapping(recs(m_job="AUT32223232", h_job="AUT1212121212"), [ROW])["status"] == "FAIL"        # swapped
    assert "swapped" in p3.judge_mapping(recs(m_job="AUT32223232", h_job="AUT1212121212"), [ROW])["reason"]
    assert p3.judge_mapping(recs(m_job="OTHER1"), [ROW])["status"] == "FAIL"                                       # wrong number
    empty = p3.judge_mapping(recs(m_job="Job Number", h_job=""), [ROW])
    assert empty["status"] == "FAIL" and "no job number" in empty["reason"]


def test_mapping_review_when_bills_do_not_match_the_report():
    m = p3.judge_mapping(recs(m_bill="OTHER", h_bill="OTHER2"), [ROW])
    assert m["status"] == "REVIEW" and "only row" in m["matched_by"] or "one row" in m["matched_by"]
    two = [ROW, {**ROW, "master": "X", "house": "Y"}]
    assert p3.judge_mapping(recs(m_bill="Q", h_bill="Z"), two)["status"] == "FAIL"                                # no row can be matched


def test_mapping_needs_both_rows():
    assert p3.judge_mapping([{"kind": "Master", "cell": "A", "bill": "B"}], [ROW])["status"] == "FAIL"


def test_created_checks():
    row = {"ipa": "IPA/3300/2026-27", "text": "IPA/3300/2026-27 ... 100% Pending"}
    assert p3.judge_created(row, recs())["status"] == "PASS"
    assert p3.judge_created({**row, "text": "58% Pending"}, recs())["status"] == "FAIL"
    assert p3.judge_created(None, [])["status"] == "FAIL"
    assert p3.judge_created(row, recs()[:1])["status"] == "FAIL"                                                   # no House row


def test_overall_needs_created_and_mapped():
    ok, bad = {"status": "PASS"}, {"status": "FAIL"}
    assert p3.overall(ok, {"status": "PASS"}) == "PASS" and p3.overall(bad, {"status": "PASS"}) == "FAIL" and p3.overall(ok, {"status": "REVIEW"}) == "REVIEW"


def test_gate():
    now = datetime(2026, 12, 2, 14, 0, 0)
    f = lambda d: d.strftime("%d-%m-%Y %H:%M:%S")
    assert not p3.gate([], now)[0]
    assert not p3.gate([{"phase": 3, "status": "REVIEW", "started": f(now)}], now)[0]
    assert p3.gate([{"phase": 3, "status": "PASS", "started": f(now - timedelta(hours=2))}], now)[0]
    assert not p3.gate([{"phase": 3, "status": "PASS", "started": f(now - timedelta(hours=30))}], now)[0]


def test_preAlert_mail_has_the_org_line(tmp_path):
    pdf = tmp_path / "FJ-0000001 - x.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    m = p3.build_prealert(pdf, p3.PREALERT_TO, "s", "FJ-0000001", "UNI")
    assert m["To"] == p3.PREALERT_TO and m.get_body().get_content().splitlines()[0] == "Org:UNI" and m["Importance"] == "High"
    assert [a.get_filename() for a in m.iter_attachments()] == [pdf.name]


def test_dry_run_and_gate_stop_are_reported(tmp_path):
    pdf = tmp_path / "FJ-0000001 - x.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    base = ["--pdf", str(pdf), "--out-root", str(tmp_path / "out"), "--report", str(tmp_path / "r.html"), "--root", str(tmp_path)]
    assert p3.main(base + ["--dry-run"]) == 0 and not (tmp_path / "out").exists()
    assert p3.main(base) == 2
    assert "no Phase 3 run has been recorded" in (tmp_path / "r.html").read_text()


def test_report_has_the_three_steps_and_phase3(tmp_path):
    rec = {"phase": 4, "started": "02-12-2026 14:00:00", "status": "PASS", "reason": "ok", "file": "f.pdf", "subject": "s", "message_id": "m", "evidence": str(tmp_path),
           "prealert": {"ipa": "IPA/3300/2026-27", "received": "02-12-2026 02:05 PM", "mot": "AIR"}, "preflight": {"pre_alerts": [], "others": []},
           "created": {"status": "PASS", "checks": [{"check": "row", "ok": True, "detail": "IPA/3300"}]},
           "mapping": {"status": "PASS", "reason": "fine", "matched_by": "both", "report_row": ROW,
                       "rows": [{"kind": "Master", "bill": "157", "shown": "A", "expected": "A", "ok": True, "note": "matches"}]}}
    jr_report.write_report(tmp_path / "h.json", tmp_path / "r.html", rec, "now")
    html = (tmp_path / "r.html").read_text()
    assert "Step 3" in html and "IPA/3300/2026-27" in html and "Job created?" in html and "Job numbers mapped" in html


def test_line_break_in_the_job_report_cell_is_not_a_mismatch():
    row = {**ROW, "house_job_raw": "AUT32223232\n", "master_job_raw": "AUT1212121212"}          # the tester typed a line break after the Shipment ID
    m = p3.judge_mapping(recs(h_job="AUT32223232&#10;"), [row])
    assert m["status"] == "PASS" and m["rows"][1]["ok"] and "line break" in m["rows"][1]["note"] and "&#10;" in m["rows"][1]["note"]


def test_stray_text_not_in_the_source_is_still_a_fail():
    row = {**ROW, "house_job_raw": "AUT32223232", "master_job_raw": "AUT1212121212"}              # the cell is clean
    m = p3.judge_mapping(recs(h_job="AUT32223232&#10;"), [row])
    assert m["status"] == "FAIL" and "no line break" in m["reason"]
    assert p3.judge_mapping(recs(h_job="AUT32223232&#10;"), [ROW])["status"] == "FAIL"            # no raw value known: strict


def test_tester_can_declare_the_line_break():
    m = p3.judge_mapping(recs(h_job="AUT32223232&#10;"), [ROW], accept_line_break=True)
    assert m["status"] == "PASS" and "declared by the tester" in m["rows"][1]["note"]
    assert p3.judge_mapping(recs(h_job="AUT32223232&#10;"), [ROW])["status"] == "FAIL"            # without the declaration it stays a FAIL
    assert p3.judge_mapping(recs(h_job="AUT32223232XYZ"), [ROW], accept_line_break=True)["status"] == "FAIL"   # other extra text is never accepted


def test_job_report_and_document_mails_never_share_a_subject():
    import jr_upload_check as p1
    doc = p3.SUBJECT_TEMPLATE.format(ref="doc10926720261113153240")
    assert doc != p1.SUBJECT and p1.REQUIRED_PHRASE not in doc


def test_a_lone_dash_in_the_job_number_column_counts_as_empty():
    import jr_phase2 as p2
    assert p2._shown({"cell": "-"}) == "" and p2._shown({"cell": "–"}) == "" and p2._shown({"cell": "Job Number"}) == ""
    assert p2._shown({"cell": "SSLIN0001070"}) == "SSLIN0001070"
    r = p3.judge_multi([{"kind": "Master", "cell": "AUT1212121212", "bill": "157-39465392"},
                        {"kind": "House", "cell": "AUT32223232", "bill": "HYT552523223"},
                        {"kind": "House", "cell": "-", "bill": "UNKNOWN999"}], [ROW])
    assert not any(o["shown"] for o in r["rows"] if o["bill"] == "UNKNOWN999")


def test_phase5_judge_and_cases():
    import jr_phase5 as p5
    import jr_phase5_cases as c5
    ok = [{"kind": "Master", "bill": "BCN/MAA/06983", "shown": "CSLIN0000408"}, {"kind": "House", "bill": "1605213872", "shown": "SSLIN0001070"},
          {"kind": "House", "bill": "CODE68138100", "shown": "-"}]
    assert p5.judge_case("mapped", ok)[0] == "PASS" and p5.judge_case("none", ok)[0] == "FAIL"
    empty = [{"kind": "Master", "bill": "BCN/MAA/06983", "shown": "-"}, {"kind": "House", "bill": "1605213872", "shown": "Job Number"}]
    assert p5.judge_case("none", empty)[0] == "PASS" and p5.judge_case("mapped", empty)[0] == "FAIL"
    assert p5.judge_case("mapped", [{"kind": "Master", "bill": "x", "shown": ""}])[0] == "ERROR"
    assert [x["id"] for x in p5.select("")][0] == "A-01" and all(x["expect"] != "none" for x in p5.select("")) and len(p5.select("")) == 12 and len(c5.CASES) == 25
    assert p5.judge_case("house_only", [{"kind": "Master", "bill": "x", "shown": "-"}, {"kind": "House", "bill": "1605213872", "shown": "SSLIN0001070"}])[0] == "PASS"


def test_phase5_delete_guard():
    import jr_phase5_delete as d
    from datetime import datetime
    now, subj = datetime(2026, 12, 17, 15, 0), "Job Report automation | Pre-Alert Sea_JR_Consolidate_Doc | CONSOLIDATED"
    ok = lambda **k: d.may_delete(**{"env": "prod_lin", "ipa": "IPA/80/2026-27", "expected_ipa": "IPA/80/2026-27", "subject": subj, "received": datetime(2026, 12, 17, 15, 2), "not_before": now, **k})[0]
    assert ok()
    assert not ok(env="dubai_prod") and not ok(ipa="IPA/81/2026-27") and not ok(protected=("IPA/80/2026-27",))
    assert not ok(received=datetime(2026, 12, 17, 14, 59)) and not ok(received=None)
    assert not ok(subject="SEA-REG-001 | QA agent trigger / Don't delete / Regression testing | Pre-Alert FJ-0001380")
    assert not ok(subject="Job Report automation | Pre-Alert RT-263 | CONSOLIDATED")
    assert not ok(subject="IPA-3213-2026-27")


def test_phase5_air_profile_and_po_cases(tmp_path):
    import json
    import jr_phase5 as p5
    import jr_phase5_cases as c5
    import jr_phase2 as p2
    job = {"master": "157-39465392", "house": "HYT552523223", "consignor_code": "SHPR01", "consignor": "ACME EXPORTS LTD", "consignee": "BETA IMPORTS PVT LTD", "origin": "CNPVG",
           "destination": "INHYD", "invoice": "INV-555", "po": "PO-4455", "shipment_id": "SALIN0009999", "consol_id": "CALIN0009999", "pdf": str(tmp_path / "x.pdf")}
    f = tmp_path / "air.json"
    f.write_text(json.dumps(job))
    prof = c5.air_profile(f)
    ids = [c["id"] for c in prof["cases"]]
    assert prof["mot"] == "AIR" and {"B-13", "C-11", "C-12"} <= set(ids) and len(ids) == 28
    paths = c5.build_all(prof["template"], tmp_path / "rep", prof)
    row = p2.read_job_report(paths[0])
    assert len(row["rows"]) == 1 and row["rows"][0]["house_job"] == "SALIN0009999" and row["rows"][0]["master_job"] == "CALIN0009999"
    ok = [{"kind": "Master", "bill": "157-39465392", "shown": "CALIN0009999"}, {"kind": "House", "bill": "HYT552523223", "shown": "SALIN0009999"}]
    assert p5.judge_case("mapped", ok, prof)[0] == "PASS"
    del job["invoice"]
    f.write_text(json.dumps(job))
    try:
        c5.air_profile(f)
        raise AssertionError("a missing field must stop")
    except SystemExit:
        pass
