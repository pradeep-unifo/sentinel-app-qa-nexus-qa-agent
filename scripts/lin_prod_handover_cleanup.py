"""LIN PROD client hand-over cleanup: delete every test job (all tabs) in one run, keep a register of what was deleted, prove the
list and the dashboard are empty afterwards.

  .venv/bin/python scripts/lin_prod_handover_cleanup.py              # INVENTORY only (read-only GETs): register CSV/MD + inventory hash
  .venv/bin/python scripts/lin_prod_handover_cleanup.py --execute    # delete exactly the inventoried jobs (needs the approval below)

Approval (user, before --execute): config/safety.yaml tenant_lock.delete_cases.lin_prod
    date: "<today>"   cases: [HANDOVER:<inventory hash>]
The hash covers the sorted job ids of today's inventory, so --execute deletes only the list that was shown and approved. A job that arrives
later is not touched (reported as 'new since inventory').

How a job is deleted: DELETE /api/nexus/v1/emails/{id} (the UI's Delete; server-side cascade removes the job, its follow-up jobs, shipments,
attachments, extractions and CW job-report rows; the raw .eml stays in S3; the audit log keeps one deletion record per job). The request is
sent from the logged-in page, so the write guard sees it; the session allows only 'delete_job', and the script itself only sends ids on the
approved list. Parents first; a follow-up already removed by its parent's cascade is recorded as 'removed with parent'.

Output: runs/lin_prod/<date>/handover_cleanup/
    deleted_jobs_register.csv / .md   one row per job: IPA, tab, subject, sender, received, mode, status, bills, CW job, bug-sheet refs, result
    inventory.json                     raw list rows (fields only, no documents)
    after_*.png, dashboard_after.json  proof of the empty list and dashboard
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nexus_agent.config import Config  # noqa: E402
from nexus_agent.nexus.session import NexusSession  # noqa: E402
from nexus_agent.nexus.uat import UatPages  # noqa: E402

TENANT = "lin_prod"
BUG_SHEET, BUG_TAB = "1hB7HAfvRMvMVPLBUIv-o5AYIeeMQ550qFGVaL2weiEI", "LIN_Logisteed_Prod_Bug"
IPA_RE = re.compile(r"IPA/\d+/\d{4}-\d{2}")


def g(d: dict, *keys, default=""):
    """First non-empty value among dotted keys."""
    for k in keys:
        cur = d
        for part in k.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur not in (None, "", [], {}):
            return cur
    return default


def tab_of(row: dict) -> str:
    rel, st = str(row.get("relevancy") or ""), str(row.get("status") or "")
    if row.get("groupCompany"):
        return "Group Companies"
    if row.get("parentEmailId"):
        return f"Others (follow-up of {row.get('parentDisplayId') or '-'})"
    if rel == "prealert":
        return "Pre-Alerts"
    return {"group_company": "Group Companies", "internal": "Internal"}.get(rel, f"Others ({rel or st or '-'})")


def bills(row: dict) -> str:
    out = []
    for k in ("masterDocumentNumber", "mawb", "mbl", "shipment.masterDocumentNumber"):
        v = g(row, k)
        if v:
            out.append(str(v))
    for h in (g(row, "houses", "shipment.houses", default=[]) or []):
        if isinstance(h, dict) and h.get("houseDocumentNumber"):
            out.append(str(h["houseDocumentNumber"]))
    return ", ".join(dict.fromkeys(out))


def ipa_num(row: dict) -> int:
    m = re.search(r"/(\d+)/", str(row.get("displayId") or ""))
    return int(m.group(1)) if m else 0


def inv_hash(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:12]


def bug_refs(cfg_uat: Config) -> dict[str, list[str]]:
    """IPA id -> ['Sl 11 (Resolved)', ...] from the LIN PROD bug tab (Job No. + Issue + Comments). Read-only."""
    from nexus_agent import bugs as B
    rows = B.sheets_service(cfg_uat).spreadsheets().values().get(spreadsheetId=BUG_SHEET, range=f"{BUG_TAB}!A2:P400").execute().get("values", [])
    refs: dict[str, list[str]] = {}
    for r in rows:
        r = r + [""] * 16
        if not r[0].strip():
            continue
        for ipa in set(IPA_RE.findall(" ".join((r[1], r[3], r[10])))):
            refs.setdefault(ipa, []).append(f"Sl {r[0]} ({r[7] or '-'} / re-test {r[8] or '-'})")
    return refs


class Api:
    """GETs via the browser context (read); DELETEs via fetch() inside the page, so the session's write guard decides on each one."""

    def __init__(self, sess: NexusSession, ui: UatPages):
        self.s, self.p, self.auth = sess, sess.page, {}
        self.p.on("request", self._grab)
        ui.open_list(); self.p.wait_for_timeout(5000)
        for _ in range(60):
            if self.auth:
                break
            self.p.wait_for_timeout(1000)
        if not self.auth:
            raise RuntimeError("no API authorization seen on the list page")
        self.base = self.auth["base"] + "/api/nexus/v1"

    def _grab(self, req):
        if "/api/nexus/" in req.url and "authorization" in req.headers and not self.auth:
            self.auth.update(h=req.headers["authorization"], base=req.url.split("/api/nexus/")[0])

    def get(self, path: str, timeout: int = 120000):
        r = self.s.context.request.get(self.base + path, headers={"authorization": self.auth["h"]}, timeout=timeout)
        if not r.ok:
            raise RuntimeError(f"GET {path} -> {r.status}")
        return r.json()

    def list_all(self) -> list[dict]:
        rows, seen, off = [], set(), 0
        while True:
            j = self.get(f"/emails?limit=100&offset={off}")
            items = j.get("data") or j.get("items") or j.get("emails") or []
            new = [x for x in items if x.get("_id") not in seen]
            for x in new:
                seen.add(x["_id"]); rows.append(x)
            total = g(j, "total", "pagination.total", "meta.total", default=None)
            if len(items) < 100 or not new or (total is not None and len(rows) >= int(total)):
                return rows
            off += 100

    def delete(self, eid: str) -> dict:
        res = self.p.evaluate("""async ([url, h]) => { try { const r = await fetch(url, {method: 'DELETE', headers: {authorization: h}});
            let b = null; try { b = await r.json(); } catch (e) {} return {status: r.status, body: b}; } catch (e) { return {status: 0, body: String(e)}; } }""",
                              [f"{self.base}/emails/{eid}", self.auth["h"]])
        return res


