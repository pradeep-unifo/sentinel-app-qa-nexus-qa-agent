"""Party Master validation (user spec 16-Dec-2026): Pincode High, Party Name Medium, Address Low; the document is the truth.
Blocks below are real party blocks from the regression samples."""
from nexus_agent import party_check as P

REG005_SHIPPER = ["ELMO MOTION CONTROL LTD.", "60 AMAL ST., P.O.B: 3078,", "4951601 PETACH TIKVA 4951360,"]
REG001_CONSIGNEE = ["SCHNEIDER ELECTRIC INFRASTRUCTURE LTD", "POONAMALLEE,172 POONAMALLEE BYE PASS ROAD", ",POONAMALLEE", "CHENNAI 600056", "INDIA"]


def test_pincode_mismatch_is_high():
    r = P.validate("Postal Code", REG001_CONSIGNEE, "600067")
    assert r["result"] == "FAIL" and r["priority"] == "High" and r["expected_from_document"] == "600056"
    assert r["note"].startswith("Party Master Pincode (High)")


def test_po_box_is_not_a_pincode():
    assert P.doc_pincodes("\n".join(REG005_SHIPPER)) == ["4951601", "4951360"]
    r = P.validate("Postal Code", REG005_SHIPPER, "11714")
    assert r["result"] == "FAIL" and r["priority"] == "High"
    r = P.validate("Postal Code", REG005_SHIPPER, "3078")                       # Nexus took the P.O. Box number
    assert r["result"] == "FAIL" and "P.O.B" in r["note"]


def test_pincode_formats_match_after_normalising():
    assert P.validate("Postal Code", ["HITACHI HIGH-TECH CORPORATION", "TOKYO 105-6409 JAPAN"], "1056409")["result"] == "PASS"
    assert P.validate("Postal Code", ["SIKA INTERPLANTS SYSTEMS LIMITED", "BANGALORE 560 042 INDIA"], "560042")["result"] == "PASS"
    assert P.validate("Postal Code", ["BELZONA LIMITED", "CLARO ROAD", "HARROGATE", "HG1 4DS"], "HG1 4DS")["result"] == "PASS"
    r = P.validate("Postal Code", ["X SRL", "VIALE PULA 37", "09123 CAGLIARI"], "9123")
    assert r["result"] == "FAIL" and "leading zero" in r["note"]


def test_phone_tax_ids_and_street_numbers_are_not_pincodes():
    blk = ["LOGISTEED INDIA PVT LTD", "CHHABILDAS TOWERS, 2ND FLOOR, 6A,", "MIDDLETON STREET, KOLKATA-700071,",
           "TEL: 9836881878 / 8582837060", "GSTIN: 19AABCF2133M1Z9"]
    assert P.doc_pincodes("\n".join(blk)) == ["700071"]
    assert P.doc_pincodes("UNIT 2011-2015,20TH FLOOR, NO.5002 SHENNAN EAST ROAD SHENZHEN 518000.CHINA") == ["518000"]


def test_igm_number_and_house_number_before_street_are_not_pincodes():
    # 16-Dec LIN round 5 false alarms: IPA/4021 delivery order (IGM Number), IPA/4477 shipper block (1555 KONGJIANG ROAD)
    assert P.doc_pincodes("LOGISTEED INDIA PVT LTD\nIGM Number         3199807") == []
    blk = ["SHANGHAI FOCUS GLOBAL", "LOGISTICS CORPORATION LTD.", "ADD:ROOM 1009,INFORMATION", "TECHNOLOGY BUILDING, 1555",
           "KONGJIANG ROAD,YANGPU*"]
    assert P.doc_pincodes("\n".join(blk)) == []
    # real postal codes stay: 6-digit codes and a code before a town name
    assert P.doc_pincodes("RM. 24G, PACIFIC TRADE BUILDING,NO.4028, JIA BIN ROAD, LUOHU DISTRICT, SHENZHEN, CHINA ZIP CODE:518000") == ["518000"]
    assert P.doc_pincodes("STEIGSTRASSE 8\n8355 AADORF\nSWITZERLAND") == ["8355"]
    assert P.doc_pincodes("CL ENERGIA, 54\n08940 CORNELLA DE LLOBREGAT") == ["08940"]


def test_pincode_not_printed_is_not_a_mismatch():
    assert P.validate("Postal Code", ["ACME TRADING LLC", "DUBAI, UAE"], "")["result"] == "PASS"
    assert P.validate("Postal Code", ["ACME TRADING LLC", "DUBAI, UAE"], "00000")["result"] == "INFO"
    r = P.validate("Postal Code", REG001_CONSIGNEE, "")
    assert r["result"] == "FAIL" and "MISSING" in r["note"]                      # printed on the document, blank in Nexus


