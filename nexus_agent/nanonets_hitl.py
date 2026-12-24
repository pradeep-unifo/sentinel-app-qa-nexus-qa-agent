"""Nanonets extraction validation through the HITL page (user spec 13-Dec-2026; trial 13-Dec, India UNI REG-002 IPA/3432: read-only).

Applies only to Nexus Master and House documents (MAWB, HAWB, MBL, HBL). Never to Invoice, Packing List, Manifest or other documents,
and never to Quadance PROD. Whenever a Master / House field is FAIL or REVIEW after the false-alarm guard, the viewer's
"Verify (HITL)" button is clicked (nexus-app: a page navigation to /email/<id>/documents/<attachment>?mode=extract), the Nanonets
"Final Results" fields are read from the embedded Nanonets page, and each mismatching row is classified:

* Nanonets issue - the Nanonets value does not match the source document;
* Nexus issue    - the Nanonets value matches the document, but the Nexus UI shows a wrong value;
* Passed         - document, Nanonets and Nexus UI agree.

SAFETY (nexus-app v.prod.1.0.7, page.tsx): inside the HITL page "Approve File", "Exit" and the header "Close"/"Back" make Nexus
resync the extraction (POST .../resync-extraction) and overwrite the record. This module therefore never clicks or types anything
inside the Nanonets frame; it only reads text, scrolls the fields list, outlines a field for the screenshot, and leaves by URL
navigation. The session's write guard aborts every non-GET request in any case.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

DOC_TYPES = frozenset({"MAWB", "HAWB", "MBL", "HBL"})            # Master / House only
CLASSES = ("Nanonets issue", "Nexus issue", "Passed")
# How a class is written in every note, report and message (user rule 16-Dec-2026, do not deviate): the team that fixes it
OWNER = {"Nexus issue": "Development team (Nexus)", "Nanonets issue": "Technical team (Nanonets)"}
NOT_FOUND = "Nanonets value not found"
NO_FIELDS = "Nanonets returned no fields"          # the HITL page showed no extracted fields for this document
HITL_BUTTON = re.compile(r"Verify \(HITL\)")
MAX_ROWS = 25                                                    # per document: more means a checker / layout problem

# Nanonets field name -> Nexus label keys (normalised). Generic matching handles the rest (section + label, label alone).
SYNONYMS = {                       # keys = Nanonets field names seen on the HITL page (Air HAWB IPA/3432, Sea MBL IPA/2461), normalised
    # air
    "flightno": ["flightnumber", "flight", "flightno"], "flightdate": ["flightdate", "date"], "carriercode": ["carrier", "carriercode", "airline"],
    "carriername": ["carrier", "carriername", "shippingline"], "departurecode": ["departure", "departurecode", "origin"],
    "portofloading": ["airportofdeparture", "portofloading", "polname", "from", "pol"],
    "portofdestination": ["airportofdestination", "destination", "podname", "to", "portofdischarge", "pod"],
    "freightpayment": ["freightpayment", "freightterms", "freight"], "grossweight": ["grossweight", "weight"],
    "chargeableweight": ["chargeableweight"], "noofpackages": ["pieces", "noofpieces", "packages", "noofpackages", "numberofpieces"],
    "masternumber": ["airwaybillnumber", "masternumber", "mawb", "mawbnumber", "billno"], "housenumber": ["housenumber", "hawb", "hawbnumber", "billno"],
    "natureandquantityofgoods": ["goodsdescription", "description", "natureofgoods", "natureandquantityofgoods"],
    "volumeofgoods": ["volume", "volumeofgoods"], "incoterms": ["incoterm", "incoterms"], "ponumber": ["ponumber", "purchaseorder", "po"],
    "purchaseordernumber": ["ponumber", "purchaseorder", "po"],
    # sea
    "waybillnumber": ["billno", "billofladingnumber", "masterbillofladingnumber", "housebillofladingnumber", "blnumber"],
    "vesselname": ["vessel", "vesselname"], "voyagenumber": ["voyage", "voyageno", "voyagenumber"], "portofdischarge": ["portofdischarge", "pod"],
    "placeofreceipt": ["placeofreceipt"], "placeofdelivery": ["placeofdelivery"], "finaldestination": ["finaldestination"],
    "portoftransshipment": ["portoftransshipment", "transshipment"], "loadtype": ["loadtype", "loadterm"],                     # FCL/LCL, never the container type (16-Dec, JRT-061)
    "containertypeci": ["containertype", "containersizetype"], "containernumberci": ["containerno", "containernumber"],
    "containerqty": ["containerqty", "noofcontainers"], "precarriageby": ["precarriageby", "precarriage"],
    "dateofwaybill": ["dateofissue", "issuedate", "date"], "placeanddateofissue": ["placeofissue", "placeanddateofissue"],
}
PARTIES = ("shipper", "consignee", "notify", "delivery", "freightforwarder", "agent")


def key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _base(nn_label: str) -> tuple[str, str]:
    """('Consignee_Name' -> ('consignee', 'name')), ('FlightNo1' -> ('', 'flightno')), ('ConsigneePostalCode' -> ('consignee', 'postalcode'))."""
    k = key(re.sub(r"\d+$", "", nn_label))
    for p in PARTIES:
        if k.startswith(p) and len(k) > len(p):
            return p, k[len(p):]
    return "", k


def find_value(nn: dict[str, str], section: str, label: str) -> tuple[str | None, str | None]:
    """Nanonets (field, value) for a Nexus row (section + label), or (None, None). 'Segment N' rows -> the field ending in N
    (Segment 2 Flight Number -> FlightNo2); any other section -> the first segment (…1)."""
    sec, lab = key(section), key(label)
    m = re.search(r"segment\s*(\d)", str(section or ""), re.I)
    want = m.group(1) if m else "1"
    party = next((p for p in PARTIES if sec.startswith(p) or p in sec), "")
    best, score = None, 0
    for f in nn:
        p, b = _base(f)
        s = 0
        if party and p == party and (b == lab or b in lab or lab in b) and b:
            s = 10
        elif party and p == party and lab in ("name", "address") and ("address" in b or "name" in b) and lab in b:
            s = 9
        elif not party and not p and (b == lab or b == sec + lab):
            s = 8
        elif not p and lab and lab in SYNONYMS.get(b, []):
            s = 7
        elif not party and not p and len(lab) >= 5 and (lab in b or b in lab):
            s = 4
        n = re.search(r"([1-9])$", f)
        if s and n and n.group(1) != want:                 # another segment's field only when nothing else fits
            s -= 3
        if s > score:
            best, score = f, s
    return (best, nn[best]) if best else (None, None)


# ---------------------------------------------------------------- value comparison (same tolerance as the checker's text rules)
_LEGAL = [(r"\bPVT\b\.?", "PRIVATE"), (r"\bLTD\b\.?", "LIMITED"), (r"\bCORP\b\.?", "CORPORATION"), (r"\bCO\b\.?", "COMPANY")]
ABSENT = re.compile(r"^\s*$|no value found|not printed|not in (the )?document|^-$|^\(empty\)$", re.I)


def _fold(s: str) -> str:
    s = " " + str(s or "").upper() + " "
    for a, b in _LEGAL:
        s = re.sub(a, b, s)
    return s


def _words(s: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", _fold(s))


def _nums(s: str) -> set[float]:
    out = set()
    for m in re.finditer(r"\d[\d.,]*", str(s or "")):
        t = m.group(0).rstrip(".,")
        for c in (t.replace(",", ""), t.replace(".", "").replace(",", ".")):
            try:
                out.add(round(float(c), 3))
            except ValueError:
                pass
    return out


def same(a: str | None, b: str | None) -> bool:
    """True when two values agree: both absent; equal after folding (case, spaces, punctuation, PVT/LTD); one contained in the
    other when it covers at least 60% of it (a box label or a line break around the value); word overlap >= 80% (Jaccard);
    or, for a numeric value, the same number. One shared word is never enough (same party, not a word subset)."""
    a_abs, b_abs = a is None or bool(ABSENT.search(str(a))), b is None or bool(ABSENT.search(str(b)))
    if a_abs or b_abs:
        return a_abs and b_abs
    na, nb = key(_fold(a)), key(_fold(b))
    if not na or not nb:
        return na == nb
    if na == nb:
        return True
    short, long_ = sorted((na, nb), key=len)
    if len(short) >= 3 and short in long_ and len(short) >= 0.6 * len(long_):
        return True
    wa, wb = set(_words(a)), set(_words(b))
    if wa and wb and len(wa & wb) / len(wa | wb) >= 0.8:
        return True
    if re.fullmatch(r"[\d.,\s]+[A-Z]*", str(a).upper().strip()) and re.fullmatch(r"[\d.,\s]+[A-Z]*", str(b).upper().strip()):
        return bool(_nums(a) & _nums(b))
    return False


def on_page(v: str | None, page_text: str | None) -> bool:
    """The whole value is printed on the page as one phrase of whole words (case, spaces and punctuation ignored; at least 4
    characters), so a truncated value ('OGISTEED' for 'LOGISTEED') does not match.
    Used when the checker's reading of the box may itself be wrong (scans, layout text)."""
    if not page_text or v is None or ABSENT.search(str(v)):
        return False
    w = _words(v)
    if len("".join(w)) < 4:
        return False
    rx = r"(?<![A-Z0-9])" + r"[^A-Z0-9]*".join(map(re.escape, w)) + r"(?![A-Z0-9])"      # whole words: 'OGISTEED' is not 'LOGISTEED'
    return re.search(rx, _fold(page_text)) is not None


