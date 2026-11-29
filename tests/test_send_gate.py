"""One send gate for all tenants: parallel tenant runs share the pre-alert mailbox, so their emails must stay apart too."""
import time
from nexus_agent.config import Config
from nexus_agent.local_sender import send_gate_path, _SendGate


def test_all_tenants_share_one_gate():
    paths = {send_gate_path(Config(profile="uat", tenant=t)) for t in ("india", "japan", "dubai")}
    assert len(paths) == 1
    assert next(iter(paths)).parent.name == "state"


def test_gate_waits_across_tenants(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_SEND_GATE_DIR", str(tmp_path))
    monkeypatch.delenv("NEXUS_NO_SEND_GATE", raising=False)
    slept = []
    monkeypatch.setattr(time, "sleep", lambda s: slept.append(s))
    with _SendGate(Config(profile="uat", tenant="japan"), 30):
        pass                                                   # Japan sends
    with _SendGate(Config(profile="uat", tenant="dubai"), 30):
        pass                                                   # Dubai right after: must wait ~30 s
    assert slept and 25 < slept[-1] <= 30


def test_parallel_log_writes_keep_every_line(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from nexus_agent.devlog import append_log
    log = tmp_path / "PROGRESS_LOG.md"
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda i: append_log(log, f"entry {i}"), range(40)))
    text = log.read_text()
    assert all(f"- entry {i}\n" in text for i in range(40))


def test_sea_bill_numbers_from_labels():
    from nexus_agent.cleanup import sea_bill_numbers
    texts = ["Shipper ... B/L no.: NON-NGO-FI398900\n Ref.: 14649 X\n Master: NON-PUS-FI399133",
             "Country of Origin Bill/Lading Number\nWBL0000000730", "B/L No. HAWB No.\n14649 X"]
    assert sea_bill_numbers(texts) == ["NON-NGO-FI398900", "NON-PUS-FI399133", "WBL0000000730"]      # 'HAWB' (no digit) never taken
