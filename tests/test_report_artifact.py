"""Report page with evidence (16-Dec-2026): each finding gets its screenshots, its Nanonets proof, a root cause and its trace."""
from pathlib import Path

from PIL import Image

from nexus_agent import report_artifact as RA


def _png(p: Path, w=2000, h=900):
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (w, h), "white").save(p)


def test_slug_and_files(tmp_path):
    day = tmp_path / "day"
    _png(day / "REG-001" / "house_field_Segment_2_From.png")
    _png(day / "REG-001" / "house_data.png")
    assert RA.slug("Segment 2 · From") == "Segment_2_From"
    got = [p.name for p in RA.evidence_files(day / "REG-001", "house", "Segment 2 · From")]
    assert got == ["house_field_Segment_2_From.png", "house_data.png"]


def test_build_page_with_cause_hitl_and_trace(tmp_path):
    day, out = tmp_path / "day", tmp_path / "out"
    _png(day / "SEA-REG-002" / "master_field_Other_Final_Destination.png")
    _png(day / "SEA-REG-002" / "master_hitl_Final_Destination.png")
    tr = day / "SEA-REG-002" / "trace_1_IPA-24"
    _png(tr / "01_list.png")
    (tr / "index.html").write_text('<img src="01_list.png"><a href="01_list.png">x</a>')
    f = {"title": "t", "bugs": [{"priority": "Medium", "case": "SEA-REG-002", "issue": "Final Destination blank", "kind": "master",
                                  "field": "Other · Final Destination", "cause": RA.cause_of({"nanonets_class": "Nanonets issue"}),
                                  "hitl": str(day / "SEA-REG-002" / "master_hitl_Final_Destination.png")}]}
    st = RA.build(day, f, out)
    page = (out / "index.html").read_text()
    assert "Root cause" in page and "Technical team (Nanonets): the extraction itself is wrong" in page
    assert "ev/SEA-REG-002/master_hitl_Final_Destination.webp" in page and 'href="tr/SEA-REG-002/index.html"' in page
    tpage = (out / "tr" / "SEA-REG-002" / "index.html").read_text()
    assert 'src="data:image/webp;base64,' in tpage and "01_list.png" not in tpage.split("<img")[1][:40]
    with Image.open(out / "ev" / "SEA-REG-002" / "master_field_Other_Final_Destination.webp") as im:
        assert im.width == RA.MAX_W
    assert st["traces"] == 1 and RA.batches(out)[0][0].name == "index.html"


def test_cause_not_confirmed_says_why():
    assert RA.cause_of({"hitl_status": "not checked (wrong document)"}).startswith("Not confirmed: not checked")
    assert RA.cause_of({"nanonets_class": "Nexus issue", "nanonets_value": "250101"}).startswith("Development team (Nexus)")
