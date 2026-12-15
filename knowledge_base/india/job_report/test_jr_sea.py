"""Offline tests for the SEA runner: the plan of steps, nothing is sent and no browser is opened."""
from pathlib import Path

import jr_sea as sea


def args(*extra):
    return sea.parse_args(list(extra))


def test_default_files_are_the_sea_set():
    assert sea.DEFAULT_REPORT_FILE.is_file() and sea.DEFAULT_PDF.is_file()
    assert "SEA" in sea.DEFAULT_REPORT_FILE.name and sea.DEFAULT_PDF.suffix == ".pdf"


def test_four_steps_in_order():
    names = [n for n, _f, _a in sea.build_steps(args())]
    assert names == ["Step 1 - Phase 1", "Step 2 - Phase 2", "Step 3 - Phase 3", "Step 4 - Phase 4"]


def test_step3_never_builds_numbers_or_uploads():
    step3 = dict((n, a) for n, _f, a in sea.build_steps(args()))["Step 3 - Phase 3"]
    assert "--keep-ids" in step3 and "--skip-upload" in step3 and "--skip-dropdown" in step3
    assert "--delete-existing" not in step3                                   # only when asked


def test_delete_only_when_asked():
    step3 = dict((n, a) for n, _f, a in sea.build_steps(args("--delete-existing")))["Step 3 - Phase 3"]
    assert "--delete-existing" in step3


def test_phase2_is_sea_and_can_pick_a_pre_alert():
    step2 = dict((n, a) for n, _f, a in sea.build_steps(args("--ipa", "IPA/3413/2026-27")))["Step 2 - Phase 2"]
    assert step2[step2.index("--mot") + 1] == "SEA" and "IPA/3413/2026-27" in step2


def test_same_report_file_in_every_step():
    plan = sea.build_steps(args("--report-file", str(sea.PUSHED_REPORT_FILE)))
    for name, _f, a in plan:
        assert str(sea.PUSHED_REPORT_FILE) in a, name


def test_yes_is_passed_only_when_given():
    assert all("--yes" not in a for _n, _f, a in sea.build_steps(args()))
    sends = {n for n, _f, a in sea.build_steps(args("--yes")) if "--yes" in a}
    assert {"Step 1 - Phase 1", "Step 4 - Phase 4"} <= sends


def test_skip_upload_drops_step1():
    assert [n for n, _f, _a in sea.build_steps(args("--skip-upload"))][0] == "Step 2 - Phase 2"


def test_step3_review_counts_as_done_but_other_reviews_do_not():
    assert sea.passed("Step 3 - Phase 3", 1) and not sea.passed("Step 4 - Phase 4", 1)
    assert sea.passed("Step 1 - Phase 1", 0) and not sea.passed("Step 3 - Phase 3", 2)


def test_dry_run_runs_nothing(capsys):
    assert sea.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Step 4 - Phase 4" in out
