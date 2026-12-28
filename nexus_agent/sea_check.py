"""Sea data check: what Nexus shows for the Master / House record of a Sea shipment against the bill of lading in the source PDF.

The Air checks read an air-waybill layout; a Sea bill of lading is free-form and differs by carrier, so here every field Nexus shows is
looked up in the text of the document it came from (all pages of the MBL part for the Master, of the HBL part for the House).
PASS = the value is printed on the document, FAIL = it is not, REVIEW = partly, or the page is a scan read with OCR.
The document is the source of truth; values Nexus assigns itself (job number, branch, IDs...) are INFO."""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime

from .config import Config
from .master_check import MONTHS, _legal, attach_details as attach_master, norm, num, parse_date, row, tokens, verdict
from .house_check import attach_details as attach_house
from .nexus.session import SessionExpired
from .nexus.uat import UatPages, map_house_panel, map_master_panel, read_panel_inputs, read_party_ids
from . import docextract, house_pick, docvalue, strict_check, incoterm_check
from .pdf_split import detect_parts_sea, page_texts_layout
from .store import Store
from .testsuite import Case, sample_files
from .validate import _buffer, plan_wait

log = logging.getLogger(__name__)

# Held by Nexus itself, or a label with nothing on the document to compare.
HELD_BY_NEXUS = {"Job Number", "Page Nos.", "Branch", "Job Type", "Status", "Shipper ID", "Consignee ID", "Party ID",
                 "Carrier Code", "Split Info", "Record Type"}
UNITS = {"KGS": {"K", "KG", "KGS", "KILOS"}, "KG": {"K", "KG", "KGS"}, "CBM": {"CBM", "M3"}, "PCS": {"PCS", "PC", "PKG", "PKGS"}}


def page_map_source(cfg: Config, case: Case, kind: str, bill_no: str = "") -> dict | None:
    """The bill's exact pages from samples/<case>/_pages.json ({"MBL": {"file": "<path under the samples folder>", "pages": [1, 2]}, "HBL": ...}),
    written when a sample is built from known documents. With a bill number, the mapped bill that prints it wins."""
    import json
    from .testsuite import samples_root
    pm = samples_root(cfg) / case.id / "_pages.json"
    if not pm.exists():
        return None
    try:
        m = json.loads(pm.read_text(encoding="utf-8"))
    except ValueError:
        return None
    def load(entry):
        f = samples_root(cfg) / entry["file"]
        data = f.read_bytes()
        raw = page_texts_layout(data, ocr=False)
        idx = [p - 1 for p in entry["pages"] if 0 < p <= len(raw)]
        scanned = {i for i in idx if len(raw[i].strip()) < 25}
        texts = page_texts_layout(data, ocr=True) if scanned else raw
        return {"pdf": f, "pages": [i + 1 for i in idx], "text": "\n".join(texts[i] for i in idx), "scanned": bool(scanned), "page_map": True}
    cands = {k: v for k, v in m.items() if k in ("MBL", "HBL")}
    if bill_no and norm(bill_no):
        for k, e in cands.items():
            src = load(e)
            if norm(bill_no) in norm(src["text"]):
                return src
    return load(cands[kind]) if kind in cands else None


