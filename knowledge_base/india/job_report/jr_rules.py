"""The Job Number auto-mapping rules (pure functions: no network, no browser, unit-tested in test_jr_rules.py).

A Job Report row is matched to a pre-alert House like this:
  Rule A  Master No. and House No. are both available (in the Job Report row and on the pre-alert):
            the Master No. + House No. combination must match.
  Rule B  only one of them is available:
            that number must match, AND Consignor + Consignee must match, AND (Origin + Destination, OR Shipper Invoice Number, OR PO Number) must match.
  Rule C  neither is available:
            Consignor + Consignee must match, AND (Origin + Destination, OR Shipper Invoice Number, OR PO Number) must match.
When a rule matches, the row's Consol ID goes to the Master and its Shipment ID to the House.

The pre-alert side is a dict:  {"master": bill, "house": bill, "text": the House row's text (it holds the shipper and consignee names),
                                "facts": {"origin", "destination", "invoice", "po"}}   (a fact that was not read from Nexus is None or missing)
The Job Report side is a row from jr_phase2.read_job_report().
"""
from __future__ import annotations

import re

LEGAL = {"LTD", "LIMITED", "PVT", "PRIVATE", "LLC", "INC", "CO", "CORP", "CORPORATION", "GMBH", "SRL", "SPA", "AG", "SA", "BV", "PTE", "PLC",
         "THE", "OF", "AND", "AS", "S", "R", "L", "P", "A"}


def norm(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


def party_pos(name: str, text: str) -> int:
    """Where a company name is found in a row's text (-1 = not found). The legal suffixes (LTD, PVT, SRL ...) are ignored; the first words of the name must all be there."""
    words = [w for w in re.findall(r"[A-Z0-9]+", str(name or "").upper()) if w not in LEGAL][:3]
    if not words:
        return -1
    hay = " ".join(re.findall(r"[A-Z0-9]+", str(text or "").upper()))
    first = -1
    for w in words:
        i = re.search(r"\b" + re.escape(w) + r"\b", hay)
        if not i:
            return -1
        first = i.start() if first < 0 else min(first, i.start())
    return first


def parties_match(row: dict, text: str) -> bool:
    """Consignor and Consignee of the Job Report row are both on the pre-alert row, in that order (shipper first)."""
    a, b = party_pos(row.get("consignor"), text), party_pos(row.get("consignee"), text)
    return a >= 0 and b >= 0 and a <= b


def same_place(a, b) -> bool:
    """CargoWise codes carry the country (ITMXP) while a document may say MXP: equal, or one ends with the other."""
    x, y = norm(a), norm(b)
    return bool(x and y) and (x == y or x.endswith(y) or y.endswith(x))


def tie_breakers(row: dict, facts: dict | None) -> tuple[list[str], list[str]]:
    """(matched, unknown) among Origin+Destination, Invoice number, PO number. A tie-breaker the Job Report row does not carry is not considered.
    'unknown' = the Job Report has it but the pre-alert side was not read."""
    facts = facts or {}
    matched, unknown = [], []
    if row.get("origin") and row.get("destination"):
        if facts.get("origin") is None or facts.get("destination") is None:
            unknown.append("Origin + Destination")
        elif same_place(row["origin"], facts["origin"]) and same_place(row["destination"], facts["destination"]):
            matched.append("Origin + Destination")
    for label, k in (("Shipper Invoice Number", "invoice"), ("PO Number", "po")):
        if row.get(k):
            if facts.get(k) is None:
                unknown.append(label)
            elif norm(row[k]) == norm(facts[k]):
                matched.append(label)
    return matched, unknown


def match_row(row: dict, pre: dict) -> dict:
    """Does this Job Report row match the pre-alert House? -> {"rule": "A"|"B"|"C", "ok": True|False|None, "how": text}; ok None = not decidable (unread tie-breaker)."""
    rm, rh = norm(row.get("master")), norm(row.get("house"))
    pm, ph = norm(pre.get("master")), norm(pre.get("house"))
    m_av, h_av = bool(rm and pm), bool(rh and ph)
    if m_av and h_av:
        ok = rm == pm and rh == ph
        return {"rule": "A", "ok": ok, "how": "Master No. + House No. match" if ok else "Master No. + House No. do not match"}
    rule = "B" if (m_av or h_av) else "C"
    if rule == "B":
        if (m_av and rm != pm) or (h_av and rh != ph):
            return {"rule": "B", "ok": False, "how": "the available Master / House number does not match"}
        lead = "Master No." if m_av else "House No."
    else:
        lead = ""
    if not parties_match(row, pre.get("text", "")):
        return {"rule": rule, "ok": False, "how": "Consignor + Consignee do not match"}
    matched, unknown = tie_breakers(row, pre.get("facts"))
    base = (f"{lead} + " if lead else "") + "Consignor + Consignee"
    if matched:
        return {"rule": rule, "ok": True, "how": f"{base} + {' + '.join(matched)} match"}
    if unknown:
        return {"rule": rule, "ok": None, "how": f"{base} match; {', '.join(unknown)} could not be read from Nexus"}
    return {"rule": rule, "ok": False, "how": f"{base} match but none of Origin + Destination / Invoice Number / PO Number does"}


def expected_row(pre: dict, rows: list[dict]) -> dict:
    """The Job Report row this pre-alert House must be mapped to.
    -> {"status": "matched" | "none" | "ambiguous" | "unverified", "row": row|None, "candidates": [rows], "rule": "A|B|C|", "how": text}"""
    hits = []
    for r in rows:
        m = match_row(r, pre)
        if m["ok"] is not False:
            hits.append((r, m))
    if not hits:
        return {"status": "none", "row": None, "candidates": [], "rule": "", "how": "no Job Report row satisfies rule A, B or C"}
    sure = [h for h in hits if h[1]["ok"]]
    pool = sure or hits                                                   # a decided match wins over one that could not be checked
    best = min(h[1]["rule"] for h in pool)                                # A before B before C
    pool = [h for h in pool if h[1]["rule"] == best]
    if len(pool) > 1:
        return {"status": "ambiguous", "row": None, "candidates": [h[0] for h in pool], "rule": best,
                "how": f"{len(pool)} Job Report rows satisfy rule {best}: " + ", ".join(h[0].get("house_job") or "?" for h in pool)}
    r, m = pool[0]
    return {"status": "matched" if m["ok"] else "unverified", "row": r, "candidates": [r], "rule": m["rule"], "how": f"rule {m['rule']}: {m['how']}"}
