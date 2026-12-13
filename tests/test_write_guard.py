"""Read-only network guard and tenant lock (Phase 1, 08-Dec-2026)."""
import pytest

from nexus_agent.config import Config, ConfigError
from nexus_agent.nexus import session as S
from nexus_agent.nexus.write_guard import WriteGuard, decide

BASE = "https://uat.sentinel.unifo.in"


# --- decide(): pure rules -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "get"])
def test_reads_are_always_allowed(method):
    assert decide(method, f"{BASE}/api/nexus/v1/emails/123").allow


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/nexus/v1/emails/123/reprocess"),
    ("PUT", "/api/nexus/v1/shipments/9"),
    ("PATCH", "/api/nexus/v1/emails/123"),
    ("DELETE", "/api/nexus/v1/emails/123"),            # delete without the command
    ("POST", "/api/nexus/v1/integrations/push"),
    ("POST", "/app/api/nexus/v1/emails/1/assign"),     # API mounted under a prefix is still the data API
])
def test_writes_to_the_data_api_are_blocked(method, path):
    d = decide(method, BASE + path)
    assert not d.allow and "read-only rule" in d.reason


@pytest.mark.parametrize("path", [
    "/api/nexus/v1/emails/abc/attachments/merged-preview",
    "/api/nexus/v1/emails/abc/attachments/merged-preview-url",
    "/api/nexus/v1/ports/validate",
    "/api/nexus/v1/carriers/resolve",
    "/api/nexus/v1/integrations/mapping/preview",
    "/api/nexus/v1/party-cache/native-org-xml-preview",
])
def test_known_read_only_posts_are_allowed(path):
    assert decide("POST", BASE + path).allow


def test_read_only_post_list_is_post_only():
    assert not decide("PUT", f"{BASE}/api/nexus/v1/ports/validate").allow


def test_sign_in_is_allowed_outside_the_data_api():
    assert decide("POST", "https://cognito-idp.ap-south-1.amazonaws.com/").allow
    assert decide("POST", "https://uat.sentinel.unifo.in/auth/logIn").allow
    assert decide("POST", "https://uat-auth.auth.ap-south-1.amazoncognito.com/oauth2/token").allow


def test_sign_in_path_does_not_exempt_the_data_api():
    assert not decide("POST", f"{BASE}/api/nexus/v1/login/emails/1").allow


def test_unknown_write_outside_the_api_is_blocked():
    assert not decide("POST", "https://example.com/collect").allow


def test_commanded_delete_is_allowed_only_when_named():
    url = f"{BASE}/api/nexus/v1/emails/123"
    assert decide("DELETE", url, frozenset({"delete_job"})).allow
    assert not decide("DELETE", f"{BASE}/api/nexus/v1/emails/123/attachments/1", frozenset({"delete_job"})).allow
    assert not decide("POST", url, frozenset({"delete_job"})).allow


# --- WriteGuard with a fake Playwright route ------------------------------------------------------------------------

class _Req:
    def __init__(self, method, url):
        self.method, self.url = method, url


class _Route:
    def __init__(self):
        self.result = None

    def continue_(self):
        self.result = "continued"

    def abort(self, code=None):
        self.result = f"aborted:{code}"


class _Ctx:
    def __init__(self):
        self.routes = []

    def route(self, pattern, handler):
        self.routes.append((pattern, handler))


def test_guard_installs_on_every_request_and_blocks_writes():
    g, ctx = WriteGuard(), _Ctx()
    g.install(ctx)
    assert ctx.routes and ctx.routes[0][0] == "**/*"
    handler = ctx.routes[0][1]
    ok, bad = _Route(), _Route()
    handler(ok, _Req("GET", f"{BASE}/api/nexus/v1/emails"))
    handler(bad, _Req("POST", f"{BASE}/api/nexus/v1/emails/1/reprocess"))
    assert ok.result == "continued" and bad.result.startswith("aborted")
    assert [b["path"] for b in g.blocked] == ["/api/nexus/v1/emails/1/reprocess"]


def test_guard_records_commanded_writes():
    g, ctx = WriteGuard(allow=frozenset({"delete_job"})), _Ctx()
    g.install(ctx)
    r = _Route()
    ctx.routes[0][1](r, _Req("DELETE", f"{BASE}/api/nexus/v1/emails/77"))
    assert r.result == "continued" and len(g.allowed_writes) == 1 and not g.blocked


def test_guard_rejects_unknown_allow_names():
    with pytest.raises(ValueError):
        WriteGuard(allow=frozenset({"push_xml"})).install(_Ctx())


