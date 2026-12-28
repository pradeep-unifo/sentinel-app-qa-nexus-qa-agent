from nexus_agent import verdict3 as V


def v(field, e, s, result="FAIL", **kw):
    return V.verdict(field, e, s, result=result, **kw)


def test_carrier_prefix_added_is_pass_and_missing_on_another_segment_is_fail():
    sib = {"1": "AF963", "2": "194"}
    assert v("Segment 1 · Flight Number", "963", "AF963", siblings=sib)["verdict"] == V.PASS            # India Sl 27
    r = v("Segment 2 · Flight Number", "194", "194", result="PASS", siblings=sib)                       # India Sl 59
    assert r["verdict"] == V.FAIL and r["rule"] == "carrier_prefix_missing"
    assert v("Segment 2 · Flight Number", "194", "194", result="PASS", siblings={"2": "194"})["verdict"] == V.PASS


def test_lowercase_l_is_not_a_carrier_code():
    assert v("Segment 2 · Flight Number", "AI441", "Al441")["verdict"] == V.FAIL                       # India Sl 55 re-test


def test_old_pass_and_info_are_kept():
    assert v("Executed On", "19-Aug-26", "19/08/2026", result="PASS")["rule"] == "old_pass"
    assert v("Carrier Code", "LH", "CLH_WW", result="INFO")["verdict"] == V.PASS


def test_folding_numbers_and_units():
    assert v("Shipper", "ITG AIR & SEA GMBH", "ITG AIR AND SEA GMBH")["verdict"] == V.PASS
    assert v("Volume Of Goods Value", "10.530CBM", "10.53", result="REVIEW")["verdict"] == V.PASS
    assert v("Volume Of Goods Value", "26.74CBM, 26.7400CBM", "6.74", result="REVIEW")["verdict"] == V.FAIL
    assert v("Cargo · Pieces", "1", "1PALLET")["verdict"] == V.FAIL                                    # unit inside a count


def test_doubtful_bill_reading_is_needs_look_not_fail():
    assert v("Shipment Details · Shipper", "B/L NO. REMOSA SRL B/L n.264580192 SEAWAYBILL VI STRADA OVEST", "REMOSA SRL")["verdict"] == V.LOOK
    assert v("Other · Place Of Delivery", "WAYBILL", "ICD Patli")["verdict"] == V.LOOK
    assert v("Shipper · Address", "", "VIALE PULA 37")["verdict"] == V.LOOK                            # nothing read from the bill


def test_page_problems_are_not_checked():
    assert v("Pre-alert found in Nexus", "1", "0", note="no pre-alert with this case id in the Pre-Alerts tab")["verdict"] == V.NOTCHK
    assert v("", "no value found in the document", "", result="ERROR")["verdict"] == V.NOTCHK
    assert v("Flight Date", "x", "y", result="NOT_VERIFIABLE")["verdict"] == V.NOTCHK


def test_blank_place_of_delivery_is_accepted_and_party_master_needs_a_decision():
    assert v("Other · Place Of Delivery", "KOLKATA", "")["rule"] == "podel_blank"
    r = v("Shipper · Address", "SUPER LINK LOGISTICS LIMITED UNIT 2011-2015 SHENNAN EAST ROAD", "UNITA1,14FL, SECTION.A, TAIPINGYANG")
    assert r["verdict"] == V.LOOK and r["rule"] == "party_master"


def test_nanonets_names_the_source():
    r = v("Shipper · Postal Code", "600056", "600067", nanonets="600067")
    assert r["verdict"] == V.FAIL and "extraction" in r["why"]


def test_missing_freight_with_a_clear_bill_value_fails():
    assert v("Freight · Freight Payment", "FREIGHT PREPAID", "FREIGHT NOT FOUND", result="REVIEW")["verdict"] == V.FAIL


# ---- live mapping (step 1 live, 24-Dec-2026)
from nexus_agent.verdict3 import apply_live, live_result


def _row(field, doc, shown, result, **kw):
    return {"field": field, "expected_from_document": doc, "shown_in_nexus": shown, "result": result, "note": ""} | kw


def test_live_only_lowers_a_flag():
    assert live_result("FAIL", "PASS", "same") == "PASS"
    assert live_result("FAIL", "REVIEW", "doc_words") == "REVIEW"
    assert live_result("REVIEW", "FAIL", "differs") == "REVIEW"          # never raised: scanned-page differences stay REVIEW
    assert live_result("PASS", "FAIL", "differs") == "PASS"
    assert live_result("PASS", "FAIL", "carrier_prefix_missing") == "FAIL"  # the one measured raise (India Sl 27/59)
    assert live_result("KNOWN", "PASS", "same") == "KNOWN"


def test_live_keeps_flag_when_nexus_is_blank():
    assert live_result("FAIL", "REVIEW", "not_read", "") == "FAIL"        # Nexus extracted nothing (SEA-REG-009)
    assert live_result("FAIL", "REVIEW", "box_overread", "  ") == "FAIL"


def test_apply_live_folds_equal_values_and_notes_it():
    rows = [_row("Shipper · Name", "ACME & CO. LTD", "ACME AND CO LTD", "FAIL")]
    apply_live(rows)
    assert rows[0]["result"] == "PASS" and rows[0]["result_v1"] == "FAIL" and "verdict3: FAIL -> PASS" in rows[0]["note"]


def test_apply_live_catches_missing_carrier_prefix():
    rows = [_row("Segment 1 · Flight Number", "AF963", "AF963", "PASS"),
            _row("Segment 2 · Flight Number", "194", "194", "PASS")]
    apply_live(rows)
    assert [r["result"] for r in rows] == ["PASS", "FAIL"]


def test_apply_live_leaves_party_known_and_real_fail():
    rows = [_row("Consignee · Postal Code", "400099", "", "FAIL", party_check=True),
            _row("Cargo · Gross Weight", "1200 KGS", "120", "KNOWN"),
            _row("Cargo · Gross Weight", "1200", "1250", "FAIL")]
    apply_live(rows)
    assert [r["result"] for r in rows] == ["FAIL", "KNOWN", "FAIL"]


def test_guard_runs_verdict3_and_off_switch(monkeypatch):
    from nexus_agent.false_alarm import guard
    rows = [_row("Shipper · Name", "ACME & CO. LTD", "ACME AND CO LTD", "FAIL")]
    monkeypatch.setenv("NEXUS_VERDICT3", "0")
    guard([dict(rows[0])])
    r0 = dict(rows[0]); guard([r0]); assert r0["result"] == "FAIL"
    monkeypatch.setenv("NEXUS_VERDICT3", "1")
    r1 = dict(rows[0]); guard([r1]); assert r1["result"] == "PASS"


def test_merged_numbers_are_not_the_same():
    rows = [_row("Shipper · Address", "VIA ROMA 12 10121 TORINO", "VIA ROMA 1210121 TORINO", "FAIL")]
    apply_live(rows)
    assert rows[0]["result"] == "FAIL"


def test_blank_place_of_delivery_project_rule_still_passes():
    rows = [_row("Other · Place Of Delivery", "CMA CGM COLUMBIA GENOA KOLKATA(CALCUTTA)", "", "FAIL")]
    apply_live(rows)
    assert rows[0]["result"] == "PASS"
