"""Step 3 of the checker plan (user go 24-Dec-2026): read a bill field from the ruled box drawn around its label.

Bills of lading and air waybills are forms: every field sits in a box drawn with lines. The text readers (docextract / docvalue) work on
text lines, so a value can run into the next box (shipper + 'B/L NO.', vessel + port of loading). Here the label is found by its words,
the cell around it is taken from the page's own drawn edges, and only the words inside that cell (below / right of the label) are read.

Used only as a SECOND reader on rows that are still FAIL / REVIEW after the guard, verdict3 and Nanonets: when the ruled box holds the
value Nexus shows, the row is lowered (FAIL -> REVIEW, REVIEW -> PASS); a row is never raised. Text PDFs only (a scan has no edges).
Pure pdfplumber, offline, no Nexus."""
from __future__ import annotations

import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

# Nexus field (last part of the row label, or section for party names) -> label words printed on the form
LABELS: dict[str, list[str]] = {
    "shipper": [r"shipper", r"exporter", r"consignor"],
    "consignee": [r"consignee"],
    "notify": [r"notify"],
    "vessel": [r"vessel", r"ocean\s+vessel"],
    "port_of_loading": [r"port\s+of\s+loading"],
    "port_of_discharge": [r"port\s+of\s+discharge"],
    "place_of_delivery": [r"place\s+of\s+delivery"],
    "place_of_receipt": [r"place\s+of\s+receipt"],
    "final_destination": [r"final\s+destination", r"place\s+of\s+delivery"],
}
TOL = 2.5          # points: a drawn edge this close to a label edge still bounds it
MIN_W, MIN_H = 25, 8


def field_key(field: str, section: str = "") -> tuple[str, str] | None:
    """('shipper', 'name') etc. for the fields the box reader handles; None for the rest (numbers, units, dates: table columns)."""
    f = (field or "").lower()
    parts = [p.strip() for p in f.split("·")]
    last = parts[-1] if parts else ""
    sec = (section or (parts[0] if len(parts) > 1 else "")).lower()
    for party in ("shipper", "consignee", "notify"):
        if last == party and "shipment details" in f:
            return party, "name"
        if party in sec and last in ("name", "address"):
            return party, last
    for k, rx in (("vessel", r"^vessel( name)?$"), ("port_of_loading", r"^(port of loading|polname)$"),
                  ("port_of_discharge", r"^(port of discharge|podname)$"), ("place_of_delivery", r"^place of delivery$"),
                  ("place_of_receipt", r"^place of receipt$"), ("final_destination", r"^final destination$")):
        if re.match(rx, last) and "segment" not in f:
            return k, "value"
    return None


def _label_hits(words: list[dict], patterns: list[str]) -> list[dict]:
    """Label phrases on the page: consecutive words on one line matching a pattern; returns merged bboxes."""
    out = []
    for i, w in enumerate(words):
        for n in (1, 2, 3, 4):
            seq = words[i:i + n]
            if len(seq) < n or any(abs(x["top"] - w["top"]) > 2 for x in seq):
                break
            phrase = " ".join(x["text"] for x in seq)
            for p in patterns:
                if re.fullmatch(rf"[^A-Za-z]*{p}[^A-Za-z]*(?:\s*[/(].*)?", phrase, re.I):
                    out.append({"x0": min(x["x0"] for x in seq), "x1": max(x["x1"] for x in seq), "top": w["top"],
                                "bottom": max(x["bottom"] for x in seq), "n": n, "i": i})
    return out


def _cell(edges: list[dict], lab: dict, width: float, height: float) -> tuple[float, float, float, float] | None:
    """The drawn cell around a label: nearest vertical edges left / right that span the label's line, nearest horizontal edges
    above / below that span the label's x."""
    ymid, xmid = (lab["top"] + lab["bottom"]) / 2, (lab["x0"] + lab["x1"]) / 2
    vert = [e for e in edges if e["orientation"] == "v" and e["top"] - TOL <= ymid <= e["bottom"] + TOL]
    left = max((e["x0"] for e in vert if e["x0"] <= lab["x0"] + TOL), default=None)
    right = min((e["x0"] for e in vert if e["x0"] >= lab["x1"] - TOL), default=None)
    if left is None or right is None:
        return None
    hor = [e for e in edges if e["orientation"] == "h" and e["x0"] - TOL <= xmid <= e["x1"] + TOL]
    top = max((e["top"] for e in hor if e["top"] <= lab["top"] + TOL), default=None)
    bottom = min((e["top"] for e in hor if e["top"] >= lab["bottom"] + 1), default=None)
    if top is None or bottom is None:
        return None
    if right - left < MIN_W or bottom - top < MIN_H or right - left > 0.95 * width:
        return None
    return left, top, right, bottom


