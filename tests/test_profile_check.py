"""Startup check: a real Nexus with the mock profile must stop before any browser opens (04-Dec: Config() without
profile='uat' loaded the mock selectors and the valid session looked logged out)."""
import pytest

from nexus_agent.config import Config, ConfigError
from nexus_agent.nexus import session as S


def test_real_nexus_without_uat_profile_is_a_problem():
    cfg = Config(tenant="dubai_prod")                       # profile left out, as in the 04-Dec script
    assert cfg.is_real_nexus
    assert "cannot be used with the real Nexus" in cfg.profile_problem()


def test_real_nexus_with_uat_profile_is_fine():
    for t in ("india", "dubai", "dubai_prod", "japan"):
        assert Config(profile="uat", tenant=t).profile_problem() is None


def test_mock_nexus_needs_no_uat_profile(monkeypatch):
    monkeypatch.setenv("NEXUS_MOCK", "1")
    cfg = Config()
    assert not cfg.is_real_nexus
    assert cfg.profile_problem() is None


def test_session_stops_before_the_browser_opens(monkeypatch):
    started = []
    monkeypatch.setattr(S, "sync_playwright", lambda: started.append(1))
    with pytest.raises(ConfigError, match="Nothing was opened"):
        with S.NexusSession(Config(tenant="dubai_prod")):
            pass
    assert started == []                                    # Playwright was never started


def test_every_tenant_has_its_own_run_prefix():
    """04-Dec: dubai_prod had no prefix, so `run-finalise DUB-...` was refused and runner runs stayed RUNNING."""
    from nexus_agent import execution as EX
    from nexus_agent.config import available_tenants
    tenants = available_tenants()
    assert set(tenants) <= set(EX.PREFIX), f"no run prefix for {set(tenants) - set(EX.PREFIX)}"
    assert len(set(EX.PREFIX.values())) == len(EX.PREFIX)
    for t in tenants:
        assert EX.tenant_of(f"{EX.PREFIX[t]}-20261204-001") == t
