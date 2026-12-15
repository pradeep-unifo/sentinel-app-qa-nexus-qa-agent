"""Offline tests for jr_upload_check.py (no network, no browser, nothing is sent).
Run:  .venv/bin/python -m pytest knowledge_base/india/job_report/test_jr_upload_check.py -q
"""
import base64
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jr_upload_check as jr  # noqa: E402

SUBJ = jr.SUBJECT


def row(ipa, subject, received, sender="pradeep.e@unifo.in"):
    return jr.parse_row_text(f"{ipa}\n{subject}\n{sender}\n{received}", subject)


def test_subject_must_hold_the_compulsory_phrase():
    assert jr.subject_matches("FW: LOGISTEED INDIA PRIVATE LIMITED - LOGISTEED INDIA PRIVATE LIMITED | CHENNAI - (UNI) - PreAlert AI Not Uploaded (Daily) Shipment Profile Report", SUBJ)
    assert jr.subject_matches("prealert  ai not uploaded (daily)   shipment profile report", SUBJ)          # case and spacing do not matter
    assert not jr.subject_matches("FJ-0002594 pre-alert", SUBJ)


def test_parse_received_variants():
    assert jr.parse_received("23-11-2026 02:15 PM") == datetime(2026, 11, 23, 14, 15)
    assert jr.parse_received("23-11-2026 12:05 AM") == datetime(2026, 11, 23, 0, 5)
    assert jr.parse_received("01-12-2026 14:15") == datetime(2026, 12, 1, 14, 15)
    assert jr.parse_received("01-12-2026 02:15:30 pm") == datetime(2026, 12, 1, 14, 15, 30)
    assert jr.parse_received("no date here") is None


def test_parse_row_text():
    r = jr.parse_row_text("IPA/3050/2026-27\nLOGISTEED INDIA PRIVATE LIMITED - LOGISTEED INDIA PRIVATE LIMITED | CHENNAI - (UNI) - PreAlert AI Not Uploaded (Daily) Shipment Profile Report\npradeep.e@unifo.in\n01-12-2026 12:10 PM")
    assert r.ipa == "IPA/3050/2026-27" and r.sender == "pradeep.e@unifo.in" and r.received == datetime(2026, 12, 1, 12, 10)
    assert r.subject.endswith("PreAlert AI Not Uploaded (Daily) Shipment Profile Report")


def test_to_ui_clock_converts_utc_to_ist():
    sent = datetime(2026, 12, 1, 6, 20, 15, tzinfo=timezone.utc)
    assert jr.to_ui_clock(sent, "Asia/Kolkata") == datetime(2026, 12, 1, 11, 50, 15)


def test_found_when_latest_row_is_after_the_mail():
    sent_ui = datetime(2026, 12, 1, 11, 50, 15)
    rows = [row("IPA/1/2026-27", SUBJ, "01-12-2026 11:52 AM"), row("IPA/0/2026-27", SUBJ, "27-11-2026 10:00 AM")]
    v = jr.decide(rows, SUBJ, sent_ui)
    assert v.found and v.row.ipa == "IPA/1/2026-27"
    assert [r.ipa for r in v.earlier] == ["IPA/0/2026-27"]                    # the old upload is listed, not counted


def test_latest_of_several_fresh_rows_is_chosen():
    sent_ui = datetime(2026, 12, 1, 11, 50, 0)
    rows = [row("IPA/1/2026-27", SUBJ, "01-12-2026 11:51 AM"), row("IPA/2/2026-27", SUBJ, "01-12-2026 11:55 AM")]
    assert jr.decide(rows, SUBJ, sent_ui).row.ipa == "IPA/2/2026-27"


def test_not_found_when_only_older_uploads_exist():
    sent_ui = datetime(2026, 12, 1, 11, 50, 15)
    v = jr.decide([row("IPA/0/2026-27", SUBJ, "27-11-2026 10:00 AM")], SUBJ, sent_ui)
    assert not v.found and "older than the mail" in v.reason and len(v.earlier) == 1


def test_minute_precision_tolerance():
    sent_ui = datetime(2026, 12, 1, 11, 50, 50)                              # sent at 11:50:50, UI shows 11:50 -> still the same upload
    assert jr.decide([row("IPA/1/2026-27", SUBJ, "01-12-2026 11:50 AM")], SUBJ, sent_ui).found
    assert not jr.decide([row("IPA/1/2026-27", SUBJ, "01-12-2026 11:47 AM")], SUBJ, sent_ui).found


