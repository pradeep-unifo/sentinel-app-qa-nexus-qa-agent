"""Field evidence outline: numbered sections (Segment 1 / Segment 2) outline the field of their own segment (Sl 55, 14-Dec)."""
import pytest

from nexus_agent import field_shots as FS

PANEL = """<html><body>
<div><h4>Segments 1</h4>
  <div><label>Carrier Code</label><input value="AIC_WW"></div>
  <div><label>Flight Number</label><input id="f1" value="AI142"></div></div>
<div><h4>Segments 2</h4>
  <div><label>Carrier Code</label><input value="AIC_WW"></div>
  <div><label>Flight Number</label><input id="f2" value="Al441"></div></div>
<div><span>Consignee Name And Address</span><div><label>Name</label><input id="cn" value="HDFC"></div></div>
</body></html>"""


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                       # no local browser: skip, never fail the suite
            pytest.skip(f"no chromium: {exc}")
        pg = b.new_page()
        pg.set_content(PANEL)
        yield pg
        b.close()


def _outlined(page, label, section):
    assert page.evaluate(FS._JS, [label, section])
    return page.evaluate("() => { const e = document.querySelector('[data-qa-shot]'); return e && (e.id || e.value); }")


def test_segment_2_outlines_its_own_field(page):
    assert _outlined(page, "Flight Number", "Segment 2") == "f2"


def test_segment_1_and_unnumbered_sections_unchanged(page):
    assert _outlined(page, "Flight Number", "Segment 1") == "f1"
    assert _outlined(page, "Name", "Consignee") == "cn"
