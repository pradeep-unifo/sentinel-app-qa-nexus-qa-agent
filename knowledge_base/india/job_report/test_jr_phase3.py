"""Offline tests for jr_phase3.py (fresh job numbers). No network, no browser, nothing is sent."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jr_phase2 as p2  # noqa: E402
import jr_phase3 as p3  # noqa: E402
import jr_phase4 as p4  # noqa: E402


def test_new_number_shape_and_range():
    n = p3.new_number("SALIN0001391", 3, 1234)
    assert n.startswith("SALIN9") and len(n) == len("SALIN0001391")
    assert p3.new_number("CALIN0001246", 0, 1).startswith("CALIN9")


def test_id_map_is_unique_and_keeps_shared_masters_shared():
    rows = [{"master_job": "C1", "house_job": "S1"}, {"master_job": "C1", "house_job": "S2"}, {"master_job": "", "house_job": "S3"}]
    m = p3.build_id_map(rows, minute=500)
    olds = [o for _, o, _ in m]
    news = [n for _, _, n in m]
    assert olds == ["C1", "S1", "S2", "S3"] and len(set(news)) == 4 and not set(olds) & set(news)


def test_copy_of_the_sample_has_only_fresh_numbers():
    src = p2.DEFAULT_FILE
    if not src.is_file():
        return
    jr = p2.read_job_report(src)
    m = p3.build_id_map(jr["rows"], minute=777)
    tmp = Path(__file__).resolve().parent / "output" / "_test_fresh.xlsx"
    tmp.parent.mkdir(exist_ok=True)
    try:
        changed = p3.make_fresh_copy(src, tmp, m)
        assert changed >= len(jr["rows"])
        ok, why = p3.verify_copy(jr["rows"], p2.read_job_report(tmp)["rows"], m)
        assert ok, why
        assert p2.read_job_report(src)["rows"] == jr["rows"]                 # the original is untouched
    finally:
        tmp.unlink(missing_ok=True)


def test_verify_copy_catches_a_changed_column_or_an_old_number():
    row = {"master_job": "C1", "house_job": "S1", "master": "m", "house": "h", "consignor": "a", "consignee": "b", "origin": "o", "destination": "d", "po": "", "invoice": "", "mot": "AIR"}
    m = [("Master (Consol ID)", "C1", "C9"), ("House (Shipment ID)", "S1", "S9")]
    good = dict(row, master_job="C9", house_job="S9")
    assert p3.verify_copy([row], [good], m)[0]
    assert not p3.verify_copy([row], [dict(good, consignor="x")], m)[0]
    assert not p3.verify_copy([row], [dict(good, house_job="S1")], m)[0]
    assert not p3.verify_copy([row], [], m)[0]


def test_delete_guards():
    assert p3.deletable("Job Report automation | Pre-Alert x")[0]
    assert not p3.deletable("FJ-1 don't delete")[0]
    assert not p3.deletable("Do not delete this")[0]
    assert not p3.deletable("REG-001 AIR single house")[0]


def test_phase4_uses_the_fresh_copy_when_present(tmp_path):
    f = tmp_path / "x.xlsx"
    f.write_bytes(b"x")
    assert p4.latest_fresh_file([{"phase": 3, "fresh_file": str(f)}]) == str(f)
    assert p4.latest_fresh_file([{"phase": 3, "fresh_file": str(tmp_path / "gone.xlsx")}]) == ""
    assert p4.latest_fresh_file([]) == ""


def test_dry_run_writes_and_sends_nothing(tmp_path):
    assert p3.main(["--dry-run", "--out-root", str(tmp_path), "--report", str(tmp_path / "r.html")]) == 0
    assert not list(tmp_path.iterdir())


def test_keep_ids_copy_must_be_identical():
    rows = [{"master_job": "C1", "house_job": "S1", "master": "m", "house": "h", "consignor": "a", "consignee": "b", "origin": "o", "destination": "d", "po": "", "invoice": "", "mot": "AIR"}]
    assert p3.verify_copy(rows, [dict(rows[0])], [])[0]
    assert not p3.verify_copy(rows, [dict(rows[0], house_job="S2")], [])[0]