def _text_in(words: list[dict], box, skip: set[int]) -> str:
    x0, top, x1, bottom = box
    inside = [w for j, w in enumerate(words) if j not in skip and w["x0"] >= x0 - 1 and w["x1"] <= x1 + 1
              and w["top"] >= top - 1 and w["bottom"] <= bottom + 1]
    lines: list[list[dict]] = []
    for w in sorted(inside, key=lambda w: (round(w["top"]), w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= 2:
            lines[-1].append(w)
        else:
            lines.append([w])
    return "\n".join(" ".join(x["text"] for x in sorted(ln, key=lambda x: x["x0"])) for ln in lines)


_LABEL_NOISE = re.compile(r"^[\s/&:()\-.,]*((name|voyage|no|and|address|complete|of|the|or|nr|number|vessel|ocean|pre-?carriage|by)"
                          r"[\s/&:()\-.,]*)+$", re.I)


def _clean(txt: str) -> str:
    """Drops leading lines that are only label words ('Name / Voyage', '(complete name and address)')."""
    lines = [ln for ln in (txt or "").splitlines() if ln.strip()]
    while lines and (_LABEL_NOISE.match(lines[0]) or re.fullmatch(r"\(.*\)", lines[0].strip())):
        lines.pop(0)
    return "\n".join(lines).strip()


def read_box(pdf_path: Path, pages_1based: list[int], key: str) -> str | None:
    """Text of the ruled box labelled `key` (LABELS), label words removed; None when no ruled box is found on these pages,
    or when the label is found in more than one box (ambiguous: never guess)."""
    try:
        import pdfplumber
        found: list[str] = []
        with pdfplumber.open(str(pdf_path)) as pdf:
            for pno in pages_1based:
                if not 0 < pno <= len(pdf.pages):
                    continue
                page = pdf.pages[pno - 1]
                words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
                edges = page.edges
                if len(edges) < 8:
                    continue
                for lab in _label_hits(words, LABELS[key]):
                    box = _cell(edges, lab, page.width, page.height)
                    if box is None:
                        continue
                    if lab["top"] - box[1] > 14 or lab["x0"] - box[0] > max(45, 0.5 * (box[2] - box[0])):
                        continue                                                  # not a form label: the word sits inside running text
                    same_line = [w for w in words if abs(w["top"] - lab["top"]) <= 2 and box[0] - 1 <= w["x0"] and w["x1"] <= box[2] + 1]
                    if len(same_line) > lab["n"] + 5 or box[3] - box[1] > 260:  # a sentence or a terms block, not a label
                        continue
                    skip = set(range(lab["i"], lab["i"] + lab["n"]))
                    txt = _clean(_text_in(words, box, skip))
                    if not txt and box[3] - box[1] < 20:                          # a label strip: the value is in the cell below
                        below = _cell(edges, {"x0": lab["x0"], "x1": lab["x1"], "top": box[3] + 1.5, "bottom": box[3] + 3},
                                      page.width, page.height)
                        if below and abs(below[1] - box[3]) <= TOL:
                            txt = _clean(_text_in(words, (box[0], below[1], box[2], below[3]), skip))
                    if txt:
                        found.append(txt)
        uniq = list(dict.fromkeys(found))
        return uniq[0] if len(uniq) == 1 else None
    except Exception as exc:                                     # a reader must never break a check
        log.warning("box read %s failed: %s", key, str(exc).splitlines()[0][:120])
        return None


def _fold(s: str) -> str:
    s = re.sub(r"\b(PVT|PRIVATE)\b\.?", "PRIVATE", (s or "").upper())
    s = re.sub(r"\bLTD\b\.?", "LIMITED", s)
    s = re.sub(r"\bINT'?L\b\.?", "INTERNATIONAL", s)
    s = re.sub(r"\bCO\b\.?", "COMPANY", s)
    return re.sub(r"[^A-Z0-9]+", "", s)


def holds(box: str, part: str, nexus: str) -> bool:
    """Does the ruled box hold the Nexus value? name: the box's first lines start with it; address: most Nexus words in the box;
    value: the box's first line equals it (folded) or starts with it."""
    nx = _fold(nexus)
    if not nx or not box:
        return False
    lines = [ln for ln in box.splitlines() if ln.strip()]
    if part == "name":
        head = _fold(" ".join(lines[:2]))
        return head.startswith(nx) or (len(nx) >= 8 and nx in head)
    if part == "address":
        words = [w for w in re.findall(r"[A-Z0-9]{3,}", (nexus or "").upper())]
        body = _fold(box)
        return bool(words) and sum(1 for w in words if _fold(w) in body) / len(words) >= 0.8
    first = _fold(lines[0]) if lines else ""
    return first == nx or (len(nx) >= 4 and first.startswith(nx))


def recheck(rows: list[dict], pdf_path: Path | None, pages_1based: list[int] | None, scanned: bool = False) -> int:
    """Second reader for rows still FAIL / REVIEW: if the ruled box holds the Nexus value, FAIL -> REVIEW and REVIEW -> PASS,
    with the box text in the note. Never raises a row; leaves rows where Nexus is blank. Returns rows changed."""
    if not pdf_path or not pages_1based or scanned:
        return 0
    cache: dict[str, str | None] = {}
    n = 0
    for r in rows:
        if r.get("result") not in ("FAIL", "REVIEW") or r.get("party_check"):
            continue
        nexus = " ".join(str(r.get("shown_in_nexus", "")).split())
        fk = field_key(r.get("field", ""), r.get("section", ""))
        if not nexus or fk is None:
            continue
        key, part = fk
        if key not in cache:
            cache[key] = read_box(Path(pdf_path), list(pages_1based), key)
        box = cache[key]
        if box and holds(box, part, nexus):
            old = r["result"]
            new = "REVIEW" if old == "FAIL" else "PASS"
            r["result_v1"] = r.get("result_v1") or old
            r["result"] = new
            r["note"] = (r.get("note") or "") + f" [boxread: {old} -> {new}; the ruled '{key}' box reads '{' / '.join(box.splitlines()[:3])[:120]}']"
            n += 1
    return n
