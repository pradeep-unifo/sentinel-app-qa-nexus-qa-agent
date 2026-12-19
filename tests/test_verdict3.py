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