def sea_source(cfg: Config, case: Case, kind: str, bill_no: str = "") -> dict | None:
    """The MBL / HBL part of the case's PDF: {pdf, pages (1-based), text, scanned}.
    With `bill_no` (the bill number Nexus shows) the bill that prints that number is used, whatever the screening called it:
    a sample may have two bills and Nexus may take the first one as the Master."""
    sea = cfg.settings["pdf_split_sea"]
    mapped = page_map_source(cfg, case, kind, bill_no)
    if mapped:
        return mapped
    state: dict = {}                                     # the sample's first carrier bill is the master across ALL its files
    files = []
    for f in [x for x in sample_files(cfg, case) if x.suffix.lower() == ".pdf"]:
        data = f.read_bytes()
        raw = page_texts_layout(data, ocr=False)
        scanned = {i for i, t in enumerate(raw) if len(t.strip()) < 25}
        if f"{f.parent.name}/{f.name}" in (cfg.settings.get("pdf_split", {}).get("force_ocr") or []):   # text layer is only a watermark
            scanned = set(range(len(raw)))                                                                # (MSC Direct BL, 02 Dec 2026)
        texts = page_texts_layout(data, ocr=True) if scanned else raw
        if f"{f.parent.name}/{f.name}" in (cfg.settings.get("pdf_split", {}).get("force_ocr") or []):
            from . import ocr as _ocr
            texts = [_ocr.page_text(data, i) for i in range(len(raw))]
        from .pdf_split import file_parts_sea
        files.append((f, texts, scanned, file_parts_sea(cfg, f, texts, sea, state)))
    exact = (r"\s*".join(re.escape(c) for c in re.sub(r"\s+", "", bill_no)) + r"(?![A-Za-z0-9])") if bill_no and norm(bill_no) else ""

    def _out(f, texts, scanned, part):
        return {"pdf": f, "pages": [i + 1 for i in part.pages], "text": "\n".join(texts[i] for i in part.pages),
                "scanned": any(i in scanned for i in part.pages)}

    if exact:                                            # 1) the bill that prints EXACTLY this number, in ANY file of the sample
        wanted_first = [(f, t, s, [p for p in ps if p.label == kind]) for f, t, s, ps in files] + files   # (302392/2026/GE-A must not take
        for f, texts, scanned, parts in wanted_first:    #    the page of 302392/2026/GE); a bill of the WANTED kind first: an HBL that
            for p in parts:                              #    prints 'MBL No.: X' must not win the Master check over MBL X (04 Dec 2026)
                if p.label in ("MBL", "HBL"):
                    own = [i for i in p.pages if re.search(exact, texts[i], re.IGNORECASE)]
                    if own:
                        return _out(f, texts, scanned, type(p)(**{**p.__dict__, "pages": own}) if len(own) < len(p.pages) else p)
    for f, texts, scanned, parts in files:               # 2) otherwise the first bill of the wanted kind
        part = next((p for p in parts if p.label == kind), None)
        if part:
            return _out(f, texts, scanned, part)
    if kind == "HBL" and case.id in ((cfg.settings.get("validation") or {}).get("direct_master_cases") or []):   # Direct BL: Nexus makes the
        for f, texts, scanned, parts in files:                                                                     # House from the Master bill,
            part = next((p for p in parts if p.label == "MBL"), None)                                            # so it is checked against it
            if part:
                return _out(f, texts, scanned, part)
    return None


def _numbers(text: str) -> set[float]:
    """Every number printed on the page, read both ways: 7,735.000 (comma = thousands) and 3800,00 (comma = decimals)."""
    out = set()
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", text):
        v = num(m.group(0))
        if v is not None:
            out.add(round(v, 4))
        if "," in m.group(0) and "." not in m.group(0):
            v = num(m.group(0).replace(",", "."))
            if v is not None:
                out.add(round(v, 4))
    return out


def _date_forms(d: tuple[int, int, int]) -> list[str]:
    day, month, year = d
    mon = list(MONTHS)[month - 1] if 1 <= month <= 12 and isinstance(MONTHS, dict) else ""
    return [f"{year}-{month:02d}-{day:02d}", f"{day:02d}/{month:02d}/{year}", f"{day}/{month}/{year}", f"{day:02d}.{month:02d}.{year}",
            f"{day:02d}-{mon}-{year}", f"{day:02d} {mon} {year}", f"{day:02d}-{mon}-{str(year)[2:]}", f"{day:02d}/{month:02d}/{str(year)[2:]}", f"{day}/{month}/{str(year)[2:]}", f"{day:02d}{mon}{year}",
            f"{mon} {day} {year}", f"{mon} {day:02d} {year}", f"{mon}.{day},{year}"]          # Jul.21,2026 / Jul 21, 2026 (month first)


