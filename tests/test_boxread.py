"""Step 3 (24-Dec-2026): ruled-box reader - offline tests (synthetic page words / edges + one real sample when present)."""
from pathlib import Path

import pytest

from nexus_agent import boxread as BR


def test_field_key():
    assert BR.field_key("Shipment Details · Shipper") == ("shipper", "name")
    assert BR.field_key("Consignee · Address") == ("consignee", "address")
    assert BR.field_key("Other · Vessel Name") == ("vessel", "value")
    assert BR.field_key("Segment 1 · Polname") is None            # flight legs are not form boxes
    assert BR.field_key("Cargo · Gross Weight") is None


def test_holds():
    box = "LOGISTEED INDIA PVT LTD\nCHHABILDAS TOWERS, 2ND FLOOR, 6A,\nMIDDLETON STREET, KOLKATA-700071"
    assert BR.holds(box, "name", "LOGISTEED INDIA PRIVATE LIMITED")
    assert not BR.holds(box, "name", "HITACHI ENERGY INDIA LIMITED")
    assert BR.holds(box, "address", "CHHABILDAS TOWERS, 2ND FLOOR, MIDDLETON STREET")
    assert not BR.holds(box, "address", "VIA PASUBIO 3, NOVATE MILANESE")
    assert BR.holds("CMA CGM COLUMBIA", "value", "CMA CGM COLUMBIA")
    assert not BR.holds("GENOA", "value", "CMA CGM COLUMBIA")


def test_clean_drops_label_lines():
    assert BR._clean("Name / Voyage\nMSC SURABAYA VIII / IP631R") == "MSC SURABAYA VIII / IP631R"
    assert BR._clean("(complete name and address)\nACME LTD") == "ACME LTD"


def _w(text, x0, top, w=None):
    return {"text": text, "x0": x0, "x1": x0 + (w or 6 * len(text)), "top": top, "bottom": top + 8}


def _edges(xs, ys, x0=0, x1=600, y0=0, y1=800):
    return ([{"orientation": "v", "x0": x, "top": y0, "bottom": y1} for x in xs] +
            [{"orientation": "h", "top": y, "x0": x0, "x1": x1} for y in ys])


def test_cell_and_text():
    edges = _edges([0, 300, 600], [0, 100, 200])
    words = [_w("SHIPPER", 5, 5), _w("ACME", 10, 20), _w("LTD", 50, 20), _w("OTHER", 310, 20)]
    lab = BR._label_hits(words, BR.LABELS["shipper"])[0]
    box = BR._cell(edges, lab, 600, 800)
    assert box == (0, 0, 300, 100)
    assert BR._text_in(words, box, {0}) == "ACME LTD"


def test_recheck_lowers_only_and_skips_blank_nexus(tmp_path, monkeypatch):
    monkeypatch.setattr(BR, "read_box", lambda pdf, pages, key: "CMA CGM COLUMBIA" if key == "vessel" else None)
    rows = [{"field": "Other · Vessel Name", "shown_in_nexus": "CMA CGM COLUMBIA", "result": "FAIL", "note": ""},
            {"field": "Other · Vessel Name", "shown_in_nexus": "", "result": "FAIL", "note": ""},
            {"field": "Other · Vessel Name", "shown_in_nexus": "CMA CGM COLUMBIA", "result": "PASS", "note": ""},
            {"field": "Other · Vessel Name", "shown_in_nexus": "MSC OTHER", "result": "REVIEW", "note": ""}]
    assert BR.recheck(rows, tmp_path / "x.pdf", [1]) == 1
    assert [r["result"] for r in rows] == ["REVIEW", "FAIL", "PASS", "REVIEW"]
    assert BR.recheck(rows, tmp_path / "x.pdf", [1], scanned=True) == 0        # no edges on a scan


SAMPLE = Path(__file__).resolve().parent.parent / "samples/india/SEA-REG-001/FJ-0001380 - Consolidated - Invoice and Packing list.pdf"


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample PDF not present")
def test_real_bill_vessel_box_not_port():
    assert BR.read_box(SAMPLE, [1], "vessel") == "CMA CGM COLUMBIA"          # the old text reader took 'GENOA' (port of loading)
    assert BR.read_box(SAMPLE, [1], "port_of_loading") == "GENOA"
