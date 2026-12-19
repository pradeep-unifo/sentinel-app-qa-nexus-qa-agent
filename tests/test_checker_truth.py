import sqlite3

from nexus_agent import checker_truth as CT
from nexus_agent.bugs import fingerprint

HDR = "case_id,ipa,source,section,field,expected_from_document,shown_in_nexus,result,note,nanonets_field,nanonets_value,nanonets_class\n"


def test_fold_and_same_value():
    assert CT.same_value("Shipper", "ITG AIR & SEA GMBH", "ITG AIR AND SEA GMBH")
    assert CT.same_value("Volume Of Goods Value", "10.530CBM", "10.53")
    assert CT.same_value("Volume Of Goods Value", "64.000CBM, 64.0000CBM", "64")
    assert not CT.same_value("Volume Of Goods Value", "26.74CBM, 26.7400CBM", "6.74")      # a real truncation stays a difference
    assert not CT.same_value("Flight Number", "963", "AF963")
    assert not CT.same_value("Shipper", "no value found in the document", "")
    assert CT.fold("1.05") == "105" and CT.fold("100") == "100"


def _setup(tmp_path):
    rep = tmp_path / "_reports"
    rep.mkdir()
    (rep / "house_data_20261210_100000.csv").write_text(HDR + "\n".join([
        "REG-005,IPA/1,f,,Segment 1 · Flight Number,963,AF963,FAIL,,,,",     # verified OK -> false alarm
        "REG-005,IPA/1,f,,Segment 2 · Flight Number,194,194,PASS,,,,",       # verified BUG -> missed bug
        "REG-001,IPA/1,f,,Consignee · Postal Code,600056,600067,FAIL,,,,",    # LOGGED -> caught
        "REG-011,IPA/1,f,,Shipper,A & B,A AND B,FAIL,,,,",                   # rule -> false alarm (literal)
        "REG-002,IPA/1,f,,Cargo · Pieces,1,2,REVIEW,,,,",                    # unlabelled -> queue
    ]) + "\n", encoding="utf-8")
    # a re-check of the same pre-alert flips the logged bug to PASS: counted once (newest) and as flaky
    (rep / "house_data_20261210_120000.csv").write_text(HDR + "REG-001,IPA/1,f,,Consignee · Postal Code,600056,600067,KNOWN,,,,\n",
                                                        encoding="utf-8")
    db = tmp_path / "agent.db"
    con = sqlite3.connect(db)
    con.execute("create table bugs (fingerprint text, case_id text, document text, field text, status text, data text, "
                "found_at text, decided_at text, note text)")
    con.execute("insert into bugs (fingerprint, status, note) values (?, 'LOGGED', 'sheet row 1')",
                (fingerprint("REG-001", "House", "Consignee · Postal Code", "600056", "600067"),))
    con.execute("insert into bugs (fingerprint, status, note) values (?, 'NOT_A_BUG', 'covered by bug sheet row 238')",
                (fingerprint("REG-002", "House", "Cargo · Pieces", "1", "2"),))
    con.commit()
    con.close()
    labels = tmp_path / "checker_truth.yaml"
    labels.write_text("labels:\n"
                      f"  - {{fp: {fingerprint('REG-005', 'House', 'Segment 1 · Flight Number', '963', 'AF963')}, truth: OK, cause: business_rule}}\n"
                      f"  - {{fp: {fingerprint('REG-005', 'House', 'Segment 2 · Flight Number', '194', '194')}, truth: BUG}}\n",
                      encoding="utf-8")
    return rep, db, labels


def test_baseline_counts_each_outcome(tmp_path):
    rep, db, labels = _setup(tmp_path)
    rows, flaky = CT.latest_per_ipa(CT.read_results(rep))
    assert len(rows) == 5 and flaky == 0                   # the re-check replaced the older row (KNOWN is still FLAGGED)
    CT.label_rows(rows, CT.load_verified(labels), CT.load_decisions(db))
    by = {r["case_id"]: CT.outcome(r) for r in rows}
    assert by == {"REG-005": by["REG-005"], "REG-001": "caught", "REG-011": "false alarm", "REG-002": "caught"}
    outs = sorted(CT.outcome(r) for r in rows if r["case_id"] == "REG-005")
    assert outs == ["false alarm", "missed bug"]
    b = CT.baseline(rows, flaky)
    assert b["outcomes"]["caught"] == 2 and b["outcomes"]["missed bug"] == 1 and b["outcomes"]["false alarm"] == 2
    assert b["flag_precision"] == "50.0%"
    assert b["false_alarm_causes"] == {"business_rule": 1, "literal_compare": 1}
    assert len(b["missed_bugs"]) == 1 and b["missed_bugs"][0]["field"] == "Segment 2 · Flight Number"
    assert CT.review_queue(rows) == []                     # every flag is labelled here


def test_unlabelled_flag_goes_to_the_queue_and_pass_is_never_auto_labelled(tmp_path):
    rep, db, labels = _setup(tmp_path)
    rows, _ = CT.latest_per_ipa(CT.read_results(rep))
    CT.label_rows(rows, {}, {})                            # no verified labels, no decisions
    q = CT.review_queue(rows)
    assert {x["case_id"] for x in q} == {"REG-005", "REG-001", "REG-002"}
    seg2 = next(r for r in rows if r["field"] == "Segment 2 · Flight Number")
    assert seg2["label"] is None                           # equal values on a PASS row prove nothing (Sl 59 was such a row)


def test_flip_between_rechecks_is_counted(tmp_path):
    rep = tmp_path / "_reports"
    rep.mkdir()
    (rep / "master_data_20261201_090000.csv").write_text(HDR + "REG-009,IPA/9,f,,Shipper,X,Y,FAIL,,,,\n", encoding="utf-8")
    (rep / "master_data_20261201_100000.csv").write_text(HDR + "REG-009,IPA/9,f,,Shipper,X,Y,PASS,,,,\n", encoding="utf-8")
    rows, flaky = CT.latest_per_ipa(CT.read_results(rep))
    assert len(rows) == 1 and rows[0]["result"] == "PASS" and flaky == 1