def check_value(label: str, value: str, text: str, nums: set[float]) -> tuple[str, str]:
    """(result, note) for one Nexus value against the document text."""
    flat, key = " ".join(text.upper().split()), norm(text)
    v = " ".join(str(value).split())
    if label == "Bill No." or label.lower().startswith("bill no"):
        return ("PASS", "printed on the document") if norm(v) in key else ("FAIL", "this bill number is not printed on the document")
    d = parse_date(v)
    if d:
        if any(norm(f) in key or f.upper() in flat for f in _date_forms(d)):
            return "PASS", "date printed on the document"
        return "FAIL", "this date is not printed on the document"
    n = num(v)
    if n is not None and re.fullmatch(r"[\d.,]+", v):
        return ("PASS", "number printed on the document") if round(n, 4) in nums else ("FAIL", "this number is not printed on the document")
    up = v.upper()
    if up in UNITS:
        return ("PASS", "unit printed on the document") if (tokens(text) & UNITS[up] or up in tokens(text)) else ("REVIEW", "unit not found as printed")
    e = _legal(v)
    toks = {t for t in tokens(e) if len(t) > 1}
    if not toks:
        return "INFO", "too short to compare"
    doc_toks = tokens(_legal(text))
    # a word also counts when the document prints it abbreviated (SPEDIZ. for SPEDIZIONI, INT for INTERNAZIONALI, SRL for SR)
    have = {t for t in toks if t in doc_toks or t in key or any(len(d) >= 3 and (t.startswith(d) or (len(t) >= 2 and d.startswith(t))) for d in doc_toks)}
    share = len(have) / len(toks)
    if share >= 0.9:
        return "PASS", "every word is on the document"
    if share >= 0.6:
        return "REVIEW", f"{len(have)}/{len(toks)} words are on the document"
    return "FAIL", f"only {len(have)}/{len(toks)} words are on the document (the party master / Nexus value may differ from the bill)"


INCOTERMS = r"(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP|DAT)"
# (section pattern, label pattern, what the bill must print for an empty Nexus field to be a finding, what to tell the tester)
EMPTY_RULES = [
    ("", r"^incoterm$", r"\bTERMS\b.{0,60}?\b" + INCOTERMS + r"\b", "the bill prints the Incoterm (Terms)"),
    ("shipper", r"^(name|address)$", r"\bSHIPPER\b", "the bill prints a shipper"),
    ("consignee", r"^(name|address)$", r"\bCONSIGNEE\b", "the bill prints a consignee"),
    ("", r"^vessel name$", r"\bVESSEL\b", "the bill prints a vessel"),
    ("", r"^place of delivery$", r"PLACE OF DELIVERY", "the bill prints a place of delivery"),
    ("", r"^final destination$", r"FINAL DESTINATION|PLACE OF DELIVERY", "the bill prints a destination"),
    ("", r"^container type$", r"\b(20|40|45)'?\s?(DRY|GP|DC|HC|HQ|RF|OT|FR)\b", "the bill prints the container type"),
    ("", r"^description$", r"DESCRIPTION OF GOODS|\bGOODS\b", "the bill prints the goods description"),
    ("", r"^volume of goods value$", r"\d[\d.,]*\s*(CBM|M3)\b", "the bill prints a volume"),
    ("", r"^place$", r"PLACE (AND DATE )?OF (BILL\(S\) )?ISSUE", "the bill prints the place of issue"),
]


def empty_finding(section: str, label: str, text: str) -> str:
    """A reason when Nexus left the field empty although the bill prints a value for it, else ''."""
    flat = " ".join(text.upper().split())
    for sec, lab, doc, why in EMPTY_RULES:
        if re.search(lab, label.strip().lower()) and (not sec or sec in section.lower()) and re.search(doc, flat):
            return why
    return ""


PARTY_BOX = {"Shipper": "shipper", "Consignee": "consignee", "Notify Party": "notify party", "For Delivery": "for delivery"}
SAME_AS = re.compile(r"^\W*SAME\s+AS\s+CONSIGNEE\b", re.IGNORECASE)