def classify(document: str | None, nexus: str | None, nanonets: str | None, found: bool = True, page_text: str | None = None) -> str:
    """Nanonets issue / Nexus issue / Passed (user spec 13-Dec). With page_text, a value printed on the page as one phrase also
    counts as matching the document."""
    if not found:
        return NOT_FOUND
    if not (same(nanonets, document) or on_page(nanonets, page_text)):
        return "Nanonets issue"
    if not (same(nexus, document) or on_page(nexus, page_text)):
        return "Nexus issue"
    return "Passed"


# ---------------------------------------------------------------- reading the Nanonets HITL page (read-only)
_READ_JS = """() => {
  // Nanonets 'Final Results' rows (probe 13-Dec, IPA/3432): the value box carries data-testid="label_box_div_<FieldName>".
  // The list is virtualised, so only rows near the viewport exist; the caller scrolls and reads repeatedly.
  const res = {};
  document.querySelectorAll('[data-testid^="label_box_div_"]').forEach(e => {
    res[e.getAttribute('data-testid').slice('label_box_div_'.length)] = (e.innerText || '').trim();
  });
  return res;
}"""

_SCROLL_JS = """(step) => {
  const box = document.querySelector('[data-testid^="label_box_div_"]');
  let sc = box; while (sc && !(sc.scrollHeight > sc.clientHeight + 20 && getComputedStyle(sc).overflowY !== 'visible')) sc = sc.parentElement;
  if (!sc) return -1;
  if (step === 0) { sc.scrollTop = 0; return 0; }
  const before = sc.scrollTop; sc.scrollTop = before + sc.clientHeight * 0.7; return sc.scrollTop > before ? 1 : 0;
}"""

