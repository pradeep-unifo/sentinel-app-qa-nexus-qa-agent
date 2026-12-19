import json
from types import SimpleNamespace

from nexus_agent import nightly_cleanup as NC


def cfg(tmp_path, tenant="india", org="UNI", profile="uat", url="https://uat.sentinel.unifo.in", allowed=("india",), **nc):
    return SimpleNamespace(tenant=tenant, profile=profile, base_url=url, runs_dir=tmp_path,
                           safety={"tenant_lock": {"allowed_tenants": list(allowed)}},
                           settings={"nexus": {"organisation_code": org},
                                     "nightly_cleanup": {"enabled": True, "base_url": "https://uat.sentinel.unifo.in", **nc}})


def test_tenant_guard_accepts_only_india_uni_uat(tmp_path):
    assert NC.tenant_problem(cfg(tmp_path)) is None
    assert "india" in NC.tenant_problem(cfg(tmp_path, tenant="dubai"))
    assert "UNI" in NC.tenant_problem(cfg(tmp_path, org="LAE"))
    assert "uat" in NC.tenant_problem(cfg(tmp_path, profile="prod"))
    assert "URL" in NC.tenant_problem(cfg(tmp_path, url="https://prod.sentinel.unifo.in"))


def test_tenant_guard_needs_safety_lock_india_only(tmp_path):
    assert "tenant_lock" in NC.tenant_problem(cfg(tmp_path, allowed=("india", "dubai")))


def test_open_runs_today_blocks_unfinished_india_run(tmp_path):
    day = tmp_path / "2026-12-15"
    (day / "IND-20261215-001").mkdir(parents=True)
    (day / "IND-20261215-001" / "manifest.json").write_text(json.dumps({"state": "COMPLETED"}))
    assert NC.open_runs_today(cfg(tmp_path), "2026-12-15") == []
    (day / "IND-20261215-002").mkdir()
    (day / "IND-20261215-002" / "manifest.json").write_text(json.dumps({"state": "RUNNING"}))
    assert NC.open_runs_today(cfg(tmp_path), "2026-12-15") == ["IND-20261215-002 (RUNNING)"]


def test_norm_ipa_reads_both_spellings():
    assert NC.norm_ipa("IPA-3439-2026-27\nIPA/124/2026-27, ") == ["IPA/3439/2026-27", "IPA/124/2026-27"]
    assert NC.norm_ipa("no job") == []


def test_bug_row_open_or_closed():
    assert NC.is_open("Development Completed", "")
    assert NC.is_open("Resolved", "Not Resolved - Nanonets extraction issue")
    assert NC.is_open("Open", "")
    assert not NC.is_open("Resolved", "Resolved")
    assert not NC.is_open("Development Completed", "Resolved")
    assert not NC.is_open("Not an issue", "")


def row(ipa, own, received="14-12-2026 04:30:25 PM", sender="dev@unifo.in"):
    return {"ipa": ipa, "own": own, "tab": "Pre-Alerts", "subject": "s", "from": sender, "received": received, "terms": ["B1"]}


def test_classify_dev_copy_deleted_own_needs_evidence_protected_kept():
    found = {"REG-001": [row("IPA/10/2026-27", False), row("IPA/11/2026-27", True)],
             "REG-002": [row("IPA/10/2026-27", False), row("IPA/12/2026-27", False), row("IPA/13/2026-27", True, "13-12-2026 10:00:00 AM")]}
    jobs = {j["ipa"]: j for j in NC.classify(found, {"IPA/12/2026-27": "named in an open bug row"}, {"2026-12-13"})}
    assert jobs["IPA/10/2026-27"]["action"] == "delete" and jobs["IPA/10/2026-27"]["cases"] == ["REG-001", "REG-002"]   # listed once
    assert jobs["IPA/11/2026-27"]["action"] == "skip" and "evidence" in jobs["IPA/11/2026-27"]["reason"]                # own, 14-Dec not in Drive
    assert jobs["IPA/12/2026-27"]["action"] == "skip" and "open bug" in jobs["IPA/12/2026-27"]["reason"]
    assert jobs["IPA/13/2026-27"]["action"] == "delete" and jobs["IPA/13/2026-27"]["owner"] == "agent"


def test_run_refuses_before_any_browser(tmp_path, monkeypatch):
    monkeypatch.setattr(NC, "outside_window", lambda *a, **k: "")              # test the other guards at any time of day
    monkeypatch.setattr(NC, "busy_processes", lambda: [])
    c = cfg(tmp_path, tenant="dubai")
    assert NC.run(c, dry_run=True, out=lambda m: None, today="2026-12-15") == 2
    c = cfg(tmp_path); c.settings["nightly_cleanup"]["enabled"] = False
    assert NC.run(c, dry_run=True, out=lambda m: None, today="2026-12-15") == 2
    c = cfg(tmp_path)
    monkeypatch.setattr(NC, "busy_processes", lambda: ["123: python -m nexus_agent --tenant india suite"])
    assert NC.run(c, dry_run=True, out=lambda m: None, today="2026-12-15") == 2
    log = next((tmp_path / "_cleanup" / "2026-12-15").glob("*/cleanup.log")).read_text()
    assert "REFUSED" in log


def test_evening_window_blocks_a_late_timer():
    from datetime import datetime
    from nexus_agent import nightly_cleanup as NC
    assert NC.outside_window({}, datetime(2026, 12, 16, 8, 29))                 # woke up in the morning: refused
    assert NC.outside_window({}, datetime(2026, 12, 16, 20, 30)) == ""
    assert NC.outside_window({}, datetime(2026, 12, 16, 8, 29), manual=True) == ""   # confirmed manual run is not limited
