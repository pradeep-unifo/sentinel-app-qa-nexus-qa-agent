"""Stage 1 of the reporting redesign: run ID, lifecycle, one result collector, idempotent finalise (no Nexus, no emails)."""
import csv
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from nexus_agent import execution as EX


class Cfg:
    def __init__(self, root, tenant):
        self.runs_dir = root / ("runs" if tenant == "india" else f"runs/{tenant}")
        self.tenant = tenant
        self.profile = "uat"
        self.base_url = "https://uat.example"
        self.settings = {"nexus": {"organisation_code": {"india": "UNI", "japan": "LJP", "dubai": "LAE"}[tenant]}}


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.delenv(EX.ENV_RUN, raising=False)
    return Cfg(tmp_path, "dubai")


def test_run_ids_are_unique_per_tenant_and_day(cfg, tmp_path):
    a, b = EX.Run.start(cfg), EX.Run.start(cfg)
    assert a.run_id.startswith("DXB-") and a.run_id.endswith("-001") and b.run_id.endswith("-002")
    j = EX.Run.start(Cfg(tmp_path, "japan"))
    assert j.run_id.startswith("JPN-") and j.run_id.endswith("-001")          # tenants never share numbers or folders
    assert a.dir != j.dir and a.manifest()["state"] == "RUNNING"


def test_parallel_starts_get_different_ids(cfg):
    with ThreadPoolExecutor(6) as ex:
        ids = list(ex.map(lambda _: EX.Run.start(cfg).run_id, range(6)))
    assert len(set(ids)) == 6


def test_command_attaches_to_runner_run_of_same_tenant_only(cfg, tmp_path, monkeypatch):
    runner = EX.Run.start(cfg, "runner", owned=False)
    monkeypatch.setenv(EX.ENV_RUN, runner.run_id)
    joined = EX.Run.open(cfg, "validate", "SEA-DXB-001")
    assert joined.run_id == runner.run_id and not joined.owned
    other = EX.Run.open(Cfg(tmp_path, "japan"), "validate")                   # Japan never joins a Dubai run
    assert other.run_id.startswith("JPN-") and other.owned


def _feed(run):
    EX._current = run
    EX.record_preflight({"DXB-001": [], "DXB-002": [{"tab": "Pre-Alerts", "ipa": "IPA/9/2026-27"}], "DXB-003": [], "DXB-004": []})
    EX.record_send([{"case_id": "DXB-001", "status": "SENT", "subject": "DXB-001 | x", "sent_at": "2026-11-27T10:00:00"},
                    {"case_id": "DXB-003", "status": "SENT", "subject": "DXB-003 | x", "sent_at": "2026-11-27T10:01:00"},
                    {"case_id": "DXB-004", "status": "DRY_RUN", "subject": "DXB-004 | x"}])
    EX.record_mapping([{"case_id": "DXB-001", "nexus_status": "CREATED_IN_NEXUS", "ipa": "IPA/1/2026-27", "verdict": "PASS",
                        "details": "MASTER: PASS", "appeared_after_s": 183},
                       {"case_id": "DXB-003", "nexus_status": "NOT_RECEIVED", "ipa": "", "verdict": "FAIL", "details": "no pre-alert"}],
                      started="2026-11-27T10:00:30")
    EX.record_checks("Master", [{"case_id": "DXB-001", "verdict": "PASS", "rows": [{"result": "PASS"}, {"result": "REVIEW"}]}])
    EX.record_checks("House", [{"case_id": "DXB-001", "verdict": "FAIL", "rows": [
        {"result": "FAIL", "field": "Routing · Airport Of Departure", "expected_from_document": "MXP", "shown_in_nexus": "MXF",
         "shot": "runs/x.png"}]}])


def test_statuses_and_not_executed(cfg):
    run = EX.Run.start(cfg)
    _feed(run)
    data = EX.build(run)
    by = {s["case_id"]: s for s in data["scenarios"]}
    assert by["DXB-001"]["status"] == "FAILED" and "Airport Of Departure" in by["DXB-001"]["failure_reason"]
    assert by["DXB-001"]["needs_a_look"] == 1                                 # REVIEW counted, status unchanged by it
    assert by["DXB-002"]["status"] == "BLOCKED"
    assert by["DXB-003"]["status"] == "FAILED"                                # NOT_RECEIVED = FAILED (approved)
    assert {s["step"]: s["status"] for s in by["DXB-003"]["steps"]}["Document mapping"] == "NOT_EXECUTED"
    assert by["DXB-004"]["status"] == "SKIPPED"
    c = data["counts"]
    assert (c["total"], c["PASSED"], c["FAILED"], c["BLOCKED"], c["SKIPPED"]) == (4, 0, 2, 1, 1)
    assert c["pass_rate"] == 0.0 and c["pass_rate_basis"] == "PASSED / (scenarios - SKIPPED)"
    assert data["outcome"] == "FAILED"