def _doc_boxes(src: dict) -> dict:
    """{'consignee': (text, page), ...}: the boxes of the bill read by position (cached on the source)."""
    if "boxes" not in src:
        try:
            src["boxes"] = docvalue.blocks_from_pdf(src["pdf"].read_bytes(), src["pages"]) if not src.get("scanned") else {}
        except Exception as exc:
            log.warning("boxes of %s not read: %s", src.get("pdf"), exc)
            src["boxes"] = {}
    return src["boxes"]


def _box_value(boxes: dict, key: str) -> str:
    t, pg = boxes[key]
    return f"{t}  [bill page {pg}, box '{key.upper()}']"


def _consistent(value: str, box_text: str) -> bool:
    """The box read by position really is the party Nexus shows: most words of the Nexus value are in it."""
    v = {t for t in tokens(_legal(value)) if len(t) > 2}
    return bool(v) and len(v & tokens(_legal(box_text))) / len(v) >= 0.5


def _party_master(section: str, label: str, value: str, flds: list[dict], src: dict, boxes: dict) -> dict | None:
    """Party Master row for a Sea Shipper / Consignee field: the party's block on the bill is located from the Nexus party name
    (block under that name, same column), else the box read by position (then a mismatch is only REVIEW: it may be another box).
    None when no block can be found (the old check stays)."""
    from . import party_check as PC
    pname = next((g["value"] for g in flds if g["section"] == section and g["label"] == "Name" and (g["value"] or "").strip()), "")
    if pname:
        blk, sure = PC.locate_block(docextract._layout_lines(src), pname)
        if blk:
            r = PC.validate(label, blk, value, located=True, reliable=sure >= 0.75)
            r["note"] += f" [block '{blk[0][:40]}', bill page {', '.join(str(p) for p in src.get('pages', []))}]"
            return r
    key = PARTY_BOX.get(section)
    if key in boxes:
        text, pg = boxes[key]
        reliable = bool(pname) and _consistent(pname, text)
        r = PC.validate(label, text, value, reliable=reliable)
        r["note"] += f" [box '{key.upper()}' read by position, bill page {pg}]"
        return r
    return None


