"""Nanonets (HITL) classification - offline tests (no browser, no Nexus)."""
from pathlib import Path

from nexus_agent import nanonets_hitl as H

NN = {"CarrierCode1": "CX", "Consignee_Name": "HITACHI ENERGY INDIA LIMITED", "Consignee_Address": "PPTR-DRY TRANSFORMER, VADODARA PLOT",
      "ConsigneePostalCode": "391775", "DepartureCode": "ICN", "FlightNo1": "CX035", "FlightNo2": "AI441", "FlightDate1": "2026-08-22",
      "FreightPayment": "FREIGHT COLLECT", "Shipper_Name": "HANKUK ELECTRICAL INSULATING CO LTD"}


def test_find_value_party_fields():
    assert H.find_value(NN, "Consignee", "Name") == ("Consignee_Name", "HITACHI ENERGY INDIA LIMITED")
    assert H.find_value(NN, "Consignee Name And Address", "Address")[0] == "Consignee_Address"
    assert H.find_value(NN, "Consignee", "Postal Code")[0] == "ConsigneePostalCode"
    assert H.find_value(NN, "Shipper", "Name")[0] == "Shipper_Name"


def test_find_value_first_segment_and_synonyms():
    assert H.find_value(NN, "Flight Route", "Flight Number") == ("FlightNo1", "CX035")
    assert H.find_value(NN, "Routing", "Freight Payment")[0] == "FreightPayment"


def test_find_value_not_found():
    assert H.find_value(NN, "Shipment", "Volume") == (None, None)


def test_same_is_strict_about_parties():
    assert H.same("HITACHI ENERGY INDIA LTD", "HITACHI ENERGY INDIA LIMITED")
    assert not H.same("HITACHI", "HITACHI ENERGY INDIA LIMITED")          # one shared word is never a match
    assert H.same("1,260.00", "1260")
    assert H.same("no value found in the document", "")
    assert not H.same("", "KGS")


def test_classify_three_ways():
    assert H.classify("CX035", "CX036", "CX036") == "Nanonets issue"
    assert H.classify("HITACHI ENERGY INDIA LTD", "HITACHI", "HITACHI ENERGY INDIA LIMITED") == "Nexus issue"
    assert H.classify("CX035", "CX 035", "CX035") == "Passed"
    assert H.classify("X", "Y", None, found=False) == H.NOT_FOUND


def test_annotate_only_mismatch_rows():
    rows = [{"section": "Consignee", "label": "Name", "expected_from_document": "HITACHI ENERGY INDIA LTD", "shown_in_nexus": "HITACHI",
             "result": "FAIL"},
            {"section": "Flight Route", "label": "Flight Number", "expected_from_document": "CX035", "shown_in_nexus": "CX035", "result": "PASS"}]
    n = H.annotate(rows, NN, doc_key="expected_from_document", nexus_key="shown_in_nexus", result_key="result")
    assert n == 1
    assert rows[0]["defect_class"] == "Nexus issue" and rows[0]["nanonets_field"] == "Consignee_Name"
    assert "defect_class" not in rows[1]
    assert "Development team (Nexus)" in H.note_text(rows[0])          # owner wording (user rule 16-Dec)


class _NoPage:
    url = "x"

    def __getattr__(self, name):                       # any page use would mean the step did not skip
        raise AssertionError(f"page.{name} used")


class _UI:
    page = _NoPage()


def test_check_skips_without_touching_the_page(tmp_path: Path):
    rows = [{"result": "FAIL", "label": "Name"}]
    assert H.check(_UI(), rows, tmp_path, "inv", "Invoice")["status"] == "skipped"          # not a Master / House document
    assert H.check(_UI(), rows, tmp_path, "m", "MAWB", enabled=False)["status"] == "skipped"
    assert H.check(_UI(), [{"result": "PASS"}], tmp_path, "m", "MAWB", all_fields=False)["reason"] == "no mismatch"
    # step 2 (24-Dec): with all_fields (default) a Master / House with no mismatch is still read -> the page IS used
    import pytest
    with pytest.raises(AssertionError, match="page"):
        H.check(_UI(), [{"result": "PASS"}], tmp_path, "m", "MAWB")


def test_only_master_and_house_types():
    assert H.DOC_TYPES == {"MAWB", "HAWB", "MBL", "HBL"}


