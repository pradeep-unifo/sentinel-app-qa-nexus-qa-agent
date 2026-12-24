"""Step 4 of the checker plan (user go 24-Dec-2026): a second, independent OCR engine (Tesseract) votes on scanned-page rows.

RapidOCR (ocr.py) reads scanned pages; its character errors ('0' for 'O', a dropped letter) make REVIEW rows. Tesseract uses a
different model family, so the two engines rarely make the same mistake. A REVIEW row from a scanned page is lowered to PASS only when
  1. Tesseract reads the Nexus value on the same page (whole words, folded), AND
  2. RapidOCR's reading is a near-miss of the Nexus value (similarity >= NEAR): the same value with a character error.
A different value (low similarity) stays REVIEW, FAIL rows are not touched (scans never FAIL), nothing is ever raised.
Free and local: Tesseract (tesseract-ocr system package) + pytesseract. Without Tesseract this step does nothing.
The Tesseract text is cached next to the RapidOCR cache (state/ocr_cache/<hash>_<page>_tess.txt)."""
from __future__ import annotations

import difflib
import hashlib
import logging
import re
import shutil
from pathlib import Path

from .ocr import CACHE, ocr_page

log = logging.getLogger(__name__)
NEAR = 0.8


def available() -> bool:
    try:
        import pytesseract  # noqa: F401
        return shutil.which("tesseract") is not None
    except Exception:
        return False


_LEGAL = [(r"\bPVT\b\.?", "PRIVATE"), (r"\bLTD\b\.?", "LIMITED"), (r"\bCO\b\.?", "COMPANY"), (r"\bCORP\b\.?", "CORPORATION"),
          (r"\bINT'?L\b\.?", "INTERNATIONAL")]


def _fold(s: str) -> str:
    s = (s or "").upper()
    for rx, rep in _LEGAL:
        s = re.sub(rx, rep, s)
    return re.sub(r"[^A-Z0-9]+", " ", s).strip()


def tess_page(pdf_bytes: bytes, index: int) -> str:
    """Tesseract text of one page, turned like the RapidOCR read (its cached rotation). Cached by (file hash, page)."""
    key = hashlib.sha1(pdf_bytes).hexdigest()[:16]
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{key}_{index}_tess.txt"
    if f.exists():
        return f.read_text(encoding="utf-8")
    import pypdfium2 as pdfium
    import pytesseract
    rot = (ocr_page(pdf_bytes, index) or {}).get("rotation", 0)
    img = pdfium.PdfDocument(pdf_bytes)[index].render(scale=2.5).to_pil().convert("RGB")
    if rot:
        img = img.rotate(rot, expand=True)
    txt = pytesseract.image_to_string(img, config="--psm 3")
    f.write_text(txt, encoding="utf-8")
    return txt


def on_page(value: str, text: str) -> bool:
    """The value printed on the page as one phrase (folded); a long text value (goods description, > 30 chars) by its first 4 words."""
    v = _fold(value)
    if not v:
        return False
    t = _fold(text)
    if re.search(rf"(?<![A-Z0-9]){re.escape(v)}(?![A-Z0-9])", t):
        return True
    w = v.split()
    if len(v) > 30 and len(w) >= 4 and len(" ".join(w[:4])) >= 15:
        return re.search(rf"(?<![A-Z0-9]){re.escape(' '.join(w[:4]))}(?![A-Z0-9])", t) is not None
    return False


def near(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _fold(a), _fold(b)).ratio()


_CODE = re.compile(r"[A-Z]{2,4}(_[A-Z]{2})?")             # units / Nexus codes (KGS, CBM, VIR_WW): never matched by look-up
NOT_FOUND = re.compile(r"not found in the scan|^\s*$", re.I)


def specific(value: str) -> bool:
    """A value specific enough that finding it on the page means it is printed there: >= 6 letters/digits with a letter,
    not a unit / code word and not a number or date (those match by chance)."""
    v = _fold(value)
    if len(v.replace(" ", "")) < 6 or not re.search(r"[A-Z]", v):
        return False
    if re.fullmatch(r"[\d\s./:-]+", value or "") or re.search(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", value or ""):
        return False
    return v not in {"FREIGHT PREPAID", "FREIGHT COLLECT", "CONNECTING", "DIRECT"}


def recheck(rows: list[dict], pdf_path: Path | None, pages_1based: list[int] | None, scanned: bool) -> int:
    """Votes on REVIEW rows of a scanned document. Returns rows lowered to PASS."""
    if not scanned or not pdf_path or not pages_1based or not available():
        return 0
    todo = [r for r in rows if r.get("result") == "REVIEW" and not r.get("party_check")
            and " ".join(str(r.get("shown_in_nexus", "")).split()) and " ".join(str(r.get("expected_from_document", "")).split())]
    if not todo:
        return 0
    try:
        data = Path(pdf_path).read_bytes()
        text = "\n".join(tess_page(data, p - 1) for p in pages_1based)
    except Exception as exc:                                  # a second reader must never break a check
        log.warning("Tesseract read failed: %s", str(exc).splitlines()[0][:120])
        return 0
    from .master_check import _found_in_scan, tokens            # the same look-up ocr_adjust does on the RapidOCR text
    flat, toks = " ".join(text.upper().split()), tokens(text)
    nums = {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", text) if x.replace(",", "").replace(".", "", 1).isdigit()}
    n = 0
    for r in todo:
        nexus, doc = str(r["shown_in_nexus"]), str(r["expected_from_document"])
        ok, how = _found_in_scan(nexus.strip(), flat, toks, nums, r.get("field", ""))
        if ok and (specific(nexus) or NOT_FOUND.search(doc)) and not _CODE.fullmatch(nexus.strip()):
            r["result_v1"] = r.get("result_v1") or "REVIEW"
            r["result"] = "PASS"
            r["note"] = (r.get("note") or "") + f" [ocr2: REVIEW -> PASS; found in the Tesseract text of the scanned page ({how})]"
            n += 1
            continue
        if NOT_FOUND.search(doc) and specific(nexus) and on_page(nexus, text):
            r["result_v1"] = r.get("result_v1") or "REVIEW"
            r["result"] = "PASS"
            r["note"] = (r.get("note") or "") + (f" [ocr2: REVIEW -> PASS; RapidOCR did not find it, Tesseract reads '{nexus[:60]}' "
                                                 "on the page (the same look-up ocr_adjust does on the RapidOCR text)]")
            n += 1
            continue
        sim = near(doc, nexus)
        if len(_fold(nexus)) >= 3 and sim >= NEAR and on_page(nexus, text):
            r["result_v1"] = r.get("result_v1") or "REVIEW"
            r["result"] = "PASS"
            r["note"] = (r.get("note") or "") + (f" [ocr2: REVIEW -> PASS; Tesseract reads '{nexus[:60]}' on the page and RapidOCR's "
                                                 f"'{doc[:60]}' is the same value with a character error ({sim:.0%})]")
            n += 1
    return n
