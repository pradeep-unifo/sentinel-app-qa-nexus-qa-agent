"""Unified regression dashboard for India, Dubai and Japan (stage 3 of the reporting redesign, 28 Nov 2026).

One page for the selected runs of all tenants: overall counts, a collapsible section per tenant (Not Executed when a tenant has no run in
the period), cases grouped by module, a case opens into a left step list + right step detail, REVIEW NEEDED (orange, bold) for items
marked 'needs discussion' in ./nx bugs, global filters and search, a run picker per tenant and a comparison with that tenant's previous run.

Source of truth: the runs' data.json (execution.py) and each tenant's bug store (review status). Days before run IDs existed are shown as
'day results (before run IDs)', rebuilt read-only from the stored CSVs. Nothing is invented: a tenant without results says Not Executed.
Output: runs/consolidated/<date>/<SET-ID>/report/{index.html, data.json, evidence-index.json}; SET-ID is a hash of the included runs, so
the same selection is never written twice and a new selection never overwrites an older one. Evidence stays in the tenant folders and
is linked relatively. Style: teal + mild teal-green with the Nexus logo.
"""
from __future__ import annotations

import csv
import glob
import hashlib
import json
import os
import re
import sqlite3
from datetime import date as _date
from pathlib import Path

from . import execution as EX
from .config import Config
from .run_package import _logo

ROOT = Path(__file__).resolve().parent.parent
TENANTS = ("india", "dubai", "japan")
STATUS_ORDER = ("FAILED", "ERROR", "REVIEW NEEDED", "BLOCKED", "PASSED", "SKIPPED")
csv.field_size_limit(10**8)


