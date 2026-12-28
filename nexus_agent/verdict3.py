"""Step 2 of the checker plan: one verdict from three sources (the bill, Nanonets, Nexus), with named Nexus rules.

Pure functions, no browser: the live checkers can call verdict() per field, and `./nx checker-baseline --replay` re-scores every saved
field result with it against the golden set (checker_truth.py), so a change is measured before it is switched on.

Verdicts
  PASS         Nexus = the bill (after folding), or a named Nexus rule explains the difference
  FAIL         the bill reading is reliable, Nexus differs, and no rule explains it (a bug candidate)
  NEEDS LOOK   Nexus differs but the bill reading is doubtful, or the rule needs a QA decision (never counted as a bug)
  NOT CHECKED  nothing to compare: the value was not read from the bill, or the page/pre-alert was not there (re-run it)

Each verdict carries `rule` (which rule decided) and `why` (one line, plain English).
Rules are listed in RULES with the Nexus behaviour they encode, so step 3 can tie each one to a source file (code_sync watch)."""
from __future__ import annotations

import re
import unicodedata

from .checker_truth import DOC_WORDS, NUMERIC_FIELD, fold, same_value, _numbers

PASS, FAIL, LOOK, NOTCHK = "PASS", "FAIL", "NEEDS LOOK", "NOT CHECKED"

RULES = {
    "same": "values equal after folding (case, spacing, punctuation, & = AND, trailing zeros)",
    "numbers": "number fields: the same numbers (units and formatting ignored)",
    "lookalike": "equal after folding Cyrillic / Greek look-alike letters to Latin (INFO, not a bug)",
    "carrier_prefix": "flight number: Nexus adds the IATA carrier code when the bill prints digits only (India Sl 27)",
    "carrier_prefix_missing": "flight number: another segment of the same document got the carrier code, this one did not (India Sl 59)",
    "blank_both": "nothing printed and nothing in Nexus",
    "podel_blank": "Place of Delivery / Final Destination left blank by Nexus is accepted (project rule, incoterm notes)",
    "party_master": "party name / address / postal code not on the bill: Nexus may show the party-master value (QA decision pending)",
    "country_dropped": "place: Nexus shows the place without the country printed after it (QA decision pending)",
    "box_overread": "the bill text read is much longer than the field and contains the Nexus value: the reader took a whole box",
    "doc_words": "the bill text read contains form labels (B/L, WAYBILL, SAY ..., PAN NO ...): the reader took the wrong box",
    "present_on_bill": "the reader found the Nexus value printed on the bill",
    "not_read": "the value was not read from the bill",
    "old_pass": "the old field-type comparison passed it (kept)",
    "workflow": "a workflow status, not a document value",
    "page": "no pre-alert / page did not load / read error",
    "differs": "the bill reading is reliable and Nexus differs",
}

STATUS = re.compile(r"·\s*status$|^status$", re.I)
PLACEHOLDERS = re.compile(r"^(FREIGHT NOT FOUND|NOT FOUND|N/?A|-)$", re.I)
PARTY = re.compile(r"shipper|consignee|notify|party|delivery|for delivery|agent", re.I)
ADDRESS_LIKE = re.compile(r"address|name|shipper$|consignee$", re.I)     # postal codes are printed numbers: compared, not excused
PLACE = re.compile(r"destination|place of|port|airport|polname|podname", re.I)
PODEL = re.compile(r"place of delivery|final destination$", re.I)
FLIGHT = re.compile(r"flight number", re.I)
LOOKALIKE = str.maketrans("АВЕКМНОРСТХаеорсхІіЈјΑΒΕΗΙΚΜΝΟΡΤΧΥΖ", "ABEKMHOPCTXaeopcxIiJjABEHIKMNOPTXYZ")


def _blank(v: str) -> bool:
    return not (v or "").strip() or bool(PLACEHOLDERS.match((v or "").strip()))


def _not_read(v: str) -> bool:
    v = (v or "").strip().lower()
    return not v or v.startswith(("no value", "(not ", "not found"))


PRESENT = re.compile(r"^\((printed|found|address) on the (document|bill)", re.I)


def _segment(field: str) -> str:
    m = re.search(r"Segment\s*(\d+)", field or "")
    return m.group(1) if m else ""


