"""18-Dec: an own row that is only found by the bill search (older rows are not loaded in the list) is deleted, not held for review."""
from nexus_agent.cleanup import bill_hit_is_ours

SUBJ = "MH-001 | QA agent trigger / Don't delete / Regression testing | Pre-Alert EVLHR035465 | INDIVIDUAL | HOUSE"


def test_own_subject_found_by_bill_is_ours():
    assert bill_hit_is_ours({"ipa": "IPA/20/2026-27", "subject": SUBJ, "from": "a@b.c"}, "MH-001")


def test_sender_must_match_when_named():
    m = {"ipa": "IPA/20/2026-27", "subject": SUBJ, "from": "other@b.c"}
    assert not bill_hit_is_ours(m, "MH-001", sender="a@b.c")
    assert bill_hit_is_ours({**m, "from": "A@B.C"}, "MH-001", sender="a@b.c")


def test_other_subjects_stay_for_review():
    assert not bill_hit_is_ours({"ipa": "IPA/9/2026-27", "subject": "FW: pre-alert 098-45997836", "from": "a@b.c"}, "MH-001")
    assert not bill_hit_is_ours({"ipa": "IPA/9/2026-27", "subject": SUBJ.replace("MH-001", "MH-002"), "from": "a@b.c"}, "MH-001")
    assert not bill_hit_is_ours({"ipa": "IPA/9/2026-27", "subject": "MH-001 | manual test by dev", "from": "a@b.c"}, "MH-001")
    assert not bill_hit_is_ours({"ipa": "", "subject": SUBJ}, "MH-001")
