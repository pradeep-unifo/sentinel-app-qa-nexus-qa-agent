"""Re-test evidence (15-Dec-2026): PASS fields of bugs waiting for QA are outlined green and captured in the same pass."""
import json
from types import SimpleNamespace

import pytest

from nexus_agent import field_shots as FS
from nexus_agent import retest_watch as W

ENTRY = {"bug": "India Sl 55", "sheet": "S", "tab": "India Tenant Bug List", "sl": "55", "cases": ["REG-007", "REG-003"],
         "check": "house", "fields": ["Flight Route · *", "Segment 2 · *"]}


def test_pending_only_when_dev_done_and_qa_blank():
    assert W.pending("Resolved", "") and W.pending("Development Completed", "Development Completed")
    assert not W.pending("Resolved", "Resolved") and not W.pending("Resolved", "Not Resolved")
    assert not W.pending("In development", "") and not W.pending("Discussion Needed", "")


def test_match_case_check_and_field_pattern():
    row = {"field": "Segment 2 · Flight Number", "section": "Segment 2", "label": "Flight Number", "result": "PASS"}
    assert W.match([ENTRY], "REG-007", "house", row) == "India Sl 55"
    assert W.match([ENTRY], "reg-003", "House", row) == "India Sl 55"
    assert W.match([ENTRY], "REG-001", "house", row) is None                # other case
    assert W.match([ENTRY], "REG-007", "master", row) is None               # other check
    assert W.match([ENTRY], "REG-007", "house", {"field": "Segment 1 · Flight Number"}) is None


def test_active_drops_rows_already_retested(monkeypatch):
    cfg = SimpleNamespace(settings={"retest_watch": [ENTRY, dict(ENTRY, bug="India Sl 54", sl="54")]})
    monkeypatch.setattr(W, "_read_rows", lambda c, e: {("S", "India Tenant Bug List", "55"): True, ("S", "India Tenant Bug List", "54"): False})
    W._cache.clear()
    assert [e["bug"] for e in W.active(cfg)] == ["India Sl 55"]


def test_active_keeps_everything_when_sheet_unreadable(monkeypatch):
    cfg = SimpleNamespace(settings={"retest_watch": [ENTRY]})
    monkeypatch.setattr(W, "_read_rows", lambda c, e: None)
    W._cache.clear()
    assert W.active(cfg) == [ENTRY]


PANEL = """<html><body>
<div><h4>Flight Route</h4><div><label>Type</label><input id="t" value="connecting"></div></div>
<div><h4>Segments 1</h4><div><label>Flight Number</label><input id="f1" value="AI142"></div></div>
<div><h4>Segments 2</h4><div><label>From</label><input id="s2from" value="DEL"></div>
  <div><label>Flight Number</label><input id="f2" value="AI441"></div></div>
</body></html>"""


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"no chromium: {exc}")
        pg = b.new_page()
        pg.set_content(PANEL)
        yield pg
        b.close()


def test_capture_outlines_watched_pass_fields_green_one_shot_per_section(page, tmp_path, monkeypatch):
    shots = []
    ui = SimpleNamespace(page=page, screenshot=lambda path: (shots.append((path, page.evaluate(
        "() => [...document.querySelectorAll('[data-qa-shot]')].map(e => e.id + ':' + e.style.outline)"))), path.write_bytes(b"png")))
    monkeypatch.setattr(W, "active", lambda cfg: [ENTRY])
    folder = tmp_path / "REG-007"
    folder.mkdir()
    rows = [{"field": "Segment 2 · From", "section": "Segment 2", "label": "From", "result": "PASS"},
            {"field": "Segment 2 · Flight Number", "section": "Segment 2", "label": "Flight Number", "result": "PASS"},
            {"field": "Segment 1 · Flight Number", "section": "Segment 1", "label": "Flight Number", "result": "PASS"},   # not watched
            {"field": "Flight Route · Type", "section": "Flight Route", "label": "Type", "result": "FAIL"}]            # FAIL: red path
    n = FS.capture(ui, rows, folder, "house", cfg=object())
    retest = [s for s in shots if "_retest_" in s[0].name]
    assert len(retest) == 1 and n >= 1
    outlined = sorted(retest[0][1])
    assert [o.split(":")[0] for o in outlined] == ["f2", "s2from"] and all("22, 163, 74" in o or "16a34a" in o for o in outlined)
    assert rows[0]["retest_bug"] == "India Sl 55" and "retest_shot" not in rows[2]
    red = [s for s in shots if "_field_" in s[0].name]
    assert len(red) == 1 and red[0][1][0].startswith("t:")                          # the FAIL field still gets its red shot
    data = json.loads((folder / "retest_evidence.json").read_text())
    assert data[0]["bug"] == "India Sl 55" and data[0]["section"] == "Segment 2" and len(data[0]["fields"]) == 2


def test_no_cfg_means_old_behaviour(page, tmp_path):
    shots = []
    ui = SimpleNamespace(page=page, screenshot=lambda path: (shots.append(path), path.write_bytes(b"png")))
    rows = [{"field": "Segment 2 · Flight Number", "section": "Segment 2", "label": "Flight Number", "result": "PASS"}]
    assert FS.capture(ui, rows, tmp_path, "house") == 0 and not shots


def test_runreport_lists_retest_evidence(tmp_path):
    from nexus_agent.runreport import retest_evidence, _retest_text
    d = tmp_path / "2026-12-15" / "REG-007"
    d.mkdir(parents=True)
    (d / "retest_evidence.json").write_text(json.dumps([{"bug": "India Sl 55", "check": "house", "section": "Segment 2",
                                                         "shot": str(d / "house_retest_x.png"), "fields": [{}, {}]}]))
    items = retest_evidence(tmp_path, "2026-12-15")
    assert items[0]["case"] == "REG-007"
    assert "India Sl 55 · REG-007 · house Segment 2: 2 field(s) PASS" in "\n".join(_retest_text(items))


def test_japan_retest_case_ids_are_accepted_for_delete():
    import pytest
    from nexus_agent.cleanup import expand
    assert expand(["jrt-057", "SEA-JRT-059", "SEA-JRT-061A", "SEA-JRT-061B"]) == ["JRT-057", "SEA-JRT-059", "SEA-JRT-061A", "SEA-JRT-061B"]
    with pytest.raises(ValueError):
        expand(["JRT-57"])
