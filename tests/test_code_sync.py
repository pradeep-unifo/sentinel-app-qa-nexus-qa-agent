import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from nexus_agent import code_sync as CS


def git(repo: Path, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def make_repo(root: Path) -> Path:
    repo = root / "nexus-prealert-service"
    (repo / "src/services").mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    (repo / "src/services/extraction-enricher.service.ts").write_text("a\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "start")
    git(repo, "tag", "v.uat.1.0.9")
    git(repo, "tag", "v.prod.1.0.1")
    (repo / "src/services/extraction-enricher.service.ts").write_text("a\nb\n")
    (repo / "src/services/party-matching.test.ts").write_text("t\n")
    (repo / ".env.bak").write_text("X=1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "fix(normalizer): clean air master numbers (India Sl 54)")
    git(repo, "tag", "v.uat.1.0.10")
    return repo


def cfg_for(tmp: Path, source: Path):
    st = {"code_sync": {"enabled": True, "source_root": str(source), "repos": ["nexus-prealert-service"],
                        "baseline": {"uat": {"nexus-prealert-service": "v.uat.1.0.9"}},
                        "area_map": [{"match": "extraction-enricher", "area": "flight/airport fields"}],
                        "watch": [{"rule": "carrier prefix", "repo": "nexus-prealert-service", "path": "src/services/extraction-enricher.service.ts"}]}}
    (tmp / "state").mkdir()
    (tmp / "runs").mkdir()
    return SimpleNamespace(settings=st, state_dir=tmp / "state", runs_dir=tmp / "runs", profile="uat", path=lambda p: tmp / p)


def test_tag_order_is_numeric():
    assert CS.latest_tag(["v.uat.1.0.99", "v.uat.1.0.100", "v.prod.1.0.200"], "uat") == "v.uat.1.0.100"
    assert CS.latest_tag(["v.prod.1.0.3"], "uat") is None


def test_bug_refs_from_commit_text():
    refs = CS.bug_refs("fix(direct-bl): remove house (IPA/124 row 26) india-sl54 dubai-uat-46 NW-165")
    assert {"IPA/124", "row 26", "India Sl 54", "Dubai Sl 46", "NW-165"} <= set(refs)


def test_secret_names_hidden_and_tests_flagged():
    assert CS.SECRET_NAME.search(".env.bak") and CS.SECRET_NAME.search("cdk/config/secrets.json")
    assert not CS.SECRET_NAME.search("layers/shared/resolve-secret.ts")
    assert CS.TEST_FILE.search("src/a.test.ts") and CS.TEST_FILE.search("tests/unit/test_x.py")


def test_sync_pins_deployed_tag_and_reports_changes(tmp_path: Path):
    source = tmp_path / "src_root"
    repo = make_repo(source)
    cfg = cfg_for(tmp_path, source)
    lines = []
    rc = CS.run(cfg, fetch=False, out=lines.append)
    assert rc == 0
    res = json.loads(next((tmp_path / "runs/_code_sync").glob("*/*/code_sync.json")).read_text())
    r = res["repos"][0]
    assert r["tag"] == "v.uat.1.0.10" and r["previous"] == "v.uat.1.0.9"
    ch = r["changes"]
    paths = [f["path"] for f in ch["files"]]
    assert ".env.bak" not in paths and ch["hidden_files"] == 1                  # secret-like names never listed
    assert "flight/airport fields" in ch["areas"]
    assert ch["watch_hits"][0]["rule"] == "carrier prefix"
    assert "India Sl 54" in ch["refs"]
    pinned = Path(r["pinned"])
    assert (pinned / "src/services/extraction-enricher.service.ts").read_text() == "a\nb\n"   # the copy holds the deployed tag
    assert subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True).stdout == ""  # clone untouched
    assert "prealert-service v.uat.1.0.10" in (tmp_path / "runs/_code_sync/stamp.txt").read_text()
    assert CS.stamp_for_report(tmp_path / "runs").startswith("Nexus code (UAT")
    assert any("NEW Nexus code" in x for x in lines)
    lines.clear()                                                                 # second sync: nothing new
    assert CS.run(cfg, fetch=False, out=lines.append) == 0
    assert any("no new deployed code" in x for x in lines)


def test_missing_clone_is_reported_not_fatal(tmp_path: Path):
    cfg = cfg_for(tmp_path, tmp_path / "nowhere")
    assert CS.run(cfg, fetch=False, out=lambda m: None) == 1
    assert "no clone" in (tmp_path / "runs/_code_sync/latest.md").read_text()
