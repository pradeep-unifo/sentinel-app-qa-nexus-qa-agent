"""Run report as a publishable page WITH its evidence (user, 16-Dec-2026: "we have the traces attached to make easier to refer").

Builds a folder that is published as one multi-file Claude artifact:
  index.html            the report: summary, bugs, repeated bugs, extra tables, every case
  ev/<case>/<name>.webp  the evidence screenshots of each finding (outlined field shots, mapping shots), shown under the finding
  tr/<case>/index.html   the case's full trace (every screenshot in the order taken), opened from the finding with "Open trace"

Screenshots are re-encoded as WebP (max 1600 px wide) so a whole day fits the publish limits (256 files / 64 MB per call: publish in
batches). PDFs are never put in the page (artifacts refuse them): the source PDFs stay in Drive and are linked.

Input: a findings JSON (curated after verification, see the schema in `load`), or none: then every FAIL/REVIEW field of the day's reports
is listed per case (raw, unverified). Offline and read-only: it reads runs/<date>/ and runs/_reports/, writes only the output folder.
"""
from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

from PIL import Image

MAX_W, QUALITY = 1600, 62
ESC = html.escape

# Which screenshots of a case folder belong to a finding, by kind. {f} = the field slug, e.g. Segment_2_From.
KIND_SHOTS = {
    "house": ["house_field_{f}.png", "house_hitl_*{t}*.png", "house_data.png"],
    "master": ["master_field_{f}.png", "master_hitl_*{t}*.png", "master_data.png"],
    "invoice": ["invoice_field_{f}.png", "invoice_data.png"],
    "packing": ["packing_field_{f}.png", "packing_data.png"],
    "manifest": ["manifest_field_{f}.png", "manifest_data.png"],
    "debitnote": ["debitnote_field_{f}.png", "debitnote_data.png"],
    "directbl": ["directbl_house.png", "directbl_master.png", "directbl_row.png"],
    "mapping": ["unresolved_row.png", "prealert_expanded.png", "parent_*.png", "others_tab.png"],   # the Unresolved row first: it shows what is not linked
}


def slug(field: str) -> str:
    """'Segment 2 · From' -> 'Segment_2_From' (the names the checks give their field screenshots)."""
    return re.sub(r"[^A-Za-z0-9]+", "_", field.replace("·", " ")).strip("_")


def tail(field: str) -> str:
    """Last part of a field label without spaces, for the Nanonets (HITL) shot names: 'Cargo · Volume' -> 'Volume'."""
    return re.sub(r"[^A-Za-z0-9]", "", field.split("·")[-1])


def evidence_files(case_dir: Path, kind: str, field: str = "", limit: int = 4) -> list[Path]:
    """The case's screenshots for one finding: the outlined field shot first, then the Nanonets shot, then the section overview."""
    out: list[Path] = []
    for pat in KIND_SHOTS.get(kind, KIND_SHOTS["mapping"]):
        if ("{f}" in pat or "{t}" in pat) and not field:
            continue
        for p in sorted(case_dir.glob(pat.format(f=slug(field), t=tail(field)))):
            if p not in out:
                out.append(p)
    return out[:limit]


def latest_trace(case_dir: Path) -> Path | None:
    traces = sorted((p for p in case_dir.glob("trace_*") if (p / "index.html").exists()), key=lambda p: p.name)
    return traces[-1] if traces else None