_MARK_JS = """async (name) => {
  // outline only (a local style change for the screenshot); the row's 'Mark this data as correct' tick is never touched
  document.querySelectorAll('[data-qa-hitl]').forEach(x => { x.style.outline = ''; x.removeAttribute('data-qa-hitl'); });
  const box = document.querySelector('[data-testid="label_box_div_' + name + '"]');
  if (!box) {                                           // a line-item column (spec 16-Dec): scroll its table sideways to it,
    const m = name.match(/^(.*?)(?:_(\\d+))?$/), col = m[1], row = Number(m[2] || 1);    // outline the header and the row's cell
    const sleep = ms => new Promise(r => setTimeout(r, ms));
    const find = () => Array.from(document.querySelectorAll('[role=combobox] input')).find(e => (e.value || '').trim() === col);
    const scrollers = new Set();
    document.querySelectorAll('[role=combobox] input').forEach(h => { let p = h.parentElement;
      while (p && !(p.scrollWidth > p.clientWidth + 20 && getComputedStyle(p).overflowX !== 'visible')) p = p.parentElement;
      if (p) scrollers.add(p); });
    let h = find();
    for (const sc of scrollers) {
      if (h) break;
      sc.scrollLeft = 0; await sleep(300);
      for (let i = 0; i < 40 && !(h = find()); i++) {
        const before = sc.scrollLeft; sc.scrollLeft = before + sc.clientWidth * 0.6; await sleep(350);
        if (sc.scrollLeft <= before) { h = find(); break; }
      }
    }
    if (!h) return false;
    const head = h.closest('[role=combobox]') || h;
    head.scrollIntoView({block: 'center', inline: 'center'}); await sleep(300);
    const hr = h.getBoundingClientRect();
    const cells = Array.from(document.querySelectorAll('input')).filter(e => !e.closest('[role=combobox]') && e.type !== 'hidden')
      .map(e => [e, e.getBoundingClientRect()]).filter(([e, r]) => r.width && Math.abs(r.x - hr.x) < 20 && r.y > hr.y)
      .sort((a, b) => a[1].y - b[1].y);
    const marks = [head];
    if (cells[row - 1]) marks.push(cells[row - 1][0].parentElement || cells[row - 1][0]);
    marks.forEach(x => { x.setAttribute('data-qa-hitl', '1'); x.style.outline = '3px solid #e11d48'; });
    return true;
  }
  const row = box.closest('[data-index]') || box;
  row.scrollIntoView({block: 'center'}); row.setAttribute('data-qa-hitl', '1'); row.style.outline = '3px solid #e11d48';
  return true;
}"""