def test_seven_digit_typo_on_an_indian_bill_is_review():
    r = P.validate("Postal Code", ["LOGISTEED INDIA PRIVATE LIMITED", "ANDHERI (EAST) MUMBAI 4000059 INDIA"], "400059")
    assert r["result"] == "REVIEW" and r["priority"] == "High" and "typo" in r["note"]


def test_name_partial_match_passes_and_significant_mismatch_is_medium():
    ok = [("SIKA INTERPLANT SYSTEMS LIMITED", ["SIKA INTERPLANTS SYSTEMS LIMITED"]),                    # spelling
          ("LOGISTEED INDIA PVT LTD", ["LOGISTEED INDIA PRIVATE LIMITED"]),                             # abbreviations
          ("BLUE WATER SHIPPING AS", ["BLUE WATER SHIPPING A/S (ODENSE)"]),                             # A/S, branch
          ("SCHNEIDER ELECTRIC INDUSTRIES SAS", ["SCHNEIDER ELECTRIC", "BP 147"]),                     # short form on the document
          ("ITG AIR AND SEA GMBH", ["ITG AIR & SEA GMBH", "HESSENRING 13"])]
    for nexus, blk in ok:
        assert P.validate("Name", blk, nexus)["result"] == "PASS", nexus
    for nexus, blk in (("MENETA DANMARK APS", ["Meneta Composite Material Aps", "Strandholtvej 49"]),
                       ("LOGISTEED BUTSTEED tactfor INDIA PVT . E", ["LOGISTEED INDIA PVT LTD"])):
        r = P.validate("Name", blk, nexus)
        assert r["result"] == "FAIL" and r["priority"] == "Medium", nexus


def test_address_differences_are_low_priority_review():
    r = P.validate("Address", ["SUPER LINK LOGISTICS LIMITED", "UNIT 2011-2015,20TH FLOOR", "SHENNAN EAST ROAD SHENZHEN 518000"],
                   "UNITA1,14FL, SECTION.A, TAIPINGYANG COMMERCIAL & TRADE BG")
    assert r["result"] == "REVIEW" and r["priority"] == "Low"
    assert P.validate("Address", REG001_CONSIGNEE, "172 POONAMALLEE BYE PASS ROAD, CHENNAI")["result"] == "PASS"
    assert P.validate("Address", ["X LTD", "GANGADHAR CHETTY ROAD", "BANGALORE"], "GANGADHAR CHETTY ROAD DR SHARMA BUILDING BANGALORE")["result"] == "PASS"


def test_unreadable_block_and_position_read_box():
    assert P.validate("Name", [], "ANY")["result"] == "NOT_VERIFIABLE"
    r = P.validate("Postal Code", REG001_CONSIGNEE, "600067", reliable=False)
    assert r["result"] == "REVIEW" and "another box" in r["note"]


def test_guard_leaves_party_rows_alone():
    from nexus_agent.false_alarm import guard
    r = dict(P.validate("Postal Code", REG001_CONSIGNEE, "600067"), field="Consignee · Postal Code")
    guard([r], "")
    assert r["result"] == "FAIL"


def test_locate_block_name_on_one_line_and_name_over_two_lines():
    b, sc = P.locate_block(["  Schunk Sintermetalltechnik GmbH · Roßtrappenstraße 62 · D-06502 Thale        Invoice No 1234", "", "  Customer:"],
                           "Schunk Sintermetalltechnik GmbH")
    assert b[0] == "Schunk Sintermetalltechnik GmbH" and sc == 1.0
    assert P.validate("Postal Code", b, "D-06502", located=True)["result"] == "PASS"           # country prefix
    b, _ = P.locate_block(["Consignee", "RENAULT NISSAN", "TECHNOLOGY & BUSINESS CENTRE INDIA PRIVATE LTD", "ORAGADAM, KANCHIPURAM 602105"],
                          "RENAULT NISSAN TECHNOLOGY & BUSINESS CENTRE INDIA PRIVATE LIMITED")
    assert b == ["RENAULT NISSAN TECHNOLOGY & BUSINESS CENTRE INDIA PRIVATE LTD", "ORAGADAM, KANCHIPURAM 602105"]


def test_block_stops_at_goods_and_skips_form_labels():
    b, _ = P.locate_block(["OMRON HONG KONG LIMITED", "ORDER NUMBERS / OWNER'S REFERENCE", "4398"], "OMRON HONG KONG LIMITED")
    assert b == ["OMRON HONG KONG LIMITED"]
    b, _ = P.locate_block(["WITTENSTEIN ALPHA GMBH", "Copies 1,2 and 3 of the Air Waybill are originals", "WALTER-WITTENSTEIN-STR, 1",
                           "D 97999 IGERSHEIM"], "WITTENSTEIN ALPHA GMBH")
    assert P.validate("Postal Code", b, "", located=True)["result"] == "FAIL"                  # printed, Party Master blank


