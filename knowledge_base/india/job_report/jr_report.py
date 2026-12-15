"""HTML execution report for jr_upload_check.py. Rewritten after EVERY run from output/run_history.json, so the page is always current.
Pure Python, no network. The page reloads itself every AUTO_REFRESH_SECONDS while it is open in a browser."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from html import escape as e
from pathlib import Path

AUTO_REFRESH_SECONDS = 30
MAX_HISTORY = 100          # runs kept in the history file
SHOWN_RUNS = 5             # runs listed in the page: the latest ones only

CSS = """
:root{--bg:#f5f6f8;--card:#fff;--ink:#1c2330;--muted:#5d6675;--line:#d9dde3;--ok:#1a7f4b;--ok-bg:#e3f4ea;--wait:#9a6700;--wait-bg:#fff3d1;
--info:#1f5fbf;--info-bg:#e4eefc;--bad:#b42318;--bad-bg:#fde8e6;--code:#eef0f4}
@media (prefers-color-scheme:dark){:root{--bg:#12161d;--card:#1b212b;--ink:#e6e9ef;--muted:#98a2b3;--line:#2d3644;--ok:#5fd18f;--ok-bg:#173325;
--wait:#f0c05a;--wait-bg:#3a2f12;--info:#7fb0ff;--info-bg:#1a2a45;--bad:#ff8a80;--bad-bg:#44201d;--code:#232b37}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1000px;margin:0 auto;padding:28px 16px 48px}header h1{font-size:24px;margin:0 0 4px}header p{margin:0;color:var(--muted)}
h2{font-size:17px;margin:0 0 12px}section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:18px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:18px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.tile .label{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em}.tile .value{font-size:20px;font-weight:650;margin:4px 0 2px}
.tile .note{color:var(--muted);font-size:13px}
.badge{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12.5px;font-weight:600;white-space:nowrap}
.ok{color:var(--ok);background:var(--ok-bg)}.wait{color:var(--wait);background:var(--wait-bg)}.info{color:var(--info);background:var(--info-bg)}.bad{color:var(--bad);background:var(--bad-bg)}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600}table.kv th{width:26%}tr:last-child td,tr:last-child th{border-bottom:0}
code{background:var(--code);border-radius:6px;font:13px/1.5 ui-monospace,Menlo,Consolas,monospace;padding:1px 6px;word-break:break-word}
.scroll{overflow-x:auto}ul,ol{margin:6px 0 0;padding-left:22px}li{margin:3px 0}.muted{color:var(--muted)}
img{max-width:100%;border:1px solid var(--line);border-radius:6px;margin-top:8px}
.callout{border-left:4px solid var(--wait);background:var(--wait-bg);padding:10px 14px;border-radius:0 8px 8px 0}
footer{color:var(--muted);font-size:12.5px;margin-top:24px}@media print{body{background:#fff}section,.tile{break-inside:avoid}}
"""

STATUS_CLASS = {"FOUND": "ok", "NOT FOUND": "wait", "ERROR": "bad", "SENT (NOT CHECKED)": "info", "CANCELLED": "info",
                "PASS": "ok", "FAIL": "bad", "REVIEW": "wait", "NOT VERIFIABLE": "info", "BLOCKED": "wait"}


def badge(status: str) -> str:
    return f'<span class="badge {STATUS_CLASS.get(status.upper(), "info")}">{e(status)}</span>'


def load_history(path: Path) -> list[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def add_run(path: Path, record: dict) -> list[dict]:
    """Appends one run record (newest last) and keeps the last MAX_HISTORY."""
    hist = load_history(path)
    hist.append(record)
    hist = hist[-MAX_HISTORY:]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(Path(path), json.dumps(hist, indent=2, default=str))
    return hist


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _row_cells(r: dict) -> str:
    return f"<td><code>{e(str(r.get('ipa', '')))}</code></td><td>{e(str(r.get('subject', '')))}</td><td>{e(str(r.get('sender', '')))}</td><td>{e(str(r.get('received_text', '')))}</td>"


def _rel(path: str, base: Path) -> str:
    try:
        return Path(path).resolve().relative_to(base.resolve()).as_posix()
    except (ValueError, OSError):
        return path


def _since(run: dict, rows: list[dict]) -> tuple[list[dict], int]:
    """Only the rows received at or after this run's mail (1 min tolerance): the latest upload(s). Returns (latest rows, how many older rows are hidden)."""
    try:
        floor = datetime.strptime(run.get("mail_time_ui", ""), "%d-%m-%Y %H:%M:%S").replace(second=0) - timedelta(seconds=60)
    except ValueError:
        return rows, 0                                  # no mail time (error or manual entry): nothing to compare, show all
    fresh = []
    for r in rows:
        try:
            if datetime.fromisoformat(str(r.get("received"))) >= floor:
                fresh.append(r)
        except ValueError:
            pass
    return fresh, len(rows) - len(fresh)


def _phase2(r: dict | None, report_dir: Path) -> str:
    """The Phase 2 section: the Job Number dropdown check of the latest Phase 2 run."""
    if not r:
        return ('<section><h2>Phase 2: Job Number dropdown (Master and House)</h2><div class="callout">Not run yet. After Phase 1 shows FOUND, run '
                '<code>jr_phase2.py</code>: it picks a random pre-alert job and reads the Job Number dropdown of its Master and House.</div></section>')
    pk = r.get("picked") or {}
    out = ['<section><h2>Phase 2: Job Number dropdown (Master and House)</h2><table class="kv">'
           f'<tr><th>Result</th><td>{badge(r.get("status", ""))} {e(r.get("reason", ""))}</td></tr>'
           f'<tr><th>Started</th><td>{e(r.get("started", ""))} ({e(str(r.get("seconds", "")))} s)</td></tr>'
           f'<tr><th>Pick rule</th><td>{e(r.get("pick_rule", "") or "random")}</td></tr>'
           f'<tr><th>Pre-alert picked (random)</th><td>{("<code>" + e(pk.get("ipa", "")) + "</code> " + e(pk.get("subject", "")) + " &middot; MOT " + e(pk.get("mot") or "not shown on the row")) if pk else "none"}</td></tr>'
           f'<tr><th>Uploaded Job Report</th><td>{e(r.get("file", ""))}</td></tr>'
           f'<tr><th>Job numbers expected (same MOT)</th><td>{e(" | ".join(r.get("expected_jobs") or []) or "none")}</td></tr>'
           f'<tr><th>Other-MOT job numbers (must not show)</th><td>{e(" | ".join(r.get("other_mot_jobs") or []) or "none")}</td></tr></table>']
    recs = r.get("records") or []
    if recs:
        out.append('<div class="scroll"><table style="margin-top:12px"><tr><th>Record</th><th>Result</th><th>Options in dropdown</th><th>Expected found</th><th>Missing</th><th>Other MOT shown</th><th>Job Number already on this row</th><th>Note</th></tr>')
        for x in recs:
            out.append(f'<tr><td>{e(x.get("kind", ""))}</td><td>{badge(x.get("verdict", ""))}</td><td>{e(str(x.get("options_count", 0)))}</td>'
                       f'<td>{e(", ".join(x.get("present") or []) or "none")}</td><td>{e(", ".join(x.get("missing") or []) or "none")}</td>'
                       f'<td>{e(", ".join(x.get("other_mot_seen") or []) or "none")}</td><td>{e(x.get("assigned_value", "") or "empty")}</td><td>{e(x.get("reason", ""))}</td></tr>')
        out.append('</table></div>')
    if r.get("screening"):
        out.append('<h3 style="margin:18px 0 6px;font-size:15px">Screening: which pre-alerts could be used</h3>'
                   '<p class="muted" style="margin:0 0 6px">A pre-alert is used only when it has a Master and a real House row and neither already holds a Job Number (a chosen or pushed job cannot be clicked, so its list cannot be viewed).</p>'
                   '<div class="scroll"><table><tr><th>Pre-alert</th><th>MOT</th><th>Master</th><th>House</th><th>Used?</th></tr>'
                   + "".join(f'<tr><td><code>{e(x.get("ipa", ""))}</code></td><td>{e(x.get("mot", ""))}</td><td>{e(x.get("master", ""))}</td><td>{e(x.get("house", ""))}</td>'
                             f'<td>{badge("PASS") if x.get("usable") else badge("NOT VERIFIABLE")} {"used" if x.get("usable") else "skipped"}</td></tr>' for x in r["screening"])
                   + '</table></div>')
    if r.get("skipped_assigned") and not r.get("screening"):
        out.append(f'<p class="muted" style="margin:10px 0 0">Skipped (a job already chosen on them, or no Master/House row): {e(", ".join(r["skipped_assigned"]))}</p>')
    mf = r.get("mot_filter")
    if mf:
        mp = mf.get("picked") or {}
        out.append('<h3 style="margin:18px 0 6px;font-size:15px">MOT filter check: another MOT must not list the Job Report\'s job</h3><table class="kv">'
                   f'<tr><th>Result</th><td>{badge(mf.get("status", ""))} {e(mf.get("reason", ""))}</td></tr>'
                   f'<tr><th>Pre-alert picked</th><td>{("<code>" + e(mp.get("ipa", "")) + "</code> " + e(mp.get("subject", "")) + " &middot; MOT " + e(mp.get("mot", ""))) if mp else "none"}</td></tr></table>')
        if mf.get("records"):
            out.append('<div class="scroll"><table style="margin-top:12px"><tr><th>Record</th><th>Result</th><th>Other-MOT job shown (must be none)</th><th>Note</th></tr>')
            for x in mf["records"]:
                out.append(f'<tr><td>{e(x.get("kind", ""))}</td><td>{badge(x.get("verdict", ""))}</td><td>{e(", ".join(x.get("other_mot_seen") or []) or "none")}</td><td>{e(x.get("reason", ""))}</td></tr>')
            out.append('</table></div>')
        for name in ("master_job_number_dropdown.png", "house_job_number_dropdown.png"):
            f = Path(r.get("evidence", "")) / "mot_filter" / name
            if f.exists():
                out.append(f'<p class="muted" style="margin:14px 0 0">MOT filter, {e(name.split("_")[0].title())} dropdown:</p><a href="{e(_rel(str(f), report_dir))}"><img alt="{e(name)}" src="{e(_rel(str(f), report_dir))}"></a>')
    ev = r.get("evidence")
    if ev:
        for name in ("master_job_number_dropdown.png", "house_job_number_dropdown.png"):
            f = Path(ev) / name
            if f.exists():
                out.append(f'<p class="muted" style="margin:14px 0 0">{e(name.split("_")[0].title())} Job Number dropdown:</p><a href="{e(_rel(str(f), report_dir))}"><img alt="{e(name)}" src="{e(_rel(str(f), report_dir))}"></a>')
        out.append(f'<p class="muted" style="margin-bottom:0">Evidence folder: <code>{e(_rel(ev, report_dir))}</code>. Read-only: no option was selected, nothing saved, pushed or approved.</p>')
    out.append('</section>')
    return "".join(out)


def _phase4(r: dict | None, report_dir: Path) -> str:
    """The Phase 4 section: pre-alert uploaded, job created, job numbers mapped to Master and House."""
    if not r:
        return ('<section><h2>Phase 4: pre-alert upload, job created, job number mapping</h2><div class="callout">Not run yet. After Phase 3 passes, run '
                '<code>run_phase4.sh</code>: it uploads the pre-alert PDF, checks the job is created and that the Job Report\'s job numbers sit on the Master and House.</div></section>')
    pa = r.get("prealert") or {}
    out = ['<section><h2>Phase 4: pre-alert upload, job created, job number mapping</h2><table class="kv">'
           f'<tr><th>Result</th><td>{badge(r.get("status", ""))} {e(r.get("reason", ""))}</td></tr>'
           f'<tr><th>Started</th><td>{e(r.get("started", ""))} ({e(str(r.get("seconds", "")))} s)</td></tr>'
           f'<tr><th>Document sent</th><td>{e(r.get("file", ""))}</td></tr>'
           f'<tr><th>Subject</th><td>{e(r.get("subject", ""))}</td></tr>'
           f'<tr><th>Gmail message ID / mail time</th><td><code>{e(r.get("message_id", "") or "n/a")}</code> &middot; {e(r.get("mail_time_ui", "") or "n/a")} (Nexus clock)</td></tr>'
           f'<tr><th>Pre-alert in Nexus</th><td>{("<code>" + e(pa.get("ipa", "")) + "</code> received " + e(pa.get("received", "")) + " &middot; MOT " + e(pa.get("mot", ""))) if pa else "not found"}</td></tr>'
           f'<tr><th>Looked before sending</th><td>{e("Pre-Alerts: " + (", ".join((r.get("preflight") or {}).get("pre_alerts", [])) or "none") + " | Others: " + (", ".join((r.get("preflight") or {}).get("others", [])) or "none")) if r.get("preflight") else "n/a"}</td></tr></table>']
    cr = r.get("created")
    if cr:
        out.append(f'<h3 style="margin:18px 0 6px;font-size:15px">Job created? {badge(cr.get("status", ""))}</h3><div class="scroll"><table><tr><th>Check</th><th>Result</th><th>Detail</th></tr>'
                   + "".join(f'<tr><td>{e(c["check"])}</td><td>{badge("PASS" if c["ok"] else "FAIL")}</td><td>{e(c.get("detail", ""))}</td></tr>' for c in cr.get("checks", [])) + '</table></div>')
    mp = r.get("mapping")
    if mp:
        out.append(f'<h3 style="margin:18px 0 6px;font-size:15px">Job numbers mapped to Master and House? {badge(mp.get("status", ""))}</h3>'
                   f'<p class="muted" style="margin:0 0 6px">{e(mp.get("reason", ""))}. Job Report row found by: {e(mp.get("matched_by", ""))}.</p>'
                   '<div class="scroll"><table><tr><th>Record</th><th>Bill No. in Nexus</th><th>Job Number shown in Nexus</th><th>Expected from the Job Report</th><th>Result</th></tr>'
                   + "".join(f'<tr><td>{e(o["kind"])}</td><td>{e(o.get("bill", ""))}</td><td>{e(o.get("shown", "") or "none")}</td><td>{e(o.get("expected", "") or "none")}</td>'
                             f'<td>{badge("PASS" if o["ok"] else "FAIL")} {e(o.get("note", ""))}</td></tr>' for o in mp.get("rows", [])) + '</table></div>')
        rr = mp.get("report_row") or {}
        if rr:
            out.append(f'<p class="muted" style="margin:8px 0 0">Job Report row used: Master {e(rr.get("master", ""))}, House {e(rr.get("house", ""))}, Consol ID {e(rr.get("master_job", ""))}, Shipment ID {e(rr.get("house_job", ""))}, MOT {e(rr.get("mot", ""))}.</p>')
    ev = r.get("evidence")
    if ev:
        for name, cap in (("prealert_expanded.png", "The pre-alert expanded: Shipment Details with the Job Number of Master and House"), ("prealerts_list.png", "The Pre-Alerts list")):
            f = Path(ev) / name
            if f.exists():
                out.append(f'<p class="muted" style="margin:14px 0 0">{e(cap)}:</p><a href="{e(_rel(str(f), report_dir))}"><img alt="{e(name)}" src="{e(_rel(str(f), report_dir))}"></a>')
        out.append(f'<p class="muted" style="margin-bottom:0">Evidence folder: <code>{e(_rel(ev, report_dir))}</code>. Read-only: nothing was selected, saved, pushed or approved.</p>')
    out.append('</section>')
    return "".join(out)


def _phase3(r: dict | None, report_dir: Path) -> str:
    """The Phase 3 section: fresh (unrelated) Consol ID / Shipment ID in a copy of the Job Report, re-uploaded and checked in the dropdown."""
    h = '<section><h2>Phase 3: fresh job numbers, re-upload, dropdown check</h2>'
    if not r:
        return (h + '<div class="callout">Not run yet. Run <code>run_phase3.sh</code>: it puts unrelated Consol IDs / Shipment IDs into a copy of the Job Report, '
                'deletes the earlier pre-alert of the document if one is there (only with <code>--delete-existing</code>), uploads the copy and checks the new jobs in the Job Number dropdown.</div></section>')
    out = [h + '<table class="kv">'
           f'<tr><th>Result</th><td>{badge(r.get("status", ""))} {e(r.get("reason", ""))}</td></tr>'
           f'<tr><th>Started</th><td>{e(r.get("started", ""))} ({e(str(r.get("seconds", "")))} s)</td></tr>'
           f'<tr><th>Fresh Job Report</th><td>{e(Path(r.get("fresh_file", "")).name or "n/a")}</td></tr>'
           f'<tr><th>Earlier pre-alert(s) of the document</th><td>{e(", ".join(r.get("existing", [])) or "none")}'
           f'{" &middot; deleted: " + e(", ".join(r.get("deleted", []))) if r.get("deleted") else ""}</td></tr>'
           f'<tr><th>Steps</th><td>{e(" | ".join(r.get("steps", [])) or "n/a")}</td></tr></table>']
    if r.get("id_map"):
        out.append('<div class="scroll"><table><tr><th>Kind</th><th>Old number</th><th>New (fresh) number</th></tr>'
                   + "".join(f'<tr><td>{e(k)}</td><td>{e(o)}</td><td>{e(n)}</td></tr>' for k, o, n in r["id_map"]) + '</table></div>')
    out.append('</section>')
    return "".join(out)


def _overview(r1, r2, r3, r4) -> str:
    """One strip with the latest result of each phase."""
    def tile(label, r, note):
        return (f'<div class="tile"><div class="label">{label}</div><div class="value">{badge(r["status"]) if r else badge("NOT RUN")}</div>'
                f'<div class="note">{e((r or {}).get("started", "") or note)}</div></div>')
    return ('<div class="tiles">' + tile("Step 1 &middot; Phase 1: Job Report in Others tab", r1, "not run") + tile("Step 2 &middot; Phase 2: job in Job Number dropdown", r2, "not run")
            + tile("Step 3 &middot; Phase 3: fresh job numbers re-uploaded", r3, "not run")
            + tile("Step 4 &middot; Phase 4: job created + job numbers mapped", r4, "not run") + '</div>')


def render(history: list[dict], report_dir: Path, generated: str) -> str:
    allruns = list(reversed(history))                  # newest first, both phases
    runs = [r for r in allruns if r.get("phase", 1) == 1]        # Phase 1 (upload + Others tab)
    runs2 = [r for r in allruns if r.get("phase", 1) == 2]       # Phase 2 (Job Number dropdown)
    runs3 = [r for r in allruns if r.get("phase", 1) == 3]       # Phase 3 (fresh job numbers, re-upload, dropdown)
    runs4 = [r for r in allruns if r.get("phase", 1) == 4]       # Phase 4 (pre-alert upload, job created, mapping)
    checked = [r for r in runs if r.get("status") in ("FOUND", "NOT FOUND")]
    last = runs[0] if runs else None
    ever_found = next((r for r in checked if r["status"] == "FOUND"), None)

    out = [f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
           f'<meta http-equiv="refresh" content="{AUTO_REFRESH_SECONDS}"><title>Job Report Upload: Execution Report</title><style>{CSS}</style></head><body><main>']
    out.append('<header><h1>Job Report Upload: Execution Report</h1>'
               f'<p>Nexus UAT &middot; India tenant &middot; updated {e(generated)} after the last run &middot; this page reloads itself every {AUTO_REFRESH_SECONDS} s</p></header>')

    out.append(_overview(runs[0] if runs else None, runs2[0] if runs2 else None, runs3[0] if runs3 else None, runs4[0] if runs4 else None))

    # tiles
    if last:
        n_found = sum(1 for r in checked if r["status"] == "FOUND")
        out.append('<div class="tiles">'
                   f'<div class="tile"><div class="label">Last run</div><div class="value">{badge(last.get("status", ""))}</div><div class="note">{e(last.get("started", ""))}</div></div>'
                   f'<div class="tile"><div class="label">Latest upload row</div><div class="value">{e((last.get("row") or {}).get("ipa") or "none")}</div>'
                   f'<div class="note">{e((last.get("row") or {}).get("received_text") or "not found in the Others tab")}</div></div>'
                   f'<div class="tile"><div class="label">Checks done</div><div class="value">{len(checked)}</div><div class="note">{n_found} found, {len(checked) - n_found} not found</div></div>'
                   f'<div class="tile"><div class="label">All runs recorded</div><div class="value">{len(history)}</div><div class="note">{sum(1 for r in history if r.get("status") == "ERROR")} ended in an error</div></div>'
                   '</div>')
    else:
        out.append('<section><div class="callout">No run has been recorded yet. Run <code>jr_upload_check.py</code> and this page fills in by itself.</div></section>')

    # latest run detail
    if last:
        row = last.get("row") or {}
        out.append('<section><h2>Phase 1: latest run in detail</h2><table class="kv">'
                   f'<tr><th>Result</th><td>{badge(last.get("status", ""))} {e(last.get("reason", ""))}</td></tr>'
                   f'<tr><th>Mode</th><td>{e(last.get("mode", ""))}</td></tr>'
                   f'<tr><th>Started / finished</th><td>{e(last.get("started", ""))} &rarr; {e(last.get("finished", ""))} ({e(str(last.get("seconds", "")))} s)</td></tr>'
                   f'<tr><th>Subject</th><td>{e(last.get("subject", ""))}</td></tr>'
                   f'<tr><th>File sent</th><td>{e(last.get("file", "") or "none (check only)")}</td></tr>'
                   f'<tr><th>Gmail message ID</th><td><code>{e(last.get("message_id", "") or "n/a")}</code></td></tr>'
                   f'<tr><th>Mail timestamp</th><td>{e(last.get("mail_time_ui", "") or "n/a")} (Nexus clock) &middot; {e(last.get("mail_time_utc", "") or "n/a")} UTC</td></tr>'
                   + (f'<tr><th>Matched row</th><td><code>{e(row.get("ipa", ""))}</code> from {e(row.get("sender", ""))}, received {e(row.get("received_text", ""))}</td></tr>' if row else "")
                   + '</table>')
        looks = last.get("looks") or []
        if looks:
            out.append('<h2 style="margin-top:16px">Looks at the Others tab</h2><div class="scroll"><table><tr><th>Look</th><th>Time</th><th>Matching rows</th><th>Result</th></tr>')
            for lk in looks:
                out.append(f'<tr><td>{e(str(lk.get("n", "")))}</td><td>{e(lk.get("at", ""))}</td><td>{len(lk.get("rows", []))}</td>'
                           f'<td>{badge("FOUND" if lk.get("found") else "NOT FOUND")} {e(lk.get("reason", ""))}</td></tr>')
            out.append('</table></div>')
            seen_rows, hidden = _since(last, looks[-1].get("rows", []))
            out.append('<h2 style="margin-top:16px">Latest upload in the Others tab</h2>')
            if seen_rows:
                out.append('<div class="scroll"><table><tr><th>ID</th><th>Subject</th><th>From</th><th>Received</th></tr>'
                           + "".join(f"<tr>{_row_cells(r)}</tr>" for r in seen_rows) + '</table></div>')
            else:
                out.append('<p class="muted" style="margin:0">No Job Report row at or after this mail was seen.</p>')
            if hidden:
                out.append(f'<p class="muted" style="margin:8px 0 0">{hidden} older Job Report row(s) from earlier mails are ignored and not shown.</p>')
            shot = looks[-1].get("screenshot")
            if shot:
                out.append(f'<p class="muted" style="margin:14px 0 0">Screenshot of the last look:</p><a href="{e(_rel(shot, report_dir))}"><img alt="Others tab" src="{e(_rel(shot, report_dir))}"></a>')
        if last.get("evidence"):
            out.append(f'<p class="muted" style="margin-bottom:0">Evidence folder: <code>{e(_rel(last["evidence"], report_dir))}</code></p>')
        out.append('</section>')

    out.append(_phase2(runs2[0] if runs2 else None, report_dir))
    out.append(_phase3(runs3[0] if runs3 else None, report_dir))
    out.append(_phase4(runs4[0] if runs4 else None, report_dir))

    # run history
    if allruns:
        out.append(f'<section><h2>Run history (latest {SHOWN_RUNS})</h2><div class="scroll"><table><tr><th>Phase</th><th>Started</th><th>Result</th><th>Mode</th><th>Message ID</th><th>Matched row</th><th>Note</th></tr>')
        for r in allruns[:SHOWN_RUNS]:
            out.append(f'<tr><td>{e(str(r.get("phase", 1)))}</td><td>{e(r.get("started", ""))}</td><td>{badge(r.get("status", ""))}</td><td>{e(r.get("mode", ""))}</td>'
                       f'<td><code>{e(r.get("message_id", "") or "n/a")}</code></td><td>{e((r.get("row") or {}).get("ipa", "") or (r.get("picked") or {}).get("ipa", "") or (r.get("prealert") or {}).get("ipa", "") or "")}</td><td>{e(r.get("reason", ""))}</td></tr>')
        out.append('</table></div></section>')

    # confirmed / unconfirmed
    out.append('<section><h2>What is confirmed</h2>')
    if ever_found:
        out.append(f'<p style="margin-top:0">{badge("FOUND")} A Job Report upload was seen in the <strong>Others</strong> tab as <code>{e(ever_found["row"]["ipa"])}</code>, '
                   f'received {e(ever_found["row"]["received_text"])}, not older than its mail ({e(ever_found.get("mail_time_ui", ""))} Nexus clock).</p>')
    else:
        out.append('<div class="callout">No upload has been seen in Nexus yet. Not confirmed: that the Job Report appears in the <strong>Others</strong> tab, that its Received '
                   'time is the mail time, that the Nexus list shows India time, and that the Email Subject filter works. The first FOUND result settles these.</div>')
    out.append('</section>')

    out.append('<section><h2>How a run works</h2><ol>'
               '<li>Send the xlsx by Gmail (subject must contain <strong>PreAlert AI Not Uploaded (Daily) Shipment Profile Report</strong>).</li>'
               '<li>Read the Gmail send time (the mail timestamp), converted to the Nexus clock.</li>'
               '<li>Wait 2 minutes.</li>'
               '<li>Open the Others tab (read-only), filter by Email Subject, read the matching rows.</li>'
               '<li>FOUND when the newest matching row is not older than the mail timestamp; older rows are earlier uploads and are never counted.</li>'
               '<li>Not found: look again every 60 s, 3 more times. Then this page and <code>result.json</code> are rewritten.</li></ol>'
               '<p class="muted" style="margin-bottom:0">Exit code 0 = FOUND, 1 = NOT FOUND, 2 = could not run (expired login, wrong organisation, Gmail problem, bad file).</p></section>')
    out.append('<footer>Written by <code>jr_report.py</code> at the end of every run of <code>jr_upload_check.py</code>. Data: <code>output/run_history.json</code>.</footer></main></body></html>')
    return "".join(out)


def write_report(history_file: Path, report_file: Path, record: dict | None, generated: str) -> list[dict]:
    """Adds this run (if any) to the history and rewrites the HTML page."""
    hist = add_run(history_file, record) if record else load_history(history_file)
    _atomic_write(Path(report_file), render(hist, Path(report_file).parent, generated))
    return hist