def to_webp(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return dst
    with Image.open(src) as im:
        im = im.convert("RGB")
        if im.width > MAX_W:
            im = im.resize((MAX_W, round(im.height * MAX_W / im.width)))
        im.save(dst, "WEBP", quality=QUALITY, method=4)
    return dst


def copy_trace(trace: Path, dst: Path) -> Path:
    """The trace as ONE page with its screenshots embedded (WebP data URIs): a day's traces stay a few dozen files, inside the publish limits."""
    import base64
    dst.mkdir(parents=True, exist_ok=True)
    tmp = dst / "_img"
    data = {}
    for p in sorted(trace.glob("*.png")):
        w = to_webp(p, tmp / (p.stem + ".webp"))
        data[p.name] = "data:image/webp;base64," + base64.b64encode(w.read_bytes()).decode()
    page = (trace / "index.html").read_text(encoding="utf-8")
    page = re.sub(r'<a href="([^"/]+\.png)">', lambda m: '<a>' if m.group(1) in data else m.group(0), page)
    page = re.sub(r'src="([^"/]+\.png)"', lambda m: f'src="{data[m.group(1)]}"' if m.group(1) in data else m.group(0), page)
    if "<meta name=\"viewport\"" not in page:
        page = page.replace("<meta charset=utf-8>", '<meta charset=utf-8><meta name="viewport" content="width=device-width,initial-scale=1">', 1)
    (dst / "index.html").write_text(page, encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    return dst / "index.html"


def load(path: Path | None) -> dict:
    """Findings JSON. Keys (all optional except bugs):
    title, subtitle, lead, decisions [str], links {label: url},
    bugs / repeated [{priority, case, job, issue, expected, actual, compare, kind, field}],
    tables [{title, note, columns [str], rows [[str]], status_col}], cases [[case, scenario, job, mapping, fields]], notes [str]."""
    return json.loads(path.read_text(encoding="utf-8")) if path else {}


# Owner wording (user, 16-Dec-2026): the team that fixes it, as in the Cliq rule (Nexus issue -> Development team, Nanonets -> Technical team)
DEV, TECH = "Development team (Nexus)", "Technical team (Nanonets)"
CAUSE = {"Nanonets issue": f"{TECH}: the extraction itself is wrong (Nexus shows what Nanonets gave)",
         "Nexus issue": f"{DEV}: Nanonets has the right value, Nexus changes or drops it",
         "Passed": f"{TECH}: Nanonets gives the same value as Nexus"}


def cause_of(r: dict) -> str:
    """Root-cause line from the Nanonets (HITL) step and the Nexus code check; 'Not confirmed' with the reason otherwise."""
    c = CAUSE.get((r.get("nanonets_class") or "").strip(), "")
    if not c:
        c = "Not confirmed: " + (r.get("hitl_status") or "the Nanonets (HITL) step did not run for this field")
    if r.get("nanonets_value"):
        c += f" · Nanonets value '{r['nanonets_value']}'"
    if r.get("nexus_code"):
        c += f" · Code: {r['nexus_code']}"
    return c


def raw_findings(runs_dir: Path, cases: list[str]) -> dict:
    """No curated file: every FAIL/REVIEW field of the latest reports, unverified (the page says so)."""
    from .uat_compare import latest_rows
    rows = latest_rows(runs_dir, set(cases))
    bugs = [{"priority": r["result"], "case": k[0], "job": r.get("ipa", ""), "issue": f"{k[1].title()} · {k[2]}",
             "expected": r.get("expected_from_document", ""), "actual": r.get("shown_in_nexus", ""), "compare": r.get("note", "")[:160],
             "kind": k[1], "field": k[2], "cause": cause_of(r), "hitl": r.get("hitl_evidence", "")} for k, r in sorted(rows.items()) if r.get("result") in ("FAIL", "REVIEW")]
    return {"title": "Run report (unverified findings)", "lead": "Every FAIL and REVIEW field the checks reported. Not yet verified against the PDFs.",
            "bugs": bugs}


CSS = """:root{color-scheme:light dark;--bg:light-dark(#fff,#0f1a1a);--ink:light-dark(#10201f,#e6f2f0);--mut:light-dark(#4f6563,#9fb7b3);
--teal:#0f766e;--band:light-dark(#e3f4f1,#14302d);--line:light-dark(#d3e3e0,#25403c);--red:#c62828;--amb:#b26a00;--ok:#18794e}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Inter,system-ui,sans-serif;overflow-x:clip}
.band{padding:clamp(22px,4vw,52px) max(5vw,16px)}.wrap{max-width:1240px;margin:0 auto}.alt{background:var(--band)}
header{background:var(--teal);color:#fff}header .wrap{display:flex;gap:16px;align-items:center}
.logo{width:48px;height:48px;flex:none;background:#fff;border-radius:10px;padding:6px}
h1{font:700 clamp(28px,4.4vw,44px)/1.05 "Inter Tight",sans-serif;margin:0}h2{font:700 clamp(22px,3vw,30px)/1.15 "Inter Tight",sans-serif;margin:0 0 8px}
header p{margin:6px 0 0;opacity:.9}.lead{font-size:18px;max-width:72ch}.note{color:var(--mut);font-size:14px}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin-top:20px}
.kpi div{background:var(--band);padding:16px;border-radius:12px}.kpi b{display:block;font:700 40px/1 "Inter Tight",sans-serif;color:var(--teal)}.kpi .r b{color:var(--red)}
.kpi span{color:var(--mut);font-size:14px}.nav{display:flex;gap:16px;flex-wrap:wrap;margin-top:14px}.nav a{color:inherit}
article{border-top:1px solid var(--line);padding:18px 0}article h3{margin:0 0 6px;font-size:18px}
.p{display:inline-block;font-weight:700;margin-right:8px}.High,.FAIL{color:var(--red)}.Medium,.REVIEW{color:var(--amb)}.Low{color:var(--mut)}
dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:4px 14px;margin:8px 0}dt{color:var(--mut)}dd{margin:0;overflow-wrap:anywhere}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px;margin:10px 0}
.shots a{display:block;border:1px solid var(--line);border-radius:8px;overflow:hidden;color:inherit;text-decoration:none;background:var(--bg)}
.shots img{display:block;width:100%;height:170px;object-fit:cover;object-position:top}.shots span{display:block;font-size:13px;padding:6px 8px;color:var(--mut)}
.btn{display:inline-block;padding:8px 14px;border-radius:8px;background:var(--teal);color:#fff;text-decoration:none;font-weight:600;margin:4px 8px 0 0}
.btn.o{background:none;color:var(--teal);border:1px solid var(--teal)}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:15px}th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mut);font-weight:600;font-size:14px}td.Pass,td.ok{color:var(--ok);font-weight:600}td.Fail{color:var(--red);font-weight:600}td.mute{color:var(--mut)}
@media(max-width:600px){table{font-size:13px}.stack thead{display:none}.stack tr{display:grid;padding-block:10px}.stack td{display:flow-root;border:0;padding:3px 0;padding-inline-start:8em;text-align:start}.stack td::before{content:attr(data-l);float:inline-start;width:7.5em;margin-inline-start:-8em;white-space:normal;color:var(--mut)}.stack td:empty{display:none}}"""
STACK_JS = ("new MutationObserver(()=>{for(const c of document.querySelectorAll('.stack td:not([data-l])')){let i=0,p=c;"
            "while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}})"
            ".observe(document,{childList:true,subtree:true})")


def cell(v: str) -> str:
    """Table cell text; '[label](relative/path.html)' becomes a link (e.g. to a per-job XML page inside the artifact)."""
    m = re.fullmatch(r"\[(.+?)\]\(([^()\s]+)\)", str(v))
    return f'<a href="{ESC(m.group(2))}">{ESC(m.group(1))}</a>' if m else ESC(str(v))


def _finding(b: dict, day_dir: Path, out: Path, links: dict, n: int) -> tuple[str, int]:
    """One finding with its screenshots and trace link. Returns (html, files written)."""
    case = b.get("case", "")
    case_dir = day_dir / case
    shots, files = [], 0
    found = evidence_files(case_dir, b.get("kind", "mapping"), b.get("field", ""))
    hitl = Path(b["hitl"]) if b.get("hitl") else None
    if hitl and hitl.exists() and hitl not in found:
        found.insert(1, hitl)                                   # outlined Nexus field first, then the Nanonets proof
    for p in found[:5]:
        w = to_webp(p, out / "ev" / case / (p.stem + ".webp"))
        files += 1
        rel = w.relative_to(out).as_posix()
        shots.append(f'<a href="{ESC(rel)}"><img src="{ESC(rel)}" loading="lazy" alt="{ESC(p.stem)}"><span>{ESC(p.stem.replace("_", " "))}</span></a>')
    btns = ""
    tr = latest_trace(case_dir) if case_dir.is_dir() else None
    if tr:
        btns += f'<a class="btn" href="tr/{ESC(case)}/index.html">Open trace ({len(list(tr.glob("*.png")))} screenshots)</a>'
    for label, url in (links or {}).items():
        btns += f'<a class="btn o" href="{ESC(url)}">{ESC(label)}</a>'
    rows = "".join(f"<dt>{ESC(k)}</dt><dd>{ESC(str(b[v]))}</dd>" for k, v in (("Case", "case"), ("Job", "job"), ("Expected (document)", "expected"),
                                                                            ("Actual (Nexus)", "actual"), ("Root cause", "cause"), ("Compared", "compare")) if b.get(v))
    body = (f'<article id="f{n}"><h3><span class="p {ESC(b.get("priority", ""))}">{ESC(b.get("priority", ""))}</span>{ESC(b.get("issue", ""))}</h3>'
            f'<dl>{rows}</dl>' + (f'<div class="shots">{"".join(shots)}</div>' if shots else '<p class="note">No screenshot of this finding was captured.</p>')
            + btns + "</article>")
    return body, files


def build(day_dir: Path, findings: dict, out: Path, logo_svg: str = "") -> dict:
    """Writes out/index.html, out/ev/, out/tr/. Returns {files, mb, traces, shots}."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    links = findings.get("links") or {}
    n, files, sections, used_cases = 0, 0, [], set()
    for key, title in (("bugs", "New bugs, verified against the PDF"), ("repeated", "Repeated bugs still open")):
        items = findings.get(key) or []
        if not items:
            continue
        parts = []
        for b in items:
            n += 1
            h, f = _finding(b, day_dir, out, links, n)
            parts.append(h)
            files += f
            used_cases.add(b.get("case", ""))
        sections.append(f'<section class="band{" alt" if len(sections) % 2 else ""}" id="{key}"><div class="wrap"><h2>{ESC(title)}</h2>{"".join(parts)}</div></section>')
    traces = 0
    for case in sorted(c for c in used_cases if c):
        tr = latest_trace(day_dir / case) if (day_dir / case).is_dir() else None
        if tr:
            copy_trace(tr, out / "tr" / case)
            traces += 1
    for t in findings.get("tables") or []:
        sc = t.get("status_col")
        head = "".join(f"<th>{ESC(c)}</th>" for c in t["columns"])
        body = "".join("<tr>" + "".join(f'<td class="{ESC(str(v).split(" ")[0]) if i == sc else ""}">{cell(v)}</td>' for i, v in enumerate(r)) + "</tr>"
                       for r in t["rows"])
        sections.append(f'<section class="band{" alt" if len(sections) % 2 else ""}"><div class="wrap"><h2>{ESC(t["title"])}</h2>'
                        + (f'<p class="note">{ESC(t["note"])}</p>' if t.get("note") else "")
                        + f'<div class="scroll"><table class="stack"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div></div></section>')
    notes = "".join(f"<p>{ESC(x)}</p>" for x in findings.get("notes") or [])
    kpi = "".join(f'<div class="{"r" if k.get("alert") else ""}"><b>{ESC(str(k["value"]))}</b><span>{ESC(k["label"])}</span></div>' for k in findings.get("kpi") or [])
    dec = "".join(f"<li>{ESC(x)}</li>" for x in findings.get("decisions") or [])
    nav = "".join(f'<a href="#{k}">{ESC(t)}</a>' for k, t in (("bugs", "New bugs"), ("repeated", "Repeated bugs")) if findings.get(k))
    page = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{ESC(findings.get("title", "Run report"))}</title>'
            '<meta name="claude:search" content="QA run report for the Nexus pre-alert system. Each bug shows the expected and actual value with its '
            'evidence screenshots, and opens the full step-by-step trace of the test case. Teal report pages with tables and screenshot galleries.">'
            '<link href="https://fonts.googleapis.com/css2?family=Inter+Tight:wght@600;700&family=Inter:wght@400;600&display=swap" rel="stylesheet">'
            f'<style>{CSS}</style><script>{STACK_JS}</script></head><body>'
            f'<header class="band"><div class="wrap"><div class="logo">{logo_svg}</div><div><h1>{ESC(findings.get("title", "Run report"))}</h1>'
            f'<p>{ESC(findings.get("subtitle", ""))}</p></div></div></header>'
            f'<section class="band"><div class="wrap"><p class="lead">{ESC(findings.get("lead", ""))}</p>'
            + (f'<div class="kpi">{kpi}</div>' if kpi else "") + (f'<h2 style="margin-top:22px">What needs your decision</h2><ul>{dec}</ul>' if dec else "")
            + (f'<div class="nav">{nav}</div>' if nav else "") + '</div></section>'
            + "".join(sections)
            + (f'<section class="band"><div class="wrap"><h2>Notes</h2>{notes}</div></section>' if notes else "")
            + "</body></html>")
    (out / "index.html").write_text(page, encoding="utf-8")
    all_files = [p for p in out.rglob("*") if p.is_file()]
    return {"files": len(all_files), "mb": round(sum(p.stat().st_size for p in all_files) / 1e6, 1), "traces": traces, "shots": files}


def batches(out: Path, max_files: int = 250, max_mb: float = 60) -> list[list[Path]]:
    """Files to publish, in batches inside the publish limits; index.html comes in the first batch."""
    files = sorted((p for p in out.rglob("*") if p.is_file()), key=lambda p: (p.name != "index.html" or p.parent != out, str(p)))
    groups, cur, size = [], [], 0.0
    for p in files:
        s = p.stat().st_size / 1e6
        if cur and (len(cur) >= max_files or size + s > max_mb):
            groups.append(cur)
            cur, size = [], 0.0
        cur.append(p)
        size += s
    return groups + ([cur] if cur else [])