def _frame(page, wait_ms: int = 30000):
    waited = 0
    while waited <= wait_ms:
        for f in page.frames:
            if "nanonets.com" in (f.url or ""):
                return f
        page.wait_for_timeout(1000)
        waited += 1000
    return None


def read_fields(frame) -> dict[str, str]:
    """All Nanonets 'Final Results' fields (name -> value). Scrolls the fields list (scrolling only, nothing clicked or typed)."""
    fields: dict[str, str] = {}
    try:
        frame.evaluate(_SCROLL_JS, 0)
        for _ in range(30):
            frame.page.wait_for_timeout(400)
            for k, v in (frame.evaluate(_READ_JS) or {}).items():
                if k not in fields or (not fields[k] and v):
                    fields[k] = v
            if frame.evaluate(_SCROLL_JS, 1) != 1:
                frame.page.wait_for_timeout(400)
                for k, v in (frame.evaluate(_READ_JS) or {}).items():
                    fields.setdefault(k, v)
                break
        frame.evaluate(_SCROLL_JS, 0)
    except Exception as exc:
        log.warning("reading the Nanonets fields failed: %s", str(exc).splitlines()[0][:120])
    return fields


_TABLES_JS = """async () => {
  // Nanonets 'Line items' tables (probe 16-Dec, SEA-REG-006 IPA/3610 House): the header row is one Autocomplete input per column
  // (value = column name, e.g. measurement_LI, VolumeOfGoodsValue); each data cell is a plain input placed under its column.
  // Columns further right render only after a horizontal scroll, so every scroller is stepped through (scrollLeft only).
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const heads = () => Array.from(document.querySelectorAll('[role=combobox] input'));
  const cols = {};                                    // column name -> {row offset (px below its header): value}
  const read = () => {
    const hs = heads().map(h => { const r = h.getBoundingClientRect(); return {name: (h.value || '').trim(), x: r.x, y: r.y}; })
                      .filter(h => h.name);
    document.querySelectorAll('input').forEach(e => {
      if (e.closest('[role=combobox]') || e.closest('.MuiSlider-root') || e.type === 'hidden') return;
      const r = e.getBoundingClientRect(); if (!r.width) return;
      const above = hs.filter(h => Math.abs(h.x - r.x) < 20 && h.y < r.y);
      if (!above.length) return;
      const h = above.reduce((a, b) => (b.y > a.y ? b : a));
      const off = Math.round(r.y - h.y);
      (cols[h.name] = cols[h.name] || {})[off] = (e.value || '').trim();
    });
  };
  const scrollers = new Set();
  heads().forEach(h => { let p = h.parentElement;
    while (p && !(p.scrollWidth > p.clientWidth + 20 && getComputedStyle(p).overflowX !== 'visible')) p = p.parentElement;
    if (p) scrollers.add(p); });
  read();
  for (const sc of scrollers) {
    const start = sc.scrollLeft;
    for (let i = 0; i < 40; i++) {
      const before = sc.scrollLeft; sc.scrollLeft = before + sc.clientWidth * 0.6; await sleep(350); read();
      if (sc.scrollLeft <= before) break;
    }
    sc.scrollLeft = start;
  }
  const out = {};
  for (const [name, rows] of Object.entries(cols)) {
    Object.keys(rows).map(Number).sort((a, b) => a - b).forEach((off, i) => { out[i ? name + '_' + (i + 1) : name] = rows[off]; });
  }
  return out;
}"""


