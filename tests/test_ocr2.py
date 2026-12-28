"""Step 4 (24-Dec-2026): second OCR engine vote - offline tests (Tesseract text is faked)."""
from nexus_agent import ocr2 as O


def _r(doc, nexus, result="REVIEW"):
    return {"field": "Shipper · Name", "expected_from_document": doc, "shown_in_nexus": nexus, "result": result, "note": ""}


def _fake(monkeypatch, text):
    monkeypatch.setattr(O, "available", lambda: True)
    monkeypatch.setattr(O, "tess_page", lambda data, i: text)


def test_character_error_with_tesseract_agreeing_passes(monkeypatch, tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"%PDF")
    _fake(monkeypatch, "SHIPPER\nMENETA DANMARK APS\nSTRANDHOLTVEJ 49")
    rows = [_r("MENETA DANMARK AP5", "MENETA DANMARK APS")]
    assert O.recheck(rows, tmp_path / "x.pdf", [1], scanned=True) == 1
    assert rows[0]["result"] == "PASS" and rows[0]["result_v1"] == "REVIEW" and "ocr2" in rows[0]["note"]


def test_found_in_tesseract_text_passes_like_ocr_adjust(monkeypatch, tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"%PDF")
    _fake(monkeypatch, "VESSEL CMA CGM COLUMBIA PORT GENOA")
    rows = [_r("GENOA", "CMA CGM COLUMBIA")]                           # same scan rule as ocr_adjust: the Nexus value is on the scan
    assert O.recheck(rows, tmp_path / "x.pdf", [1], scanned=True) == 1 and rows[0]["result"] == "PASS"


def test_value_not_on_the_scan_stays_review(monkeypatch, tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"%PDF")
    _fake(monkeypatch, "VESSEL MSC SURABAYA PORT GENOA")
    rows = [_r("GENOA", "CMA CGM COLUMBIA")]
    assert O.recheck(rows, tmp_path / "x.pdf", [1], scanned=True) == 0 and rows[0]["result"] == "REVIEW"


def test_units_and_codes_are_never_looked_up(monkeypatch, tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"%PDF")
    _fake(monkeypatch, "GROSS WEIGHT 120 KGS VIRGIN ATLANTIC")
    rows = [_r("(not found in the scan)", "KGS"), _r("(not found in the scan)", "VIR_WW")]
    assert O.recheck(rows, tmp_path / "x.pdf", [1], scanned=True) == 0


def test_tesseract_must_see_the_nexus_value(monkeypatch, tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"%PDF")
    _fake(monkeypatch, "MENETA DANMARK AP5")
    rows = [_r("MENETA DANMARK AP5", "MENETA DANMARK APS")]
    assert O.recheck(rows, tmp_path / "x.pdf", [1], scanned=True) == 0


def test_only_scanned_review_rows(monkeypatch, tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"%PDF")
    _fake(monkeypatch, "MENETA DANMARK APS")
    rows = [_r("MENETA DANMARK AP5", "MENETA DANMARK APS", "FAIL"), _r("MENETA DANMARK AP5", "", "REVIEW")]
    assert O.recheck(rows, tmp_path / "x.pdf", [1], scanned=True) == 0           # FAIL untouched, blank Nexus untouched
    assert O.recheck([_r("MENETA DANMARK AP5", "MENETA DANMARK APS")], tmp_path / "x.pdf", [1], scanned=False) == 0


def test_without_tesseract_does_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(O, "available", lambda: False)
    assert O.recheck([_r("A", "A")], tmp_path / "x.pdf", [1], scanned=True) == 0