def test_not_found_without_matching_rows_or_dates():
    sent_ui = datetime(2026, 12, 1, 11, 50, 0)
    assert not jr.decide([], SUBJ, sent_ui).found
    assert not jr.decide([row("IPA/9/2026-27", "something else", "01-12-2026 11:55 AM")], SUBJ, sent_ui).found
    nodate = jr.parse_row_text("IPA/5/2026-27\n" + SUBJ + "\nx@y.com", SUBJ)
    assert "readable" in jr.decide([nodate], SUBJ, sent_ui).reason


def test_org_claim_is_read_from_the_id_token_cookie():
    payload = base64.urlsafe_b64encode(json.dumps({jr.ORG_CLAIM: "UNI"}).encode()).decode().rstrip("=")
    assert jr.org_from_cookies([{"name": jr.ID_TOKEN_COOKIE, "value": f"h.{payload}.s"}]) == "UNI"
    assert jr.org_from_cookies([]) == ""


def test_build_message(tmp_path):
    f = tmp_path / "x.xlsx"
    f.write_bytes(b"PK\x03\x04data")
    m = jr.build_message(f, jr.TO_ADDRESS, SUBJ, "")
    assert m["To"] == jr.TO_ADDRESS and m["Subject"] == SUBJ
    att = [p for p in m.iter_attachments()]
    assert len(att) == 1 and att[0].get_filename() == "x.xlsx"


def _paths(tmp_path):
    return ["--out-root", str(tmp_path / "out"), "--report", str(tmp_path / "report.html")]


def test_subject_without_phrase_is_refused(tmp_path):
    assert jr.main(["--subject", "random", "--file", __file__] + _paths(tmp_path)) == 2
    html = (tmp_path / "report.html").read_text()
    assert "ERROR" in html and "must contain" in html                        # the failed run is in the report too


def test_dry_run_sends_nothing_and_writes_nothing(tmp_path):
    f = tmp_path / "x.xlsx"
    f.write_bytes(b"PK")
    assert jr.main(["--file", str(f), "--dry-run"] + _paths(tmp_path)) == 0
    assert not (tmp_path / "out").exists() and not (tmp_path / "report.html").exists()


def test_report_is_rewritten_after_every_run(tmp_path):
    import jr_report
    hist, rep = tmp_path / "h.json", tmp_path / "r.html"
    jr_report.write_report(hist, rep, None, "now")
    assert "No run has been recorded yet" in rep.read_text()
    found = {"started": "01-12-2026 12:00:00", "status": "FOUND", "reason": "ok", "mode": "Send + check", "message_id": "m1", "subject": SUBJ,
             "row": {"ipa": "IPA/9/2026-27", "subject": SUBJ, "sender": "a@b.com", "received_text": "01-12-2026 12:02 PM"}, "looks": [], "mail_time_ui": "01-12-2026 12:00:10"}
    jr_report.write_report(hist, rep, found, "t1")
    html = rep.read_text()
    assert "IPA/9/2026-27" in html and "A Job Report upload was seen" in html and 'http-equiv="refresh"' in html
    jr_report.write_report(hist, rep, {**found, "started": "02-12-2026 09:00:00", "status": "NOT FOUND", "row": None, "reason": "none"}, "t2")
    assert len(jr_report.load_history(hist)) == 2 and html != rep.read_text()


def test_report_escapes_html(tmp_path):
    import jr_report
    rec = {"started": "x", "status": "ERROR", "reason": "<script>alert(1)</script>", "mode": "m", "subject": "<b>s</b>", "row": None, "looks": []}
    jr_report.write_report(tmp_path / "h.json", tmp_path / "r.html", rec, "now")
    html = (tmp_path / "r.html").read_text()
    assert "<script>alert" not in html and "&lt;script&gt;" in html


def test_environment_switch():
    import jr_upload_check as m
    argv = ["x", "--env", "prod", "--yes"]
    assert m.env_from_argv(argv, {}) == "prod" and argv == ["x", "--yes"]
    assert m.env_from_argv(["x"], {}) == "uat" and m.env_from_argv(["x"], {"JR_ENV": "prod"}) == "prod"
    try:
        m.env_from_argv(["--env", "nope"], {})
        assert False
    except SystemExit:
        pass
    try:
        m.apply_env("prod")
        assert m.BASE_URL == "https://sentinel.unifo.in" and m.TO_ADDRESS == "prealert.nexus@unifo.in" and "dubai_prod" in m.SESSION_FILE
        assert m.REPORT_FILE.name == "EXECUTION_REPORT_PROD.html" and str(m.OUT_ROOT).endswith("output/prod")
    finally:
        m.apply_env("uat")
    assert m.BASE_URL == "https://uat.sentinel.unifo.in" and m.OUT_ROOT.name == "output"