def read_tables(frame) -> dict[str, str]:
    """Nanonets line-item table cells: column name -> row-1 value (column_2, column_3 … for further rows).
    Scrolls the tables sideways only; nothing is clicked, focused or typed."""
    try:
        return {str(k): str(v) for k, v in (frame.evaluate(_TABLES_JS) or {}).items()}
    except Exception as exc:
        log.warning("reading the Nanonets line-item tables failed: %s", str(exc).splitlines()[0][:120])
        return {}


_BILL_FIELDS = ("waybillnumber", "masternumber", "housenumber", "airwaybillnumber", "mawbnumber", "hawbnumber", "blnumber",
                "billofladingnumber")


_MASTER_FIELDS = ("masternumber", "mawbnumber")


def bill_mismatch(nn: dict[str, str], bill_no: str | None, doc_type: str = "", header: str = "") -> str:
    """'' when the HITL page belongs to the expected Master / House (or cannot be told); else the bill number(s) Nanonets shows.
    Guards spec point 4: the right document preview must be the one verified. On a House page the Master number is printed too
    (an air HAWB's top line '020 NCE 27293980'), so for a House it is not taken as the page's own bill (LIN PROD REG-001, 16-Dec)."""
    want = key(bill_no)
    if len(want) < 5 or want in key(header):                     # the HITL page names its file '...-HAWB-ONAE26049373.pdf': that decides
        return ""
    house = str(doc_type).upper() in ("HBL", "HAWB", "HOUSE")
    seen = [v for f, v in nn.items() if key(re.sub(r"\d+$", "", f)) in _BILL_FIELDS and key(v)
            and not (house and key(re.sub(r"\d+$", "", f)) in _MASTER_FIELDS)]
    if not seen or any(want in key(v) or key(v) in want for v in seen if len(key(v)) >= 5):
        return ""
    return ", ".join(dict.fromkeys(seen))


# spec 16-Dec, step 3: final validation status wording per class
STATUS = {"Nexus issue": "Investigate: Nexus differs from the document, Nanonets matches it",
          "Nanonets issue": "Review: Nanonets also differs from the document",
          "Passed": "Passed: document, Nanonets and Nexus agree",
          NOT_FOUND: "Review: Nanonets value not found", NO_FIELDS: "Review: Nanonets returned no fields"}