def _load(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def tenant_runs(cfg: Config) -> list[dict]:
    """Every finalised run of the tenant (newest first): {run_id, day, dir, data, manifest}."""
    prefix = EX.PREFIX.get(cfg.tenant, cfg.tenant[:3].upper())
    out = []
    for d in glob.glob(str(Path(cfg.runs_dir) / "*" / f"{prefix}-*")):
        d = Path(d)
        data, man = _load(d / "data.json"), _load(d / "manifest.json")
        if data and man and man.get("state") in EX.STATES_FINAL:
            out.append({"run_id": d.name, "day": d.parent.name, "dir": d, "data": data, "manifest": man})
    return sorted(out, key=lambda r: r["run_id"], reverse=True)


def legacy_day(cfg: Config, day: str) -> dict | None:
    """A day before run IDs: the newest result per case from that day's stored CSVs (read only). None when the tenant has none."""
    rep = Path(cfg.runs_dir) / "_reports"
    stamp = day.replace("-", "")
    scen: dict[str, dict] = {}
    for f in sorted(glob.glob(str(rep / f"validate_{stamp}_*.csv"))):
        for r in csv.DictReader(open(f, encoding="utf-8")):
            cid = r.get("case_id", "")
            if not cid:
                continue
            created = r.get("nexus_status") == "CREATED_IN_NEXUS"
            steps = [{"step": "Pre-alert in Nexus", "status": "PASSED" if created else "FAILED", "expected": "", "actual":
                      f"{r.get('nexus_status', '')} {r.get('ipa', '')}".strip(), "reason": "", "evidence": [], "started": None, "ended": None, "review": 0}]
            if created:
                steps.append({"step": "Document mapping", "status": EX.VERDICT.get(r.get("verdict", ""), "ERROR"), "expected": "",
                              "actual": (r.get("details") or "")[:400], "reason": "", "evidence": [], "started": None, "ended": None, "review": 0})
            scen[cid] = {"case_id": cid, "steps": steps}
    for kind, title in (("master_data", "Master"), ("house_data", "House"), ("invoice_data", "Invoice"), ("packing_data", "Packing List"),
                        ("manifest_data", "Manifest"), ("debitnote_data", "Debit Note")):
        files = sorted(glob.glob(str(rep / f"{kind}_{stamp}_*.csv")))
        latest: dict[str, list[dict]] = {}
        for f in files:
            per: dict[str, list[dict]] = {}
            for r in csv.DictReader(open(f, encoding="utf-8")):
                per.setdefault(r.get("case_id", "").split(" ")[0], []).append(r)
            latest.update(per)
        for cid, rows in latest.items():
            if not cid or cid == "-":
                continue
            res = [r.get("result", "") for r in rows]
            st = "ERROR" if "ERROR" in res else "FAILED" if "FAIL" in res else "PASSED"
            scen.setdefault(cid, {"case_id": cid, "steps": []})["steps"].append(
                {"step": EX.CHECK_STEP.get(title, f"{title} fields"), "status": st, "expected": "every field matches the document",
                 "actual": ", ".join(f"{k} {res.count(k)}" for k in ("PASS", "FAIL", "REVIEW", "NOT_VERIFIABLE", "KNOWN") if res.count(k)),
                 "reason": "", "evidence": [], "started": None, "ended": None, "review": res.count("REVIEW") + res.count("NOT_VERIFIABLE")})
    if not scen:
        return None
    scenarios = []
    for cid, s in scen.items():
        status = EX.scenario_status(s["steps"])
        bad = next((x for x in s["steps"] if x["status"] == status and status != "PASSED"), None)
        scenarios.append({"case_id": cid, "tenant": cfg.tenant, "run_id": f"day {day}", "module": EX._module(cid), "scenario": "",
                          "documents": "", "expected_mapping": "", "expected_result": "", "task_id": "", "status": status,
                          "started": None, "ended": None, "duration_s": None,
                          "failure_reason": f"{bad['step']}: {bad['actual']}" if bad else "",
                          "needs_a_look": sum(x["review"] for x in s["steps"]), "steps": s["steps"]})
    counts = {k: sum(1 for x in scenarios if x["status"] == k) for k in EX.STATUSES}
    counts["total"] = len(scenarios)
    return {"run": {"run_id": f"day {day}", "tenant": cfg.tenant, "label": "day results (before run IDs)"}, "outcome": "",
            "counts": counts, "scenarios": scenarios, "legacy": True}


def review_items(cfg: Config) -> dict[str, list[dict]]:
    """Per case: findings marked 'needs discussion' and logged bugs (with their sheet row note) from the tenant's bug store."""
    out: dict[str, list[dict]] = {}
    try:
        db = sqlite3.connect(Path(cfg.state_dir) / "agent.db")
        for cid, status, field, note, decided in db.execute(
                "SELECT case_id, status, field, note, decided_at FROM bugs WHERE status IN ('DISCUSSION','LOGGED')"):
            out.setdefault(cid, []).append({"status": status, "field": field, "note": note or "", "decided_at": decided or ""})
    except Exception:
        pass
    return out


def _rel(path: str, base: Path) -> dict:
    p = Path(path)
    p = p if p.is_absolute() else ROOT / p
    return {"name": p.name or str(p), "href": os.path.relpath(p, base), "ok": p.exists()}


def _view(run: dict, cfg: Config, base: Path, reviews: dict) -> dict:
    """A run's data shaped for the page: relative evidence links, the display status (REVIEW NEEDED), and the review items."""
    data = json.loads(json.dumps(run["data"]))
    day_dir = Path(cfg.runs_dir) / run.get("day", "")
    for s in data["scenarios"]:
        for st in s["steps"]:
            st["links"] = [_rel(e, base) for e in st.get("evidence") or []]
        folder = day_dir / s["case_id"]
        s["folder"] = {"href": os.path.relpath(folder, base), "ok": folder.is_dir()}
        s["reviews"] = reviews.get(s["case_id"], [])
        disc = [r for r in s["reviews"] if r["status"] == "DISCUSSION"]
        s["display"] = "REVIEW NEEDED" if disc and s["status"] in ("PASSED", "SKIPPED", "BLOCKED") else s["status"]
        s["review_reason"] = "; ".join(f"{r['field']}: {r['note']}" for r in disc)
    return data


def build(day: str | None = None, run_ids: list[str] | None = None, tenants: tuple[str, ...] = TENANTS, cfgs: dict | None = None,
          out_root: Path | None = None) -> Path:
    """Writes the dashboard for `day` (default today) or for the given run IDs. Returns the index.html path (existing one when the
    same selection was already written)."""
    day = day or _date.today().isoformat()
    chosen = set(run_ids or [])
    sections, selected_ids, evidence = {}, [], {}
    cfgs = cfgs or {t: Config(profile="uat", tenant=t) for t in tenants}
    runs_all = {t: tenant_runs(c) for t, c in cfgs.items()}
    for t in tenants:
        pool = [r for r in runs_all[t] if (r["run_id"] in chosen if chosen else r["day"] == day)]
        if not pool and not chosen:
            legacy = legacy_day(cfgs[t], day)
            pool = [{"run_id": f"day {day}", "day": day, "dir": None, "data": legacy, "manifest": {}}] if legacy else []
        sections[t] = pool
        selected_ids += [r["run_id"] for r in pool]
    set_id = hashlib.sha256(json.dumps([day, sorted(selected_ids), list(tenants)]).encode()).hexdigest()[:10].upper()
    out = (out_root or ROOT / "runs" / "consolidated") / day / f"SET-{set_id}" / "report"
    if (out / "index.html").exists():
        return out / "index.html"                             # idempotent: this selection was already written
    out.mkdir(parents=True, exist_ok=True)
    payload = {"period": day, "set_id": f"SET-{set_id}", "generated_at": EX.now(), "tenants": {}}
    for t in tenants:
        cfg, reviews = cfgs[t], review_items(cfgs[t])
        views = [{"run_id": r["run_id"], "state": (r["manifest"] or {}).get("state", "day results"),
                  "started": (r["manifest"] or {}).get("started_at", ""), "data": _view(r, cfg, out, reviews)} for r in sections[t]]
        hist = {r["run_id"]: {s["case_id"]: s["status"] for s in r["data"]["scenarios"]} for r in runs_all[t]}
        payload["tenants"][t] = {"organisation": str(cfg.settings["nexus"].get("organisation_code", "")),
                                 "executed": bool(views), "runs": views, "history_order": [r["run_id"] for r in runs_all[t]],
                                 "history": hist}
        for v in views:
            for s in v["data"]["scenarios"]:
                for st in s["steps"]:
                    for l in st["links"]:
                        evidence.setdefault(f"{t}/{v['run_id']}/{s['case_id']}", []).append(l)
    (out / "data.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "evidence-index.json").write_text(json.dumps(evidence, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "index.html").write_text(TEMPLATE.replace("__LOGO__", _logo()).replace(
        "__DATA__", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8")
    return out / "index.html"


TEMPLATE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nexus Regression Dashboard</title>
<style>
:root{--teal:#0f766e;--teal2:#14b8a6;--mint2:#e6fbf6;--ink:#0f2a2a;--sub:#4b6464;--line:#cfe9e4;--card:#fff;--bg:#f2fbf9;
--pass:#15803d;--passbg:#dcfce7;--fail:#b91c1c;--failbg:#fee2e2;--rev:#c2410c;--revbg:#ffedd5;--blk:#475569;--blkbg:#e2e8f0;
--skip:#6b7280;--skipbg:#f3f4f6;--err:#a16207;--errbg:#fef3c7}
@media (prefers-color-scheme:dark){:root{--ink:#e6fffb;--sub:#9cc5bf;--line:#1f4744;--card:#0f2624;--bg:#0a1c1b;--mint2:#0f302d}}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--ink);background:var(--bg)}
header{display:flex;gap:14px;align-items:center;padding:16px 20px;color:#fff;background:linear-gradient(120deg,var(--teal),var(--teal2) 70%,#5eead4)}
header .logo{width:46px;height:46px;flex:none;background:#fff;border-radius:10px;padding:5px}header .logo svg{width:100%;height:100%}
header h1{margin:0;font-size:20px}header p{margin:2px 0 0;opacity:.92;font-size:13px}
main{max-width:1280px;margin:0 auto;padding:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));gap:10px;margin:4px 0 14px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;border-top:4px solid var(--teal2)}
.tile b{display:block;font-size:24px}.tile span{color:var(--sub);font-size:12px}
.k-FAILED{border-top-color:var(--fail)}.k-ERROR{border-top-color:var(--err)}.k-REVIEW{border-top-color:var(--rev)}
.k-BLOCKED{border-top-color:var(--blk)}.k-PASSED{border-top-color:var(--pass)}.k-SKIPPED{border-top-color:var(--skip)}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 0 12px}
.bar button,.bar select{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:5px 12px;cursor:pointer;font:inherit}
.bar button.on{background:var(--teal);color:#fff;border-color:var(--teal)}
.bar input{flex:1;min-width:200px;padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink)}
.tenant{background:var(--card);border:1px solid var(--line);border-radius:12px;margin-bottom:12px;overflow:hidden}
.tenant>summary{list-style:none;cursor:pointer;padding:12px 14px;display:flex;flex-wrap:wrap;gap:12px;align-items:center;background:var(--mint2)}
.tenant>summary::-webkit-details-marker,.case>summary::-webkit-details-marker,.mod>summary::-webkit-details-marker{display:none}
.tenant>summary h2{margin:0;font-size:16px;color:var(--teal);min-width:110px}.tenant.hasfail>summary{border-left:5px solid var(--fail)}
.chips{display:flex;flex-wrap:wrap;gap:6px}.chip{font-size:12px;padding:2px 8px;border-radius:999px;background:var(--skipbg);color:var(--blk)}
.tbody{padding:10px 14px}.runbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px;color:var(--sub);font-size:13px}
.runbar select{font:inherit;padding:3px 8px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
.mod>summary{cursor:pointer;font-weight:700;color:var(--teal);padding:6px 0;list-style:none}
.case{border:1px solid var(--line);border-radius:10px;margin:6px 0;overflow:hidden;background:var(--card)}
.case>summary{list-style:none;cursor:pointer;display:grid;grid-template-columns:130px 1fr 150px 80px;gap:10px;align-items:center;padding:9px 12px}
.case[open]>summary{background:var(--mint2)}.cid{font-weight:700}.why{grid-column:2/5;color:var(--sub);font-size:12.5px}
.case.rev .cname,.case.rev .cid{font-weight:800}.case.rev{border-left:5px solid var(--rev)}
.pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:700;text-align:center}
.s-PASSED{background:var(--passbg);color:var(--pass)}.s-FAILED{background:var(--failbg);color:var(--fail)}
.s-REVIEW{background:var(--revbg);color:var(--rev)}.s-BLOCKED{background:var(--blkbg);color:var(--blk)}
.s-SKIPPED{background:var(--skipbg);color:var(--skip)}.s-ERROR{background:var(--errbg);color:var(--err)}
.s-NOT_EXECUTED{color:var(--skip);border:1px dashed var(--skip)}
.two{display:grid;grid-template-columns:260px 1fr;border-top:1px solid var(--line)}
.steps{border-right:1px solid var(--line);padding:6px}.steps button{display:flex;width:100%;gap:8px;align-items:center;text-align:left;border:0;
background:transparent;color:var(--ink);padding:7px 8px;border-radius:8px;cursor:pointer;font:inherit}
.steps button.sel{background:var(--mint2);outline:2px solid var(--teal2)}.steps .ic{width:18px;text-align:center;font-weight:800}
.ic.PASSED{color:var(--pass)}.ic.FAILED{color:var(--fail)}.ic.ERROR{color:var(--err)}.ic.BLOCKED,.ic.SKIPPED,.ic.NOT_EXECUTED{color:var(--skip)}
.steps .ev{margin-left:auto;font-size:11px;color:var(--teal)}
.detail{padding:10px 14px}.kv{display:grid;grid-template-columns:120px 1fr;gap:4px 10px;font-size:13px}.kv div:nth-child(odd){color:var(--sub)}
.reviews{margin-top:10px;padding:8px 10px;border-radius:8px;background:var(--revbg);color:var(--rev);font-size:13px}
a{color:var(--teal)}.missing{color:var(--skip);font-style:italic}.none{padding:14px;color:var(--sub)}
.cmp{margin:8px 0;padding:8px 10px;border:1px dashed var(--teal2);border-radius:8px;font-size:13px}
.cmp b{color:var(--teal)}footer{color:var(--sub);font-size:12px;margin:18px 0 30px}
@media (max-width:760px){.case>summary{grid-template-columns:1fr auto}.why{grid-column:1/3}.two{grid-template-columns:1fr}.steps{border-right:0;border-bottom:1px solid var(--line)}}
</style></head><body>
<header><div class="logo">__LOGO__</div><div><h1>Nexus Regression Dashboard</h1><p id="sub"></p></div></header>
<main><div class="tiles" id="tiles"></div><div class="bar" id="bar"></div><div id="tenants"></div><footer id="foot"></footer></main>
<script>
const P = __DATA__;
const NAMES = {india:'India', dubai:'Dubai', japan:'Japan'};
const ORDER = {'FAILED':0,'ERROR':1,'REVIEW NEEDED':2,'BLOCKED':3,'PASSED':4,'SKIPPED':5};
const ICON = {PASSED:'✓', FAILED:'✕', ERROR:'!', BLOCKED:'■', SKIPPED:'–', NOT_EXECUTED:'○'};
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const cls = s => s === 'REVIEW NEEDED' ? 'REVIEW' : s;
const st = {status:'ALL', tenant:'ALL', module:'ALL', q:'', run:{}, open:new Set(), openT:new Set(Object.keys(P.tenants).filter(t => P.tenants[t].executed)), step:{}, cmp:false};
Object.keys(P.tenants).forEach(t => { const r = P.tenants[t].runs; st.run[t] = r.length ? r[0].run_id : null; });
document.getElementById('sub').textContent = 'Period ' + P.period + ' · ' + P.set_id + ' · generated ' + P.generated_at.replace('T',' ');
const runOf = t => (P.tenants[t].runs.find(r => r.run_id === st.run[t]) || null);
const visible = (t, s) => (st.status === 'ALL' || s.display === st.status) && (st.module === 'ALL' || s.module === st.module) &&
  (!st.q || [s.case_id, s.task_id, s.scenario, s.module, t, s.run_id, s.failure_reason, s.review_reason].join(' ').toLowerCase().includes(st.q));
function counts(list){ const c = {total:list.length}; Object.keys(ORDER).forEach(k => c[k] = list.filter(s => s.display === k).length);
  const d = c.total - c.SKIPPED; c.rate = d ? Math.round(1000 * c.PASSED / d) / 10 : null; return c; }
function tiles(){
  const all = []; Object.keys(P.tenants).forEach(t => { if (st.tenant !== 'ALL' && st.tenant !== t) return; const r = runOf(t); if (r) r.data.scenarios.filter(s => visible(t, s)).forEach(s => all.push(s)); });
  const c = counts(all);
  document.getElementById('tiles').innerHTML = [['','Scenarios',c.total],['PASSED','Passed',c.PASSED],['FAILED','Failed',c.FAILED],['REVIEW','Review needed',c['REVIEW NEEDED']],
    ['BLOCKED','Blocked',c.BLOCKED],['SKIPPED','Skipped',c.SKIPPED],['ERROR','Automation errors',c.ERROR]]
    .map(([k,l,v]) => `<div class="tile k-${k}"><b>${v}</b><span>${l}</span></div>`).join('');
}
function bar(){
  const mods = new Set(); Object.keys(P.tenants).forEach(t => { const r = runOf(t); r && r.data.scenarios.forEach(s => mods.add(s.module)); });
  document.getElementById('bar').innerHTML = ['ALL','FAILED','REVIEW NEEDED','ERROR','BLOCKED','SKIPPED','PASSED'].map(f =>
    `<button data-s="${f}" class="${st.status===f?'on':''}">${f==='ALL'?'All':f.charAt(0)+f.slice(1).toLowerCase()}</button>`).join('')
    + `<select id="ft"><option value="ALL">All tenants</option>${Object.keys(P.tenants).map(t => `<option value="${t}" ${st.tenant===t?'selected':''}>${NAMES[t]}</option>`).join('')}</select>`
    + `<select id="fm"><option value="ALL">All modules</option>${[...mods].sort().map(m => `<option ${st.module===m?'selected':''}>${esc(m)}</option>`).join('')}</select>`
    + `<input id="q" placeholder="Search test case, task, scenario, module, tenant, run…" value="${esc(st.q)}">`
    + `<button id="ea">Expand all</button><button id="ca">Collapse all</button><button id="cmp" class="${st.cmp?'on':''}">Compare with previous run</button>`;
  document.querySelectorAll('[data-s]').forEach(b => b.onclick = () => { st.status = b.dataset.s; render(); });
  document.getElementById('ft').onchange = e => { st.tenant = e.target.value; render(); };
  document.getElementById('fm').onchange = e => { st.module = e.target.value; render(); };
  const q = document.getElementById('q'); q.oninput = () => { st.q = q.value.toLowerCase(); tiles(); draw(); };
  document.getElementById('ea').onclick = () => { Object.keys(P.tenants).forEach(t => st.openT.add(t)); document.querySelectorAll('.case').forEach(d => st.open.add(d.dataset.k)); draw(); };
  document.getElementById('ca').onclick = () => { st.openT.clear(); st.open.clear(); draw(); };
  document.getElementById('cmp').onclick = () => { st.cmp = !st.cmp; render(); };
}
function compare(t, r){
  const order = P.tenants[t].history_order, i = order.indexOf(r.run_id), prevId = i >= 0 ? order[i+1] : null;
  if (!prevId) return '<div class="cmp">No earlier run of this tenant to compare with.</div>';
  const now = P.tenants[t].history[r.run_id] || {}, prev = P.tenants[t].history[prevId] || {};
  const pick = f => Object.keys(now).filter(f).sort();
  const nf = pick(c => now[c] === 'FAILED' && prev[c] !== 'FAILED'), res = pick(c => now[c] === 'PASSED' && ['FAILED','ERROR'].includes(prev[c]));
  const np = pick(c => now[c] === 'PASSED' && prev[c] && !['PASSED','FAILED','ERROR'].includes(prev[c])), still = pick(c => now[c] === 'FAILED' && prev[c] === 'FAILED');
  const gone = Object.keys(prev).filter(c => !(c in now)).sort(), added = Object.keys(now).filter(c => !(c in prev));
  const line = (l, a) => `<div><b>${l} (${a.length})</b> ${esc(a.join(', ')) || '–'}</div>`;
  return `<div class="cmp">Compared with ${esc(prevId)} (same tenant; only the cases present in both runs are compared${added.length ? '; new in this run: ' + esc(added.join(', ')) : ''})`
    + line('Newly failed', nf) + line('Still failing', still) + line('Resolved', res) + line('Newly passed', np) + line('Not executed in this run', gone) + '</div>';
}
function stepDetail(s, i){
  const x = s.steps[i]; if (!x) return '';
  return `<div class="kv"><div>Step</div><div><b>${i+1}. ${esc(x.step)}</b></div><div>Status</div><div><span class="pill s-${cls(x.status)}">${esc(x.status.replace('_',' '))}</span></div>`
    + `<div>Expected</div><div>${esc(x.expected)||'–'}</div><div>Actual</div><div>${esc(x.actual)||'–'}</div>`
    + (x.reason ? `<div>Reason</div><div>${esc(x.reason)}</div>` : '') + (x.review ? `<div>Needs a look</div><div>${x.review} field(s)</div>` : '')
    + `<div>Time</div><div>${esc((x.started||'').replace('T',' '))}${x.ended ? ' → ' + esc(x.ended.replace('T',' ')) : ''}</div>`
    + `<div>Evidence</div><div>${(x.links||[]).map(l => l.ok ? `<a href="${esc(l.href)}" target="_blank" rel="noopener">${esc(l.name)}</a>` : `<span class="missing">${esc(l.name)} (not available)</span>`).join('<br>') || '<span class="missing">none for this step</span>'}</div></div>`;
}
function caseHtml(t, s){
  const k = t + '|' + s.run_id + '|' + s.case_id, sel = st.step[k] ?? Math.max(0, s.steps.findIndex(x => ['FAILED','ERROR'].includes(x.status)));
  const rev = s.display === 'REVIEW NEEDED';
  return `<details class="case ${rev?'rev':''}" data-k="${esc(k)}" ${st.open.has(k)?'open':''}><summary><span class="cid">${esc(s.case_id)}</span>`
    + `<span class="cname">${esc(s.scenario || s.documents || '')}${s.needs_a_look ? ` <span style="color:var(--rev);font-size:12px">· ${s.needs_a_look} field(s) need a look</span>` : ''}</span>`
    + `<span class="pill s-${cls(s.display)}">${esc(s.display)}</span><span>${s.duration_s != null ? Math.round(s.duration_s) + ' s' : ''}</span>`
    + ((rev ? s.review_reason : s.failure_reason) ? `<span class="why">${esc(rev ? 'Review: ' + s.review_reason : s.failure_reason)}</span>` : '') + `</summary>`
    + `<div class="two"><div class="steps">${s.steps.map((x, i) => `<button data-k="${esc(k)}" data-i="${i}" class="${i===sel?'sel':''}"><span class="ic ${x.status}">${ICON[x.status]||'·'}</span>${i+1}. ${esc(x.step)}${(x.links||[]).some(l=>l.ok)?'<span class="ev">📎</span>':''}</button>`).join('')}</div>`
    + `<div class="detail">${stepDetail(s, sel)}<div class="kv" style="margin-top:10px"><div>Expected result</div><div>${esc(s.expected_result)||'–'}</div><div>Expected mapping</div><div>${esc(s.expected_mapping)||'–'}</div>`
    + `<div>Evidence folder</div><div>${s.folder && s.folder.ok ? `<a href="${esc(s.folder.href)}" target="_blank" rel="noopener">${esc(s.case_id)}</a>` : '<span class="missing">not available</span>'}</div></div>`
    + (s.reviews && s.reviews.length ? `<div class="reviews">${s.reviews.map(r => `<div><b>${r.status === 'DISCUSSION' ? 'Needs discussion' : 'Logged bug'}</b> · ${esc(r.field)} · ${esc(r.note)}</div>`).join('')}</div>` : '')
    + `</div></div></details>`;
}
function draw(){
  document.getElementById('tenants').innerHTML = Object.keys(P.tenants).filter(t => st.tenant === 'ALL' || st.tenant === t).map(t => {
    const T = P.tenants[t], r = runOf(t);
    if (!r) return `<details class="tenant"><summary><h2>${NAMES[t]}</h2><span class="chip">Not executed in this period</span></summary><div class="none">No run of ${NAMES[t]} for ${esc(P.period)}.</div></details>`;
    const list = r.data.scenarios.filter(s => visible(t, s)), c = counts(r.data.scenarios);
    const mods = {}; list.sort((a, z) => (ORDER[a.display] ?? 9) - (ORDER[z.display] ?? 9) || a.case_id.localeCompare(z.case_id)).forEach(s => (mods[s.module] = mods[s.module] || []).push(s));
    return `<details class="tenant ${c.FAILED?'hasfail':''}" data-t="${t}" ${st.openT.has(t)?'open':''}><summary><h2>${NAMES[t]}</h2>`
      + `<div class="chips"><span class="chip">${esc(r.run_id)}${r.data.legacy ? ' · day results (before run IDs)' : ''}</span><span class="chip">Total ${c.total}</span>`
      + `<span class="chip s-PASSED">Passed ${c.PASSED}</span><span class="chip s-FAILED">Failed ${c.FAILED}</span><span class="chip s-REVIEW">Review ${c['REVIEW NEEDED']}</span>`
      + `<span class="chip s-BLOCKED">Blocked ${c.BLOCKED}</span><span class="chip s-SKIPPED">Skipped ${c.SKIPPED}</span><span class="chip s-ERROR">Error ${c.ERROR}</span>`
      + `<span class="chip">Pass rate ${c.rate == null ? '–' : c.rate + '%'}</span></div></summary><div class="tbody">`
      + `<div class="runbar">Run <select data-run="${t}">${T.runs.map(x => `<option value="${esc(x.run_id)}" ${x.run_id===r.run_id?'selected':''}>${esc(x.run_id)} · ${esc(x.state)}</option>`).join('')}</select>`
      + `<span>pass rate = passed ÷ (scenarios − skipped)</span></div>` + (st.cmp && !r.data.legacy ? compare(t, r) : '')
      + (list.length ? Object.keys(mods).sort().map(m => `<details class="mod" open><summary>${esc(m)} (${mods[m].length})</summary>${mods[m].map(s => caseHtml(t, s)).join('')}</details>`).join('') : '<div class="none">No scenarios match the filters.</div>')
      + `</div></details>`; }).join('');
  document.querySelectorAll('.tenant').forEach(d => d.addEventListener('toggle', () => { d.open ? st.openT.add(d.dataset.t) : st.openT.delete(d.dataset.t); }));
  document.querySelectorAll('.case').forEach(d => d.addEventListener('toggle', () => { d.open ? st.open.add(d.dataset.k) : st.open.delete(d.dataset.k); }));
  document.querySelectorAll('[data-run]').forEach(s => s.onchange = () => { st.run[s.dataset.run] = s.value; render(); });
  document.querySelectorAll('.steps button').forEach(b => b.onclick = () => { st.step[b.dataset.k] = +b.dataset.i; st.open.add(b.dataset.k); draw(); });
}
function render(){ bar(); tiles(); draw(); }
document.getElementById('foot').innerHTML = 'Source: each tenant\'s run data (data.json) and bug store · <a href="data.json">data.json</a> · <a href="evidence-index.json">evidence-index.json</a>'
  + ' · Counts and pass rates come only from the runs shown; a tenant without a run says Not executed.';
render();
</script></body></html>"""
