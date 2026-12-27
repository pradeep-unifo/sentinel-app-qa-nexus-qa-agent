"""Read-only network guard (Phase 1, 08-Dec-2026).

CLAUDE.md: "Never call any API with POST, PUT, PATCH, or DELETE, except the login request. Data access must be GET only."
This module enforces that rule inside the browser, so a wrong click, a changed Nexus UI or a script mistake cannot write data:
every request the page makes passes `decide()` first, and anything that is not allowed is aborted before it leaves the machine.

Allowed:
* GET / HEAD / OPTIONS - reading.
* Sign-in and token refresh: requests outside the Nexus data API (`/api/nexus/`) whose host or path is an auth endpoint
  (the sign-in app owns /auth/logIn; tokens come from Cognito).
* POSTs that only READ, taken from the Nexus UI code (nexus-app api-middleware, tag v.uat.1.0.229): document preview URLs,
  port validation, carrier lookup, mapping preview, party XML preview.
* The pre-alert delete (`DELETE /api/nexus/v1/emails/{id}`, nexus-app `deleteJob`) - only when the session was opened with
  allow={"delete_job"}, which only the commanded delete (`./nx delete`) does.
* A Master / House push to CargoWise (`push_job`) and a party / branch pick (`map_party`) - only in a session the user commanded
  for that re-test (user, 08-Dec-2026); never on by default.

Everything else that is not a GET is blocked and recorded (method, path without query string, reason).
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlparse

log = logging.getLogger(__name__)

READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
NEXUS_API = "/api/nexus/"

# POST endpoints that only read (nexus-app api-middleware: fetchMergedPreviewUrl, fetchMergedPreview, validatePorts, resolveCarrier,
# previewFieldMapping, nativeOrgXmlPreview).
READ_ONLY_POSTS = tuple(re.compile(p) for p in (
    r"^/api/nexus/v1/emails/[^/]+/attachments/merged-preview(-url)?/?$",
    r"^/api/nexus/v1/ports/validate/?$",
    r"^/api/nexus/v1/carriers/resolve/?$",
    r"^/api/nexus/v1/integrations/mapping/preview/?$",
    r"^/api/nexus/v1/party-cache/native-org-xml-preview/?$",
))

# Writes a command may switch on explicitly: name -> (method, path pattern).
COMMANDED_WRITES = {
    "delete_job": ("DELETE", re.compile(r"^/api/nexus/v1/emails/[^/]+/?$")),     # nexus-app deleteJob
    # User, 08-Dec-2026 ("Narrow commanded push" for the Dubai PROD demo re-test of Sl 12 / 13). Only a script the user commands
    # opens a session with these; nexus-app tag v.prod.1.0.7, api-middleware/nexus/cargowise.ts pushConsol / pushHouse.
    "push_job": ("POST", re.compile(r"^/api/nexus/v1/shipments/[^/]+/(cargowise/push-consol|houses/\d+/cargowise/push-house)/?$")),
    # Same decision: the row's party / branch pick (shipments.ts persistPartySelection, branches.ts updateShipmentBranch).
    "map_party": ("PATCH", re.compile(r"^/api/nexus/v1/shipments/[^/]+/(party|branch)/?$")),
    # User, 09-Dec-2026 (Dubai UAT Sl 43: "You execute it" / "allow now" - set the IPA/310 Master Freight Payment, then push).
    # The viewer's Save (nexus-app changeset.ts applyChangeset). Only with pinned bodies: the exact request body seen blocked in a
    # dry pass and checked field by field.
    "edit_fields": ("POST", re.compile(r"^/api/nexus/v1/emails/[^/]+/apply-changeset/?$")),
    # User, 21-Dec-2026 ("Cover these re-test as part of Regression": India Tenant Sl 66, merge then demerge of the agent's own test jobs).
    # nexus-prealert-service v.uat.1.0.499 email.routes.ts POST /emails/{id}/merge (body childIds) and /emails/{id}/demerge.
    # Always scoped: every email id in the path AND in childIds must be in the session's merge_scope.
    "merge_mail": ("POST", re.compile(r"^/api/nexus/v1/emails/[^/]+/(merge|demerge)/?$")),
}
PINNED_BODY = frozenset({"edit_fields"})          # these writes also need the body's sha256 in the session's pinned set

_AUTH_HOST = re.compile(r"(^|\.)(cognito-idp\.[a-z0-9-]+\.amazonaws\.com|[a-z0-9-]*auth[a-z0-9-]*\.amazoncognito\.com)$", re.I)
_AUTH_PATH = re.compile(r"(^|/)(auth|oauth2|login|logIn|signin|token)(/|$)", re.I)


@dataclass(frozen=True)
class Decision:
    allow: bool
    reason: str


def body_sha(body: str | None) -> str:
    return hashlib.sha256((body or "").encode("utf-8")).hexdigest()


def decide(method: str, url: str, allow: frozenset[str] | set[str] = frozenset(), body: str | None = None,
           pinned: frozenset[str] | set[str] = frozenset(), push_scope: frozenset[str] | set[str] = frozenset(),
           merge_scope: frozenset[str] | set[str] = frozenset(), strict: bool = False) -> Decision:
    """Allow or block one request. Pure: no browser needed, so every rule is unit-tested.
    push_scope: when not empty, a push_job is allowed only for these shipment ids (LIN PROD push test, user 17-Dec-2026)."""
    m = (method or "").upper()
    if m in READ_METHODS:
        return Decision(True, "read")
    p = urlparse(url)
    path, host = p.path or "/", (p.hostname or "").lower()
    if strict:                                           # LIN PROD read-only (RULE 24-Dec-2026: "don't change or touch in PROD env"):
        if NEXUS_API not in path and (_AUTH_HOST.search(host) or _AUTH_PATH.search(path)):   # GET only + the sign-in request;
            return Decision(True, "sign-in")             # no read-only POST, no commanded write, whatever the session asked for
        return Decision(False, f"{m} blocked: strict read-only tenant (GET only)")
    if NEXUS_API in path:                                # the Nexus data API (also behind a path prefix): no sign-in exemption here
        path = path[path.index(NEXUS_API):]
        if m == "POST" and any(r.match(path) for r in READ_ONLY_POSTS):
            return Decision(True, "read-only POST")
        for name in allow:
            want_method, pattern = COMMANDED_WRITES.get(name, ("", None))
            if pattern is not None and m == want_method and pattern.match(path):
                if name in PINNED_BODY and body_sha(body) not in pinned:
                    return Decision(False, f"{name}: request body is not one of the pinned (checked) bodies")
                if name == "push_job" and push_scope:
                    sid = path.split("/")[5] if len(path.split("/")) > 5 else ""
                    if sid not in push_scope:
                        return Decision(False, f"push_job: shipment {sid or '-'} is not in this session's push scope")
                if name == "merge_mail":
                    eid = path.split("/")[5] if len(path.split("/")) > 5 else ""
                    try:
                        kids = [str(x) for x in ((__import__("json").loads(body or "{}") or {}).get("childIds") or [])]
                        target = (__import__("json").loads(body or "{}") or {}).get("targetEmailId")
                    except ValueError:
                        return Decision(False, "merge_mail: request body is not JSON")
                    ids = {eid, *kids} | ({str(target)} if target else set())
                    if not merge_scope or not ids <= set(merge_scope):
                        return Decision(False, f"merge_mail: {sorted(ids - set(merge_scope)) or 'ids'} not in this session's merge scope")
                return Decision(True, f"commanded: {name}")
        return Decision(False, f"{m} to the Nexus data API is not allowed (read-only rule)")
    if _AUTH_HOST.search(host) or _AUTH_PATH.search(path):
        return Decision(True, "sign-in")
    return Decision(False, f"{m} outside the Nexus data API is not allowed (read-only rule)")


@dataclass
class WriteGuard:
    """Installed on a Playwright BrowserContext; keeps the list of blocked requests for the run's log and report."""
    allow: frozenset[str] = frozenset()
    push_scope: frozenset[str] = frozenset()         # shipment ids a push_job may reach (empty = any; required on a view-only tenant)
    merge_scope: frozenset[str] = frozenset()        # email ids a merge_mail may touch (empty = none)
    pinned: frozenset[str] = frozenset()             # sha256 of request bodies a PINNED_BODY write may send
    strict: bool = False                             # GET only + sign-in (LIN PROD read-only, RULE 24-Dec-2026)
    blocked: list[dict] = field(default_factory=list)
    allowed_writes: list[dict] = field(default_factory=list)

    def install(self, context) -> None:
        if self.strict and self.allow:
            raise ValueError(f"strict read-only session: no commanded write may be allowed (asked: {sorted(self.allow)})")
        unknown = set(self.allow) - set(COMMANDED_WRITES)
        if unknown:
            raise ValueError(f"unknown commanded write(s): {sorted(unknown)}")
        context.route("**/*", self._handle)

    def _handle(self, route, request) -> None:
        try:
            body = request.post_data
        except Exception:
            body = None
        d = decide(request.method, request.url, self.allow, body, self.pinned, self.push_scope, self.merge_scope, self.strict)
        if d.allow:
            if d.reason.startswith("commanded"):
                self.allowed_writes.append(self._row(request, d))
                log.warning("write guard: ALLOWED %s %s (%s)", request.method, urlparse(request.url).path, d.reason)
            route.continue_()
            return
        self.blocked.append(self._row(request, d))
        log.warning("write guard: BLOCKED %s %s - %s", request.method, urlparse(request.url).path, d.reason)
        route.abort("blockedbyclient")

    @staticmethod
    def _row(request, d: Decision) -> dict:
        try:                                          # the request body, so a blocked save can be inspected before any write is allowed
            body = (request.post_data or "")[:200000]
        except Exception:
            body = ""
        return {"at": datetime.now().isoformat(timespec="seconds"), "method": request.method,
                "path": urlparse(request.url).path, "reason": d.reason, "body": body}