def test_finalise_is_idempotent_and_counts_match_details(cfg):
    run = EX.Run.start(cfg)
    _feed(run)
    m1 = run.finalise()
    files = {p: p.read_bytes() for p in run.dir.rglob("*") if p.is_file() and not p.name.startswith(".")}
    m2 = run.finalise()
    assert m1["finalised_at"] == m2["finalised_at"]                            # second call: nothing rewritten
    assert files == {p: p.read_bytes() for p in run.dir.rglob("*") if p.is_file() and not p.name.startswith(".")}
    summary = list(csv.DictReader(open(run.dir / "report" / "summary.csv")))
    details = list(csv.DictReader(open(run.dir / "report" / "details.csv")))
    assert len(summary) == m1["counts"]["total"] == len({d["case_id"] for d in details})
    assert sum(r["status"] == "FAILED" for r in summary) == m1["counts"]["FAILED"]
    assert m1["state"] == "COMPLETED"


def test_late_results_refinalise_without_duplicates(cfg):
    run = EX.Run.start(cfg)
    _feed(run)
    run.finalise()
    EX.record_checks("House", [{"case_id": "DXB-001", "verdict": "PASS", "rows": [{"result": "PASS"}]}])   # a later re-check
    m = run.finalise()
    data = json.loads((run.dir / "data.json").read_text())
    house = [s for sc in data["scenarios"] if sc["case_id"] == "DXB-001" for s in sc["steps"] if s["step"] == "House fields"]
    assert len(house) == 1 and house[0]["status"] == "PASSED" and m["counts"]["total"] == 4


def test_interrupted_run_keeps_results(cfg):
    run = EX.Run.start(cfg)
    _feed(run)
    run._update(interrupted=True)
    m = run.finalise("INTERRUPTED")
    assert m["state"] == "INTERRUPTED" and m["outcome"] == "INTERRUPTED" and m["counts"]["total"] == 4


def test_empty_run_is_not_a_success(cfg):
    m = EX.Run.start(cfg).finalise()
    assert m["outcome"] == "NO SCENARIOS EXECUTED" and m["counts"]["total"] == 0 and m["counts"]["pass_rate"] is None


def test_report_failure_keeps_results_and_outcomes(cfg, monkeypatch):
    run = EX.Run.start(cfg)
    _feed(run)
    before = run.results.read_bytes()
    monkeypatch.setattr(EX, "write_outputs", lambda r, d: (_ for _ in ()).throw(OSError("disk full")))
    m = run.finalise()
    assert "disk full" in m["report_error"] and m["outcome"] == "FAILED" and run.results.read_bytes() == before


def test_attached_command_does_not_finalise(cfg, monkeypatch):
    runner = EX.Run.start(cfg, owned=False)
    monkeypatch.setenv(EX.ENV_RUN, runner.run_id)
    EX._current = EX.Run.open(cfg, "validate")
    EX.end("interrupted")                                                      # a child interrupted: flagged, the runner finalises
    m = runner.manifest()
    assert m["interrupted"] is True and m["state"] == "RUNNING"


def test_collector_is_silent_without_a_run():
    EX._current = None
    EX.record_send([{"case_id": "X", "status": "SENT"}])                       # never raises, never writes


def test_sent_but_not_checked_is_skipped_with_reason(cfg):
    run = EX.Run.start(cfg)
    EX._current = run
    EX.record_preflight({"SEA-DXB-012": []})
    EX.record_send([{"case_id": "SEA-DXB-012", "status": "SENT", "subject": "SEA-DXB-012 | x"}])
    s = EX.build(run)["scenarios"][0]
    assert s["status"] == "SKIPPED" and "not checked in Nexus" in s["failure_reason"]
    EX.record_mapping([{"case_id": "SEA-DXB-012", "nexus_status": "CREATED_IN_NEXUS", "verdict": "PASS", "details": "ok"}])
    assert EX.build(run)["scenarios"][0]["status"] == "PASSED"               # the Sea validation later in the same run


def test_untimed_copy_keeps_the_step_time(cfg):
    run = EX.Run.start(cfg)
    EX._current = run
    run.step("DXB-001", "Master fields", "PASSED", started="2026-11-27T10:00:00", ended="2026-11-27T10:00:40")
    run.step("DXB-001", "Master fields", "PASSED", ended="2026-11-27T10:05:00")        # the end-of-command copy (_note_bugs)
    st = EX.build(run)["scenarios"][0]["steps"][0]
    assert (st["started"], st["ended"]) == ("2026-11-27T10:00:00", "2026-11-27T10:00:40")


def test_report_shows_final_state(cfg):
    run = EX.Run.start(cfg)
    _feed(run)
    run.finalise()
    page = (run.dir / "report" / "index.html").read_text()
    assert '"final_state": "COMPLETED"' in page and "Regression run" in page


def test_automation_error_is_not_a_business_failure(cfg):
    run = EX.Run.start(cfg)
    EX._current = run
    EX.record_mapping([{"case_id": "SEA-DXB-001", "nexus_status": "CREATED_IN_NEXUS", "verdict": "PASS", "details": "ok"}])
    EX.record_checks("House", [{"case_id": "SEA-DXB-001", "verdict": "ERROR", "rows": [], "message": "no HBL found"}])
    data = EX.build(run)
    assert data["scenarios"][0]["status"] == "ERROR" and data["outcome"] == "AUTOMATION ERROR"
