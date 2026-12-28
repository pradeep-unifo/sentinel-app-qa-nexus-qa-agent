"""Consolidated daily QA report (daily morning E2E plan, 24-Dec-2026): one page with one section per environment.

  India - UNI UAT        fixed-bug re-tests + India regression        (tenant india,      runs IND-)
  Japan - UNI UAT        fixed-bug re-tests + Japan regression        (profile japan_uni, runs JUN-)  never mixed with India
  Dubai - Dubai UAT      re-tests of Dubai PROD + UAT rows + regression (tenant dubai,     runs DXB-)
  LIN PROD               Nexus-only Auto-forwarding, read-only: document vs UI vs GET API vs Nanonets (when the HITL button is there)

Offline: reads the day's run data (runs/.../<date>/<RUN>/data.json), the re-test results the daily run writes
(runs/_daily/<date>/retests_<section>.json) and the LIN results (runs/_daily/<date>/lin_autoforward.json), plus each tenant's bug
store. Nothing in Nexus is opened. Style: teal + the Nexus logo, self-contained HTML.

Per section: re-tests (Resolved / Reopened = Not Resolved / Blocked / Pending), scenarios (Passed / Failed / Review / Blocked / Error),
regression completion %, new bug candidates with root-cause class, high-priority items, evidence links, pending developer actions.
LIN PROD also: counts per root-cause class."""
from __future__ import annotations

import glob
import html
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

SECTIONS = [
    {"key": "india", "title": "India – UNI UAT", "scope": "Fixed-bug re-testing + India regression", "tenant": "india"},
    {"key": "japan_uni", "title": "Japan – UNI UAT", "scope": "Fixed-bug re-testing + Japan regression", "tenant": "japan_uni"},
    {"key": "dubai", "title": "Dubai – Dubai UAT (LAE)", "scope": "Dubai PROD + UAT bug re-tests + Dubai regression", "tenant": "dubai"},
    {"key": "lin_prod", "title": "LIN PROD – Auto-forwarding", "scope": "Nexus-only validation, read-only (UI + GET API + Nanonets)",
     "tenant": "lin_prod"},
]
CLASSES = ("Nanonets extraction issue", "Development logic issue", "Business-rule / configuration issue", "Mapping issue",
           "Review required")
HIGH_FIELD = re.compile(r"bill no|house number|master number|air waybill number|bill of lading number|consignee id|shipper id|"
                        r"document type|mapping|classified|parent", re.I)


def root_class(text: str, document: str = "", field: str = "") -> str:
    """Root-cause class from a finding's note / owner wording (the five classes of the spec)."""
    t = f"{text} {document} {field}".lower()
    if "mapping" in t or "classified" in t or "document type" in t or "unmatched" in t or "unresolved" in t:
        return "Mapping issue"
    if "technical team" in t or "nanonets issue" in t:
        return "Nanonets extraction issue"
    if "development team" in t or "nexus issue" in t or "nexus dropped" in t:
        return "Development logic issue"
    if "party master" in t or "business rule" in t or "configuration" in t or "rule" in t:
        return "Business-rule / configuration issue"
    return "Review required"


def _runs_dir(cfg_root: Path, tenant: str) -> Path:
    return cfg_root / "runs" if tenant == "india" else cfg_root / "runs" / tenant


def _state_db(cfg_root: Path, tenant: str) -> Path:
    return cfg_root / "state" / ("agent.db" if tenant == "india" else f"{tenant}/agent.db")


def regression(cfg_root: Path, tenant: str, day: str) -> dict:
    """Latest result per case over the day's runs of this tenant."""
    latest: dict[str, dict] = {}
    runs = []
    for f in sorted(glob.glob(str(_runs_dir(cfg_root, tenant) / day / "*-*-*" / "data.json"))):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (d.get("run") or {}).get("tenant") != tenant:
            continue
        runs.append({"id": d["run"]["run_id"], "report": str(Path(f).parent / "report" / "index.html")})
        for s in d.get("scenarios") or []:
            k = s["case_id"]
            if k not in latest or (s.get("ended") or "") >= (latest[k].get("ended") or ""):
                latest[k] = s | {"_run": d["run"]["run_id"]}
    c = {"Passed": 0, "Failed": 0, "Review": 0, "Blocked": 0, "Error": 0}
    for s in latest.values():
        st = s.get("status", "")
        c["Passed" if st == "PASSED" else "Failed" if st == "FAILED" else "Blocked" if st in ("BLOCKED", "SKIPPED") else "Error"] += 1
        if st == "PASSED" and (s.get("needs_a_look") or 0):
            c["Review"] += 1
    executed = c["Passed"] + c["Failed"]
    return {"cases": latest, "counts": c, "runs": runs,
            "completion": round(100 * executed / len(latest), 1) if latest else 0.0}