def test_pincode_noise_formats():
    assert P.doc_pincodes("Av. das Industrias, 1333\n13213-100 - Jundiai")[0] == "13213-100"      # Brazil CEP
    assert P.doc_pincodes("24 de Junho, 453 - 4800-128 Penselo - PORTUGAL") == ["4800-128"]       # Portugal
    assert P.doc_pincodes("PO Box 632505\n632505 VELLORE, TAMIL NADU") == ["632505"]
    assert P.doc_pincodes("1817.2 8074.92") == [] and P.doc_pincodes("99999 OTHER TERRITORY") == []
    assert P.doc_pincodes("PLOT NO AA2 6TH AVENUE\n603002 INDIA") == ["603002"]                 # not a UK postcode
    assert P.doc_pincodes("DEBIT NOTE DML001570") == []
    assert P.validate("Postal Code", ["Stellar", "603104TAMILNADU-CHENGALPET", "INDIA"], "603104")["result"] == "PASS"
    assert P.validate("Postal Code", ["LOGISTEED INDIA", "CHENNAI TN 60000", "INDIA"], "600032")["result"] == "REVIEW"


def test_address_not_readable_or_read_in_part():
    assert P.validate("Address", ["BRAKES INDIA", ": 1 pkg : 5.00 kgs"], "", located=True)["result"] == "NOT_VERIFIABLE"
    r = P.validate("Address", ["LOGISTEED", "25-32 READYMADE GARMENT"], "25-32 READYMADE GARMENT COMPLEX SIDCO INDUSTRIAL ESTATE", located=True)
    assert r["result"] == "PASS" and "in part" in r["note"]


def test_round6_lin_false_alarms_21dec():
    # IPA/5019: Unicode hyphen and a space inside a Japanese postal code
    assert P.validate("Postal Code", ["HITACHI ASTEMO", "OWARIASAHI SHI, AICHI KEN,", "488\u2010 8501,JAPAN"], "488-8501")["result"] == "PASS"
    # IPA/4746: OCR 'l' for '1' in a Canadian postal code; '9.563-8080' is a phone, not a Japanese postal code
    assert P.validate("Postal Code", ["GARLOCK OF CANADA LTD", "41OO RUE GARLOCK", "SHERBROOKE, QC JlL1W5", "Canada", "81 9.563-8080"],
                      "J1L 1W5")["result"] == "PASS"
    # IPA/5046: the postal code after a P.O. box is the box's; the street address has its own -> REVIEW, not FAIL
    r = P.validate("Postal Code", ["F. REYHER Nchfg. GmbH & Co. KG \u00b7 Postfach 501263 \u00b7 22712 Hamburg Germany"], "22769")
    assert r["result"] == "REVIEW"
    # IPA/3988: the next labelled field ('Shipper : ...') ends the block
    lines = [" On A/C                     : SCHNEIDER ELECTRIC IT BUSINESS INDIA PVT LTD",
             " Shipper                    : SMET SINGAPORE PTE LTD",
             "                              230 VICTORIA STREET SINGAPORE",
             "                              188024"]
    blk, _ = P.locate_block(lines, "SCHNEIDER ELECTRIC IT BUSINESS INDIA PVT LTD")
    assert not any("188024" in x or "SMET" in x for x in blk)
    # IPA/5012: equal name scores go to the cell with the legal form too ('soplar s.a.', not 'Soplar (India) Pvt. Ltd.')
    lines = ["                                       Soplar (India) Pvt. Ltd.",
             "                                       IN 562123 Bangalore Rural",
             "",
             "Exporter:",
             "soplar s.a.",
             "Transportstrasse 1",
             "CH 9450 Altstatten"]
    blk, _ = P.locate_block(lines, "soplar s.a.")
    assert blk and blk[0].lower().startswith("soplar s.a") and any("9450" in x for x in blk)


def test_round6_side_effects_21dec():
    # an en dash in a phone number is not a hyphen: 73037 stays a postal code (IPA/3498 replay)
    r = P.validate("Postal Code", ["X GMBH", "KUHNBERGSTRASSE 1 T: +49 (7161) 8509 \u2013 170 73037 GOEPPINGEN"], "73037")
    assert r["result"] == "PASS"
    # IPA/5019: the layout splits '488\u2010' and '8501' over two lines
    assert P.validate("Postal Code", ["IKEGAMI, HARUOKA-CHO,", "8501,JAPAN 488\u2010"], "488-8501")["result"] == "PASS"


def test_your_reference_line_is_not_the_party_block():
    lines = ["Shipment Number: 122.630.2612.0170                        Your Reference: AGRO 99461 HUBER",
             "Shipper:         AGRO AG                                  Consignee:      Hensel Electric India Pvt. Ltd.",
             "                 CH \u2013 Hunzenschwil                                        IN \u2013 Sriperumbudu"]
    blk, _ = P.locate_block(lines, "AGRO AG")
    assert blk and "REFERENCE" not in blk[0].upper() and not any("99461" in x for x in blk)
