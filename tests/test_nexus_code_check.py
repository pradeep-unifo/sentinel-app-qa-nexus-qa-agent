from pathlib import Path

from nexus_agent import nexus_code_check as C

RULES = C.load_rules(Path(__file__).resolve().parents[1] / "config" / "nexus_code_rules.yaml")


def _fake_source(tmp_path: Path) -> Path:
    f = tmp_path / "nexus-app" / "lib" / "jobs-view" / "partyDumpDetail.ts"
    f.parent.mkdir(parents=True)
    f.write_text('x\nexport function dumpValueForField() {\n  if (fieldKey.endsWith("_postal_code")) return d.pinCode ?? "";\n}\n')
    return tmp_path


def test_rules_file_is_valid():
    assert RULES and all({"id", "field", "when", "repo", "file", "symbol", "explain"} <= set(r) for r in RULES)


def test_nexus_issue_postal_points_at_party_master_code(tmp_path: Path):
    C._locate.cache_clear()
    row = {"section": "Shipper", "label": "Postal Code", "defect_class": "Nexus issue"}
    refs = C.refs_for(row, RULES, _fake_source(tmp_path))
    assert any("partyDumpDetail.ts:3" in r and "Party Master" in r for r in refs)
    assert any("code path moved or not synced" in r for r in refs)        # party-detail-from-dump.ts absent in the fake tree


def test_nanonets_issue_freight_names_missing_fallback(tmp_path: Path):
    row = {"section": "Other", "label": "Freight Payment", "defect_class": "Nanonets issue"}
    refs = C.refs_for(row, RULES, tmp_path)
    assert len(refs) == 1 and "freight-payment-resolution.ts" in refs[0] and "no" in refs[0] and "OCR-text fallback" in refs[0]


def test_passed_or_unclassified_rows_get_nothing(tmp_path: Path):
    for cls in ("Passed", ""):
        assert C.refs_for({"section": "Shipper", "label": "Postal Code", "defect_class": cls}, RULES, tmp_path) == []