def flight_prefix_rule(field: str, expected: str, shown: str, siblings: dict | None) -> tuple[str, str] | None:
    """Flight numbers. siblings = {segment: shown flight number} for the same document of the same pre-alert."""
    if not FLIGHT.search(field or ""):
        return None
    e, s = (expected or "").strip(), (shown or "").strip()
    if not e or not s:
        return None
    if re.fullmatch(r"\d{1,5}", e):                                     # the bill prints digits only
        m = re.fullmatch(r"([A-Z0-9]{2})\s?0*(\d{1,5})", s)              # case-sensitive: 'Al441' is not a carrier code
        if m and m.group(2).lstrip("0") == e.lstrip("0"):
            return PASS, "carrier_prefix"
        if s.lstrip("0") == e.lstrip("0"):
            others = [v for k, v in (siblings or {}).items() if k != _segment(field) and re.fullmatch(r"[A-Z0-9]{2}\s?\d{1,5}", v or "")]
            if others:
                return FAIL, "carrier_prefix_missing"
            return PASS, "same"
    return None


def verdict(field: str, expected: str, shown: str, *, result: str = "", nanonets: str = "", siblings: dict | None = None,
            note: str = "") -> dict:
    """The three-source verdict for one field. `result` is the old checker's verdict (used only to keep page problems apart)."""
    e, s = " ".join((expected or "").split()), " ".join((shown or "").split())

    def out(v, rule, extra=""):
        why = RULES[rule] + (f"; {extra}" if extra else "")
        if nanonets and v in (FAIL, LOOK):
            src = "Nanonets gave the same value (extraction)" if same_value(field, nanonets, s) else \
                  "Nanonets gave the bill's value (Nexus changed it)" if same_value(field, nanonets, e) else "Nanonets differs from both"
            why += f"; {src}"
        return {"verdict": v, "rule": rule, "why": why}

    res = (result or "").upper()
    if res == "ERROR" or re.search(r"no pre-alert|did not load|timed? ?out|not created yet", note or "", re.I):
        return out(NOTCHK, "page")
    if res == "NOT_VERIFIABLE":
        return out(NOTCHK, "not_read")
    if res in ("PASS", "INFO"):
        # the old field-type comparisons (dates, airline-master codes, joined address lines ...) stay; only the rules that find
        # bugs a literal PASS hides are applied on top
        r = flight_prefix_rule(field, e, s, siblings)
        if r and r[0] == FAIL:
            return out(*r)
        return out(PASS, "old_pass", res.lower())
    m = re.fullmatch(r"day (\d{1,2})", e, re.I)                       # the bill prints only the day of the flight
    if m:
        d = re.match(r"(\d{1,2})[/.-]", s)
        return out(FAIL, "differs", "date missing") if _blank(s) else \
            out(PASS if d and int(d.group(1)) == int(m.group(1)) else FAIL, "same" if d and int(d.group(1)) == int(m.group(1)) else "differs")
    if PRESENT.match(e):                                                # the old reader confirmed the Nexus value is on the bill
        return out(PASS if not _blank(s) else FAIL, "present_on_bill" if not _blank(s) else "differs")
    r = flight_prefix_rule(field, e, s, siblings)
    if r:
        return out(*r)
    if _not_read(e):                                   # the old checker flagged it but read nothing from the bill
        return out(LOOK, "not_read", "the old checker flagged it; check the bill by eye")
    if fold(e) == fold(s) and re.findall(r"\d+", e) == re.findall(r"\d+", s):   # '12 10121' vs '1210121' = merged numbers, not the same
        return out(PASS, "same")
    if same_value(field, e, s) and not re.sub(r"[\d.,\s]", "", s):    # '1PALLET' for Pieces is not 'the same number'
        return out(PASS, "numbers")
    if re.findall(r"\d+", e) == re.findall(r"\d+", s) and (fold(e.translate(LOOKALIKE)) == fold(s.translate(LOOKALIKE)) or
                                                            fold(unicodedata.normalize("NFKD", e)) == fold(unicodedata.normalize("NFKD", s))):
        return out(PASS, "lookalike")
    if _blank(s) and PODEL.search(field or ""):
        return out(PASS, "podel_blank")
    words = not NUMERIC_FIELD.search(field or "") and DOC_WORDS.search(e)
    fe, fs = fold(e), fold(s)
    if fs and len(e) > 2.5 * max(len(s), 1) and fs in fe and not NUMERIC_FIELD.search(field or ""):
        return out(LOOK, "box_overread")
    if words:
        return out(LOOK, "doc_words")
    if PLACE.search(field or "") and fs and fe.startswith(fs) and re.match(r"^[^,]+,\s*[A-Z ]+$", e.upper()):
        return out(LOOK, "country_dropped")
    if PARTY.search(field or "") and ADDRESS_LIKE.search(field or "") and s and not _blank(s):
        on_bill = [w for w in re.findall(r"[A-Z0-9]{3,}", s.upper()) if w in fe]
        total = re.findall(r"[A-Z0-9]{3,}", s.upper())
        if total and len(on_bill) / len(total) < 0.5:
            return out(LOOK, "party_master", f"{len(on_bill)}/{len(total)} Nexus words on the bill")
    if len(e) > 2.5 * max(len(s), 1) and not NUMERIC_FIELD.search(field or "") and len(e) > 40:
        return out(LOOK, "box_overread", "Nexus value not inside it")
    return out(FAIL, "differs")