def test_page_text_rescues_a_misread_box():
    page = "CONSIGNEE: LOGISTEED INDIA PVT LTD  NO. 25 READYMADE GARMENT COMPLEX"
    # the checker read the box as 'EMAIL' (scan); Nanonets and Nexus both print the real consignee
    assert H.classify("EMAIL", "LOGISTEED INDIA PVT LTD", "LOGISTEED INDIA PRIVATE LIMITED", page_text=page) == "Passed"
    assert H.classify("EMAIL", "OGISTEED INDIA PVT LTD", "LOGISTEED INDIA PVT LTD", page_text=page) == "Nexus issue"   # truncated: not a whole word
    assert H.classify("EMAIL", "ACME", "LOGISTEED INDIA PVT LTD", page_text=page) == "Nexus issue"


def test_real_field_names_air_and_sea():
    air = {"NoOfPackages": "1PALLET", "PortofLoading": "INCHEON AIRPORT, KOREA", "MasterNumber": "16015776084", "HouseNumber": "CHJE262335"}
    assert H.find_value(air, "Cargo", "Pieces")[0] == "NoOfPackages"
    assert H.find_value(air, "Routing", "Airport Of Departure")[0] == "PortofLoading"
    sea = {"Vessel_Name": "MSC X", "Voyage_Number": "639N", "Port_of_Loading": "GENOA", "Notify_party_name": "LOGISTEED", "Load_Type": "FCL"}
    assert H.find_value(sea, "Shipment", "Vessel Name")[0] == "Vessel_Name"
    assert H.find_value(sea, "Shipment", "Voyage")[0] == "Voyage_Number"
    assert H.find_value(sea, "Routing", "Port Of Loading")[0] == "Port_of_Loading"
    assert H.find_value(sea, "Notify Party", "Name")[0] == "Notify_party_name"
    assert H.find_value(sea, "Shipment", "Load Term")[0] == "Load_Type"


def test_delivery_party_and_empty_nanonets():
    assert H.find_value({"DeliveryName": "ACME"}, "For Delivery Details", "Name")[0] == "DeliveryName"
    rows = [{"section": "Shipment Route", "label": "Vessel Name", "doc": "X", "nexus": "Y", "verdict": "FAIL"}]
    H.annotate(rows, {}, doc_key="doc", nexus_key="nexus", result_key="verdict")
    assert rows[0]["defect_class"] == H.NO_FIELDS


def test_segment_n_reads_its_own_nanonets_field():
    """Sl 55 (IPA/3439, 14-Dec): Segment 2 Flight Number was compared with FlightNo1 and wrongly called a Nexus issue."""
    nn = {"FlightNo1": "AI142", "FlightNo2": "Al441", "FlightDate1": "15", "FlightDate2": "17", "Transit1": "DEL", "Transit2": "BOM"}
    assert H.find_value(nn, "Segment 2", "Flight Number") == ("FlightNo2", "Al441")
    assert H.find_value(nn, "Segment 1", "Flight Number") == ("FlightNo1", "AI142")
    assert H.find_value(nn, "Segment 2", "Flight Date") == ("FlightDate2", "17")
    assert H.classify("AI441", "Al441", "Al441") == "Nanonets issue"


# ---- spec 16-Dec: line-item tables, right-document guard, final status wording
def test_bill_mismatch_guards_the_document():
    nn = {"Waybill_Number": "HTHC26072463", "Voyage_Number": "V.2612S"}
    assert H.bill_mismatch(nn, "HTHC26072463") == ""
    assert H.bill_mismatch(nn, "SITTAGBO667780") == "HTHC26072463"          # the Master's number against the House page
    assert H.bill_mismatch({"MasterNumber": "176-12345678"}, "17612345678") == ""
    assert H.bill_mismatch({"Voyage_Number": "V1"}, "HTHC26072463") == ""      # no bill field read: cannot tell, not blocked
    assert H.bill_mismatch(nn, "") == ""
    hawb = {"MasterNumber": "020NCE27293980", "CarrierCode1": "LH"}       # LIN PROD REG-001: the right HAWB page also prints its Master
    assert H.bill_mismatch(hawb, "ONAE26049373", "HBL") == ""
    assert H.bill_mismatch(hawb, "ONAE26049373", "MBL") == "020NCE27293980"   # on a Master check the Master number still decides
    wb = {"Waybill_Number": "020NCE27293980"}                                # Nanonets puts the MAWB in Waybill_Number on the HAWB page
    assert H.bill_mismatch(wb, "ONAE26049373", "HBL", "FJ-0000723 - Consolidated - 1M,1H,Packinglist and CIV-3-HAWB-ONAE26049373.pdf") == ""
    assert H.bill_mismatch(wb, "ONAE26049373", "HBL", "FJ-0000723-1-MAWB-02027293980.pdf") == "020NCE27293980"


