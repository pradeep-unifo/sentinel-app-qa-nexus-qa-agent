"""Stage 3: the unified dashboard (no Nexus, temporary folders only)."""
import json
import sqlite3

import pytest

from nexus_agent import dashboard as DB
from nexus_agent import execution as EX


class Cfg:
    def __init__(self, root, tenant):
        self.runs_dir = root / ("runs" if tenant == "india" else f"runs/{tenant}")
        self.state_dir = root / ("state" if tenant == "india" else f"state/{tenant}")
        self.tenant, self.profile, self.base_url = tenant, "uat", "https://uat.example"
        self.settings = {"nexus": {"organisation_code": {"india": "UNI", "japan": "LJP", "dubai": "LAE"}[tenant]}}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv(EX.ENV_RUN, raising=False)
    cfgs = {t: Cfg(tmp_path, t) for t in DB.TENANTS}
    return tmp_path, cfgs


def _run(cfg, cases):
    run = EX.Run.start(cfg)
    EX._current = run
    for cid, verdict in cases:
        EX.record_mapping([{"case_id": cid, "nexus_status": "CREATED_IN_NEXUS", "verdict": "PASS", "details": "ok"}])
        EX.record_checks("Master", [{"case_id": cid, "verdict": verdict, "rows": [{"result": verdict.replace("ED", "")}]}])
    run.finalise()
    return run


def _data(page):
    return json.loads((page.parent / "data.json").read_text())


def test_not_executed_tenant_and_counts(env):
    root, cfgs = env
    d = _run(cfgs["dubai"], [("DXB-001", "PASS"), ("DXB-002", "FAIL")])
    j = _run(cfgs["japan"], [("SEA-JPN-001", "PASS")])
    page = DB.build(d.run_id.split("-")[1][:4] + "-" + d.run_id.split("-")[1][4:6] + "-" + d.run_id.split("-")[1][6:],
                    cfgs=cfgs, out_root=root / "consolidated")
    data = _data(page)
    assert data["tenants"]["india"]["executed"] is False                      # never invented
    dub = data["tenants"]["dubai"]["runs"][0]["data"]
    assert dub["counts"]["PASSED"] == 1 and dub["counts"]["FAILED"] == 1
    assert data["tenants"]["japan"]["runs"][0]["run_id"].startswith("JPN-")
    assert all(s["tenant"] == "dubai" for s in dub["scenarios"])               # no tenant mixing
    assert "Nexus Regression Dashboard" in page.read_text()


def test_same_selection_is_written_once_new_selection_new_folder(env):
    root, cfgs = env
    d = _run(cfgs["dubai"], [("DXB-001", "PASS")])
    p1 = DB.build(run_ids=[d.run_id], cfgs=cfgs, out_root=root / "c")
    before = p1.stat().st_mtime_ns
    p2 = DB.build(run_ids=[d.run_id], cfgs=cfgs, out_root=root / "c")
    assert p1 == p2 and p2.stat().st_mtime_ns == before
    d2 = _run(cfgs["dubai"], [("DXB-001", "FAIL")])
    p3 = DB.build(run_ids=[d.run_id, d2.run_id], cfgs=cfgs, out_root=root / "c")
    assert p3 != p1 and p1.exists()                                            # the older selection is kept


def test_discussion_item_shows_review_needed(env):
    root, cfgs = env
    d = _run(cfgs["dubai"], [("DXB-005", "PASS")])
    cfgs["dubai"].state_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(cfgs["dubai"].state_dir / "agent.db")
    db.execute("CREATE TABLE IF NOT EXISTS bugs (fingerprint TEXT, case_id TEXT, document TEXT, field TEXT, status TEXT, data TEXT, "
               "found_at TEXT, decided_at TEXT, note TEXT)")
    db.execute("INSERT INTO bugs VALUES ('f1','DXB-005','House','Consignee · Address','DISCUSSION','{}','','','address from the party record?')")
    db.commit()
    page = DB.build(run_ids=[d.run_id], cfgs=cfgs, out_root=root / "c")
    s = _data(page)["tenants"]["dubai"]["runs"][0]["data"]["scenarios"][0]
    assert s["status"] == "PASSED" and s["display"] == "REVIEW NEEDED" and "party record" in s["review_reason"]


def test_evidence_links_are_relative_and_missing_is_marked(env):
    root, cfgs = env
    run = EX.Run.start(cfgs["dubai"])
    EX._current = run
    shot = cfgs["dubai"].runs_dir / "x.png"
    shot.parent.mkdir(parents=True, exist_ok=True); shot.write_bytes(b"png")
    EX.record_checks("House", [{"case_id": "DXB-009", "verdict": "FAIL", "rows": [
        {"result": "FAIL", "field": "Consignee · Address", "shot": str(shot)}, {"result": "FAIL", "field": "X", "shot": str(root / "gone.png")}]}])
    run.finalise()
    page = DB.build(run_ids=[run.run_id], cfgs=cfgs, out_root=root / "c")
    links = _data(page)["tenants"]["dubai"]["runs"][0]["data"]["scenarios"][0]["steps"][0]["links"]
    assert {l["ok"] for l in links} == {True, False} and all(not l["href"].startswith("/") for l in links)
