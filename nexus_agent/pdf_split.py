"""Splits one consolidated PDF into separate documents (MBL, HBL, invoice, ...) by page text,
and reads the shipment reference from the PDF text."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

from pypdf import PdfReader, PdfWriter

from .config import Config
from .debit_rule import is_agent_bill


@dataclass
class Part:
    label: str          # MBL / HBL / INVOICE / PACKING / OTHER
    pages: list[int]    # 0-based page indexes

    @property
    def page_range(self) -> str:
        return f"{self.pages[0] + 1}-{self.pages[-1] + 1}" if len(self.pages) > 1 else str(self.pages[0] + 1)


def page_texts(pdf_bytes: bytes, ocr: bool = False) -> list[str]:
    """Text of every page. ocr=True reads pages that have no text layer (scans) with OCR (used when checking, not when sending)."""
    texts = [(p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf_bytes)).pages]
    if ocr:
        from . import ocr as _ocr
        texts = [t if len(t.strip()) >= 25 else (_ocr.page_text(pdf_bytes, i) or t) for i, t in enumerate(texts)]
    return texts


def page_texts_layout(pdf_bytes: bytes, ocr: bool = False) -> list[str]:
    """Like page_texts but read with pdfplumber, which keeps the reading order of Sea bills (pypdf scrambles the first lines)."""
    import pdfplumber
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        texts = [(pg.extract_text() or "") for pg in pdf.pages]
    if ocr:
        from . import ocr as _ocr
        texts = [t if len(t.strip()) >= 25 else (_ocr.page_text(pdf_bytes, i) or t) for i, t in enumerate(texts)]
    return texts


def classify_page(text: str, keywords: dict[str, list[str]]) -> str | None:
    """First type (config order) whose phrase occurs on the page. A `_WEAK` / `__n` suffix only sets priority."""
    flat = " ".join(text.split())
    squashed = re.sub(r"\s+", "", text).upper()          # catches letter-spaced headings: C A R G O ...
    for label, phrases in keywords.items():
        for ph in phrases:
            if re.search(r"(?<![A-Z0-9])" + re.escape(ph) + r"(?![A-Z0-9])", flat, re.IGNORECASE):
                return re.sub(r"(_WEAK|__\d+)$", "", label)
            if len(ph) >= 8 and re.sub(r"\s+", "", ph).upper() in squashed:
                return re.sub(r"(_WEAK|__\d+)$", "", label)
    return None


def page_labels(texts: list[str], keywords: dict[str, list[str]]) -> list[str | None]:
    """Per-page type. An air waybill form that quotes a MAWB or HAWB is a house bill; otherwise the first
    such form is the master and later ones are houses."""
    labels = [classify_page(t, keywords) for t in texts]
    for i, lb in enumerate(labels):
        if lb == "AWBFORM":
            is_house = re.search(r"(?<![A-Z0-9])(?:MAWB|HAWB)", texts[i], re.IGNORECASE) is not None
            labels[i] = "HBL" if is_house or "MBL" in labels[:i] else "MBL"
    return labels


def file_page_labels(cfg, path, texts: list[str]) -> list[str | None]:
    """page_labels(), unless the tenant names the page types of this sample file (settings pdf_split.page_types, key
    '<case folder>/<file name>'): forms whose titles are printed as an image (DXB-003 AWB) or scans OCR cannot type (01 Dec 2026)."""
    pt = (cfg.settings.get("pdf_split", {}).get("page_types") or {}).get(f"{path.parent.name}/{path.name}")
    if pt:
        return (list(pt) + [None] * len(texts))[:len(texts)]
    return page_labels(texts, cfg.settings["pdf_split"]["keywords"])


def detect_parts(texts: list[str], keywords: dict[str, list[str]], labels: list[str | None] | None = None) -> list[Part]:
    """Consecutive pages of the same type form one document. Unmatched pages continue the previous document."""
    parts: list[Part] = []
    for i, label in enumerate(labels if labels is not None else page_labels(texts, keywords)):
        label = label or (parts[-1].label if parts else "OTHER")
        if parts and parts[-1].label == label:
            parts[-1].pages.append(i)
        else:
            parts.append(Part(label, [i]))
    return parts


def _gapped(phrase: str, text: str, gap: int = 80) -> bool:
    """A multi-word title whose words are printed apart: 'EXPRESS BILL OF 302392/2026/GE / MEKAR SRL / LADING' (the bill number and the
    consignor sit between the words in the layout text, SEA-DXB-001, 28 Nov 2026). Words in order, at most `gap` characters apart."""
    words = phrase.split()
    if len(words) < 2:
        return False
    pat = r"(?<![A-Z0-9])" + (r"(?![A-Z0-9])[\s\S]{0,%d}?(?<![A-Z0-9])" % gap).join(re.escape(w) for w in words) + r"(?![A-Z0-9])"
    return re.search(pat, text, re.IGNORECASE) is not None


def sea_page_labels(texts: list[str], sea: dict, state: dict | None = None) -> list[str | None]:
    """Per-page type for a Sea PDF. The first carrier form is the MASTER; a later carrier form that is not a
    continuation or a copy of the master's first page is a HOUSE, and so is a page that starts with the
    forwarder's own reference or says HOUSE BILL OF LADING. Blank pages return None (they continue the previous document)."""
    house_ref = re.compile(sea["house_ref_pattern"])
    n = sea.get("head_chars", 300)
    has = lambda phrases, text: any(re.search(r"(?<![A-Z0-9])" + re.escape(p) + r"(?![A-Z0-9])", text, re.IGNORECASE) for p in phrases)
    labels: list[str | None] = []
    state = {} if state is None else state           # shared by the files of one sample: a bill in a LATER file is a house
    master_first = state.get("master_first")
    for t in texts:
        lines = [l.strip() for l in t.splitlines() if l.strip()]
        if not lines:
            labels.append(None)
            continue
        first, head = lines[0], " ".join(t.split())[:n]
        if has(sea["debitnote"], head):
            labels.append("DEBITNOTE")
        elif is_agent_bill(t, sea.get("agent_bill_to") or [], sea.get("agent_bill_starts") or []):   # INVOICE with LOGISTEED EXPRESS = Debit Note
            labels.append("DEBITNOTE")
        elif has(sea["packing"], head):
            labels.append("PACKING")
        elif has(sea["invoice"], head):
            labels.append("INVOICE")
        elif has(sea["manifest"], head) and not has(sea["carrier_form"], head):
            labels.append("MANIFEST")
        elif house_ref.match(first) or re.search(r"HOUSE\s+BILL\s+OF\s+LAD", head, re.IGNORECASE):
            labels.append("HBL")
        elif any(first.upper().startswith(c.upper()) for c in sea["continuation_starts"]):
            labels.append(None)                                  # page 2+ of the previous bill
        elif any(c in t[:600].upper() for c in sea["carrier_form"]) or any(_gapped(c, t[:600]) for c in sea["carrier_form"]):   # SEAWAYBILL, WAYBILL, BILL OF (..) LADING
            if master_first is None:
                master_first = first
                labels.append("MBL")
            else:
                labels.append("MBL" if first == master_first else "HBL")
        else:
            labels.append(None)
    state["master_first"] = master_first
    return labels


