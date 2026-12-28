"""LIN PROD (live customer organisation): look only; an email goes out only for an approved case (user, 16-Dec-2026)."""
import pytest

from nexus_agent.config import Config, ConfigError
from nexus_agent.local_sender import LocalSender
from nexus_agent.nexus import session as S


def lin():
    return Config(profile="uat", tenant="lin_prod")


def test_lin_prod_config():
    c = lin()
    c.validate()
    assert c.base_url == "https://sentinel.unifo.in" and c.settings["nexus"]["organisation_code"] == "LIN"
    assert c.settings["gmail"]["forward_to"] == "prealert.nexus@unifo.in" and c.settings["local_docs"]["body_org_format"].format(org="LIN") == "Org:LIN"
    assert c.settings["local_docs"]["root"] != Config(profile="uat").settings["local_docs"]["root"]


def test_view_passes_but_general_lock_does_not(monkeypatch):
    monkeypatch.setattr(Config, "safety", property(lambda self: {"tenant_lock": {"allowed_tenants": ["india"], "view_only_tenants": ["lin_prod"]}}))
    assert lin().tenant_lock_problem(view=True) is None
    with pytest.raises(ConfigError):
        lin().assert_tenant_allowed()
    assert Config(profile="uat", tenant="japan").tenant_lock_problem(view=True)


def test_only_approved_cases_are_sent(monkeypatch):
    monkeypatch.setattr(Config, "safety", property(lambda self: {"tenant_lock": {
        "allowed_tenants": ["india"], "view_only_tenants": ["lin_prod"], "send_cases": {"lin_prod": ["REG-001"]}}}))
    lin().assert_send_allowed("REG-001")
    for case in ("REG-002", "", None):
        with pytest.raises(ConfigError):
            lin().assert_send_allowed(case)
    s = LocalSender.__new__(LocalSender)
    s.cfg = lin()
    with pytest.raises(ConfigError):
        s._send_once(None, None, "REG-002 | x", case="REG-002")


def test_no_commanded_write_session(monkeypatch):
    monkeypatch.setattr(S, "sync_playwright", lambda: pytest.fail("browser opened"))
    from nexus_agent.config import Config as _C
    monkeypatch.setattr(_C, "delete_allowed", lambda self, cases=None: False)      # no dated delete approval
    with pytest.raises(ConfigError):
        S.NexusSession(lin(), allow_writes={"delete_job"}).__enter__()


def test_push_scope_blocks_other_shipments():
    from nexus_agent.nexus.write_guard import decide
    u = "https://sentinel.unifo.in/api/nexus/v1/shipments/{}/cargowise/push-consol"
    h = "https://sentinel.unifo.in/api/nexus/v1/shipments/{}/houses/0/cargowise/push-house"
    scope = {"aaa"}
    assert decide("POST", u.format("aaa"), {"push_job"}, push_scope=scope).allow
    assert decide("POST", h.format("aaa"), {"push_job"}, push_scope=scope).allow
    assert not decide("POST", u.format("bbb"), {"push_job"}, push_scope=scope).allow
    assert not decide("POST", "https://sentinel.unifo.in/api/nexus/v1/emails/aaa/apply-changeset", {"push_job"}, push_scope=scope).allow
    assert not decide("POST", u.format("bbb"), set(), push_scope=scope).allow


def test_dated_delete_on_view_only_tenant(monkeypatch):
    from datetime import date
    from nexus_agent.config import Config
    cfg = Config(profile="uat", tenant="lin_prod")
    lock = {"delete_cases": {"lin_prod": {"date": date.today().isoformat(), "cases": ["REG-001"]}}}
    monkeypatch.setattr(Config, "_lock", lambda self, key: lock.get(key) or [])
    assert cfg.delete_allowed(["REG-001"]) and not cfg.delete_allowed(["REG-002"])
    lock["delete_cases"]["lin_prod"]["date"] = "2000-01-01"
    assert not cfg.delete_allowed(["REG-001"]) and not cfg.delete_allowed()


# RULE, user 21-Dec-2026: "Don't test anything from now in LIN Prod" -> tenant_lock.frozen_tenants (checked against the real safety.yaml).
def test_lin_prod_is_frozen_in_safety_yaml():
    assert lin().frozen and not Config(profile="uat").frozen


def test_frozen_tenant_cannot_even_view(monkeypatch):
    monkeypatch.setattr(S, "sync_playwright", lambda: pytest.fail("browser opened"))
    assert "frozen" in lin().tenant_lock_problem(view=True)
    for allow in (set(), {"push_job"}, {"delete_job"}):
        with pytest.raises(ConfigError, match="frozen"):
            S.NexusSession(lin(), allow_writes=allow).__enter__()


def test_frozen_tenant_sends_nothing_even_for_listed_cases(monkeypatch):
    monkeypatch.setattr(Config, "safety", property(lambda self: {"tenant_lock": {
        "allowed_tenants": ["india"], "view_only_tenants": ["lin_prod"], "frozen_tenants": ["lin_prod"], "send_cases": {"lin_prod": ["REG-001"]}}}))
    with pytest.raises(ConfigError, match="frozen"):
        lin().assert_send_allowed("REG-001")
    Config(profile="uat").assert_send_allowed("REG-001")        # India UAT is not affected


