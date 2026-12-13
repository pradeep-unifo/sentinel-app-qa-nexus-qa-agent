"""The panel readers return what Nexus paints for a dropdown (08-Dec-2026 false alarm): IncotermSelect.tsx hides the native select
text (-webkit-text-fill-color: transparent) and draws the code in an aria-hidden span, so 'CIF' is seen, not 'CIF – Cost, ...'."""
import pytest
from playwright.sync_api import sync_playwright

from nexus_agent.incoterm_check import display_row
from nexus_agent.nexus.uat import read_panel_fields, read_panel_inputs


def _page_html(overlay: bool) -> str:
    fill = "-webkit-text-fill-color: transparent;" if overlay else ""
    span = '<span aria-hidden="true"><span>CIF</span></span>' if overlay else ""
    return f"""<div><div><div>Shipment Data</div>
      <div><label>Incoterm</label>
        <div style="position:relative"><select aria-label="Incoterm" style="{fill}">
          <option value="">Select option</option>
          <option value="CIF" selected>CIF – Cost, Insurance And Freight</option>
        </select>{span}</div></div>
    </div></div>"""


@pytest.fixture(scope="module")
def page():
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)          # local HTML only, no Nexus
        yield b.new_page()
        b.close()


@pytest.mark.parametrize("reader", [read_panel_inputs, read_panel_fields])
def test_painted_code_is_read(page, reader):
    page.set_content(_page_html(overlay=True))
    sel = [r for r in reader(page) if r["tag"] == "SELECT"]
    assert sel and sel[0]["value"] == "CIF"
    assert display_row(sel[0]["value"], "House", "SELECT")[0]["result"] == "PASS"


@pytest.mark.parametrize("reader", [read_panel_inputs, read_panel_fields])
def test_full_wording_without_overlay_still_fails(page, reader):
    """If Nexus ever stops painting the code, the full option text is what the user sees, and the display check must FAIL."""
    page.set_content(_page_html(overlay=False))
    sel = [r for r in reader(page) if r["tag"] == "SELECT"]
    assert sel[0]["value"].startswith("CIF – Cost")
    assert display_row(sel[0]["value"], "House", "SELECT")[0]["result"] == "FAIL"