def test_sl60_volume_from_table_2_is_a_nanonets_issue():
    nn = {"Waybill_Number": "HTHC26072463", "measurement_LI": "26.74", "VolumeOfGoodsValue": "6.7400"}
    rows = [{"section": "Other", "label": "Volume Of Goods Value", "expected_from_document": "26.74", "shown_in_nexus": "6.74",
             "result": "FAIL"}]
    H.annotate(rows, nn, doc_key="expected_from_document", nexus_key="shown_in_nexus", result_key="result",
               page_text="1X40'GP TIIU5499664/SITZ836669/37PALLETS/17875.000KGS/26.7400CBM  26.74CBM")
    assert rows[0]["nanonets_field"] == "VolumeOfGoodsValue" and rows[0]["defect_class"] == "Nanonets issue"
    assert rows[0]["hitl_status"].startswith("Review")


def test_status_wording():
    assert H.STATUS["Nexus issue"].startswith("Investigate")
    assert H.STATUS["Nanonets issue"].startswith("Review")


class _Frame:
    url = "https://app.nanonets.com/x"

    def __init__(self, fields, tables):
        self.fields, self.tables, self.page = fields, tables, None

    def evaluate(self, js, *a):
        if js is H._TABLES_JS:
            return self.tables
        if js is H._READ_JS:
            return self.fields
        if js is H._MARK_JS:
            return True
        return 0                                       # scroll: nothing more to scroll


class _Btn:
    def __init__(self, page):
        self.first, self.p = self, page

    def wait_for(self, **k):
        pass

    def click(self):
        self.p.clicks += 1


class _Text:
    def count(self):
        return 0


class _Page:
    def __init__(self, frame):
        self.url, self.clicks, self.gone, self.frames = "https://nexus/view", 0, None, [frame]
        frame.page = self

    def get_by_role(self, *a, **k):
        return _Btn(self)

    def get_by_text(self, *a, **k):
        return _Text()

    def wait_for_timeout(self, ms):
        pass

    def goto(self, url, **k):
        self.gone = url


class _HUI:
    def __init__(self, page):
        self.page, self.shots = page, []

    def screenshot(self, p):
        self.shots.append(p)


def _sl60_rows():
    return [{"section": "Other", "label": "Volume Of Goods Value", "expected_from_document": "26.74", "shown_in_nexus": "6.74",
             "result": "FAIL"}, {"section": "Other", "label": "Vessel", "expected_from_document": "X", "shown_in_nexus": "X",
                                 "result": "PASS"}]


def test_check_reads_tables_once_and_leaves_by_url(tmp_path: Path):
    fr = _Frame({"Waybill_Number": "HTHC26072463"}, {"VolumeOfGoodsValue": "6.7400", "measurement_LI": "26.74"})
    pg = _Page(fr)
    rows = _sl60_rows()
    out = H.check(_HUI(pg), rows, tmp_path, "house", "HBL", bill_no="HTHC26072463")
    assert out["status"] == "done" and out["table_cells_read"] == 2 and pg.clicks == 1
    assert rows[0]["nanonets_value"] == "6.7400" and "defect_class" not in rows[1]
    assert pg.gone == "https://nexus/view"                         # left by URL, never through Approve / Exit / Close


def test_check_refuses_another_documents_hitl_page(tmp_path: Path):
    fr = _Frame({"Waybill_Number": "SITTAGBO667780"}, {"VolumeOfGoodsValue": "6.7400"})
    pg = _Page(fr)
    rows = _sl60_rows()
    out = H.check(_HUI(pg), rows, tmp_path, "house", "HBL", bill_no="HTHC26072463")
    assert out["status"] == "wrong document" and "defect_class" not in rows[0]
    assert "not checked" in rows[0]["note"] and pg.gone == "https://nexus/view"


def test_container_type_is_not_load_type():
    nn = {"Load_Type": "FCL", "containerType_CI": "40GP"}
    assert H.find_value(nn, "For Delivery Details", "Container Type") == ("containerType_CI", "40GP")
    assert H.find_value({"Load_Type": "FCL"}, "For Delivery Details", "Container Type") == (None, None)   # not extracted -> not found