def open_hitl(page, button_wait_ms: int = 8000):
    """Clicks the viewer's 'Verify (HITL)' button (the only click; a navigation) and returns the Nanonets frame, or (None, reason)."""
    btn = page.get_by_role("button", name=HITL_BUTTON)
    try:
        btn.first.wait_for(state="visible", timeout=button_wait_ms)
    except Exception:
        return None, "no 'Verify (HITL)' button for this document (permission shipments.otherFeatures.verifyHitl or tenant setting)"
    btn.first.click()
    page.wait_for_timeout(3000)
    if page.get_by_text("document verification (HITL)", exact=False).count():
        return None, "no access to the HITL page for this account"
    fr = _frame(page)
    if fr is None:
        return None, "the Nanonets page did not load"
    page.wait_for_timeout(6000)                                   # fields render after the frame loads
    return fr, ""


def leave(page, url: str | None) -> None:
    """Leaves the HITL page by URL navigation: never through Approve File / Exit / Close / Back (those resync = write)."""
    try:
        page.goto(url or "about:blank", wait_until="domcontentloaded", timeout=60000)
    except Exception as exc:
        log.warning("leaving the HITL page: %s", str(exc).splitlines()[0][:120])
        page.goto("about:blank")


def annotate(rows: list[dict], nn: dict[str, str], *, doc_key: str, nexus_key: str, result_key: str, frame=None, shot=None,
             folder: Path | None = None, prefix: str = "", page_text: str | None = None) -> int:
    """Adds nanonets_field / nanonets_value / defect_class (and a screenshot) to every FAIL / REVIEW row. Returns rows classified."""
    n = 0
    for r in rows:
        if r.get(result_key) not in ("FAIL", "REVIEW") or n >= MAX_ROWS:
            continue
        label = (r.get("label") or str(r.get("field", "")).split("·")[-1]).strip()
        f, v = find_value(nn, r.get("section", ""), label)
        r["nanonets_field"], r["nanonets_value"] = f or "", v if v is not None else ""
        r["defect_class"] = NO_FIELDS if not nn else classify(r.get(doc_key), r.get(nexus_key), v, found=f is not None, page_text=page_text)
        r["hitl_status"] = STATUS.get(r["defect_class"], r["defect_class"])
        if frame is not None and shot is not None and folder is not None and f:
            try:
                frame.evaluate(_SCROLL_JS, 0)
                for _ in range(30):
                    if frame.evaluate(_MARK_JS, f) or frame.evaluate(_SCROLL_JS, 1) != 1:
                        break
                    frame.page.wait_for_timeout(300)
                frame.page.wait_for_timeout(400)
                p = folder / f"{prefix}_hitl_{re.sub(r'[^A-Za-z0-9]+', '_', f)[:50]}.png"
                shot(p)
                r["hitl_shot"] = str(p)
            except Exception as exc:
                log.warning("HITL screenshot of %s failed: %s", f, str(exc).splitlines()[0][:120])
        n += 1
    return n


MAX_DROP_SHOTS = 10                                              # Rule A screenshots per document


def _shot_field(frame, f: str, shot, folder: Path, prefix: str):
    frame.evaluate(_SCROLL_JS, 0)
    for _ in range(30):
        if frame.evaluate(_MARK_JS, f) or frame.evaluate(_SCROLL_JS, 1) != 1:
            break
        frame.page.wait_for_timeout(300)
    frame.page.wait_for_timeout(400)
    p = folder / f"{prefix}_hitl_{re.sub(r'[^A-Za-z0-9]+', '_', f)[:50]}.png"
    shot(p)
    return str(p)


def lower_passed(rows: list[dict]) -> int:
    """Rule B (step 2, 24-Dec-2026): a FAIL whose Nexus value Nanonets classifies 'Passed' (Nanonets and Nexus both match the
    document / are printed on the page) becomes REVIEW: the checker read the wrong box. Never PASS (the golden set has a real bug
    with 'Passed'), and never when Nexus shows nothing. Returns rows changed."""
    n = 0
    for r in rows:
        if r.get("result") == "FAIL" and r.get("defect_class") == "Passed" and " ".join(str(r.get("shown_in_nexus", "")).split()):
            r["result_v1"] = r.get("result_v1") or "FAIL"
            r["result"] = "REVIEW"
            r["note"] = (r.get("note") or "") + " [nanonets: FAIL -> REVIEW; Nanonets and Nexus agree and the value is on the document]"
            n += 1
    return n


