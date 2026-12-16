"""One self-contained HTML file of the day's run report WITH every attachment, for Google Drive (rule 15-Dec-2026).

The normal report (runs/_reports/runreport_<date>.html) points at screenshots and trace pages by relative path, so a copy in Drive has
broken links. This builds 'Automated test report <date>.html' in which:
  - every <img> is embedded (screenshots re-encoded as JPEG, at most MAX_W px wide, so 400+ screenshots stay a few tens of MB);
  - every link to a screenshot opens the embedded copy in the Attachments section;
  - every link to a trace page opens that trace (its own screenshots embedded) in the Traces section;
  - the source PDFs of every case in the report can be downloaded from the Source documents section.
It only reads local files; nothing is sent to Nexus.
"""
from __future__ import annotations

import base64
import html as H
import io
import re
from pathlib import Path

MAX_W = 1400
QUALITY = 60
_BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACw="
_SRC = re.compile(r'(\ssrc=)"([^"#][^"]*)"')
_HREF = re.compile(r'(\shref=)"([^"#][^"]*)"')
_CASE = re.compile(r'href="#((?:SEA-)?(?:REG|MH|AMF|RT|DBL|UNR|DXB)-[A-Z0-9-]+)"')


class _Images:
    """Each distinct image is stored ONCE (a JSON map in the page); <img> tags carry only its id and get the picture when shown."""

    def __init__(self):
        self.cache: dict[Path, str] = {}           # path -> id
        self.by_hash: dict[str, str] = {}          # content hash -> id
        self.uris: dict[str, str] = {}             # id -> data URI
        self.raw = self.packed = 0

    def tag(self, p: Path) -> str:
        """The attributes for an <img> showing this file: a 1-pixel placeholder plus data-img=<id>."""
        return f'"{_BLANK}" data-img="{self.uri(p)}"'

    def uri(self, p: Path) -> str:
        p = p.resolve()
        if p not in self.cache:
            import hashlib
            data = p.read_bytes()
            h = hashlib.sha1(data).hexdigest()
            if h in self.by_hash:
                self.cache[p] = self.by_hash[h]
                return self.cache[p]
            self.raw += len(data)
            mime = "image/png"
            try:
                from PIL import Image
                im = Image.open(io.BytesIO(data))
                if im.width > MAX_W:
                    im = im.resize((MAX_W, round(im.height * MAX_W / im.width)))
                buf = io.BytesIO()
                im.convert("RGB").save(buf, "JPEG", quality=QUALITY, optimize=True)
                if buf.tell() < len(data):
                    data, mime = buf.getvalue(), "image/jpeg"
            except Exception:
                pass
            self.packed += len(data)
            key = f"i{len(self.uris) + 1}"
            self.uris[key] = f"data:{mime};base64,{base64.b64encode(data).decode()}"
            self.cache[p] = self.by_hash[h] = key
        return self.cache[p]


def _is_img(ref: str) -> bool:
    return ref.lower().split("?")[0].endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))


def _trace_html(index: Path, imgs: _Images) -> str:
    """The trace page's content with its screenshots embedded (its own page styles dropped; the bundle styles .trace instead); its links
    to screenshots become in-page (the image is already shown)."""
    text = index.read_text(encoding="utf-8", errors="ignore")
    text = re.sub(r"(?is)<!doctype[^>]*>|<meta[^>]*>|<title>.*?</title>|<style>.*?</style>|<script.*?</script>", "", text)
    base = index.parent

    def src(m):
        p = base / m.group(2)
        return f'{m.group(1)}{imgs.tag(p)}' if p.is_file() else m.group(0)

    def href(m):
        ref = m.group(2)
        return f'{m.group(1)}"#"' if _is_img(ref) and (base / ref).is_file() else m.group(0)

    return _HREF.sub(href, _SRC.sub(src, text))


