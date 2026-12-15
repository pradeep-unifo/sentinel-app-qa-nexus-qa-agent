"""Offline tests for jr_rules.py and Phase 4's multi-house judge, using the sample set's own data (no network, no browser)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jr_phase4 as p3  # noqa: E402
import jr_rules as R  # noqa: E402

TURBO = "TURBO ENERGY PRIVATE LIMITED"
SEVAL = {"house_job": "SALIN0001406", "master_job": "CALIN0001246", "master": "", "house": "", "consignor": "SEVAL SRL", "consignee": "BARANI HYDRAULICS INDIA PRIVATE LIMITED",
         "origin": "ITMXP", "destination": "INMAA", "po": "", "invoice": "E2026/327"}
TECNO = {"house_job": "SALIN0001429", "master_job": "", "master": "", "house": "", "consignor": "TECNOGOMMA INTERNATIONAL SPA", "consignee": TURBO,
         "origin": "", "destination": "INMAA", "po": "", "invoice": "RD 261-01284"}
COGEME = {"house_job": "SALIN0001427", "master_job": "CALIN0001246", "master": "", "house": "", "consignor": "COGEME ITALIA SRL", "consignee": TURBO,
          "origin": "", "destination": "INMAA", "po": "58000.0_0389", "invoice": ""}
OTHER = {"house_job": "SALCN0001116", "master_job": "CALCN0001083", "master": "15748784805", "house": "SALCN0001116", "consignor": "TOFFLON SCIENCE AND TECHNOLOGY CO.",
         "consignee": "HETERO BIOPHARMA LIMITED", "origin": "CNPVG", "destination": "INHYD", "po": "", "invoice": ""}
ROWS = [OTHER, SEVAL, TECNO, COGEME]


def pre(house, text, **facts):
    return {"master": "157-39465392", "house": house, "text": text, "facts": facts or None}


def test_party_matching_ignores_legal_suffixes_and_needs_shipper_before_consignee():
    assert R.parties_match(SEVAL, "SEVAL S.R.L: Shipper ID ... BARANI HYDRAULICS INDIA PVT LTD Consignee ID")
    assert not R.parties_match(SEVAL, "BARANI HYDRAULICS INDIA PVT LTD ... SEVAL S.R.L")            # swapped
    assert not R.parties_match(SEVAL, "SEVAL SRL ... ANOTHER CONSIGNEE LTD")


def test_places_compare_with_or_without_country_prefix():
    assert R.same_place("ITMXP", "MXP") and R.same_place("INMAA", "INMAA") and not R.same_place("INMAA", "INBLR") and not R.same_place("", "INMAA")


def test_rule_c_needs_parties_and_one_tie_breaker():
    text = "262580995 SEVAL S.R.L Shipper ID BARANI HYDRAULICS INDIA PRIVATE LIMITED Consignee ID"
    ex = R.expected_row(pre("262580995", text, origin="MXP", destination="MAA", invoice="E2026/327", po=""), ROWS)
    assert ex["status"] == "matched" and ex["row"]["house_job"] == "SALIN0001406" and ex["rule"] == "C"
    assert R.expected_row(pre("262580995", text, origin="XXX", destination="MAA", invoice="OTHER", po=""), ROWS)["status"] == "none"      # no tie-breaker matches
    assert R.expected_row(pre("262580995", text, origin="MXP", destination="MAA", invoice="E2026/327", po=""), ROWS[2:])["status"] == "none"   # no row has this consignor


def test_invoice_alone_is_enough_and_po_alone_is_enough():
    text_t = "262580993 TECNOGOMMA INTERNATIONAL SPA Shipper ID TURBO ENERGY PRIVATE LIMITED Consignee ID"
    assert R.expected_row(pre("262580993", text_t, invoice="RD26101284", po=None), ROWS)["row"]["house_job"] == "SALIN0001429"
    text_c = "262580992 COGEME ITALIA SRL Shipper ID TURBO ENERGY PRIVATE LIMITED Consignee ID"
    assert R.expected_row(pre("262580992", text_c, invoice="", po="58000.0_0389"), ROWS)["row"]["house_job"] == "SALIN0001427"
    assert R.expected_row(pre("262580992", text_c, invoice="", po="5800000319"), ROWS)["status"] == "none"                                   # a different PO does not match


def test_unread_tie_breaker_is_unverified_never_a_pass():
    text_c = "262580992 COGEME ITALIA SRL Shipper ID TURBO ENERGY PRIVATE LIMITED Consignee ID"
    ex = R.expected_row({"master": "157-39465392", "house": "262580992", "text": text_c, "facts": {}}, ROWS)
    assert ex["status"] == "unverified" and "could not be read" in ex["how"]


def test_rule_a_and_rule_b():
    a_row = dict(COGEME, master="157-39465392", house="262580992")
    assert R.expected_row(pre("262580992", "x"), [a_row])["rule"] == "A"
    assert R.expected_row(pre("262580993", "x"), [a_row])["status"] == "none"                         # both numbers given and the House differs: no fall-through
    b_row = dict(COGEME, master="157-39465392", house="")                                              # only the Master is available
    text_c = "COGEME ITALIA SRL ... TURBO ENERGY PRIVATE LIMITED"
    ex = R.expected_row(pre("262580992", text_c, po="58000.0_0389"), [b_row])
    assert ex["status"] == "matched" and ex["rule"] == "B"
    assert R.expected_row({"master": "157-00000000", "house": "262580992", "text": text_c, "facts": {"po": "58000.0_0389"}}, [b_row])["status"] == "none"


def test_two_houses_with_the_same_parties_and_invoice_are_ambiguous_for_one_row_each():
    rows = [TECNO, dict(TECNO, house_job="SALIN0009999")]
    text_t = "TECNOGOMMA INTERNATIONAL SPA ... TURBO ENERGY PRIVATE LIMITED"
    assert R.expected_row(pre("262580993", text_t, invoice="RD26101284"), rows)["status"] == "ambiguous"


def rec(kind, bill, job, text=""):
    return {"kind": kind, "bill": bill, "cell": job, "rowText": text or f"{kind} {bill}"}


def test_multi_house_pass_with_a_house_that_must_stay_unmapped():
    recs = [rec("Master", "157-39465392", "CALIN0001246"),
            rec("House", "262580995", "SALIN0001406", "SEVAL S.R.L Shipper ID BARANI HYDRAULICS INDIA PRIVATE LIMITED"),
            rec("House", "262580996", "", "M.C.M. GUARNIZIONI TURBO ENERGY PRIVATE LIMITED")]
    facts = {"262580995": {"invoice": "E2026/327", "po": "", "origin": "MXP", "destination": "MAA"}, "262580996": {"invoice": "X", "po": "Y", "origin": "MXP", "destination": "MAA"}}
    m = p3.judge_multi(recs, ROWS, facts)
    assert m["status"] == "PASS", m["reason"]


def test_multi_house_fails_when_a_house_with_no_rule_got_a_number_or_the_number_is_wrong():
    recs = [rec("Master", "157-39465392", "CALIN0001246"), rec("House", "262580996", "SALIN0001406", "M.C.M. TURBO ENERGY PRIVATE LIMITED")]
    m = p3.judge_multi(recs, ROWS, {"262580996": {"invoice": "X", "po": "Y", "origin": "MXP", "destination": "MAA"}})
    assert m["status"] == "FAIL" and "although no rule matches" in m["reason"]
    recs = [rec("Master", "157-39465392", "CALIN0001246"), rec("House", "262580995", "SALIN0009999", "SEVAL SRL BARANI HYDRAULICS INDIA PRIVATE LIMITED")]
    assert p3.judge_multi(recs, ROWS, {"262580995": {"invoice": "E2026/327", "po": "", "origin": "MXP", "destination": "MAA"}})["status"] == "FAIL"


def test_multi_house_without_facts_is_review_not_pass():
    recs = [rec("Master", "157-39465392", "CALIN0001246"), rec("House", "262580995", "SALIN0001406", "SEVAL S.R.L BARANI HYDRAULICS INDIA PRIVATE LIMITED")]
    assert p3.judge_multi(recs, ROWS, {})["status"] == "REVIEW"