_CODE_LABELS = re.compile(r"^(from|to|carrier code|.*\bunit)$", re.I)       # codes / units: Nanonets gives names or the number


def comparable(label: str, field: str, nn_field: str, nn_value: str | None) -> bool:
    """Is this Nanonets field a fair third source for this Nexus field? Not for codes vs names (FRA vs FRANKFURT), unit fields,
    a Segment 2+ field matched to an unsegmented Nanonets field (PortofLoading), or a date Nanonets gives as the day only."""
    if _CODE_LABELS.match(label.strip()):
        return False
    m = re.search(r"segment\s*(\d+)", field or "", re.I)
    if m and m.group(1) not in (nn_field or ""):       # a leg field vs an unsegmented Nanonets field: only leg 1's departure is the same
        if not (m.group(1) == "1" and re.search(r"polname|departure", label, re.I)):
            return False
    if re.search(r"date", label, re.I) and len(re.sub(r"\D", "", nn_value or "")) < 6:
        return False
    return True


def annotate_all(rows: list[dict], nn: dict[str, str], page_text: str | None = None, frame=None, shot=None,
                 folder: Path | None = None, prefix: str = "") -> dict:
    """Step 2 (user go 24-Dec-2026): the Nanonets value of EVERY field read on this HITL visit, not only the flagged ones.
    Adds nanonets_field / nanonets_value / nanonets_agree to unflagged rows. Rule A: the bill was not read (INFO / NOT_VERIFIABLE),
    Nexus is blank, and Nanonets has a value that is printed on the document -> REVIEW, 'Nexus issue' (Nexus dropped the value).
    Pairs that are not comparable (codes vs names, units, Segment 2+ vs an unsegmented field, day-only dates) get 'n/a'. Returns counts."""
    c = {"compared": 0, "agree": 0, "differ": 0, "dropped": 0}
    if not nn:
        return c
    shots = 0
    for r in rows:
        if r.get("result") in ("FAIL", "REVIEW") or r.get("defect_class"):
            continue
        label = (r.get("label") or str(r.get("field", "")).split("·")[-1]).strip()
        f, v = find_value(nn, r.get("section", ""), label)
        if f is None:
            continue
        nexus = " ".join(str(r.get("shown_in_nexus", "")).split())
        r["nanonets_field"], r["nanonets_value"] = f, v or ""
        if not comparable(label, r.get("field", ""), f, v):
            r["nanonets_agree"] = "n/a"
            continue
        c["compared"] += 1
        agree = same(v, nexus) or (ABSENT.match(v or "") is not None and not nexus)
        r["nanonets_agree"] = "yes" if agree else "no"
        c["agree" if agree else "differ"] += 1
        if agree:
            continue
        podel = re.search(r"place\s*of\s*delivery|final\s*destination|^place$", label, re.I) or \
            re.search(r"placeofdelivery|finaldestination", key(f))       # blank PoDel / Final Destination is accepted (project rule)
        if r.get("result") in ("INFO", "NOT_VERIFIABLE") and not nexus and not podel and not ABSENT.match(v or "") and on_page(v, page_text):
            r["result_v1"], r["result"] = r["result"], "REVIEW"
            r["defect_class"] = "Nexus issue"
            r["hitl_status"] = "Investigate: Nexus is blank, Nanonets has the value printed on the document"
            r["note"] = (r.get("note") or "") + (f" [nanonets: {r['result_v1']} -> REVIEW; Nexus is blank, Nanonets {f}='{str(v)[:60]}' "
                                                 "is printed on the document -> Development team (Nexus) dropped it?]")
            c["dropped"] += 1
            if frame is not None and shot is not None and folder is not None and shots < MAX_DROP_SHOTS:
                try:
                    r["hitl_shot"] = _shot_field(frame, f, shot, folder, prefix)
                    shots += 1
                except Exception as exc:
                    log.warning("HITL screenshot of %s failed: %s", f, str(exc).splitlines()[0][:120])
    return c


