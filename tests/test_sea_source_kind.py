"""An HBL that prints 'MBL No.: X' must not be taken as the Master source for MBL X (Dubai mock SEA-DXB-M04, 04 Dec 2026)."""
from types import SimpleNamespace

from nexus_agent import sea_check as S
from nexus_agent.pdf_split import Part


def test_master_source_prefers_the_mbl_over_an_hbl_printing_the_mbl_number(monkeypatch, tmp_path):
    hbl, mbl = tmp_path / "HBL - H1.pdf", tmp_path / "MBL - M1.pdf"          # HBL sorts first, like the real sample folder
    for f in (hbl, mbl):
        f.write_bytes(b"%PDF")
    texts = {hbl.name: ["HOUSE BILL OF LADING H1  MBL No.: QAMOCKMBL0004"], mbl.name: ["BILL OF LADING  B/L No. QAMOCKMBL0004"]}
    labels = {hbl.name: "HBL", mbl.name: "MBL"}
    monkeypatch.setattr(S, "page_map_source", lambda *a, **k: None)
    monkeypatch.setattr(S, "sample_files", lambda cfg, case: [hbl, mbl])
    monkeypatch.setattr(S, "page_texts_layout", lambda data, ocr=False: [""])
    import nexus_agent.pdf_split as P
    monkeypatch.setattr(P, "file_parts_sea", lambda cfg, f, t, sea, state: [Part(labels[f.name], [0])])
    real = S.page_texts_layout
    cur = {}
    def fake_texts(data, ocr=False):
        return cur["t"]
    orig_read = type(hbl).read_bytes
    def read_bytes(self):
        cur["t"] = texts[self.name]
        return orig_read(self)
    monkeypatch.setattr(type(hbl), "read_bytes", read_bytes)
    monkeypatch.setattr(S, "page_texts_layout", fake_texts)
    cfg = SimpleNamespace(settings={"pdf_split_sea": {}, "pdf_split": {}, "validation": {}})
    case = SimpleNamespace(id="SEA-DXB-M04")
    assert S.sea_source(cfg, case, "MBL", "QAMOCKMBL0004")["pdf"] == mbl
    assert S.sea_source(cfg, case, "HBL", "QAMOCKMBL0004")["pdf"] == hbl      # House check: an HBL printing the number still wins
