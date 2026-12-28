"""Send-first pipeline (24-Dec-2026): split + window launcher - offline tests."""
from nexus_agent import pipeline as PL


def test_sent_cases_in_send_order_only_sent():
    rows = [{"case_id": "REG-001", "status": "SENT"}, {"case_id": "REG-001", "status": "SENT"},
            {"case_id": "REG-002", "status": "BLOCKED"}, {"case_id": "SEA-REG-001", "status": "SENT"}]
    assert PL.sent_cases(rows) == ["REG-001", "SEA-REG-001"]


def test_split_every_case_once_and_interleaved():
    cases = [f"C{i}" for i in range(7)]
    g = PL.split(cases, 2)
    assert g == [["C0", "C2", "C4", "C6"], ["C1", "C3", "C5"]]
    assert sorted(sum(g, [])) == sorted(cases)
    assert PL.split(["A"], 3) == [["A"]]                 # no empty windows
    assert PL.split(cases, 0) == [cases]


class _P:
    def __init__(self, code):
        self.code = code

    def wait(self):
        return self.code


def test_run_windows_joins_the_run_and_returns_worst_code():
    calls = []

    def popen(cmd, env):
        calls.append((cmd, env))
        return _P(2 if len(calls) == 2 else 0)

    rc = PL.run_windows("india", ["A", "B", "C"], 2, "IND-20261224-009", popen=popen, sleep=lambda s: None)
    assert rc == 2
    assert [c[0][-2:] for c in calls] == [["A", "C"], ["--cases", "B"]] or [c[0][c[0].index("--cases") + 1:] for c in calls] == [["A", "C"], ["B"]]
    assert all(c[1]["NEXUS_RUN_ID"] == "IND-20261224-009" for c in calls)
    assert all("validate-run" in c[0] and "--tenant" in c[0] for c in calls)