def shot_tabs(p, ui: UatPages, out: Path, prefix: str) -> dict:
    ui.open_list(); p.wait_for_timeout(6000)
    counts = dict(re.findall(r"(Pre-Alerts|Others|Group Companies|Internal) \((\d+)\)", p.locator("body").inner_text()))
    ui.screenshot(out / f"{prefix}_prealerts.png")
    for t in ("Others", "Group Companies", "Internal"):
        try:
            p.get_by_text(re.compile(rf"^{t}\s*\(\d+\)$")).first.click(timeout=120000); p.wait_for_timeout(6000)
            ui.screenshot(out / f"{prefix}_{t.lower().replace(' ', '_')}.png")
        except Exception as exc:
            counts[f"{t} screenshot"] = f"ERROR {str(exc)[:80]}"
    return counts


def write_register(out: Path, recs: list[dict], header: str) -> None:
    cols = ["ipa", "tab", "subject", "from", "received", "mode", "status", "erp_status", "bills", "cw_job", "bug_refs", "email_id", "parent_email_id", "result"]
    with open(out / "deleted_jobs_register.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(recs)
    lines = [header, "", "| # | IPA | Tab | Subject | From | Received | Mode | Bills | CW job | Bug refs | Result |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(recs, 1):
        lines.append("| " + " | ".join(str(x).replace("|", "/").replace("\n", " ") for x in (
            i, r["ipa"], r["tab"], r["subject"][:70], r["from"], r["received"], r["mode"], r["bills"][:60], r["cw_job"], r["bug_refs"], r["result"])) + " |")
    (out / "deleted_jobs_register.md").write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--execute", action="store_true", help="delete the approved inventory (default: inventory only)")
    a = ap.parse_args()
    cfg, cfg_uat = Config(profile="uat", tenant=TENANT), Config(profile="uat")
    out = cfg.runs_dir / date.today().isoformat() / "handover_cleanup"; out.mkdir(parents=True, exist_ok=True)
    inv_file = out / "inventory.json"

    if a.execute:
        if not inv_file.exists():
            print("Nothing deleted: run the inventory first (no --execute)."); return 2
        inv = json.loads(inv_file.read_text())
        want = f"HANDOVER:{inv['hash']}"
        if not cfg.delete_allowed([want]):
            print(f"Nothing deleted: config/safety.yaml tenant_lock.delete_cases.{TENANT} must have date \"{date.today().isoformat()}\" "
                  f"and cases [{want}] (the user's approval of this inventory).")
            return 2

    allow = frozenset({"delete_job"}) if a.execute else frozenset()
    with NexusSession(cfg, headless=False, allow_writes=allow) as s:
        p = s.page; p.set_default_timeout(120000); p.set_default_navigation_timeout(180000)
        s.ensure_logged_in(); ui = UatPages(p, cfg); p.set_viewport_size({"width": 1800, "height": 1050})
        api = Api(s, ui)
        rows = api.list_all()
        if not a.execute:
            refs = bug_refs(cfg_uat)
            recs = []
            for r in sorted(rows, key=ipa_num):
                ipa = str(r.get("displayId") or "")
                recs.append({"ipa": ipa, "tab": tab_of(r), "subject": str(r.get("subject") or ""), "from": str(g(r, "senderEmail", "senderName")),
                             "received": str(g(r, "receivedAt", "createdAt"))[:19], "mode": str(g(r, "shipmentMode")), "status": str(g(r, "status")),
                             "bills": "", "cw_job": "", "erp_status": str(g(r, "erpStatus")),
                             "bug_refs": "; ".join(refs.get(ipa, [])), "email_id": r["_id"], "parent_email_id": str(r.get("parentEmailId") or ""),
                             "result": "to delete"})
            for i, rec in enumerate(recs, 1):           # bills + CW job number from the job detail / its shipment (GET only)
                try:
                    d = api.get(f"/emails/{rec['email_id']}").get("data") or {}
                    rec["bills"] = ", ".join(dict.fromkeys(f"{a.get('docType') or '?'}:{a['documentNumber']}" for a in d.get("attachments") or []
                                                           if a.get("documentNumber")))
                    sid = d.get("shipmentId")
                    if sid:
                        sj = json.dumps(api.get(f"/shipments/{sid}"), default=str)
                        rec["cw_job"] = ", ".join(dict.fromkeys(re.findall(r"\b[A-Z]{2}LIN\d{7}\b", sj)))
                except Exception as exc:
                    rec["bills"] = rec["bills"] or f"(detail not read: {str(exc)[:60]})"
                if i % 20 == 0:
                    print(f"  details {i}/{len(recs)}", flush=True)
            h = inv_hash([r["email_id"] for r in recs])
            inv_file.write_text(json.dumps({"hash": h, "taken": datetime.now().isoformat(timespec="seconds"), "jobs": recs,
                                            "raw_keys": sorted(rows[0].keys()) if rows else []}, indent=1, default=str))
            write_register(out, recs, f"# LIN PROD hand-over cleanup - INVENTORY {datetime.now():%d-%b-%Y %H:%M} ({len(recs)} jobs, hash {h}) - nothing deleted yet")
            counts = shot_tabs(p, ui, out, "before")
            senders = {}
            for r in recs:
                senders[r["from"]] = senders.get(r["from"], 0) + 1
            tabs = {}
            for r in recs:
                tabs[r["tab"]] = tabs.get(r["tab"], 0) + 1
            print(json.dumps({"jobs": len(recs), "hash": h, "approval": f"HANDOVER:{h}", "ui_tab_counts": counts, "by_tab": tabs, "by_sender": senders,
                              "with_bug_refs": sum(1 for r in recs if r["bug_refs"]), "out": str(out)}, indent=1))
            return 0

        # ---- execute ----
        inv = json.loads(inv_file.read_text()); recs = inv["jobs"]; approved = {r["email_id"] for r in recs}
        live = {r["_id"] for r in rows}
        new_since = sorted(live - approved)
        order = [r for r in recs if not r["parent_email_id"]] + [r for r in recs if r["parent_email_id"]]
        log = open(out / "execute.log", "a")
        swept: dict[str, str] = {}                     # email id removed by another job's cascade -> 'deleted HH:MM:SS with IPA/x (cascade)'

        for r in order:
            if r["email_id"] not in approved:          # belt and braces: never send an id that is not on the approved list
                continue
            if r["email_id"] not in live:
                r["result"] = swept.get(r["email_id"], "already gone before execute"); continue
            res = api.delete(r["email_id"])
            st = res.get("status")
            body = res.get("body") if isinstance(res.get("body"), dict) else {}
            if st == 200:
                d = body.get("data") or {}
                r["result"] = f"deleted {datetime.now():%H:%M:%S} (cascade emails {len(d.get('emailIds') or [])}, shipments {len(d.get('shipmentIds') or [])})"
                for x in d.get("emailIds") or []:
                    live.discard(str(x))
                    if str(x) != r["email_id"]:
                        swept[str(x)] = f"deleted {datetime.now():%H:%M:%S} with {r['ipa']} (cascade)"
            elif st == 404:
                r["result"] = "removed with parent (cascade)"
            else:
                r["result"] = f"FAILED HTTP {st}: {str(res.get('body'))[:120]}"
            log.write(f"{datetime.now().isoformat(timespec='seconds')} {r['ipa']} {r['email_id']} {r['result']}\n"); log.flush()
            print(r["ipa"], r["result"], flush=True)
            time.sleep(1)
        left = api.list_all()
        left_ids = {x["_id"] for x in left}
        for r in recs:
            if r["email_id"] in left_ids and not r["result"].startswith("FAILED"):
                r["result"] += " - BUT STILL LISTED"
        dash = {}
        for path in ("/dashboard/stats?dateFrom=2020-01-01&dateTo=2030-12-31", "/dashboard/stats", "/dashboard/funnel?dateFrom=2020-01-01&dateTo=2030-12-31"):
            try:
                dash[path] = api.get(path)
            except Exception as exc:
                dash[path] = f"ERROR {exc}"
        (out / "dashboard_after.json").write_text(json.dumps(dash, indent=1, default=str))
        counts = shot_tabs(p, ui, out, "after")
        try:
            p.get_by_text("Dashboard", exact=True).first.click(); p.wait_for_timeout(10000); ui.screenshot(out / "after_dashboard.png")
        except Exception as exc:
            counts["dashboard screenshot"] = f"ERROR {str(exc)[:80]}"
        ok = sum(1 for r in recs if r["result"].startswith(("deleted", "removed with parent", "already gone")) and "STILL" not in r["result"])
        write_register(out, recs, f"# LIN PROD hand-over cleanup - DELETED {datetime.now():%d-%b-%Y %H:%M} ({ok}/{len(recs)} jobs, inventory hash {inv['hash']})\n\n"
                       f"Still listed after the run: {len(left)}; new since inventory (not touched): {', '.join(x.get('displayId', x['_id']) for x in left if x['_id'] in new_since) or 'none'}")
        print(json.dumps({"ok": ok, "total": len(recs), "still_listed": [x.get("displayId") for x in left], "ui_tab_counts_after": counts,
                          "blocked_writes": [(b["method"], b["path"]) for b in s.guard.blocked], "out": str(out)}, indent=1))
        return 0 if ok == len(recs) and not left else 1


if __name__ == "__main__":
    sys.exit(main())