# ---- step 2 (24-Dec-2026): every field on the HITL visit, Rule A (Nexus dropped the value) and Rule B (Passed lowers FAIL)
def _r(section, label, doc, shown, result):
    return {"section": section, "label": label, "field": f"{section} · {label}", "expected_from_document": doc,
            "shown_in_nexus": shown, "result": result, "note": ""}


def test_annotate_all_agree_and_differ():
    rows = [_r("Consignee", "Name", "HITACHI ENERGY INDIA LIMITED", "HITACHI ENERGY INDIA LIMITED", "PASS"),
            _r("Flight Route", "Flight Number", "CX035", "CX 999", "PASS")]
    c = H.annotate_all(rows, NN, page_text="")
    assert rows[0]["nanonets_agree"] == "yes" and rows[1]["nanonets_agree"] == "no"
    assert rows[1]["result"] == "PASS" and rows[1]["note"] == ""
    assert c["compared"] == 2 and c["agree"] == 1 and c["differ"] == 1 and c["dropped"] == 0


def test_rule_a_nexus_blank_nanonets_value_on_document():
    rows = [_r("Consignee", "Name", "", "", "NOT_VERIFIABLE")]
    c = H.annotate_all(rows, NN, page_text="CONSIGNEE HITACHI ENERGY INDIA LIMITED MUMBAI")
    assert rows[0]["result"] == "REVIEW" and rows[0]["result_v1"] == "NOT_VERIFIABLE"
    assert rows[0]["defect_class"] == "Nexus issue" and c["dropped"] == 1


def test_rule_a_needs_the_value_on_the_document():
    rows = [_r("Consignee", "Name", "", "", "INFO")]
    H.annotate_all(rows, NN, page_text="SOME OTHER TEXT")
    assert rows[0]["result"] == "INFO" and not rows[0].get("defect_class")


def test_annotate_all_skips_flagged_rows():
    rows = [_r("Consignee", "Name", "X", "Y", "FAIL")]
    H.annotate_all(rows, NN, page_text="")
    assert "nanonets_agree" not in rows[0]


def test_rule_b_passed_lowers_fail_to_review_only():
    a = _r("Other", "Vessel Name", "GENOA", "CMA CGM COLUMBIA", "FAIL") | {"defect_class": "Passed"}
    b = _r("Shipper", "Postal Code", "no value found in the document", "", "FAIL") | {"defect_class": "Passed"}  # REG-011: real bug
    c = _r("Other", "Vessel Name", "A", "B", "FAIL") | {"defect_class": "Nanonets issue"}
    assert H.lower_passed([a, b, c]) == 1
    assert (a["result"], b["result"], c["result"]) == ("REVIEW", "FAIL", "FAIL")


def test_not_comparable_pairs_are_na():
    assert not H.comparable("From", "Segment 1 · From", "PortofLoading", "FRANKFURT")
    assert not H.comparable("Gross Weight Unit", "Cargo · Gross Weight Unit", "GrossWeight", "172,0")
    assert not H.comparable("Polname", "Segment 2 · Polname", "PortofLoading", "FRANKFURT")
    assert H.comparable("Flight Number", "Segment 2 · Flight Number", "Flight_Number_2", "QR8694")
    assert not H.comparable("Podname", "Segment 1 · Podname", "PortofDestination", "BANGALORE")      # leg 1 arrival is not the final port
    assert H.comparable("Polname", "Segment 1 · Polname", "PortofLoading", "FRANKFURT")
    assert not H.comparable("Flight Date", "Segment 1 · Flight Date", "Flight_Date_1", "31")
    rows = [_r("Segment 2", "To", "", "", "NOT_VERIFIABLE")]
    H.annotate_all(rows, {"PortofDestination": "BANGALORE"}, page_text="BANGALORE")
    assert rows[0]["result"] == "NOT_VERIFIABLE"            # no Rule A on a mismatched pair


def test_rule_a_not_for_blank_place_of_delivery():
    rows = [_r("Other", "Place", "no value found in the document", "", "INFO")]
    H.annotate_all(rows, {"PlaceOfDelivery": "NHAVA SHEVA"}, page_text="PLACE OF DELIVERY NHAVA SHEVA")
    assert rows[0]["result"] == "INFO"            # project rule: a blank Place of Delivery is not a bug (IPA/3756, 24-Dec)