def siblings_of(rows: list[dict]) -> dict[tuple, dict]:
    """{(ipa or day, document): {segment: shown flight number}} from the saved rows."""
    out: dict[tuple, dict] = {}
    for r in rows:
        if FLIGHT.search(r.get("field", "")) and _segment(r["field"]):
            out.setdefault((r["ipa"] or r["day"], r["document"]), {})[_segment(r["field"])] = r.get("shown", "")
    return out


# ---------------------------------------------------------------- step 1 live (user go 24-Dec-2026): verdict3 in the live checkers
LIVE = {PASS: "PASS", FAIL: "FAIL", LOOK: "REVIEW", NOTCHK: "NOT_VERIFIABLE"}
_RANK = {"PASS": 0, "INFO": 0, "NOT_VERIFIABLE": 1, "REVIEW": 2, "FAIL": 3}


def live_result(old: str, new: str, rule: str, shown: str = "x") -> str:
    """The live mapping is conservative: verdict3 may only LOWER a flag (FAIL -> REVIEW / PASS / NOT_VERIFIABLE,
    REVIEW -> PASS / NOT_VERIFIABLE). The one raise allowed is its measured flight rule (PASS -> FAIL, India Sl 27/59).
    REVIEW is never raised to FAIL, so scanned-page (OCR) differences stay REVIEW as before. A flag where Nexus shows nothing is
    never lowered (the false-alarm guard keeps those too: Nexus extracted nothing)."""
    if old in ("PASS", "INFO"):
        return "FAIL" if new == "FAIL" and rule == "carrier_prefix_missing" else old
    if old not in ("FAIL", "REVIEW"):
        return old
    if not " ".join((shown or "").split()) and rule != "podel_blank":   # Nexus shows nothing: a misread bill cannot explain that
        return old                                                     # (SEA-REG-009, REG-001); a blank PoDel/Final Dest. is a project rule
    return new if _RANK[new] < _RANK[old] else old


def apply_live(rows: list[dict]) -> list[dict]:
    """Runs verdict3 on the rows of ONE document after the false-alarm guard; mutates and returns `rows`.
    Each changed row keeps the old verdict in `result_v1` and says why in its note. KNOWN, ERROR and Party Master rows are left alone."""
    sib = {_segment(r.get("field", "")): r.get("shown_in_nexus", "") for r in rows
           if FLIGHT.search(r.get("field", "") or "") and _segment(r.get("field", ""))}
    for r in rows:
        old = r.get("result", "")
        if old not in _RANK or r.get("party_check"):
            continue
        v = verdict(r.get("field", ""), r.get("expected_from_document", ""), r.get("shown_in_nexus", ""),
                    result=old, note=r.get("note", ""), siblings=sib)
        new = live_result(old, LIVE[v["verdict"]], v["rule"], r.get("shown_in_nexus", ""))
        r["v3_rule"] = v["rule"]
        if new != old:
            r["result_v1"], r["result"] = old, new
            r["note"] = (r.get("note") + "  " if r.get("note") else "") + f"[verdict3: {old} -> {new}; {v['why']}]"
    return rows
