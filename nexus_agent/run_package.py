"""The run's HTML report (stage 2 of the reporting redesign): report/index.html next to data.json, written once by execution.finalise().

Summary first (outcome banner, counts, pass rate with its basis), then the scenarios grouped by module with status filters and search;
a scenario opens its steps (expected / actual / reason / evidence). Self-contained: inline CSS + JS + the Nexus logo, no CDN, no server.
Evidence links are relative paths from the report folder to the files in the tenant's run folders; a missing file says so instead of
showing a broken link. Style: teal with mild teal-green (user, 27 Nov 2026).
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BANNER = {
    "PASSED": ("ok", "All scenarios passed"),
    "FAILED": ("bad", "Failures found: the failed scenarios are listed first"),
    "BLOCKED": ("muted", "Nothing could be checked: the scenarios are blocked"),
    "INTERRUPTED": ("warn", "Run interrupted: the results below were collected before it stopped"),
    "AUTOMATION ERROR": ("warn", "No business failures; some checks could not run because of an automation error (see ERROR)"),
    "NO SCENARIOS EXECUTED": ("muted", "No scenarios were executed in this run"),
}


def _logo() -> str:
    try:
        return (ROOT / "assets" / "nexus_logo.svg").read_text(encoding="utf-8").replace('style="width: 100%; height: 100%;"', "")
    except Exception:
        return ""


def _link(path: str, report_dir: Path) -> dict:
    p = Path(path)
    p = p if p.is_absolute() else ROOT / p
    return {"name": p.name or str(p), "href": os.path.relpath(p, report_dir), "ok": p.exists()}


def render(run, data: dict) -> str:
    report_dir = run.dir / "report"
    day_dir = run.dir.parent
    for s in data["scenarios"]:
        for st in s["steps"]:
            st["links"] = [_link(e, report_dir) for e in st.get("evidence") or []]
        folder = day_dir / s["case_id"]
        s["folder"] = {"href": os.path.relpath(folder, report_dir), "ok": folder.is_dir()}
    m = run.manifest()
    payload = json.dumps({"data": data, "manifest": {k: m.get(k) for k in ("state", "finalised_at", "started_at", "report_error")}},
                         ensure_ascii=False).replace("</", "<\\/")
    title = f"Run {data['run'].get('run_id', '')}"
    return TEMPLATE.replace("__TITLE__", html.escape(title)).replace("__LOGO__", _logo()).replace("__DATA__", payload) \
        .replace("__BANNERS__", json.dumps(BANNER))


TEMPLATE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--teal:#0f766e;--teal2:#14b8a6;--mint:#ccfbf1;--mint2:#e6fbf6;--ink:#0f2a2a;--sub:#4b6464;--line:#cfe9e4;--card:#ffffff;--bg:#f2fbf9;
--pass:#15803d;--passbg:#dcfce7;--fail:#b91c1c;--failbg:#fee2e2;--rev:#c2410c;--revbg:#ffedd5;--blk:#475569;--blkbg:#e2e8f0;
--skip:#6b7280;--skipbg:#f3f4f6;--err:#a16207;--errbg:#fef3c7}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--ink:#e6fffb;--sub:#9cc5bf;--line:#1f4744;--card:#0f2624;--bg:#0a1c1b;--mint:#12403b;--mint2:#0f302d}}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--ink);background:var(--bg)}
header{display:flex;gap:14px;align-items:center;padding:16px 20px;color:#fff;background:linear-gradient(120deg,var(--teal),var(--teal2) 70%,#5eead4)}
header .logo{width:46px;height:46px;flex:none;background:#fff;border-radius:10px;padding:5px}header .logo svg{width:100%;height:100%}
header h1{margin:0;font-size:20px}header p{margin:2px 0 0;opacity:.92;font-size:13px}
main{max-width:1200px;margin:0 auto;padding:16px}
.banner{padding:12px 16px;border-radius:10px;font-weight:600;margin-bottom:14px;border:1px solid var(--line)}
.banner.ok{background:var(--passbg);color:var(--pass)}.banner.bad{background:var(--failbg);color:var(--fail)}
.banner.warn{background:var(--errbg);color:var(--err)}.banner.muted{background:var(--skipbg);color:var(--blk)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px;margin-bottom:14px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;border-top:4px solid var(--teal2)}
.tile b{display:block;font-size:24px}.tile span{color:var(--sub);font-size:12px}
.tile.t-PASSED{border-top-color:var(--pass)}.tile.t-FAILED{border-top-color:var(--fail)}.tile.t-BLOCKED{border-top-color:var(--blk)}
.tile.t-SKIPPED{border-top-color:var(--skip)}.tile.t-ERROR{border-top-color:var(--err)}.tile.t-look{border-top-color:var(--rev)}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 0 10px}
.bar button{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:5px 12px;cursor:pointer}
.bar button.on{background:var(--teal);color:#fff;border-color:var(--teal)}
.bar input{flex:1;min-width:180px;padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink)}
h2{font-size:15px;margin:18px 0 6px;color:var(--teal)}
.sc{background:var(--card);border:1px solid var(--line);border-radius:10px;margin-bottom:8px;overflow:hidden}
.sc>summary{list-style:none;cursor:pointer;display:grid;grid-template-columns:120px 1fr 120px 80px;gap:10px;align-items:center;padding:10px 12px}
.sc>summary::-webkit-details-marker{display:none}.sc[open]>summary{background:var(--mint2)}
.id{font-weight:700}.reason{color:var(--sub);font-size:12.5px;grid-column:2/5}
.pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:700;text-align:center}
.s-PASSED{background:var(--passbg);color:var(--pass)}.s-FAILED{background:var(--failbg);color:var(--fail)}
.s-BLOCKED{background:var(--blkbg);color:var(--blk)}.s-SKIPPED{background:var(--skipbg);color:var(--skip)}
.s-ERROR{background:var(--errbg);color:var(--err)}.s-NOT_EXECUTED{background:transparent;color:var(--skip);border:1px dashed var(--skip)}
.look{color:var(--rev);font-weight:700;font-size:12px}
.body{padding:4px 12px 12px;border-top:1px solid var(--line)}
.meta{display:grid;grid-template-columns:160px 1fr;gap:4px 10px;margin:10px 0;font-size:13px}.meta div:nth-child(odd){color:var(--sub)}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--sub);font-weight:600;background:var(--mint2)}td.st{white-space:nowrap}
a{color:var(--teal)}.missing{color:var(--skip);font-style:italic}
footer{color:var(--sub);font-size:12px;margin:20px 0 30px}
@media (max-width:700px){.sc>summary{grid-template-columns:1fr auto}.sc>summary .dur{display:none}.reason{grid-column:1/3}
.meta{grid-template-columns:1fr}table,thead,tbody,tr,td,th{display:block}th{display:none}td{border:0;padding:3px 0}tr{border-bottom:1px solid var(--line);padding:6px 0}}
</style></head><body>
<header><div class="logo">__LOGO__</div><div><h1 id="h1"></h1><p id="sub"></p></div></header>
<main>
<div id="banner" class="banner"></div>
<div class="tiles" id="tiles"></div>
<div class="bar" id="filters"></div>
<div id="list"></div>
<footer id="foot"></footer>
</main>
<script>
const P = __DATA__, B = __BANNERS__, D = P.data, M = P.manifest, R = D.run;
const ORDER = {FAILED:0, ERROR:1, BLOCKED:2, PASSED:3, SKIPPED:4};
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fmt = s => s ? s.replace('T', ' ') : '';
const dur = s => s == null ? '' : (s >= 60 ? Math.floor(s/60) + ' min ' + Math.round(s%60) + ' s' : Math.round(s) + ' s');
let filter = 'ALL', query = '';
document.getElementById('h1').textContent = 'Regression run ' + (R.run_id || '');
document.getElementById('sub').textContent = [ (R.tenant||'').toUpperCase() + (R.organisation ? ' (' + R.organisation + ')' : ''),
  (R.environment || '').toUpperCase(), 'started ' + fmt(M.started_at || R.created_at), M.finalised_at ? 'finalised ' + fmt(M.finalised_at) : '',
  'state ' + (D.final_state || M.state || '') ].filter(Boolean).join('  ·  ');
const b = B[D.outcome] || ['muted', D.outcome];
const banner = document.getElementById('banner'); banner.className = 'banner ' + b[0];
banner.textContent = b[1] + ((D.final_state || M.state) === 'INTERRUPTED' && D.outcome !== 'INTERRUPTED' ? ' (run interrupted)' : '');
const C = D.counts, look = D.scenarios.reduce((a, s) => a + (s.needs_a_look || 0), 0);
document.getElementById('tiles').innerHTML = [['total','Scenarios',C.total],['PASSED','Passed',C.PASSED],['FAILED','Failed',C.FAILED],
  ['BLOCKED','Blocked',C.BLOCKED],['SKIPPED','Skipped',C.SKIPPED],['ERROR','Automation errors',C.ERROR],
  ['rate','Pass rate', C.pass_rate == null ? '–' : C.pass_rate + '%'],['look','Fields that need a look',look]]
  .map(([k,l,v]) => `<div class="tile t-${k}"><b>${esc(v)}</b><span>${esc(l)}${k==='rate' ? '<br>' + esc(C.pass_rate_basis||'') : ''}</span></div>`).join('');
function buttons(){
  document.getElementById('filters').innerHTML = ['ALL','FAILED','ERROR','BLOCKED','SKIPPED','PASSED'].map(f =>
    `<button class="${f===filter?'on':''}" data-f="${f}">${f==='ALL'?'All':f.charAt(0)+f.slice(1).toLowerCase()} (${f==='ALL'?C.total:(C[f]||0)})</button>`).join('')
    + `<input id="q" placeholder="Search case, scenario, reason…" value="${esc(query)}">`;
  document.querySelectorAll('[data-f]').forEach(x => x.onclick = () => { filter = x.dataset.f; buttons(); draw(); });
  const q = document.getElementById('q'); q.oninput = () => { query = q.value.toLowerCase(); draw(); };
}
function stepRows(s){
  return s.steps.map((st, i) => `<tr><td>${i+1}</td><td>${esc(st.step)}</td><td class="st"><span class="pill s-${st.status}">${esc(st.status.replace('_',' '))}</span>`
    + (st.review ? `<div class="look">${st.review} to look at</div>` : '') + `</td><td>${esc(st.expected)}</td><td>${esc(st.actual)}</td><td>${esc(st.reason)}</td><td>`
    + (st.links||[]).map(l => l.ok ? `<a href="${esc(l.href)}" target="_blank" rel="noopener">${esc(l.name)}</a>` : `<span class="missing">${esc(l.name)} (not available)</span>`).join('<br>')
    + `</td><td>${esc(dur(st.started && st.ended ? (new Date(st.ended) - new Date(st.started))/1000 : null))}</td></tr>`).join('');
}
function draw(){
  const rows = D.scenarios.filter(s => (filter === 'ALL' || s.status === filter) &&
    (!query || [s.case_id, s.scenario, s.failure_reason, s.module, s.documents].join(' ').toLowerCase().includes(query)))
    .sort((a, z) => (ORDER[a.status] ?? 9) - (ORDER[z.status] ?? 9) || a.case_id.localeCompare(z.case_id));
  const groups = {}; rows.forEach(s => (groups[s.module] = groups[s.module] || []).push(s));
  document.getElementById('list').innerHTML = rows.length ? Object.keys(groups).sort().map(g => `<h2>${esc(g)} (${groups[g].length})</h2>` +
    groups[g].map(s => `<details class="sc"><summary><span class="id">${esc(s.case_id)}</span><span>${esc(s.scenario || '')}`
      + (s.needs_a_look ? ` <span class="look">· ${s.needs_a_look} field(s) need a look</span>` : '') + `</span>`
      + `<span class="pill s-${s.status}">${esc(s.status)}</span><span class="dur">${esc(dur(s.duration_s))}</span>`
      + (s.failure_reason ? `<span class="reason">${esc(s.failure_reason)}</span>` : '') + `</summary><div class="body">`
      + `<div class="meta"><div>Documents</div><div>${esc(s.documents)}</div><div>Expected mapping</div><div>${esc(s.expected_mapping)}</div>`
      + `<div>Expected result</div><div>${esc(s.expected_result)}</div><div>Time</div><div>${esc(fmt(s.started))} → ${esc(fmt(s.ended))}</div>`
      + `<div>Evidence folder</div><div>${s.folder.ok ? `<a href="${esc(s.folder.href)}" target="_blank" rel="noopener">${esc(s.case_id)}</a>` : '<span class="missing">not available</span>'}</div></div>`
      + `<table><thead><tr><th>#</th><th>Step</th><th>Status</th><th>Expected</th><th>Actual</th><th>Reason</th><th>Evidence</th><th>Time</th></tr></thead><tbody>${stepRows(s)}</tbody></table>`
      + `</div></details>`).join('')).join('') : '<p class="missing">No scenarios match this filter.</p>';
}
document.getElementById('foot').innerHTML = `Generated ${esc(fmt(D.generated_at))} · data: <a href="../data.json">data.json</a> · `
  + `<a href="summary.csv">summary.csv</a> · <a href="details.csv">details.csv</a> · <a href="../manifest.json">manifest.json</a>`
  + (M.report_error ? ` · report error: ${esc(M.report_error)}` : '');
buttons(); draw();
</script></body></html>
"""
