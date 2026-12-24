"""Party Master validation (user spec 16-Dec-2026), shared by the regression checkers and the Auto-forwarding re-check.

The original document is the source of truth. The Party Master values Nexus shows for a party (Shipper / Consignee ...) are
compared with the party's own block on the document:

  Field        Rule                                     Priority   Result when it differs
  Pincode      must match the pincode the block prints  High       FAIL
  Party Name   partial match allowed                    Medium     FAIL only for a significant mismatch
  Address      partial match allowed                    Low        REVIEW (a low-priority mismatch, never a critical failure)

A field the document does not print is not a mismatch: blank in Nexus = PASS, a Party Master value = INFO (nothing to compare).
A block that could not be read = NOT_VERIFIABLE. Every row carries `priority`, `party_check` = True (the false-alarm guard leaves
these rows to this module) and a note that starts with 'Party Master <field> (<priority>)'."""
from __future__ import annotations

import difflib
import re

PRIORITY = {"Postal Code": "High", "Name": "Medium", "Address": "Low"}
FIELD_NAME = {"Postal Code": "Pincode", "Name": "Party Name", "Address": "Address"}

# ------------------------------------------------------------------ pincodes
_PO_BOX = re.compile(r"\b(?:P\.?\s?O\.?\s?B(?:OX)?\.?|POST\s?BOX|POSTFACH|BOITE\s+POSTALE|B\.\s?P\.|BP|C\.\s?P\.|CASILLA|APARTADO|"
                     r"PO\s+BOX|P\s+O\s+BOX)[ \t]*(?:NO\.?)?[ \t]*[:.#]?[ \t]*\d[\d \t]*", re.I)
_PHONE_LOCAL = re.compile(r"\b0\d{1,4}-\d{2,4}-\d{3,4}\b|\(\d{2,5}\)\s?\d[\d\s-]{5,}\d")   # 03-1482-0034, (0755) 3293 5933
_PHONE = re.compile(r"(?:\b(?:TEL|TELE|TELEPHONE|PH|PHONE|FAX|MOB|MOBILE|CELL|CONTACT|T|F|M)\b\.?\s*(?:NO\.?)?\s*[:.]?\s*|\+)"
                    r"[\d(][\d\s()./+-]{5,}\d", re.I)
_TAX_ID = re.compile(r"\b(?:IGM|GSTIN|GST|PAN|IEC|IE\s?CODE|VAT|EORI|CIN|TAX\s?ID|TIN|USCI|REG(?:ISTRATION)?\s?NO|ACCOUNT|ACC|A/C|"
                     r"COMPANY\s+NUMBER|IATA|CNPJ|CPF|NIF|CONTRIBUINTE|MATRICULADA|CAPITAL\s+SOCIAL|I\.E\.|SIRET|SIREN|KVK|UST-?ID|STEUER-?NR|BRANCH\s+SNO)\b\s*(?:NO\.?|NUMBER)?\s*[:.#-]?\s*[A-Z0-9][A-Z0-9-]{3,}", re.I)
_EMAIL_URL = re.compile(r"\S+@\S+|\bWWW\.\S+|HTTPS?://\S+", re.I)
_RANGE = re.compile(r"\b\d{3,}\s?-\s?\d{3,}\b(?!-)")                     # 'UNIT 2011-2015' (Japanese 123-4567 is handled first)
_PIN_PATTERNS = [
    re.compile(r"\b(\d{5}-\d{3})\b"),                                     # Brazil CEP 13213-100
    re.compile(r"〒?\s?(?<![\d.])\b(\d{3}-\d{4})\b"),                     # Japan 105-6409 (not '9.563-8080', a phone)
    re.compile(r"\b(\d{4}-\d{3})\b"),                                     # Portugal 4800-128
    re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2})\b(?=[ \t]*(?:$|,|\.|UK\b|UNITED|ENGLAND|GB\b|GREAT))", re.M),   # UK HG1 4DS
    re.compile(r"\b([A-Z]\d[A-Z]\s?\d[A-Z]\d)\b"),                        # Canada K1A 0B1
    re.compile(r"\b(?:[A-Z]{1,2}-)(\d{4,6})\b"),                          # D-64546, DK-5270, F-06516
    re.compile(r"\b(\d{3}[ \t]\d{3})\b(?![.,]\d)"),                         # India 411 016 (only in an Indian address, see below)
    re.compile(r"(?<![A-Za-z\d.,/])(\d{4,7})(?![A-Za-z\d]|[.,/]\d)"),     # not glued to letters (DML001570, 261203MMIE)                    # India 600056, Israel 4951601, Italy 09123, DK 5270
]
_INDIA = re.compile(r"\b(INDIA|INDIEN|INDE|TAMIL\s*NADU|TAMILNADU|KARNATAKA|MAHARASHTRA|TELANGANA|GUJARAT|KERALA|HARYANA|DELHI|CHENNAI|"
                    r"MUMBAI|BANGALORE|BENGALURU|PUNE|HYDERABAD|KOLKATA|NOIDA|GURGAON|GURUGRAM|COIMBATORE|VELLORE|AHMEDABAD)\b", re.I)