def build(report_html: Path, out: Path, case_pdfs: dict[str, list[Path]] | None = None) -> dict:
    """Writes the self-contained copy of report_html to out. Returns counts (attachments, traces, pdfs, missing, MB)."""
    base = report_html.parent
    text = report_html.read_text(encoding="utf-8")
    imgs = _Images()
    atts: dict[Path, int] = {}
    traces: dict[Path, int] = {}
    missing: list[str] = []

    def src(m):
        p = base / m.group(2)
        if m.group(2).startswith(("data:", "http:", "https:")):
            return m.group(0)
        if p.is_file():
            return f'{m.group(1)}{imgs.tag(p)}'
        missing.append(m.group(2))
        return m.group(0)

    def href(m):
        ref = m.group(2)
        if ref.startswith(("data:", "http:", "https:", "mailto:")):
            return m.group(0)
        p = (base / ref).resolve()
        if not p.is_file():
            missing.append(ref)
            return m.group(0)
        if _is_img(ref):
            n = atts.setdefault(p, len(atts) + 1)
            return f'{m.group(1)}"#att-{n}" data-open="att-{n}"'
        if p.name.lower().endswith((".html", ".htm")):
            n = traces.setdefault(p, len(traces) + 1)
            return f'{m.group(1)}"#trace-{n}" data-open="trace-{n}"'
        return m.group(0)

    text = _HREF.sub(href, _SRC.sub(src, text))

    def label(p: Path) -> str:
        parts = p.parts
        i = next((k for k, x in enumerate(parts) if x == "runs"), -1)
        return "/".join(parts[i + 2:]) if i >= 0 else p.name

    sec = ['<section id="bundle-attachments" style="margin:24px 0;font-family:sans-serif">',
           '<h2 style="color:#0f766e">Attachments (embedded)</h2>',
           '<p style="color:#555">Every file linked in this report is inside this one file: click a link above, or open any item below.</p>']
    if traces:
        sec.append(f'<h3 style="color:#0f766e">Traces ({len(traces)})</h3>')
        for p, n in traces.items():
            sec.append(f'<details id="trace-{n}" style="margin:6px 0"><summary>{H.escape(label(p))}</summary>'
                       f'<div class="trace">{_trace_html(p, imgs)}</div></details>')
    if atts:
        sec.append(f'<h3 style="color:#0f766e">Screenshots ({len(atts)})</h3>')
        for p, n in atts.items():
            sec.append(f'<details id="att-{n}" style="margin:6px 0"><summary>{H.escape(label(p))}</summary>'
                       f'<img style="max-width:100%;border:1px solid #ccc" src={imgs.tag(p)}></details>')
    pdfs = 0
    if case_pdfs:
        sec.append('<h3 style="color:#0f766e">Source documents (click to download)</h3><ul>')
        for case, files in case_pdfs.items():
            for f in files:
                b64 = base64.b64encode(f.read_bytes()).decode()
                sec.append(f'<li>{H.escape(case)}: <a download="{H.escape(f.name, quote=True)}" '
                           f'href="data:application/pdf;base64,{b64}">{H.escape(f.name)}</a></li>')
                pdfs += 1
        sec.append("</ul>")
    sec.append("</section>")
    import json
    sec.append('<style>.trace section{background:#fff;border:1px solid #d9dde3;border-radius:8px;padding:10px 14px;margin:0 0 14px}'
               '.trace img{max-width:100%;border:1px solid #d9dde3}.trace .n{color:#6b7280;font-size:12px}</style>')
    sec.append('<script type="application/json" id="bundle-images">' + json.dumps(imgs.uris) + "</script>")
    sec.append("""<script>
var IMG=JSON.parse(document.getElementById('bundle-images').textContent);
function fill(root){root.querySelectorAll('img[data-img]').forEach(function(i){var d=i.closest('details');if(i.dataset.done||(d&&!d.open))return;i.src=IMG[i.dataset.img];i.dataset.done=1;});}
document.addEventListener('toggle',function(e){if(e.target.open)fill(e.target);},true);
document.addEventListener('DOMContentLoaded',function(){fill(document);});
function bundleOpen(id){var d=document.getElementById(id);if(!d)return;d.open=true;d.scrollIntoView({behavior:'smooth'});}
document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[data-open]');if(a){e.preventDefault();bundleOpen(a.dataset.open);history.replaceState(null,'','#'+a.dataset.open);}});
if(location.hash)bundleOpen(location.hash.slice(1));
</script>""")
    block = "\n".join(sec)
    text = text.replace("</body>", block + "\n</body>", 1) if "</body>" in text else text + block
    out.write_text(text, encoding="utf-8")
    return {"attachments": len(atts), "traces": len(traces), "pdfs": pdfs, "images": len(imgs.uris),
            "missing": sorted(set(missing)), "mb": round(out.stat().st_size / 1e6, 1),
            "raw_mb": round(imgs.raw / 1e6, 1), "packed_mb": round(imgs.packed / 1e6, 1)}


def cases_in(report_html: Path) -> list[str]:
    return list(dict.fromkeys(_CASE.findall(report_html.read_text(encoding="utf-8", errors="ignore"))))


def case_pdfs(cfg, cases: list[str]) -> dict[str, list[Path]]:
    from .testsuite import samples_root
    root = samples_root(cfg)
    out = {}
    for c in cases:
        files = sorted((root / c).glob("*.pdf")) if (root / c).is_dir() else []
        if files:
            out[c] = files
    return out


def build_for_day(cfg, date: str) -> tuple[Path | None, dict]:
    html = cfg.runs_dir / "_reports" / f"runreport_{date.replace('-', '')}.html"
    if not html.exists():
        return None, {}
    out = cfg.runs_dir / "_reports" / f"Automated test report {date}.html"
    return out, build(html, out, case_pdfs(cfg, cases_in(html)))