# --- tenant lock ----------------------------------------------------------------------------------------------------

def _lock(monkeypatch, tenants):
    monkeypatch.setattr(Config, "safety", property(lambda self: {"tenant_lock": {"allowed_tenants": tenants}}))


def test_safety_file_locks_to_india():
    assert Config(profile="uat", tenant="india").tenant_lock_problem() is None
    for t in ("dubai", "dubai_prod", "japan"):
        assert "is locked" in Config(profile="uat", tenant=t).tenant_lock_problem()
    assert Config(profile="uat", tenant="india").write_guard_enabled


def test_empty_lock_allows_every_tenant(monkeypatch):
    _lock(monkeypatch, [])
    assert Config(profile="uat", tenant="japan").tenant_lock_problem() is None


def test_session_on_a_locked_tenant_never_opens_a_browser(monkeypatch):
    _lock(monkeypatch, ["india"])
    started = []
    monkeypatch.setattr(S, "sync_playwright", lambda: started.append(1))
    with pytest.raises(ConfigError, match="is locked"):
        with S.NexusSession(Config(profile="uat", tenant="dubai")):
            pass
    assert started == []


def test_sender_on_a_locked_tenant_sends_nothing(monkeypatch):
    _lock(monkeypatch, ["india"])
    from nexus_agent.local_sender import LocalSender

    class _Users:
        def messages(self):
            raise AssertionError("an email was about to be sent to a locked tenant")

    sender = LocalSender.__new__(LocalSender)
    sender.cfg = Config(profile="uat", tenant="japan")
    with pytest.raises(ConfigError, match="Nothing was sent"):
        sender._send_once(_Users(), _msg(), "subject")


def _msg():
    from email.message import EmailMessage
    m = EmailMessage()
    m["Subject"] = "x"
    m.set_content("x")
    return m


def test_commanded_push_and_mapping_are_narrow():
    sid = f"{BASE}/api/nexus/v1/shipments/abc123"
    push = frozenset({"push_job"}); mp = frozenset({"map_party"})
    assert decide("POST", f"{sid}/cargowise/push-consol", push).allow
    assert decide("POST", f"{sid}/houses/0/cargowise/push-house", push).allow
    assert not decide("POST", f"{sid}/cargowise/push-consol").allow                      # off by default
    assert not decide("POST", f"{BASE}/api/nexus/v1/attachments/9/cargowise/push-document", push).allow
    assert not decide("POST", f"{sid}/manifest-houses/cargowise/push", push).allow
    assert not decide("PATCH", f"{sid}/party", push).allow
    assert decide("PATCH", f"{sid}/party", mp).allow
    assert decide("PATCH", f"{sid}/branch", mp).allow
    assert not decide("PATCH", f"{sid}", mp).allow
    assert not decide("PATCH", f"{sid}/manifest-houses/party", mp).allow
    assert not decide("POST", f"{sid}/cargowise/push-consol", mp).allow
    assert not decide("DELETE", f"{BASE}/api/nexus/v1/emails/1", push | mp).allow


# --- edit_fields: body-pinned save (user, 09-Dec-2026, Dubai UAT Sl 43) -------------------------------------------------
from nexus_agent.nexus.write_guard import body_sha as _sha

_CS = "https://api.uat.nexus.sentinel.unifo.in/api/nexus/v1/emails/6b18f07b9ce473fe83951fa3/apply-changeset"


def test_edit_fields_blocked_without_allow():
    assert not decide("POST", _CS, body='{"fieldEdits":[]}').allow


def test_edit_fields_blocked_when_body_not_pinned():
    assert not decide("POST", _CS, {"edit_fields"}, body='{"fieldEdits":[1]}', pinned={_sha('{"fieldEdits":[2]}')}).allow


def test_edit_fields_blocked_without_any_pin():
    assert not decide("POST", _CS, {"edit_fields"}, body='{"fieldEdits":[1]}').allow


def test_edit_fields_allowed_only_for_pinned_body():
    b = '{"fieldEdits":[1]}'
    assert decide("POST", _CS, {"edit_fields"}, body=b, pinned={_sha(b)}).allow


def test_edit_fields_does_not_open_other_writes():
    b = '{"x":1}'
    assert not decide("DELETE", "https://h/api/nexus/v1/emails/abc", {"edit_fields"}, body=b, pinned={_sha(b)}).allow
    assert not decide("POST", "https://h/api/nexus/v1/emails/abc/apply-classification", {"edit_fields"}, body=b, pinned={_sha(b)}).allow