def compare_sea(fields: dict, src: dict) -> list[dict]:
    """Every Nexus field against the bill. Standard (Air and Sea): a value the bill prints must be in the Nexus shipment data, so an empty
    field is MISSING only when the bill really prints that value; a party block is the one Nexus headed it with (Notify Party and For
    Delivery are never the consignee); the document's value is shown next to Nexus's."""
    text, nums = src["text"], _numbers(src["text"])
    boxes = _doc_boxes(src)
    flds = fields.get("fields", [])
    filled = {(f["section"], f["label"]) for f in flds if (f["value"] or "").strip()}
    rows = []
    for f in flds:
        label, value, section = f["label"] or "(unlabelled field)", (f["value"] or "").strip(), f["section"]
        name = f"{section} · {label}"
        box_key = PARTY_BOX.get(section) if label in ("Name", "Address") else None
        if not value:
            why = ""
            doc_value = ""
            if (section, label) in filled:
                r = row(name, "", "", "INFO", f"another '{label}' field of this record holds the value; this one is an extra empty slot")
            elif box_key:
                if box_key in boxes:
                    if SAME_AS.match(boxes[box_key][0]):
                        r = row(name, boxes[box_key][0][:60], "", "INFO", "the bill says SAME AS CONSIGNEE; nothing printed to compare")
                    else:
                        r = row(name, _box_value(boxes, box_key), "", "REVIEW" if src["scanned"] else "FAIL",
                                f"MISSING: empty in Nexus ({section}), the bill prints this box")
                elif section in ("Notify Party", "For Delivery"):
                    r = row(name, "", "", "INFO", f"the bill has no '{box_key}' box that could be read; nothing to compare")
                else:
                    why = empty_finding(section, label, text)
                    party_name = next((g["value"] for g in flds if g["section"] == section and g["label"] == "Name" and (g["value"] or "").strip()), "")
                    pname, paddr = docextract.party_block(docextract._layout_lines(src), party_name) if (party_name and not src.get("scanned")) else ("", "")
                    found = paddr if label == "Address" else pname
                    if why and found:
                        r = row(name, f"{found}  [bill page {', '.join(str(p) for p in src.get('pages', []))}, block under '{pname}']", "",
                                "FAIL", f"MISSING: empty in Nexus ({section}), the bill prints this {label.lower()} under the party name")
                    else:
                        r = (row(name, "", "", "REVIEW" if src["scanned"] else "FAIL", f"MISSING: empty in Nexus, but {why} (box not located by position: check by eye)")
                             if why else row(name, "", "", "INFO", "empty field, nothing to compare"))
            else:
                why = empty_finding(section, label, text)
                if why:
                    pages = ", ".join(str(p) for p in src.get("pages", [])[:3])
                    doc_value = f"(printed on the bill, page {pages}; value not read by position)"
                    r = row(name, doc_value, "", "REVIEW" if src["scanned"] else "FAIL", f"MISSING: empty in Nexus, but {why}")
                else:
                    r = row(name, "", "", "INFO", "empty field, nothing to compare")
        elif section == "Cargo" and label == "Pieces" and not re.fullmatch(r"[\d.,]+", value):
            r = row(name, "", value, "INFO", "in the Sea panel this field holds the service type (FCL / LCL), not a piece count")
        elif label.startswith("Volume") and not re.search(r"\b(M3|CBM|MTQ|CUBIC|VOLUME|MEASUREMENT)\b", text, re.IGNORECASE):
            r = row(name, "", value, "REVIEW", "the document prints no volume, so this value cannot be confirmed")
        elif label in HELD_BY_NEXUS:
            r = row(name, "", value, "INFO", "assigned or held by Nexus; no document value")
        else:
            res, note = check_value(label, value, text, nums)
            if res == "FAIL" and src["scanned"]:
                res, note = "REVIEW", note + " (scanned page read with OCR)"
            doc_value = ""
            if box_key in boxes and _consistent(value, boxes[box_key][0]):
                doc_value = _box_value(boxes, box_key)                   # the document's value, shown next to Nexus's (also for PASS)
            if res in ("FAIL", "REVIEW") and box_key and box_key in boxes and not doc_value:
                doc_value = _box_value(boxes, box_key) + "  (Nexus value does not look like this box: check by eye)"
            r = row(name, doc_value, value, res, note)
        if section in ("Shipper", "Consignee") and label in ("Name", "Address", "Postal Code") and not src.get("scanned") \
                and (value or label == "Postal Code"):                   # an empty name / address keeps the MISSING check above
            pr = _party_master(section, label, value, flds, src, boxes)      # Party Master validation (user spec 16-Dec-2026)
            if pr:
                r = dict(pr, field=name)
        doc_now = str(r.get("expected_from_document") or "").strip()
        if not r.get("party_check") and (not doc_now or doc_now.startswith("(printed on the bill")):          # rule: 'Document says' holds the extracted value, never blank
            if label in HELD_BY_NEXUS:
                r["expected_from_document"] = docextract.NO_VALUE + " (assigned or held by Nexus)"
            else:
                dv, how = docextract.extract_from_source(src, label, value)
                r["expected_from_document"] = dv
                if how:
                    r["note"] = f"{r['note']} [document value read {how}, bill page {', '.join(str(p) for p in src.get('pages', []))}]".strip()
        r["section"], r["label"] = section, label
        rows.append(r)
    return rows


def read_incoterm(page) -> str | None:
    """The value of the 'Incoterm' box of the data panel (None when the panel has none)."""
    try:
        return page.evaluate("""() => {
            const el = [...document.querySelectorAll('legend, span, label, div')].find(e => e.children.length === 0 && e.textContent.trim() === 'Incoterm');
            if (!el) return null;
            const box = el.closest('fieldset') || el.parentElement.parentElement;
            const i = box && box.querySelector('input, textarea, select');
            return i ? (i.value || '') : '';
        }""")
    except Exception:
        return None


def _other_docs(cfg: Config, case: Case) -> list[tuple[str, str]]:
    """[(where, text)] of the sample's invoice / debit note pages: Nexus may take the Incoterm from them."""
    from .docs_check import doc_text
    out = []
    for kind in ("INVOICE", "DEBITNOTE"):
        try:
            got = doc_text(cfg, case, kind)
        except Exception:
            got = None
        if got:
            out.append((f"the {'invoice' if kind == 'INVOICE' else 'debit note'} ({got[1]})", got[0]))
    return out