def note_text(r: dict) -> str:
    if not r.get("defect_class"):
        return ""
    if r["defect_class"] == NOT_FOUND:
        return " | Nanonets (HITL): field not found"
    return f" | Nanonets (HITL) {r.get('nanonets_field')}='{str(r.get('nanonets_value', ''))[:80]}' -> {OWNER.get(r['defect_class'], r['defect_class'])}"


def check(ui, rows: list[dict], folder: Path, prefix: str, doc_type: str, enabled: bool = True, page_text: str | None = None,
          bill_no: str | None = None, all_fields: bool = True) -> dict:
    """Regression step, called right after field_shots.capture() while the viewer shows this Master / House.
    Spec 13-Dec / 16-Dec: Document vs Nexus first; only when a field is FAIL / REVIEW is 'Verify (HITL)' clicked (once per
    document). The header Fields and the line-item tables are read, and the page is checked to be the same bill (bill_no)
    before any row is classified. Never raises; returns {'status', 'classified', 'reason'} and writes the result into the rows."""
    out = {"status": "skipped", "classified": 0, "reason": ""}
    if not enabled or doc_type not in DOC_TYPES:
        out["reason"] = "not a Master / House document" if enabled else "switched off (validation.nanonets_hitl)"
        return out
    todo = [r for r in rows if r.get("result") in ("FAIL", "REVIEW")]
    if not todo and not all_fields:                     # step 2 (24-Dec): with all_fields the HITL page is read for every Master / House
        out["reason"] = "no mismatch"
        return out
    page = ui.page
    back = page.url
    try:
        frame, why = open_hitl(page)
        if frame is None:
            out.update(status="not available", reason=why)
            for r in todo:
                r["note"] = (r.get("note") or "") + f" | Nanonets (HITL): not checked ({why})"
            return out
        page.wait_for_timeout(1000)
        ui.screenshot(folder / f"{prefix}_hitl_page.png")
        nn = read_fields(frame)
        out["fields_read"] = len(nn)
        tables = read_tables(frame)
        out["table_cells_read"] = len(tables)
        for k, v in tables.items():                                 # a header Field wins over a table column of the same name
            nn.setdefault(k, v)
        out["nanonets"] = nn
        try:                                                        # the document name the Nanonets page shows (file name with the bill)
            header = " ".join([page.title() or ""] + [t for t in frame.locator("body").inner_text(timeout=3000).splitlines()[:6]])
        except Exception:
            header = ""
        other = bill_mismatch(nn, bill_no, doc_type, header)
        if other:                                                   # spec point 4: never classify against another document
            why = f"the HITL page shows bill {other}, not {bill_no}"
            out.update(status="wrong document", reason=why)
            for r in todo:
                r["note"] = (r.get("note") or "") + f" | Nanonets (HITL): not checked ({why})"
            return out
        out["classified"] = annotate(rows, nn, doc_key="expected_from_document", nexus_key="shown_in_nexus", result_key="result",
                                     frame=frame, shot=ui.screenshot, folder=folder, prefix=prefix, page_text=page_text)
        for r in todo:
            r["note"] = (r.get("note") or "") + note_text(r)
        out["lowered"] = lower_passed(todo)
        if all_fields:
            out["all_fields"] = annotate_all(rows, nn, page_text, frame=frame, shot=ui.screenshot, folder=folder, prefix=prefix)
        out["status"] = "done"
    except Exception as exc:                                        # evidence must never break a check
        log.warning("Nanonets HITL check failed: %s", str(exc).splitlines()[0][:160])
        out.update(status="error", reason=f"{type(exc).__name__}: {str(exc).splitlines()[0][:120]}")
    finally:
        leave(page, back)
    return out
