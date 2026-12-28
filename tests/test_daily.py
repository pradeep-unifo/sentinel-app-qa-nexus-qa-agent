"""./nx daily (24-Dec-2026): plans, gates, the Dubai daily lock and the re-test list - offline tests."""
from datetime import date

import pytest

from nexus_agent import daily as D
from nexus_agent import retest_list as RL
from nexus_agent.config import Config, ConfigError
from nexus_agent.nexus import session as S


def cfg_for(t):
    return Config(None, profile="uat", tenant=t)


def test_india_and_dubai_plans_delete_then_send_first():
    for step, n in (("india", 16), ("dubai", 16)):
        p = D.plan(cfg_for, step)
        assert p[0]["cmd"][-n - 2:-n] == ["delete", "--any-sender"]                 # 27-Dec: UAT sample rule, any sender
        assert p[1]["cmd"][0] == "./run_regression.sh" and "--send-first" in p[1]["cmd"]
        assert D._cases_of(p[0]["cmd"]) == D._cases_of(p[1]["cmd"])         # deletes exactly the cases it then sends
    assert "SEA-DXB-102" not in D._cases_of(D.plan(cfg_for, "dubai")[1]["cmd"])   # twin of SEA-DXB-002 stays out


def test_japan_two_waves_never_overlap_and_keep_air_001():
    p = D.plan(cfg_for, "japan")
    assert [x["what"].split(":")[0] for x in p][1:] == ["wave A", f"delete wave A's pre-alerts, any sender (keep SEA-JPN-010, JPN-AIR-001)", "wave B"]
    a, b = set(D._cases_of(p[1]["cmd"])), {c.replace(" (follow-up)", "") for c in D._cases_of(p[3]["cmd"])}
    assert not a & b and "JPN-AIR-001" in a and "JPN-AIR-002" in b
    assert "JPN-AIR-001" not in D._cases_of(p[2]["cmd"]) and "SEA-JPN-010" not in D._cases_of(p[2]["cmd"])
    assert "--follow-up-case" in p[3]["cmd"] and p[3]["cmd"][p[3]["cmd"].index("--follow-up-case") + 1] == "JPN-AIR-002"


def test_gated_step_waits_without_go(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(D, "_run", lambda *a, **k: called.append(a) or {"exit": 0, "minutes": 0, "cmd": ""})
    assert D.run_step("india", cfg_for, tmp_path) == 3 and not called
    D.run_step("go", cfg_for, tmp_path)
    assert D.run_step("india", cfg_for, tmp_path) == 0 and len(called) == 2
    assert D.run_step("india", cfg_for, tmp_path) == 0 and len(called) == 2        # done today: not repeated without --force


_LOCK = {"tenant_lock": {"allowed_tenants": ["india"], "daily_tenants": ["dubai"], "frozen_tenants": ["lin_prod"]}}


def test_dubai_daily_lock_view_before_go_writes_after(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "safety", property(lambda self: _LOCK))
    c = cfg_for("dubai")
    c.root = tmp_path                                                             # go.json is looked up under the temp folder
    monkeypatch.delenv("NEXUS_DAILY_GO", raising=False)
    assert c.tenant_lock_problem(view=True)                                       # outside a daily run: locked
    monkeypatch.setenv("NEXUS_DAILY_GO", date.today().isoformat())
    assert c.tenant_lock_problem(view=True) is None and c.tenant_lock_problem()    # inside, before the go: look only
    with pytest.raises(ConfigError):
        S.NexusSession(c, allow_writes={"delete_job"})
    (tmp_path / "runs" / "_daily" / date.today().isoformat()).mkdir(parents=True)
    (tmp_path / "runs" / "_daily" / date.today().isoformat() / "go.json").write_text("{}")
    assert c.tenant_lock_problem() is None                                         # after today's go: delete / send allowed
    S.NexusSession(c, allow_writes={"delete_job"})
    monkeypatch.setenv("NEXUS_DAILY_GO", "2026-01-01")
    assert c.tenant_lock_problem(view=True)                                        # yesterday's go does not count


def test_retest_rows_need_dev_done_and_blank_retest():
    vals = [["e", "Job No.", "MOT", "Issue/Bug", "Reported", "Att", "Type", "Status", "Re-test Status", "Re-test By"],
            ["48", "IPA/331", "Sea", "Re-classify lists unlinked docs", "", "", "Bug", "Resolved", "", ""],
            ["45", "IPA/308", "Sea", "Re-processing", "", "", "Bug", "Resolved", "Resolved", "VS"],
            ["50", "IPA/400", "Air", "Open one", "", "", "Bug", "In Development", "", ""]]
    rows = RL.pending_rows(vals, "DUBAI_UAT_Tenant_Bug tracker")
    assert [(r["sl"], r["section"], r["prod"]) for r in rows] == [("48", "dubai", False)]
    assert RL.pending_rows(vals, "Dubai_Logisteed_Prod_Bug")[0]["prod"] is True


def test_lin_step_only_reads_the_round_results(tmp_path):
    day = "2026-12-30"
    rd = tmp_path / "Auto-forwarding_Pre-alerts_LIN_India_Tenant" / "runs" / day / "lin_prod_round1"
    assert D.lin_import(tmp_path, day) == 3                                       # no round yet: nothing to import
    rd.mkdir(parents=True)
    (rd / "lin_autoforward.json").write_text('{"jobs": {"checked": 5}, "findings": [{"ipa": "IPA/1", "document": "HAWB X", '
                                              '"block": "Consignee", "label": "Name", "ui": "A", "api": "B", "class": "Development logic issue"}]}')
    (rd / "trace_log.csv").write_text("timestamp,system,action,url_or_screen,job,result\nt,N,GET,u,j,200\nt,N,POST BLOCKED,u,j,x\n")
    assert D.lin_import(tmp_path, day) == 0
    out = __import__("json").loads((tmp_path / "runs" / "_daily" / day / "lin_autoforward.json").read_text())
    assert out["guard"] == {"get": 1, "blocked": 1} and out["findings"][0]["field"] == "Consignee / Name"
    assert out["findings"][0]["nanonets"] == "not available"
