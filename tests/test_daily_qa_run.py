"""Daily QA run (27-Dec-2026): UAT sample rule (any sender), non-stop chain, LIN rows on India, simple re-test report - offline."""
import json

import pytest

from nexus_agent import cleanup as CL
from nexus_agent import daily as D
from nexus_agent import retest_list as RL
from nexus_agent import retest_report as RR
from nexus_agent.config import Config


def cfg_for(t):
    return Config(None, profile="uat", tenant=t)


@pytest.mark.parametrize("tenant", ["lin_prod", "dubai_prod", "japan"])
def test_any_sender_refused_outside_uat(tenant):
    with pytest.raises(ValueError, match="any-sender"):
        CL.run(cfg_for(tenant), ["REG-001"], any_sender=True)


def test_only_rows_holding_our_sample_are_deleted():
    assert CL.holds_sample({"why": "carries bill 157-69714304 of this case, but its subject is not 'REG-011 | ... QA agent trigger'"})
    assert CL.holds_sample({"why": "subject matches the case, but it was sent from x@y.com, not me@unifo.in"})
    assert not CL.holds_sample({"why": "subject matches the case, but its bill number is not in the case's sample document"})


def test_daily_plans_clear_samples_and_delete_any_sender():
    for step in ("india", "japan", "dubai"):
        for p in D.plan(cfg_for, step):
            assert ("--any-sender" in p["cmd"]) if "delete" in p["cmd"] else ("--clear-samples" in p["cmd"])


def test_daily_run_never_stops(tmp_path, monkeypatch):
    seen = []
    real = D.run_step

    def fake(step, *a, **k):
        if step in ("go", "morning", "retest-report"):
            return real(step, *a, **k) if step == "go" else 0
        seen.append(step)
        if step == "india":
            raise RuntimeError("browser crashed")
        return 0
    monkeypatch.setattr(D, "run_step", fake)
    assert D.run_chain(cfg_for, tmp_path) == 0
    assert seen == ["india", "japan", "dubai", "lin", "report"]                    # India failed, the rest still ran
    assert json.loads((D.day_dir(tmp_path) / "india.json").read_text())["status"] == "ERROR"
    assert D.go_given(tmp_path)                                                    # the start command is the day's go


def test_lin_prod_rows_go_to_india():
    assert RL.SECTION_OF["lin_logisteed_prod_bug"] == "india"


def test_simple_retest_report(tmp_path):
    rows = [{"tab": "India Tenant Bug List", "sl": 61, "issue": "Master Shipper Postal blank", "verdict": "RESOLVED",
             "expected": "64546", "actual": "64546", "evidence": [str(tmp_path / "a.png")]},
            {"tab": "DUBAI_UAT_Tenant_Bug tracker", "sl": 48, "issue": "Re-classify lists unlinked docs", "verdict": "PENDING",
             "needs": "Re-classify IPA/348 page 1 to House, then tell me"},
            {"tab": "LIN_Logisteed_Prod_Bug", "sl": 22, "issue": "dropdowns editable", "verdict": "NOT RESOLVED",
             "expected": "read-only", "actual": "editable"}]
    (tmp_path / "retest_results.json").write_text(json.dumps(rows))
    p = RR.write(tmp_path)
    md = (tmp_path / "retest_report.md").read_text()
    assert md.splitlines()[2] == "Re-tested 3 rows: 1 resolved · 1 not resolved · 0 blocked · 1 pending (needs you)"
    assert "## LIN PROD (on India UAT)" in md and "Re-classify IPA/348" in md
    assert "Needs you" in p.read_text()
