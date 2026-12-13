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
    assert "Nexus issue" in H.note_text(rows[0])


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
    assert H.check(_UI(), [{"result": "PASS"}], tmp_path, "m", "MAWB")["reason"] == "no mismatch"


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