def test_merge_mail_only_within_scope():
    """India Sl 66 re-test (user 21-Dec-2026): merge / demerge only on the named own test jobs."""
    import json
    from nexus_agent.nexus.write_guard import decide
    base = "https://uat.sentinel.unifo.in/api/nexus/v1/emails/{}/{}"
    scope = {"aaa", "bbb"}
    assert decide("POST", base.format("aaa", "merge"), {"merge_mail"}, json.dumps({"childIds": ["bbb"]}), merge_scope=scope).allow
    assert decide("POST", base.format("aaa", "demerge"), {"merge_mail"}, "{}", merge_scope=scope).allow
    assert not decide("POST", base.format("aaa", "merge"), {"merge_mail"}, json.dumps({"childIds": ["zzz"]}), merge_scope=scope).allow
    assert not decide("POST", base.format("zzz", "demerge"), {"merge_mail"}, "{}", merge_scope=scope).allow
    assert not decide("POST", base.format("aaa", "merge"), {"merge_mail"}, json.dumps({"childIds": ["bbb"]})).allow      # no scope = no merge
    assert not decide("POST", base.format("aaa", "merge"), set(), json.dumps({"childIds": ["bbb"]}), merge_scope=scope).allow
    assert not decide("DELETE", "https://uat.sentinel.unifo.in/api/nexus/v1/emails/aaa", {"merge_mail"}, merge_scope=scope).allow


# ---- 24-Dec-2026: LIN PROD read-only Auto-forwarding exception (RULE: UI + GET API comparison, never change or touch PROD)
from nexus_agent.nexus import write_guard as WG

_FROZEN = {"tenant_lock": {"allowed_tenants": ["india"], "frozen_tenants": ["lin_prod"],
                           "read_only_exceptions": {"lin_prod": ["autoforward"]}, "uni_profiles": {"japan_uni": "india"}}}


def test_frozen_lin_prod_opens_only_for_autoforward_and_never_sends(monkeypatch):
    monkeypatch.setattr(Config, "safety", property(lambda self: _FROZEN))
    monkeypatch.delenv("NEXUS_PURPOSE", raising=False)
    assert lin().tenant_lock_problem(view=True)                         # no purpose: still frozen
    monkeypatch.setenv("NEXUS_PURPOSE", "suite")
    assert lin().tenant_lock_problem(view=True)                         # another purpose: still frozen
    monkeypatch.setenv("NEXUS_PURPOSE", "autoforward")
    assert lin().tenant_lock_problem(view=True) is None and lin().strict_read_only
    assert lin().tenant_lock_problem(view=False)                        # never a send, even with the purpose
    with pytest.raises(ConfigError):
        lin().assert_send_allowed("REG-001")


def test_strict_session_refuses_any_commanded_write(monkeypatch):
    monkeypatch.setattr(Config, "safety", property(lambda self: _FROZEN))
    monkeypatch.setenv("NEXUS_PURPOSE", "autoforward")
    for kw in ({"allow_writes": {"delete_job"}}, {"allow_writes": {"push_job"}, "push_scope": {"x"}}, {"merge_scope": {"y"}}):
        with pytest.raises(ConfigError):
            S.NexusSession(lin(), **kw)
    assert S.NexusSession(lin()).guard.strict


def test_strict_guard_is_get_only():
    api = "https://sentinel.unifo.in/api/nexus/v1"
    for m in ("GET", "HEAD", "OPTIONS"):
        assert WG.decide(m, f"{api}/emails/1", strict=True).allow
    for m, path in (("POST", "/emails/1/attachments/merged-preview"), ("POST", "/notifications/1/read"),
                    ("DELETE", "/emails/1"), ("POST", "/emails/1/merge"), ("PUT", "/emails/1"), ("PATCH", "/emails/1")):
        assert not WG.decide(m, api + path, allow=set(WG.COMMANDED_WRITES), strict=True).allow
    assert WG.decide("POST", "https://x.auth.ap-south-1.amazoncognito.com/oauth2/token", strict=True).allow
    assert WG.decide("POST", f"{api}/emails/1/attachments/merged-preview").allow     # normal sessions unchanged


def test_japan_uni_follows_india_lock(monkeypatch):
    monkeypatch.setattr(Config, "safety", property(lambda self: _FROZEN))
    j = Config(profile="uat", tenant="japan_uni")
    j.validate()
    assert j.settings["nexus"]["organisation_code"] == "UNI" and j.tenant_lock_problem() is None
    assert Config(profile="uat", tenant="japan").tenant_lock_problem()          # the LJP tenant stays locked
    locked = {"tenant_lock": {**_FROZEN["tenant_lock"], "allowed_tenants": ["dubai"]}}
    monkeypatch.setattr(Config, "safety", property(lambda self: locked))
    assert Config(profile="uat", tenant="japan_uni").tenant_lock_problem()     # India not allowed -> japan_uni not either
