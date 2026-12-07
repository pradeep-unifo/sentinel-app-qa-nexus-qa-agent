"""XML validation phase 1 (nexus_agent/xml_validate.py): made-up UniversalShipment XML, Japan's Sl 53 rule set."""
from nexus_agent import xml_validate as XV

NS = 'xmlns="http://www.cargowise.com/Schemas/Universal/2011/11"'
RULES = [
    {"id": "SL53-SUB-STD", "label": "SubShipment ShipmentType code", "when": "direct_bl", "scope": "subshipment", "path": "ShipmentType/Code", "expect": "STD"},
    {"id": "DBL-CONSOL-TYPE", "label": "Consol ShipmentType code", "when": "direct_bl", "scope": "consol", "path": "ShipmentType/Code", "report_only": True},
    {"id": "DBL-WAYBILL", "label": "waybills agree", "when": "direct_bl", "kind": "waybill_agree"},
]


def xml(consol_wb="276593545", consol_type="DRT", subs=(("276593545", "DRT"),), trigger="NEXUS PUSH CONSOL+HOUSES"):
    sub = "".join(f"<SubShipment><DataContext><DataTargetCollection><DataTarget><Type>ForwardingShipment</Type></DataTarget></DataTargetCollection>"
                  f"<TriggerDescription>NEXUS PUSH HOUSE</TriggerDescription></DataContext><ShipmentType><Code>{t}</Code></ShipmentType>"
                  f"<ServiceLevel><Code>STD</Code></ServiceLevel><WayBillNumber>{wb}</WayBillNumber></SubShipment>" for wb, t in subs)
    return (f"<UniversalShipment {NS}><Shipment><DataContext><DataTargetCollection><DataTarget><Type>ForwardingConsol</Type><Key>C1</Key></DataTarget>"
            f"</DataTargetCollection><TriggerDescription>{trigger}</TriggerDescription></DataContext><ShipmentType><Code>{consol_type}</Code></ShipmentType>"
            f"<WayBillNumber>{consol_wb}</WayBillNumber><SubShipmentCollection>{sub}</SubShipmentCollection></Shipment></UniversalShipment>").encode()


def results(rows, rule):
    return [r["result"] for r in rows if r["rule"] == rule]


def test_direct_bl_subshipment_drt_fails_sl53():
    s, rows = XV.run({"m.xml": xml()}, RULES)
    assert s[0]["direct_bl"] and results(rows, "SL53-SUB-STD") == ["FAIL"] and XV.verdict(rows) == "FAIL"
    assert results(rows, "DBL-CONSOL-TYPE") == ["INFO"] and results(rows, "DBL-WAYBILL") == ["PASS"]


def test_direct_bl_subshipment_std_passes_and_service_level_std_is_not_mistaken():
    _, rows = XV.run({"m.xml": xml(subs=(("276593545", "STD"),))}, RULES)
    assert results(rows, "SL53-SUB-STD") == ["PASS"] and XV.verdict(rows) == "PASS"
    _, rows = XV.run({"m.xml": xml(subs=(("276593545", "DRT"),))}, RULES)   # ServiceLevel STD alone must not pass the rule
    assert results(rows, "SL53-SUB-STD") == ["FAIL"]


def test_consol_only_push_with_drt_is_direct_bl_and_sl53_not_run():
    s, rows = XV.run({"m.xml": xml(subs=(), trigger="NEXUS PUSH CONSOL")}, RULES)
    assert s[0]["direct_bl"] and results(rows, "SL53-SUB-STD") == ["NOT_RUN"] and results(rows, "DBL-WAYBILL") == ["NOT_RUN"]
    assert XV.verdict(rows) == "NOT_RUN" and XV.verdict(rows + [{"result": "PASS"}]) == "INCOMPLETE"


def test_not_direct_bl_is_not_judged_by_direct_bl_rules():
    s, rows = XV.run({"m.xml": xml(consol_type="STD", subs=(("HBL-1", "STD"),))}, RULES)
    assert not s[0]["direct_bl"] and rows == [] and XV.verdict(rows) == "NOT_RUN"


def test_bad_or_missing_files():
    _, rows = XV.run({"x.txt": b"not xml"}, RULES)
    assert rows[0]["result"] == "FAIL" and "well-formed" in rows[0]["label"]
    _, rows = XV.run({}, RULES)
    assert rows[0]["result"] == "NOT_RUN"


def test_expect_in_absent_present():
    r = [{"id": "A", "scope": "consol", "path": "ShipmentType/Code", "expect_in": ["STD", "DRT"]},
         {"id": "B", "scope": "consol", "path": "ReceivingAgent", "expect_absent": True},
         {"id": "C", "scope": "consol", "path": "WayBillNumber", "expect_present": True}]
    _, rows = XV.run({"m.xml": xml()}, r)
    assert [x["result"] for x in rows] == ["PASS", "PASS", "PASS"]


def test_load_files_reads_folder_xml_and_txt(tmp_path):
    (tmp_path / "a.xml").write_bytes(xml()); (tmp_path / "b.txt").write_bytes(xml()); (tmp_path / "c.pdf").write_bytes(b"%PDF")
    assert sorted(XV.load_files([tmp_path])) == ["a.xml", "b.txt"]


def test_expect_contains():
    from nexus_agent import xml_validate as XV
    assert XV._judge({"expect_contains": "AEDXB"}, "LAE_AEDXB")[1] == "PASS"
    assert XV._judge({"expect_contains": ["AEDXB", "DXB"]}, "UNI_AEDXB")[1] == "PASS"
    assert XV._judge({"expect_contains": "AEDXB"}, "LIN_INMAA")[1] == "FAIL"
    assert XV._judge({"expect_contains": "AEDXB"}, None)[1] == "FAIL"