_PLACEHOLDER_PIN = re.compile(r"^(0{4,}|9{4,})$")                           # 99999, 000000: a placeholder, not a pincode


def _pn(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def _pin(s: str) -> str:
    """A pincode for comparing: no spaces / hyphens, no country prefix ('D-06502' = '06502', 'DK-5270' = '5270')."""
    return _pn(re.sub(r"^\s*[A-Z]{1,3}\s?-\s?(?=\d)", "", (s or "").upper()))


def _strip_noise(text: str) -> tuple[str, list[str]]:
    """The block without P.O. boxes, phone / fax numbers, tax ids, e-mails; returns (clean text, removed pieces)."""
    removed: list[str] = []
    t = text or ""
    for rx in (_EMAIL_URL, _PO_BOX, _PHONE, _PHONE_LOCAL, _TAX_ID):
        removed += [m.group(0) for m in rx.finditer(t)]
        t = rx.sub("  ", t)
    return t, removed


def doc_pincodes(text: str) -> list[str]:
    """Pincodes / postal codes printed in a party block, in order, without P.O. boxes, phone numbers, tax ids, number ranges."""
    clean, _ = _strip_noise(text)
    clean = re.sub(r"(?:\bNO\.?|#|\b(?:ROOM|RM|SUITE|STE|UNIT|FLAT|FLOOR|FL|BLDG|BUILDING|PLOT|DOOR|SHOP|OFFICE|GATE|BOX|"
                   r"DOCK|KM|KILOMETRE|EXT|SY|S\.F)\.?)[ \t]*[:.-]?[ \t]*\d+[A-Z]?", "  ", clean, flags=re.I)   # street / room / unit numbers
    # house number before a street name, also across a line break: '1555\nKONGJIANG ROAD' (16-Dec, IPA/4477);
    # 1-5 digits only, so 6-digit Indian / Chinese postal codes are never taken for a house number
    clean = re.sub(r"(?<![\dA-Z-])\d{1,5}(?=[ \t,]*\n?[ \t]*(?:[A-Z][A-Z'.-]*[ \t]+){1,3}(?:ROAD|RD|STREET|ST|AVENUE|AVE|LANE|LN|"
                   r"BOULEVARD|BLVD|DRIVE|HIGHWAY|DADAO|LU|JIE)\b)", "  ", clean, flags=re.I)
    clean = _RANGE.sub(lambda m: m.group(0) if re.fullmatch(r"\d{3}-\d{4}|\d{5}-\d{3}|\d{4}-\d{3}", m.group(0)) else "  ", clean.upper())
    out: list[str] = []
    india = bool(_INDIA.search(text or ""))
    for rx in _PIN_PATTERNS:
        if "[ \\t]\\d{3})" in rx.pattern and not india:
            continue
        for m in rx.finditer(clean):
            v = " ".join(m.group(1).split())
            if _PLACEHOLDER_PIN.match(_pn(v)):
                continue
            if any(_pn(v) in _pn(x) for x in out):                         # already taken by a more specific pattern
                continue
            if re.fullmatch(r"(19|20)\d{2}", v) and re.search(rf"[/.,-]\s*{v}\b", clean):
                continue                                                  # a year at the end of a date, not a pincode
            out.append(v)
            clean = clean.replace(m.group(0), " " * len(m.group(0)), 1)
    return out


_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\uff0d"})          # true hyphens only; an en dash is a separator


def check_pincode(block: str, nexus: str) -> dict:
    nexus = (nexus or "").strip().translate(_DASHES)
    # rule fix 21-Dec (IPA/5019, 4746): Unicode hyphens ('488\u2010 8501') are hyphens; a lower-case 'l' glued to capitals or digits
    # in an alphanumeric postal code is the digit 1 ('JlL1W5' = 'J1L 1W5')
    block = (block or "").translate(_DASHES)
    folded = re.sub(r"(?<=[A-Z0-9])l|l(?=[A-Z0-9])", "1", block)           # only for the 'printed in the block' test below
    if not (block or "").strip():
        return _row("Postal Code", "", nexus, "NOT_VERIFIABLE", "the party block could not be read from the document")
    pins = doc_pincodes(block)
    clean, _ = _strip_noise(block)
    pv = _pin(nexus)
    if len(pv) >= 4 and re.search(rf"(?<![\d]){re.escape(pv)}(?![\d])", re.sub(r"[ \t-]", "", clean.upper())):
        return _row("Postal Code", nexus, nexus, "PASS", "printed in the party block on the document")
    if len(pv) >= 4 and re.search(rf"(?<![\d]){re.escape(pv)}(?![\d])", re.sub(r"[ \t-]", "", _strip_noise(folded)[0].upper())):
        return _row("Postal Code", nexus, nexus, "PASS", "printed in the party block (look-alike letter l for 1 on the document)")
    jp = re.fullmatch(r"(\d{3})-(\d{4})", nexus)
    if jp and re.search(rf"(?<!\d){jp[1]}\s?-", block) and re.search(rf"(?<![\d-]){jp[2]}(?!\d)", block):
        return _row("Postal Code", nexus, nexus, "PASS", "printed in the party block, split over two lines by the layout")
    if not pins:
        if not nexus:
            return _row("Postal Code", "(no pincode printed)", nexus, "PASS", "the document prints no pincode and Nexus is blank")
        return _row("Postal Code", "(no pincode printed)", nexus, "INFO",
                    "the document prints no pincode for this party; Nexus shows the Party Master value (nothing to compare)")
    shown = ", ".join(pins)
    if not nexus and len(pins) <= 2:
        return _row("Postal Code", shown, nexus, "FAIL", f"MISSING: the document prints {shown}; the Party Master pincode is blank")
    if any(_pin(nexus) == _pin(p) for p in pins):
        return _row("Postal Code", next(p for p in pins if _pin(p) == _pin(nexus)), nexus, "PASS", "matches the document")
    if _INDIA.search(block or "") and all(re.fullmatch(r"\d{5}", _pn(p)) for p in pins) and re.fullmatch(r"\d{6}", pv or ""):
        return _row("Postal Code", shown, nexus, "REVIEW", f"the document prints {shown}, not a valid Indian pincode (6 digits): "
                    f"probably cut short on the document; Nexus {nexus}: check by eye")
    if len(pins) > 2:                                                     # the block holds several numbers: which one is the pincode?
        return _row("Postal Code", shown, nexus, "REVIEW", f"the party block prints several numbers that could be the pincode ({shown}); "
                    f"Nexus {nexus or 'blank'}: check by eye")
    _, removed = _strip_noise(block)
    hit = next((x for x in removed if _pn(nexus) and _pn(nexus) in _pn(x)), "")
    why = (f"Nexus shows a number that the document prints as '{' '.join(hit.split())[:40]}', not as the pincode" if hit else
           f"Nexus {nexus} is not the pincode printed on the document ({shown})")
    if not hit and any(_pn(nexus).lstrip("0") == _pn(p).lstrip("0") for p in pins):
        why = f"leading zero lost: the document prints {shown}"
    # rule fix 21-Dec (IPA/5046): a postal code printed right after a P.O. box ('Postfach 501263 · 22712 Hamburg') belongs to
    # the box; the company's street address has its own (22769): REVIEW, not FAIL
    box_pin = [p for p in pins if re.search(_PO_BOX.pattern + r"(?:[ \t]*\u00b7[ \t]*|[ \t]+)" + re.escape(p), block, re.I)]
    if box_pin and nexus:
        return _row("Postal Code", shown, nexus, "REVIEW", f"the document prints {box_pin[0]} with a P.O. box (the box's postal code); "
                    f"Nexus {nexus} may be the street address's: check by eye")
    typo = [p for p in pins if re.fullmatch(r"\d{7}", _pn(p)) and re.fullmatch(r"\d{6}", _pn(nexus))
            and any(_pn(p)[:i] + _pn(p)[i + 1:] == _pn(nexus) for i in range(7)) and re.search(r"\bINDIA\b", (block or "").upper())]
    if typo:
        return _row("Postal Code", shown, nexus, "REVIEW", f"the document prints {typo[0]} (7 digits; Indian pincodes have 6), Nexus "
                    f"{nexus} is the same with one digit less: probably a typo on the document, check by eye")
    return _row("Postal Code", shown, nexus, "FAIL", why)


# ------------------------------------------------------------------ names and addresses
_LEGAL = {"PVT": "PRIVATE", "PRIV": "PRIVATE", "LTD": "LIMITED", "LTDA": "LIMITED", "CORP": "CORPORATION", "CO": "COMPANY",
          "INTL": "INTERNATIONAL", "INT": "INTERNATIONAL", "MFG": "MANUFACTURING", "ENGG": "ENGINEERING", "TECH": "TECHNOLOGY",
          "TECHNOLOGIES": "TECHNOLOGY", "IND": "INDUSTRIES", "INDS": "INDUSTRIES", "SYS": "SYSTEMS", "SVCS": "SERVICES",
          "MGMT": "MANAGEMENT", "ELEC": "ELECTRIC", "LOG": "LOGISTICS", "EXP": "EXPORT", "IMP": "IMPORT", "&": "AND"}
_FORM_WORDS = {"PRIVATE", "LIMITED", "COMPANY", "CORPORATION", "INC", "INCORPORATED", "LLC", "LLP", "PLC", "GMBH", "AG", "KG", "SRL",
               "SPA", "SAS", "SA", "SARL", "BV", "NV", "AS", "APS", "AB", "OY", "KK", "PTE", "PTY", "THE", "AND", "OF", "SDN", "BHD",
               "CV", "DE", "ZOO", "SP", "LTDA", "JSC", "OOO"}
_ADDR_SKIP = {"THE", "AND", "OF", "NO", "ROAD", "RD", "STREET", "ST", "AVENUE", "AVE", "FLOOR", "FL", "BUILDING", "BLDG", "DIST",
              "DISTRICT", "INDIA", "IN", "CITY", "STATE", "NEAR", "OPP", "PLOT", "STRASSE", "STRAßE", "STR", "WEG", "VEJ", "VIA",
              "RUE", "LANE", "NAGAR", "AREA", "ESTATE", "PO", "POST", "DIST", "TALUK", "TALUKA", "VILLAGE", "VIL", "DE", "DK", "FR",
              "IT", "JP", "CN", "TN", "KA", "MH", "IND", "PKG", "PKGS", "KGS", "KG", "PCS", "CBM", "CTNS", "PALLET", "PALLETS",
              "GROSS", "NET", "WEIGHT", "TOTAL", "QTY"}
_ADDR_START = re.compile(r"\d|\b(ROAD|RD|STREET|STR|ST\.|AVENUE|AVE|LANE|FLOOR|FLR|BUILDING|BLDG|BLOCK|PLOT|SECTOR|NAGAR|UNIT|SUITE|"
                         r"P\.?O\.?\s?BOX|VIA|RUE|STRASSE|STRAßE|WEG|VEJ|ZONE|ZI\b|PARK|ESTATE|COMPLEX|TOWER|HOUSE NO|DOOR)\b", re.I)


def _words(s: str) -> list[str]:
    t = (s or "").upper().replace("&", " AND ")
    t = re.sub(r"(?<=[A-Z])\.(?=[A-Z]\b)", "", t)                       # S.R.L -> SRL, A.G -> AG (before splitting)
    t = re.sub(r"\bA/S\b", "AS", t)
    return [_LEGAL.get(w, w) for w in re.sub(r"[^A-Z0-9 ]", " ", t).split()]


def _core(s: str) -> list[str]:
    return [w for w in _words(s) if w not in _FORM_WORDS and (len(w) > 1 or w.isdigit())]


def _tok_match(w: str, pool: list[str], glued: str) -> bool:
    if w in pool:
        return True
    if len(w) >= 4 and w in glued:                                        # Nexus joins / the document glues words: LOGISTEEDINDIA
        return True
    for p in pool:
        if len(w) >= 4 and len(p) >= 4 and (p.startswith(w) or w.startswith(p)):     # INTERPLANT / INTERPLANTS, TECH / TECHNO
            return True
        if len(w) >= 5 and difflib.SequenceMatcher(None, w, p).ratio() >= 0.85:      # a minor spelling difference
            return True
    return False


def split_block(lines: list[str] | str) -> tuple[str, str]:
    """(name, address) of a party block: the name is the leading line(s) before the address starts (max 2 lines)."""
    if isinstance(lines, str):
        lines = [x for x in re.split(r"\s{3,}|\n", lines) if x.strip()]
    lines = [" ".join(x.split()) for x in lines if x and x.strip()]
    if not lines:
        return "", ""
    name = [lines[0]]
    if len(lines) > 1 and not _ADDR_START.search(lines[1]):
        legal1 = set(_words(lines[0])) & _FORM_WORDS - {"THE", "AND", "OF", "DE"}
        legal2 = set(_words(lines[1])) & _FORM_WORDS - {"THE", "AND", "OF", "DE"}
        if legal2 and not legal1 or re.search(r"(&|\bAND|,|-)\s*$", lines[0]):    # 'SHENZHEN FOCUS GLOBAL LOGISTICS' / 'CORPORATION LTD'
            name.append(lines[1])
    return " ".join(name), " ".join(lines[len(name):])


def check_name(doc_name: str, block: str, nexus: str) -> dict:
    nexus = " ".join((nexus or "").split())
    if not (block or doc_name or "").strip():
        return _row("Name", "", nexus, "NOT_VERIFIABLE", "the party block could not be read from the document")
    if re.match(r"^\W*SAME\s+AS\s+(THE\s+)?CONSIGNEE", (doc_name or block).upper()):
        return _row("Name", (doc_name or block)[:60], nexus, "INFO", "the document says SAME AS CONSIGNEE; nothing to compare")
    if not nexus:
        return _row("Name", doc_name or block[:80], nexus, "FAIL", "MISSING: the document prints the party name; Nexus is blank")
    mine = _core(nexus)
    # the document's name line: of the first three lines of the block, the one that shares most words with Nexus
    cands = [doc_name] + [x for x in re.split(r"\s{3,}|\n", block or "") if x.strip()][:3]
    best, best_score = doc_name, -1.0
    for c in [x for x in cands if x and x.strip()]:
        pool, glued = _core(c), _pn(c)
        s = sum(_tok_match(w, pool, glued) for w in mine) / max(len(mine), 1)
        if s > best_score:
            best, best_score = c, s
    pool, glued = _core(best), _pn(best)
    hit_n = [w for w in mine if _tok_match(w, pool, glued)]
    theirs = pool or _core(block)
    hit_d = [w for w in theirs if _tok_match(w, mine, _pn(nexus))]
    sn, sd = len(hit_n) / max(len(mine), 1), len(hit_d) / max(len(theirs), 1)
    miss = [w for w in mine if w not in hit_n]
    if not mine:
        return _row("Name", best, nexus, "INFO", "Nexus shows only a legal-form word; nothing to compare")
    head = mine[:len(theirs)]
    starts = len(theirs) >= 2 and len(head) == len(theirs) and all(_tok_match(w, [t], t) for w, t in zip(head, theirs))
    if sn == 1 and len(mine) >= 2:                # every Nexus word is on the document's name line (it may continue with the address)
        return _row("Name", best, nexus, "PASS", "matches the document" if sd == 1 else "partial match: every Nexus word is on the "
                    f"document's name line ({len(hit_d)}/{len(theirs)} document words in Nexus)")
    if sd == 1 and sn >= 0.5 and starts:          # the document prints a short form: the Nexus name starts with it ('SCHNEIDER ELECTRIC ...')
        return _row("Name", best, nexus, "PASS", f"partial match: every document word is in Nexus; Nexus adds {', '.join(miss[:4])}")
    if sn >= 0.75 and sd >= 0.5:
        kind = "matches the document" if sn == 1 and sd == 1 else f"partial match ({len(hit_n)}/{len(mine)} Nexus words, " \
                                                                  f"{len(hit_d)}/{len(theirs)} document words)"
        return _row("Name", best, nexus, "PASS", kind)
    return _row("Name", best, nexus, "FAIL",
                f"significant name mismatch: {len(hit_n)}/{len(mine)} Nexus words on the document"
                + (f"; not on the document: {', '.join(miss[:6])}" if miss else "")
                + (f"; document words missing in Nexus: {', '.join([w for w in theirs if w not in hit_d][:6])}" if sd < 0.5 else ""))


def check_address(doc_address: str, block: str, nexus: str) -> dict:
    nexus = " ".join((nexus or "").split())
    src = doc_address or block
    if not (block or "").strip() and not (doc_address or "").strip():
        return _row("Address", "", nexus, "NOT_VERIFIABLE", "the party block could not be read from the document")
    if not (doc_address or "").strip() and (block or "").strip():
        return _row("Address", "", nexus, "NOT_VERIFIABLE", "no address lines were found with the party's name on the document")
    if not (src or "").strip():
        return _row("Address", "(no address printed)", nexus, "PASS" if not nexus else "INFO",
                    "no address printed and Nexus is blank" if not nexus else "the document prints no address; Nexus shows the Party Master value")
    doc_words = [w for w in _words(src) if len(w) >= 3 and not w.isdigit() and w not in _FORM_WORDS and w not in _ADDR_SKIP]
    if len(doc_words) < 2 or _STOP_LINE.search(src[:40] or ""):
        return _row("Address", src[:120], nexus, "NOT_VERIFIABLE", "the text found with the party's name is not an address that can be read")
    if not nexus:
        return _row("Address", src[:120], nexus, "REVIEW", "MISSING: the document prints an address; the Party Master address is blank")
    mine = [w for w in _words(nexus) if (len(w) >= 3 or (w.isdigit() and len(w) >= 2)) and w not in _ADDR_SKIP]
    pool, glued = _words(src), _pn(src)
    hit = [w for w in mine if _tok_match(w, pool, glued)]
    ratio = len(hit) / max(len(mine), 1)
    miss = [w for w in mine if w not in hit]
    if not mine:
        return _row("Address", src[:120], nexus, "INFO", "Nexus address has no comparable words")
    back = [w for w in doc_words if _tok_match(w, _words(nexus), _pn(nexus))]
    if ratio < 0.6 and len(back) / len(doc_words) >= 0.8:      # every document address word is in Nexus: the block was read only in part
        return _row("Address", src[:160], nexus, "PASS", f"partial match: {len(back)}/{len(doc_words)} document address words are in "
                    "Nexus (the document block was read only in part)")
    if ratio >= 0.6:
        return _row("Address", src[:160], nexus, "PASS",
                    "matches the document" if ratio >= 0.9 else f"partial match ({len(hit)}/{len(mine)} words)")
    return _row("Address", src[:160], nexus, "REVIEW",
                ("minor address difference" if ratio >= 0.3 else "different address")
                + f": {len(hit)}/{len(mine)} Nexus words on the document; not on the document: {', '.join(miss[:8])}")


_NEXT_PARTY = re.compile(r"^(?:NOTIFY|ALSO\s+NOTIFY|CONSIGNEE|SHIPPER|EXPORTER|IMPORTER|SAME\s+AS\b|FOR\s+DELIVERY|DELIVERY\s+AGENT|"
                         r"SOLD\s+TO|SHIP\s+TO|BILL\s+TO|BUYER|SELLER|PRE-?CARRIAGE|INVOICE|ISSUING|AGENT|CUSTOMER|ATTN)\b", re.I)
_FORM_LINE = re.compile(r"\b(AIR\s*WAYBILL|NOT\s+NEGOTIABLE|ISSUED\s+BY|ACCOUNT\s+NUMBER|COPIES\s+1|ORIGINALS|BILL\s+OF\s+LADING|"
                        r"SHIPPER'?S\s+NAME|CONSIGNEE'?S\s+NAME|NAME\s+AND\s+ADDRESS|YOUR\s+REF(?:ERENCE)?)\b", re.I)   # 21-Dec IPA/4315: 'Your Reference: AGRO 99461' is not the party
_STOP_LINE = re.compile(r"\b(UNLESS|IT IS AGREED|AGREED THAT|RECEIVED BY|LEGAL FORM|BANK|IBAN|SWIFT|DATE|INVOICE NO|PAGE \d|"
                        r"ORDER\s+NUMBERS?|OWNER'?S\s+REFERENCE|GOODS|DESCRIPTION|RELEASE\s+TYPE|DELIVERY\s+NOTE|ACCOUNT\s+NO|"
                        r"SUPPLIER\s+NUMBER|HS\s+CODE|CARTONS|INV\s+VALUE|PLACE\s+OF\s+SUPPLY|PORT\s+OF|PLANT:|DV-AREA|"
                        r"FREIGHT\s+(COLLECT|PREPAID)|CUSTOMS\s+BROKER|PRINTED\s+BY)\b", re.I)
_INTERLEAVED = re.compile(r"^[a-z]\s?\.{6,}\s*$")                         # 'g..........': the AWB's right column is interleaved


def locate_block(lines: list[str], nexus_name: str) -> tuple[list[str], float]:
    """The party's block on a laid-out document page: [name line(s), address lines ...] and how sure the name match is (0..1).
    The block is found from the Nexus party name: the text cell holding most of its words (with the cell above it when the name
    runs over two lines); the address is the rest of that cell plus the lines below it in the same column."""
    want = _core(re.sub(r"\s+-\s+\w+$", "", nexus_name or ""))
    if not want or not lines:
        return [], 0.0
    best = None
    for i, ln in enumerate(lines):
        for m in re.finditer(r"\S+(?:\s{1,2}\S+)*", ln):
            cell, col = m.group(0), m.start()
            if _FORM_LINE.search(cell):                                  # "Consignee's Name and Address": a form label, not the name
                continue
            sc = sum(_tok_match(w, _core(cell), _pn(cell)) for w in want) / len(want)
            if sc == 0:
                continue
            above = ""
            if sc < 1 and i:
                prev = lines[i - 1]
                mm = next((x for x in re.finditer(r"\S+(?:\s{1,2}\S+)*", prev) if x.start() <= col + 3 and x.end() >= col), None)
                if mm:
                    both = mm.group(0) + " " + cell
                    sc2 = sum(_tok_match(w, _core(both), _pn(both)) for w in want) / len(want)
                    if sc2 > sc:
                        sc, above = sc2, mm.group(0)
            # rule fix 21-Dec (IPA/5012): equal scores ('soplar s.a.' vs 'Soplar (India) Pvt. Ltd.') go to the cell holding more
            # of the Nexus words including the legal form, so a sister company printed first is not taken
            sec = 1.0 if len(_pn(nexus_name)) >= 6 and _pn(cell).startswith(_pn(nexus_name)) else 0.0
            if best is None or sc > best[0] + 1e-9 or (abs(sc - best[0]) <= 1e-9 and sec > best[5] + 1e-9
                                                                  and re.search(r"\(\s*[A-Z][A-Za-z ]{2,}\)", best[3]) and "(" not in (nexus_name or "")):
                best = (sc, i, col, cell, above, sec)
    if not best or best[0] < 0.6:
        return [], best[0] if best else 0.0
    sc, i, col, cell, above, _ = best
    # the name ends after its last word; the rest of the cell is address ('Schunk GmbH · Roßtrappenstraße 62 · D-06502 Thale')
    words = cell.split()
    cut = len(words)
    for k in range(len(words), 0, -1):
        part = " ".join(words[:k])
        if all(_tok_match(w, _core(above + " " + part), _pn(above + " " + part)) for w in want if _tok_match(w, _core(above + " " + cell), _pn(above + " " + cell))):
            cut = k
        else:
            break
    while cut < len(words) and all(w in _FORM_WORDS for w in _words(words[cut])) and _words(words[cut]):
        cut += 1                                                    # trailing legal form: GmbH, PRIVATE LTD, S.A.
    name = (above + " " + " ".join(words[:cut])).strip()
    tail = " ".join(words[cut:]).strip(" ·,;-")
    addr = [tail] if tail and not _STOP_LINE.search(tail) else []
    gap = 0
    mixed = any(_INTERLEAVED.match(x.strip()) for x in lines[i + 1: i + 10])
    for nl in lines[i + 1: i + 10]:
        if _INTERLEAVED.match(nl.strip()):
            continue
        seg = nl[max(col - 2, 0):].strip().split("   ")[0].strip() if len(nl) > col else ""
        if col and len(nl) > col and nl[col - 1:col].strip() and nl[:col].strip():
            break                                                   # text runs into the column from the left: another box
        left = nl[:col].strip() if col else ""
        if left and seg.startswith(":") and _NEXT_PARTY.match(left):
            break                                                   # rule fix 21-Dec (IPA/3988): 'Shipper : SMET ...' is the next labelled field
        if not seg:
            gap += 1
            if gap > 1 or not addr:
                if addr:
                    break
                continue
            continue
        if _NEXT_PARTY.match(seg) or _STOP_LINE.search(seg):
            break
        if _FORM_LINE.search(seg):                                   # a form label printed inside / beside the box: not address
            continue
        gap = 0
        addr.append(seg)
        if len(addr) >= 6:
            break
    return [name] + addr, (min(sc, 0.7) if mixed else sc)           # interleaved columns: a mismatch is only REVIEW


def _row(label: str, doc: str, nexus: str, result: str, why: str) -> dict:
    pr = PRIORITY[label]
    tag = f"Party Master {FIELD_NAME[label]} ({pr})"
    return {"field": "", "expected_from_document": doc or "", "shown_in_nexus": nexus or "", "result": result,
            "note": f"{tag}: {why}", "priority": pr if result in ("FAIL", "REVIEW") else "", "party_check": True}


def validate(label: str, block: list[str] | str, nexus: str, *, reliable: bool = True, located: bool = False) -> dict:
    """One Party Master field (label = Name | Address | Postal Code) against the party's block on the document.
    reliable=False: the block was read by position and may be another box, so a mismatch is REVIEW (check by eye), not FAIL.
    located=True: block = locate_block()'s [name, address lines ...] (the first element is the name)."""
    text = block if isinstance(block, str) else "\n".join(x for x in (block or []) if x)
    if located and not isinstance(block, str) and block:
        name, addr = block[0], " ".join(block[1:])
    else:
        name, addr = split_block(block if not isinstance(block, str) else text)
    if label == "Postal Code":
        r = check_pincode(text, nexus)
    elif label == "Name":
        r = check_name(name, text, nexus)
    else:
        r = check_address(addr, text, nexus)
    if not reliable and r["result"] == "FAIL":
        r["result"] = "REVIEW"
        r["note"] += " (the block was read by position and may be another box: check by eye)"
    return r


def summary(rows: list[dict]) -> dict:
    """Counts per field and priority for the report."""
    out: dict = {}
    for r in rows:
        if not r.get("party_check"):
            continue
        lab = (r.get("label") or r.get("field", "").split("·")[-1]).strip()
        d = out.setdefault(lab, {"PASS": 0, "FAIL": 0, "REVIEW": 0, "INFO": 0, "NOT_VERIFIABLE": 0})
        d[r["result"]] = d.get(r["result"], 0) + 1
    return out
