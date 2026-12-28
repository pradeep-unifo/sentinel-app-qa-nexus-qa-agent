"""The simple re-test report of the daily run (user 27-Dec-2026: "a Simple detailed minimalisting user friendly Re-testing Report").

Input: runs/_daily/<date>/retest_results.json, written row by row during the re-test pass:
  [{"tab", "sl", "tenant", "issue", "verdict": RESOLVED|NOT RESOLVED|BLOCKED|PENDING, "expected", "actual", "evidence": [paths/links],
    "job", "needs": "exact step for the QA lead (PENDING) or the reason (BLOCKED)"}]
Output: retest_report.html + retest_report.md next to it. One summary line, one short table per tenant, a "Needs you" list. Nothing else."""
from __future__ import annotations

import html
import json
import os
from pathlib import Path

VERDICTS = ("RESOLVED", "NOT RESOLVED", "BLOCKED", "PENDING")
TENANT_OF_TAB = {"india tenant bug list": "India", "japan tenant bug list": "Japan", "lin_logisteed_prod_bug": "LIN PROD (on India UAT)",
                 "dubai_uat_tenant_bug tracker": "Dubai UAT", "dubai_logisteed_prod_bug": "Dubai PROD (on Dubai UAT)",
                 "dubai_unifo_prod_demo_bug": "Dubai PROD demo (on Dubai UAT)"}
COLOR = {"RESOLVED": "#15803d", "NOT RESOLVED": "#b91c1c", "BLOCKED": "#b45309", "PENDING": "#1d4ed8"}


def load(day_dir: Path) -> list[dict]:
    try:
        return json.loads((day_dir / "retest_results.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def summary(rows: list[dict]) -> str:
    c = {v: sum(1 for r in rows if (r.get("verdict") or "").upper() == v) for v in VERDICTS}
    return (f"Re-tested {len(rows)} rows: {c['RESOLVED']} resolved · {c['NOT RESOLVED']} not resolved · {c['BLOCKED']} blocked · "
            f"{c['PENDING']} pending (needs you)")


def tenant(r: dict) -> str:
    return r.get("tenant") or TENANT_OF_TAB.get(str(r.get("tab", "")).lower(), r.get("tab") or "Other")


def _saw(r: dict) -> str:
    e, a = (r.get("expected") or "").strip(), (r.get("actual") or "").strip()
    return f"Expected {e} · Actual {a}" if e or a else (r.get("note") or "")


def render_md(rows: list[dict], day: str) -> str:
    L = [f"# Re-test report {day}", "", summary(rows), ""]
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(tenant(r), []).append(r)
    for t, rs in groups.items():
        L += [f"## {t}", "", "| Sl | Issue | Verdict | What we saw | Evidence |", "|---|---|---|---|---|"]
        for r in rs:
            ev = ", ".join(Path(str(x)).name for x in (r.get("evidence") or [])[:3])
            L.append(f"| {r.get('sl')} | {str(r.get('issue', ''))[:90]} | **{r.get('verdict')}** | {_saw(r)[:160]} | {ev} |")
        L.append("")
    need = [r for r in rows if (r.get("verdict") or "").upper() in ("PENDING", "BLOCKED")]
    L += ["## Needs you", ""] + ([f"- {tenant(r)} Sl {r.get('sl')} ({r.get('verdict')}): {r.get('needs') or '-'}" for r in need] or ["- Nothing."])
    return "\n".join(L) + "\n"


def render_html(rows: list[dict], day: str, base: Path) -> str:
    from .run_package import _logo
    e = lambda x: html.escape(str(x if x is not None else ""))   # noqa: E731
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(tenant(r), []).append(r)
    body = [f"<p class='sum'>{e(summary(rows))}</p>"]
    for t, rs in groups.items():
        trs = []
        for r in rs:
            v = (r.get("verdict") or "").upper()
            links = " ".join(f"<a href='{e(x if str(x).startswith('http') else os.path.relpath(str(x), base))}'>{e(Path(str(x)).name[:28])}</a>"
                             for x in (r.get("evidence") or [])[:3])
            trs.append(f"<tr><td>{e(r.get('sl'))}</td><td>{e(str(r.get('issue', ''))[:110])}</td>"
                       f"<td><b style='color:{COLOR.get(v, '#333')}'>{e(v)}</b></td><td>{e(_saw(r)[:200])}</td><td>{links}</td></tr>")
        body.append(f"<h2>{e(t)}</h2><table><tr><th>Sl</th><th>Issue</th><th>Verdict</th><th>What we saw</th><th>Evidence</th></tr>"
                    + "".join(trs) + "</table>")
    need = [r for r in rows if (r.get("verdict") or "").upper() in ("PENDING", "BLOCKED")]
    body.append("<h2>Needs you</h2>" + ("<ul>" + "".join(f"<li><b>{e(tenant(r))} Sl {e(r.get('sl'))}</b> ({e(r.get('verdict'))}): "
                                                         f"{e(r.get('needs') or '-')}</li>" for r in need) + "</ul>" if need else "<p>Nothing.</p>"))
    css = ("body{margin:0;font-family:system-ui,Segoe UI,Arial,sans-serif;background:#f2fbf9;color:#0f2a2a}"
           "header{display:flex;gap:12px;align-items:center;padding:14px 20px;color:#fff;background:linear-gradient(120deg,#0f766e,#14b8a6)}"
           "header .logo{width:40px;height:40px;background:#fff;border-radius:9px;padding:4px}header .logo svg{width:100%;height:100%}"
           "main{padding:12px 20px;max-width:1100px}.sum{font-size:17px;font-weight:600;background:#fff;border:1px solid #cfe9e4;"
           "border-radius:10px;padding:10px 14px}h2{color:#0f766e;font-size:16px;margin:18px 0 6px}table{border-collapse:collapse;width:100%;"
           "background:#fff;font-size:13px}th,td{border-bottom:1px solid #cfe9e4;padding:6px;text-align:left;vertical-align:top}th{background:#ccfbf1}"
           "a{color:#0f766e}")
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>Re-test report {e(day)}</title><style>{css}</style></head><body>"
            f"<header><div class='logo'>{_logo()}</div><h1 style='margin:0;font-size:19px'>Re-test report – {e(day)}</h1></header>"
            f"<main>{''.join(body)}</main></body></html>")


def write(day_dir: Path) -> Path:
    rows = load(day_dir)
    day = day_dir.name
    (day_dir / "retest_report.md").write_text(render_md(rows, day), encoding="utf-8")
    p = day_dir / "retest_report.html"
    p.write_text(render_html(rows, day, day_dir), encoding="utf-8")
    return p