def file_parts_sea(cfg, path, texts: list[str], sea: dict, state: dict | None = None) -> list[Part]:
    """detect_parts_sea(), unless the tenant names this sample file's page types (settings pdf_split.page_types, key
    '<case folder>/<file name>'): a carrier appendix read as a bill, an MTD or a scanned HBL the layout rules miss (02 Dec 2026).
    'OTHER' pages belong to no document; a missing / null entry continues the previous page's document."""
    pt = (cfg.settings.get("pdf_split", {}).get("page_types") or {}).get(f"{path.parent.name}/{path.name}")
    if not pt:
        return detect_parts_sea(texts, sea, state)
    parts: list[Part] = []
    for i, label in enumerate((list(pt) + [None] * len(texts))[:len(texts)]):
        label = label or (parts[-1].label if parts else "OTHER")
        if parts and parts[-1].label == label:
            parts[-1].pages.append(i)
        else:
            parts.append(Part(label, [i]))
    if state is not None and any(x.label == "MBL" for x in parts):
        state.setdefault("master_first", "(page_types)")
    return parts


def detect_parts_sea(texts: list[str], sea: dict, state: dict | None = None) -> list[Part]:
    parts: list[Part] = []
    for i, label in enumerate(sea_page_labels(texts, sea, state)):
        label = label or (parts[-1].label if parts else "OTHER")
        if parts and parts[-1].label == label:
            parts[-1].pages.append(i)
        else:
            parts.append(Part(label, [i]))
    return parts


def find_hawbs(texts: list[str], parts: list[Part], cfg: Config) -> list[str]:
    """HAWB numbers read after 'HAWB No:' style labels (token must contain a digit); HBL pages first."""
    pat = re.compile(cfg.settings["pdf_split"]["hawb_label_pattern"], re.IGNORECASE)
    hbl = [i for p in parts if p.label == "HBL" for i in p.pages]
    order = hbl + [i for i in range(len(texts)) if i not in hbl]
    found: list[str] = []
    for i in order:
        for m in pat.finditer(" ".join(texts[i].split())):
            tok = re.sub(r"\s+", "", m.group(1)).upper().removesuffix("MAWB")
            if len(tok) >= 5 and any(c.isdigit() for c in tok) and tok not in found:
                found.append(tok)
    return found


def build_documents(pdf_bytes: bytes, parts: list[Part], ref: str) -> list[tuple[str, bytes]]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    used: dict[str, int] = {}
    docs = []
    for part in parts:
        w = PdfWriter()
        for i in part.pages:
            w.add_page(reader.pages[i])
        buf = io.BytesIO()
        w.write(buf)
        n = used[part.label] = used.get(part.label, 0) + 1
        suffix = "" if n == 1 else f"_{n}"
        docs.append((f"{ref}_{part.label}{suffix}.pdf", buf.getvalue()))
    return docs