def _shot_field(ui: UatPages, heading: str, path) -> None:
    """Field-specific evidence: scroll the data panel to the field's heading and screenshot it with the bill beside it. The panel
    screenshot shows only the top of the panel; a value that later changes by hand (IPA/14 Incoterm FOB, 26 Nov 2026) is otherwise
    recorded only as text."""
    try:
        ui.page.evaluate("""h => { const el = [...document.querySelectorAll('legend, span, label, div')]
            .find(e => e.children.length === 0 && e.textContent.trim().startsWith(h)); if (el) el.scrollIntoView({block: 'center'}); }""", heading)
        ui.page.wait_for_timeout(600)
        ui.screenshot(path)
    except Exception as exc:
        log.warning("could not capture the %s field: %s", heading, exc)


def check_sea_one(cfg: Config, ui: UatPages, store: Store, case: Case, kind: str, wait_seconds: float | None) -> dict:
    v = cfg.settings["validation"]
    title = "Master" if kind == "MBL" else "House"
    res = {"case_id": case.id, "ipa": "", "source": "", "verdict": "ERROR", "rows": [], "message": ""}
    src = sea_source(cfg, case, kind)                       # replaced below by the bill that prints the number Nexus shows
    ref = store.ref_for_case(case.id)
    sent_at = store.last_sent_at(ref) if ref else None
    elapsed = (datetime.now() - sent_at).total_seconds() if sent_at else None
    sleep_s, wait = plan_wait(elapsed, v["initial_wait_seconds"], v["max_wait_seconds"], wait_seconds)
    _buffer(sleep_s, case.id)
    cell, info = ui.wait_for_case(f"{case.id} |", wait, v["poll_seconds"])
    if cell is None:
        res["message"] = f"no pre-alert for {case.id} in Nexus (checked the Pre-Alerts tab)"
        return res
    res["ipa"] = info["ipa"]
    ui.expand_row(cell)
    pick = (os.getenv("NEXUS_HOUSE_BILL") or "").strip() if kind == "HBL" else ""      # a pre-alert with several houses: check this bill
    records = ui.read_shipment_details()
    rows_ = [r for r in records if r.get("Record Type", "").startswith(title)]
    # the House whose bill is printed on the sample's House pages, never simply the first row (the first can be an extra, empty House)
    rec, extras = house_pick.choose(records, title, printed_text=(src or {}).get("text", ""), pick=pick)
    src = sea_source(cfg, case, kind, (rec or {}).get("Bill No.", "")) or src
    if not src:
        res["message"] = f"no {kind} found in samples/{case.id}/"
        return res
    pg = src["pages"]
    res["source"] = f"{src['pdf'].name} page {pg[0]}" + (f"-{pg[-1]}" if len(pg) > 1 else "")
    ui.open_viewer(cell, expanded=True)
    parent = house_pick.parent_for(ui.parent_options(), title, rec)
    if parent is None:
        res["message"] = f"no {title} parent in the viewer"
        return res
    ui.assert_viewer_job([r.get("Bill No.", "") for r in rows_], parent)
    ui.select_parent(parent)
    ui.page.wait_for_timeout(1500)
    ui.screenshot(cfg.runs_dir / datetime.now().strftime("%Y-%m-%d") / case.id / f"{title.lower()}_data.png")
    items, ids = read_panel_inputs(ui.page), read_party_ids(ui.page)
    fields = (map_master_panel if kind == "MBL" else map_house_panel)(items, ids)
    inc = read_incoterm(ui.page)
    if inc is not None:
        fields.setdefault("fields", []).append({"section": "Incoterm", "label": "Incoterm", "value": inc, "readonly": False})
        _shot_field(ui, "Incoterm", cfg.runs_dir / datetime.now().strftime("%Y-%m-%d") / case.id / f"{title.lower()}_incoterm.png")
    (attach_master if kind == "MBL" else attach_house)(fields, rec)
    res["rows"] = strict_check.tighten(compare_sea(fields, src), src, _doc_boxes(src)) \
        + house_pick.extra_rows(extras, title, [(rec or {}).get("Bill No.", "")],
                                house_pick.consolidation_map(cfg.path(cfg.settings["testsuite"]["samples_dir"]), case.id,
                                                             [x.get("Bill No.", "") for x in extras]) if extras else {})
    incoterm_check.fix_value_rows(res["rows"], src.get("text", ""), _other_docs(cfg, case))   # CIF from the invoice (IPA/11)
    res["rows"] += incoterm_check.display_row(inc or next((r.get("shown_in_nexus", "") for r in res["rows"]
                                                           if (r.get("label") or "").lower() == "incoterm"), ""), title)
    if kind == "MBL":                                  # rule 17-Dec: LOGISTEED / FLYJAC Master consignee -> branch party LIN_IN<branch>
        from . import party_ids
        party_ids.apply_master_rule(res["rows"])
    if extras:
        res["extra_records"] = [x.get("Bill No.", "") or "(empty)" for x in extras]
    res["message"] = "scanned page: read with OCR, differences are REVIEW, not FAIL" if src["scanned"] else ""
    if rec is None:
        res["message"] = f"the {title} row of the Shipment Details table was not found"
    from .false_alarm import guard
    guard(res["rows"], src.get("text", ""), cfg.settings["validation"].get("location_codes"))
    from .field_shots import capture
    capture(ui, res["rows"], cfg.runs_dir / datetime.now().strftime("%Y-%m-%d") / case.id, title.lower(), cfg=cfg)            # field evidence in the run itself
    from . import nanonets_hitl                        # Master / House mismatch -> Nanonets (HITL) value, read-only (spec 13-Dec)
    res["hitl"] = nanonets_hitl.check(ui, res["rows"], cfg.runs_dir / datetime.now().strftime("%Y-%m-%d") / case.id, title.lower(), kind, cfg.settings["validation"].get("nanonets_hitl", True), src.get("text", ""),
                                      bill_no=(rec or {}).get("Bill No.", ""), all_fields=cfg.settings["validation"].get("nanonets_hitl_all", True))
    from . import nexus_code_check                     # Nanonets classified -> Nexus code path at the deployed tag (rule 16-Dec)
    if cfg.settings["validation"].get("boxread", True):    # step 3 (24-Dec-2026): second reader from the ruled box (lowers only)
        from . import boxread
        res["boxread"] = boxread.recheck(res["rows"], src.get("pdf"), src.get("pages"), bool(src.get("scanned")))
    if cfg.settings["validation"].get("ocr2", True):       # step 4 (24-Dec-2026): Tesseract votes on scanned-page REVIEW rows
        from . import ocr2
        res["ocr2"] = ocr2.recheck(res["rows"], src.get("pdf"), src.get("pages"), bool(src.get("scanned")))
    res["nexus_code"] = nexus_code_check.annotate(cfg, res["rows"])
    res["verdict"] = verdict(res["rows"])
    return res


def run_sea_check(cfg: Config, cases: list[Case], kind: str, headless: bool = False, wait_seconds: float | None = None) -> list[dict]:
    from .nexus.session import NexusSession
    store = Store(cfg.state_dir / "agent.db")
    results: list[dict] = []
    try:
        with NexusSession(cfg, headless=headless) as sess:
            sess.ensure_logged_in()
            ui = UatPages(sess.page, cfg)
            for case in cases:
                try:
                    results.append(check_sea_one(cfg, ui, store, case, kind, wait_seconds))
                except SessionExpired:
                    raise
                except Exception as exc:
                    log.exception("sea data check of %s failed", case.id)
                    results.append({"case_id": case.id, "ipa": "", "source": "", "verdict": "ERROR", "rows": [],
                                    "message": f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"})
    except SessionExpired as exc:
        results.append({"case_id": "-", "ipa": "", "source": "", "verdict": "ERROR", "rows": [], "message": str(exc)})
    return results