def retests(cfg_root: Path, key: str, day: str) -> list[dict]:
    """The section's re-test results (runs/_daily/<date>/retest_results.json, written during the re-test pass); before the pass,
    the waiting rows of the morning brief (retests_<section>.json, verdict PENDING)."""
    from .retest_list import SECTION_OF
    d = cfg_root / "runs" / "_daily" / day
    try:
        res = json.loads((d / "retest_results.json").read_text(encoding="utf-8"))
        return [r for r in res if SECTION_OF.get(str(r.get("tab", "")).lower()) == key]
    except (OSError, ValueError):
        pass
    try:
        return json.loads((d / f"retests_{key}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def new_bugs(cfg_root: Path, tenant: str, day: str) -> list[dict]:
    db = _state_db(cfg_root, tenant)
    if not db.exists():
        return []
    con = sqlite3.connect(db)
    try:
        rows = con.execute("SELECT case_id, document, field, status, data FROM bugs WHERE found_at LIKE ? AND status != 'NOT_A_BUG'",
                           (f"{day}%",)).fetchall()
    finally:
        con.close()
    out = []
    for case_id, document, field, status, data in rows:
        d = json.loads(data or "{}")
        note = d.get("note") or ""
        out.append({"case": case_id, "ipa": d.get("ipa", ""), "document": document, "field": field, "status": status,
                    "expected": d.get("expected", ""), "shown": d.get("shown", ""), "class": root_class(note, document, field),
                    "high": bool(HIGH_FIELD.search(f"{field} {note}")) or not (d.get("shown") or "").strip(),
                    "evidence": d.get("evidence") or ""})
    return out


def lin_results(cfg_root: Path, day: str) -> dict:
    f = cfg_root / "runs" / "_daily" / day / "lin_autoforward.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    findings = d.get("findings") or []
    by = {c: 0 for c in CLASSES}
    for x in findings:
        x["class"] = x.get("class") or root_class(x.get("note", ""), x.get("document", ""), x.get("field", ""))
        by[x["class"]] = by.get(x["class"], 0) + 1
    return {"jobs": d.get("jobs", {}), "findings": findings, "by_class": by, "guard": d.get("guard", {})}


def cleared(cfg_root: Path, day: str) -> list[dict]:
    """Pre-alerts of other senders deleted under the UAT sample rule today (runs/<tenant>/<date>/_cleared_samples.csv)."""
    import csv
    rows = []
    for f in sorted(glob.glob(str(cfg_root / "runs" / day / "_cleared_samples.csv")) + glob.glob(str(cfg_root / "runs" / "*" / day / "_cleared_samples.csv"))):
        with open(f, encoding="utf-8") as fh:
            rows += [r for r in csv.DictReader(fh) if r.get("dry_run") in ("False", "false", "0", "")]
    return rows


def build(cfg_root: Path, day: str | None = None) -> dict:
    day = day or datetime.now().strftime("%Y-%m-%d")
    out = {"day": day, "generated_at": datetime.now().isoformat(timespec="seconds"), "sections": [], "cleared": cleared(cfg_root, day)}
    for sec in SECTIONS:
        s = dict(sec)
        if sec["key"] == "lin_prod":
            s["lin"] = lin_results(cfg_root, day)
        else:
            s["regression"] = regression(cfg_root, sec["tenant"], day)
            s["retests"] = retests(cfg_root, sec["key"], day)
            s["bugs"] = new_bugs(cfg_root, sec["tenant"], day)
        out["sections"].append(s)
    return out


# ------------------------------------------------------------------ HTML
def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def _tiles(pairs) -> str:
    return '<div class="tiles">' + "".join(f'<div class="tile"><b>{_e(v)}</b><span>{_e(k)}</span></div>' for k, v in pairs) + "</div>"


def _retest_block(rows: list[dict]) -> str:
    if not rows:
        return "<p class='muted'>No re-test results recorded for today.</p>"
    cnt = {k: sum(1 for r in rows if (r.get("verdict") or "").upper() == k) for k in ("RESOLVED", "NOT RESOLVED", "BLOCKED", "PENDING")}
    t = _tiles([("Re-tests", len(rows)), ("Resolved", cnt["RESOLVED"]), ("Reopened (not resolved)", cnt["NOT RESOLVED"]),
                ("Blocked", cnt["BLOCKED"]), ("Pending", cnt["PENDING"])])
    body = "".join(f"<tr><td>{_e(r.get('tab'))}</td><td>{_e(r.get('sl'))}</td><td><b>{_e(r.get('verdict'))}</b></td>"
                   f"<td>{_e(r.get('ipa'))}</td><td>{_e(r.get('note'))}</td></tr>" for r in rows)
    return t + f"<table><tr><th>Tab</th><th>Sl</th><th>Verdict</th><th>Job</th><th>Expected vs actual</th></tr>{body}</table>"


def _section(s: dict, base: Path) -> str:
    h = [f"<section><h2>{_e(s['title'])}</h2><p class='muted'>{_e(s['scope'])}</p>"]
    if s["key"] == "lin_prod":
        lin = s.get("lin") or {}
        if not lin:
            return h[0] + "<p class='muted'>Not run today.</p></section>"
        j = lin.get("jobs", {})
        h.append(_tiles([("Jobs in scope", j.get("scope", "-")), ("Checked", j.get("checked", "-")),
                         ("Carried over (not stable)", j.get("carried", "-")), ("Findings", len(lin["findings"]))]))
        h.append(_tiles([(k, v) for k, v in lin["by_class"].items()]))
        g = lin.get("guard") or {}
        h.append(f"<p class='muted'>Read-only check: GET requests {_e(g.get('get', '-'))}, blocked non-GET {_e(g.get('blocked', '-'))}, "
                 f"writes 0. No data was modified in Nexus.</p>")
        rows = "".join(f"<tr><td>{_e(x.get('ipa'))}</td><td>{_e(x.get('document'))}</td><td>{_e(x.get('field'))}</td>"
                       f"<td>{_e(x.get('doc_value'))}</td><td>{_e(x.get('ui'))}</td><td>{_e(x.get('api'))}</td>"
                       f"<td>{_e(x.get('nanonets', 'not available'))}</td><td>{_e(x['class'])}</td></tr>" for x in lin["findings"][:300])
        h.append("<table><tr><th>Job</th><th>Doc</th><th>Field</th><th>Document</th><th>Nexus UI</th><th>GET API</th><th>Nanonets</th>"
                 f"<th>Root cause</th></tr>{rows}</table></section>")
        return "".join(h)
    reg, bugs = s["regression"], s["bugs"]
    h.append("<h3>Fixed-bug re-tests</h3>" + _retest_block(s["retests"]))
    c = reg["counts"]
    h.append("<h3>Regression</h3>")
    if not reg["cases"]:
        h.append("<p class='muted'>No regression run today.</p>")
    else:
        h.append(_tiles([("Scenarios", len(reg["cases"])), ("Passed", c["Passed"]), ("Failed", c["Failed"]), ("Review", c["Review"]),
                         ("Blocked", c["Blocked"]), ("Error", c["Error"]), ("Completion", f"{reg['completion']}%")]))
        rows = "".join(f"<tr><td>{_e(k)}</td><td>{_e(v.get('module'))}</td><td><b>{_e(v.get('status'))}</b></td>"
                       f"<td>{_e(v.get('failure_reason') or '')[:220]}</td><td>{_e(v.get('_run'))}</td></tr>"
                       for k, v in sorted(reg["cases"].items()))
        h.append(f"<table><tr><th>Case</th><th>Type</th><th>Result</th><th>Reason</th><th>Run</th></tr>{rows}</table>")
        import os
        h.append("<p>Run reports: " + ", ".join(f"<a href='{_e(os.path.relpath(r['report'], base))}'>{_e(r['id'])}</a>"
                                               for r in reg["runs"]) + "</p>")
    high = [b for b in bugs if b["high"]]
    h.append(f"<h3>New bug candidates ({len(bugs)}; high priority {len(high)})</h3>")
    if bugs:
        by = {k: sum(1 for b in bugs if b["class"] == k) for k in CLASSES}
        h.append(_tiles([(k, v) for k, v in by.items()]))
        rows = "".join(f"<tr class='{'hi' if b['high'] else ''}'><td>{_e(b['case'])}</td><td>{_e(b['ipa'])}</td><td>{_e(b['document'])}</td>"
                       f"<td>{_e(b['field'])}</td><td>{_e(b['expected'])[:80]}</td><td>{_e(b['shown'])[:80]}</td><td>{_e(b['class'])}</td>"
                       f"<td>{_e(b['status'])}</td></tr>" for b in bugs)
        h.append("<table><tr><th>Case</th><th>Job</th><th>Doc</th><th>Field</th><th>Document</th><th>Nexus</th><th>Root cause</th>"
                 f"<th>Status</th></tr>{rows}</table>")
        h.append("<p class='muted'>PENDING = waiting for the QA lead's yes before it is logged. High priority = bill / party-ID / "
                 "mapping fields or a value Nexus left blank (estimated).</p>")
    else:
        h.append("<p class='muted'>None.</p>")
    pend = [r for r in s["retests"] if (r.get("verdict") or "").upper() == "NOT RESOLVED"]
    h.append(f"<h3>Pending developer actions ({len(pend)})</h3>" + ("<ul>" + "".join(
        f"<li>{_e(r.get('tab'))} Sl {_e(r.get('sl'))}: {_e(r.get('note'))}</li>" for r in pend) + "</ul>" if pend else "<p class='muted'>None from today's re-tests.</p>"))
    return "".join(h) + "</section>"


CSS = """:root{--teal:#0f766e;--teal2:#14b8a6;--mint:#ccfbf1;--line:#cfe9e4;--bg:#f2fbf9;--ink:#0f2a2a;--sub:#4b6464}
body{margin:0;font-family:system-ui,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--ink)}
header{display:flex;gap:14px;align-items:center;padding:16px 20px;color:#fff;background:linear-gradient(120deg,var(--teal),var(--teal2) 70%,#5eead4)}
header .logo{width:46px;height:46px;background:#fff;border-radius:10px;padding:5px}header .logo svg{width:100%;height:100%}
main{padding:14px 20px;max-width:1300px}section{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:14px 0}
h2{color:var(--teal);margin:4px 0}h3{margin:14px 0 6px;font-size:14px}.muted{color:var(--sub);font-size:13px}
.tiles{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0}.tile{border:1px solid var(--line);border-top:4px solid var(--teal2);border-radius:10px;padding:8px 12px;min-width:110px}
.tile b{display:block;font-size:20px}.tile span{font-size:12px;color:var(--sub)}
table{border-collapse:collapse;width:100%;font-size:12.5px;margin:6px 0}th,td{border-bottom:1px solid var(--line);padding:5px 6px;text-align:left;vertical-align:top}
th{background:var(--mint)}tr.hi td{background:#fff4e5}a{color:var(--teal)}"""


def render(data: dict, base: Path) -> str:
    from .run_package import _logo
    secs = "".join(_section(s, base) for s in data["sections"])
    cl = data.get("cleared") or []
    secs += ("<section><h2>Pre-alerts deleted under the UAT sample rule (other senders)</h2>" + (
        "<table><tr><th>Tenant</th><th>Case</th><th>Job</th><th>From</th><th>Received</th><th>Result</th></tr>" + "".join(
            f"<tr><td>{_e(r.get('tenant'))}</td><td>{_e(r.get('case'))}</td><td>{_e(r.get('ipa'))}</td><td>{_e(r.get('from'))}</td>"
            f"<td>{_e(r.get('received'))}</td><td>{_e(r.get('result'))}</td></tr>" for r in cl) + "</table>" if cl else
        "<p class='muted'>None today.</p>") + "</section>")
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>Daily QA report {_e(data['day'])}</title><style>{CSS}</style></head>"
            f"<body><header><div class='logo'>{_logo()}</div><div><h1 style='margin:0;font-size:20px'>Daily QA report – {_e(data['day'])}</h1>"
            f"<div>India · Japan (UNI) · Dubai UAT · LIN PROD Auto-forwarding — generated {_e(data['generated_at'])}</div></div></header>"
            f"<main>{secs}<p class='muted'>India and Japan run on the same UNI UAT org and are tracked separately. "
            f"OCR uncertainty is REVIEW; blocked or incomplete scenarios are never PASS.</p></main></body></html>")


def write(cfg_root: Path, day: str | None = None) -> Path:
    data = build(cfg_root, day)
    out = cfg_root / "runs" / "_daily" / data["day"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "daily_report.json").write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    p = out / "daily_report.html"
    p.write_text(render(data, out), encoding="utf-8")
    return p
