"""Checker golden set and baseline accuracy (./nx checker-baseline). Read-only: saved CSVs + the local bug store, no Nexus.

The Golden Regression gate (golden.py) asks "did a run change compared with the frozen baseline?". This module asks a different
question: "when the checker says FAIL or PASS, is it right?". It needs a truth label per finding, which comes from (in order):
  1. config/checker_truth.yaml   hand-verified labels (QA checked the bill/PDF)                 provenance 'verified'
  2. the bug store decisions      LOGGED = Nexus wrong (BUG); NOT_A_BUG = Nexus right (OK),
                                  except notes that point to a logged sheet row (still a BUG)     provenance 'decided'
  3. a folding rule              document and Nexus values identical after case / spacing / punctuation / '&'='AND' /
                                  trailing-zero folding -> Nexus right (OK)                         provenance 'rule'
Everything else is unlabelled and goes to the review queue.

Unit of counting: one finding (fingerprint = case, document, field, document value, Nexus value) in one pre-alert (IPA). Re-checks
of the same pre-alert are counted once (the newest verdict), so a case validated five times does not weigh five times.

Checker verdict groups: FLAGGED = FAIL, REVIEW, KNOWN (KNOWN is a FAIL/REVIEW the bug store silenced: the checker logic itself still
flagged it); PASSED = PASS; NOT JUDGED = INFO, NOT_VERIFIABLE, ERROR, blank.
  BUG + FLAGGED  caught        BUG + PASSED  missed bug     OK + FLAGGED  false alarm     OK + PASSED  correct pass"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import yaml

from .bugs import fingerprint

TITLES = {"master": "Master", "house": "House", "invoice": "Invoice", "manifest": "Manifest", "packing": "Packing List",
          "debitnote": "Debit Note", "shipperdoc": "Shipper Document", "directbl": "Direct BL", "drafts": "AMF drafts"}
FLAGGED, PASSED = {"FAIL", "REVIEW", "KNOWN"}, {"PASS"}
CAUSES = ("document_reading", "business_rule", "literal_compare", "page_problem", "other")
NUMERIC_FIELD = re.compile(r"volume|weight|pieces|quantity|amount|packages|count|value", re.I)
# NOT_A_BUG notes that really say "this is a logged bug" (a duplicate of a sheet row) -> BUG
STILL_A_BUG = re.compile(r"covered by bug sheet row|root cause is .* bug", re.I)
BUSINESS_NOTE = re.compile(r"party.master|derived code|fcl.lcl|units|address wording|same as consignee|carrier prefix|debit note|"
                           r"logisteed|incoterm|follow.up", re.I)
PAGE_NOTE = re.compile(r"timeout|linked in|not received|did not load|re-check", re.I)
DOC_WORDS = re.compile(r"\bB/L\b|WAYBILL|BILL OF LADING|\bSAY\b|CONTAINER|PAN NO|GSTN|TEL:|SURRENDERED|HS CODE|SWB|"
                       r"\bS\.T\.C\b|CY/CY|NOT NEGOTIABLE|\bCOPY\b", re.I)


# ---------------------------------------------------------------- folding (what "the same value" means for a person)
def fold(text: str) -> str:
    t = (text or "").upper().replace("&", " AND ")
    t = re.sub(r"(\d+\.\d*?)0+(?!\d)", r"\1", t)        # 10.530 -> 10.53, 64.000 -> 64.
    t = re.sub(r"(\d+)\.(?!\d)", r"\1", t)            # 64. -> 64
    return re.sub(r"[^A-Z0-9]", "", t)


def _numbers(text: str) -> set[float]:
    return {float(x) for x in re.findall(r"\d+(?:\.\d+)?", (text or "").replace(",", ""))}


def same_value(field: str, expected: str, shown: str) -> bool:
    """True when a person would call the two values equal: identical after folding, or (number fields) the same numbers."""
    if not expected or not shown or expected.startswith(("no value", "(")):
        return False
    if fold(expected) == fold(shown):
        return True
    if NUMERIC_FIELD.search(field or ""):
        e, s = _numbers(expected), _numbers(shown)
        return bool(e) and e == s
    return False


# ---------------------------------------------------------------- reading the saved results
def _stamp(path: Path) -> str:
    m = re.search(r"_(\d{8})_(\d{6})", path.name)
    return f"{m.group(1)}{m.group(2)}" if m else "0"


def read_results(reports: Path) -> list[dict]:
    """Every field row of every saved *_data_*.csv, newest file last."""
    out = []
    for f in sorted(reports.glob("*_data_*.csv"), key=_stamp):
        kind = f.name.split("_data_")[0]
        title = TITLES.get(kind, kind)
        with f.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                field = r.get("field") or r.get("check") or ""
                exp = " ".join((r.get("expected_from_document") or r.get("expected") or "").split())
                shown = " ".join((r.get("shown_in_nexus") or r.get("actual") or "").split())
                case = r.get("case_id") or ""
                if not case or case == "case_id":
                    continue
                out.append({"fp": fingerprint(case, title, field, exp, shown), "case_id": case, "ipa": r.get("ipa") or "",
                            "document": title, "field": field, "expected": exp, "shown": shown,
                            "result": (r.get("result") or "").strip().upper(), "note": r.get("note") or "",
                            "day": _stamp(f)[:8], "file": f.name})
    return out


def latest_per_ipa(rows: list[dict]) -> tuple[list[dict], int]:
    """One row per (fingerprint, IPA): the newest verdict. Also returns how many of them changed verdict between re-checks."""
    seen: dict[tuple, dict] = {}
    verdicts: dict[tuple, set] = defaultdict(set)
    for r in rows:                                     # rows are oldest first
        k = (r["fp"], r["ipa"] or r["day"])
        seen[k] = r
        verdicts[k].add(_group(r["result"]))
    flaky = sum(1 for v in verdicts.values() if {"FLAGGED", "PASSED"} <= v)
    return list(seen.values()), flaky


def _group(result: str) -> str:
    return "FLAGGED" if result in FLAGGED else "PASSED" if result in PASSED else "NOT JUDGED"


# ---------------------------------------------------------------- labels
def load_verified(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = {}
    for lab in data.get("labels") or []:
        truth = str(lab.get("truth", "")).upper()
        if lab.get("fp") and truth in ("BUG", "OK"):
            out[str(lab["fp"])] = {"truth": truth, "cause": lab.get("cause") or "", "why": lab.get("why") or "",
                                   "source": "verified", "by": lab.get("by") or ""}
    return out


def load_decisions(db: Path) -> dict[str, dict]:
    if not db.exists():
        return {}
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)       # read-only
    try:
        rows = con.execute("select fingerprint, status, note from bugs where status in ('LOGGED','NOT_A_BUG')").fetchall()
    finally:
        con.close()
    out = {}
    for fp, status, note in rows:
        note = note or ""
        truth = "BUG" if status == "LOGGED" or STILL_A_BUG.search(note) else "OK"
        out[fp] = {"truth": truth, "cause": "", "why": note, "source": "decided", "by": "bug store"}
    return out


def cause_of(row: dict, label: dict) -> str:
    """Why the checker was wrong about an OK row it flagged (approximate, for the breakdown only)."""
    if label.get("cause") in CAUSES:
        return label["cause"]
    note = label.get("why", "") + " " + row.get("note", "")
    if PAGE_NOTE.search(label.get("why", "")):
        return "page_problem"
    if same_value(row["field"], row["expected"], row["shown"]):
        return "literal_compare"
    if BUSINESS_NOTE.search(note):
        return "business_rule"
    exp, shown = row["expected"], row["shown"]
    if not exp or exp.startswith(("(", "no value")):                  # the checker could not find the value on the document
        return "document_reading"
    if DOC_WORDS.search(exp) or (shown and len(exp) > 2.5 * len(shown)):
        return "document_reading"
    return "other"


def label_rows(rows: list[dict], verified: dict, decided: dict) -> None:
    for r in rows:
        lab = verified.get(r["fp"]) or decided.get(r["fp"])
        if not lab and _group(r["result"]) == "FLAGGED" and same_value(r["field"], r["expected"], r["shown"]):
            lab = {"truth": "OK", "cause": "literal_compare", "why": "same value after folding", "source": "rule", "by": "rule"}
        r["label"] = lab


# ---------------------------------------------------------------- the baseline
def outcome(r: dict) -> str:
    lab, g = r.get("label"), _group(r["result"])
    if not lab:
        return "unlabelled"
    if g == "NOT JUDGED":
        return "not judged"
    return {("BUG", "FLAGGED"): "caught", ("BUG", "PASSED"): "missed bug",
            ("OK", "FLAGGED"): "false alarm", ("OK", "PASSED"): "correct pass"}[(lab["truth"], g)]


def _pct(a: int, b: int) -> str:
    return f"{100 * a / b:.1f}%" if b else "n/a"


def baseline(rows: list[dict], flaky: int = 0) -> dict:
    by_out = Counter(outcome(r) for r in rows)
    flagged = [r for r in rows if _group(r["result"]) == "FLAGGED"]
    lab_flag = [r for r in flagged if r.get("label")]
    caught = sum(1 for r in lab_flag if r["label"]["truth"] == "BUG")
    shown_now = [r for r in lab_flag if r["result"] != "KNOWN"]              # what a person saw as FAIL/REVIEW (memory not applied)
    fa = [r for r in lab_flag if r["label"]["truth"] == "OK"]
    causes = Counter(cause_of(r, r["label"]) for r in fa)
    causes_distinct = Counter(cause_of(r, r["label"]) for r in {r["fp"]: r for r in fa}.values())
    per_doc: dict[str, Counter] = defaultdict(Counter)
    per_src: dict[str, Counter] = defaultdict(Counter)
    per_case_kind: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        o = outcome(r)
        per_doc[r["document"]][o] += 1
        if r.get("label"):
            per_src[r["label"]["source"]][o] += 1
        per_case_kind["Sea" if r["case_id"].startswith("SEA") else "Air"][o] += 1
    bugs = [r for r in rows if r.get("label") and r["label"]["truth"] == "BUG"]
    return {
        "units": len(rows), "flagged": len(flagged), "flagged_labelled": len(lab_flag),
        "outcomes": dict(by_out),
        "flag_precision": _pct(caught, len(lab_flag)),
        "flag_precision_visible": _pct(sum(1 for r in shown_now if r["label"]["truth"] == "BUG"), len(shown_now)),
        "bug_recall": _pct(by_out["caught"], by_out["caught"] + by_out["missed bug"]),
        "false_alarm_causes": dict(causes), "false_alarm_causes_distinct": dict(causes_distinct),
        "flaky_rechecks": flaky,
        "per_document": {k: dict(v) for k, v in sorted(per_doc.items())},
        "per_label_source": {k: dict(v) for k, v in sorted(per_src.items())},
        "air_vs_sea": {k: dict(v) for k, v in sorted(per_case_kind.items())},
        "missed_bugs": [_brief(r) for r in bugs if outcome(r) == "missed bug"],
        "known_bug_labels": len({r["fp"] for r in bugs}),
        "distinct": {o: len({r["fp"] for r in rows if outcome(r) == o}) for o in ("caught", "missed bug", "false alarm")},
    }


def _brief(r: dict) -> dict:
    return {k: r[k] for k in ("fp", "case_id", "ipa", "document", "field", "expected", "shown", "result", "day")} | {
        "why": (r.get("label") or {}).get("why", "")}


def review_queue(rows: list[dict]) -> list[dict]:
    """Flagged findings with no label, one line per fingerprint (newest first), so they can be verified and labelled."""
    agg: dict[str, dict] = {}
    for r in rows:
        if r.get("label") or _group(r["result"]) != "FLAGGED":
            continue
        a = agg.setdefault(r["fp"], _brief(r) | {"seen_in": 0, "ipas": set()})
        a["seen_in"] += 1
        a["ipas"].add(r["ipa"])
        if r["day"] > a["day"]:
            a.update(_brief(r) | {"seen_in": a["seen_in"], "ipas": a["ipas"]})
    out = sorted(agg.values(), key=lambda a: (a["day"], a["case_id"]), reverse=True)
    for a in out:
        a["ipas"] = " ".join(sorted(x for x in a["ipas"] if x))
        a.pop("why", None)
    return out


# ---------------------------------------------------------------- step 2: replay the three-source verdict on the same rows
def replay(rows: list[dict]) -> dict:
    """Re-score every saved row with verdict3 and compare with the old checker on the golden set."""
    from . import verdict3 as V
    sib = V.siblings_of(rows)
    t = {k: Counter() for k in ("BUG", "OK", "none")}
    rules_fa, rules_look, new_fail_unlab, missed, wrong_fail = Counter(), Counter(), 0, [], []
    for r in rows:
        v = V.verdict(r["field"], r["expected"], r["shown"], result=r["result"], note=r["note"],
                      siblings=sib.get((r["ipa"] or r["day"], r["document"])))
        r["v3"] = v
        truth = (r.get("label") or {}).get("truth", "none")
        t[truth][v["verdict"]] += 1
        if truth == "OK" and v["verdict"] == V.FAIL:
            rules_fa[v["rule"]] += 1
            wrong_fail.append(r)
        if v["verdict"] == V.LOOK:
            rules_look[v["rule"]] += 1
        if truth == "BUG" and v["verdict"] in (V.PASS, V.NOTCHK):
            missed.append(_brief(r) | {"v3": v["verdict"], "rule": v["rule"]})
        if truth == "none" and v["verdict"] == V.FAIL and _group(r["result"]) != "FLAGGED":
            new_fail_unlab += 1
    caught, fa = t["BUG"][V.FAIL], t["OK"][V.FAIL]
    lv = {k: Counter() for k in ("BUG", "OK", "none")}                 # the conservative live mapping (verdict3.live_result)
    for r in rows:
        old = r["result"] if r["result"] in V._RANK else ""
        r["live"] = V.live_result(old, V.LIVE[r["v3"]["verdict"]], r["v3"]["rule"], r["shown"]) if old else r["result"]
        lv[(r.get("label") or {}).get("truth", "none")][r["live"]] += 1
    ov = {k: Counter(r["result"] for r in rows if (r.get("label") or {}).get("truth", "none") == k) for k in ("BUG", "OK")}
    ob, oo = ov["BUG"], ov["OK"]
    old_live = {"fail_precision": _pct(ob["FAIL"], ob["FAIL"] + oo["FAIL"]),
                "flag_precision": _pct(ob["FAIL"] + ob["REVIEW"], ob["FAIL"] + ob["REVIEW"] + oo["FAIL"] + oo["REVIEW"]),
                "bug_fail": ob["FAIL"], "bug_review": ob["REVIEW"], "ok_fail": oo["FAIL"], "ok_review": oo["REVIEW"],
                "bug_not_flagged": sum(n for k, n in ob.items() if k not in ("FAIL", "REVIEW", "KNOWN"))}
    lb, lo = lv["BUG"], lv["OK"]
    live = {"fail_precision": _pct(lb["FAIL"], lb["FAIL"] + lo["FAIL"]),
            "flag_precision": _pct(lb["FAIL"] + lb["REVIEW"], lb["FAIL"] + lb["REVIEW"] + lo["FAIL"] + lo["REVIEW"]),
            "bug_fail": lb["FAIL"], "bug_review": lb["REVIEW"], "bug_known": lb["KNOWN"],
            "bug_not_flagged": sum(n for k, n in lb.items() if k not in ("FAIL", "REVIEW", "KNOWN")),
            "ok_fail": lo["FAIL"], "ok_review": lo["REVIEW"], "by_truth": {k: dict(v) for k, v in lv.items()}, "before": old_live}
    last = max((r["day"] for r in rows if _group(r["result"]) == "FLAGGED"), default="")
    lr = [r for r in rows if r["day"] == last]
    last_run = {"day": last, "old_flags": sum(1 for r in lr if r["result"] in ("FAIL", "REVIEW")),
                "new": dict(Counter(r["v3"]["verdict"] for r in lr if r["result"] in ("FAIL", "REVIEW", "KNOWN")
                                    or r["v3"]["verdict"] in (V.FAIL, V.LOOK))),
                "new_fail_list": [_brief(r) | {"rule": r["v3"]["rule"], "truth": (r.get("label") or {}).get("truth", "?")}
                                  for r in lr if r["v3"]["verdict"] == V.FAIL]}
    return {"by_truth": {k: dict(v) for k, v in t.items()}, "last_run": last_run, "live": live,
            "fail_precision": _pct(caught, caught + fa), "bug_caught_as_fail": caught, "bug_as_needs_look": t["BUG"][V.LOOK],
            "bug_missed": len(missed), "false_fails": fa, "ok_as_needs_look": t["OK"][V.LOOK],
            "unlabelled_fail": t["none"][V.FAIL], "unlabelled_needs_look": t["none"][V.LOOK],
            "new_fail_on_old_pass": new_fail_unlab,
            "false_fail_rules": dict(rules_fa), "needs_look_rules": dict(rules_look),
            "missed": missed[:40],
            "false_fail_examples": [_brief(r) | {"rule": r["v3"]["rule"]} for r in list({r["fp"]: r for r in wrong_fail}.values())[:40]]}


def box_replay(cfg, rows: list[dict]) -> dict:
    """Step 3: run boxread.recheck on every labelled row still FAIL / REVIEW after the live mapping (needs replay() first).
    Reads the sample PDFs offline (same source finders as the live checks). A real bug lowered here = the step must not go live."""
    from . import boxread as BR, sea_check as S, testsuite as T
    from .master_check import find_master_source
    from .house_check import find_house_source
    cases = {c.id: c for c in T.read_cases(cfg) + T.read_sea_cases(cfg) + T.read_extra_cases(cfg)}
    srcs: dict = {}

    def src_of(cid, doc):
        if (cid, doc) not in srcs:
            out, c = None, cases.get(cid)
            try:
                if c and doc in ("Master", "House"):
                    if cid.startswith("SEA-"):
                        x = S.sea_source(cfg, c, "MBL" if doc == "Master" else "HBL")
                        out = (x["pdf"], x["pages"], bool(x.get("scanned"))) if x else None
                    else:
                        x = (find_master_source if doc == "Master" else find_house_source)(cfg, c)
                        if x:
                            import pdfplumber
                            with pdfplumber.open(str(x[0])) as pdf:
                                scan = len((pdf.pages[x[1]].extract_text() or "").strip()) < 30
                            out = (x[0], [x[1] + 1], scan)
            except Exception:
                out = None
            srcs[(cid, doc)] = out
        return srcs[(cid, doc)]

    from . import ocr2 as O2
    cnt, bug_lowered, ok_lowered = Counter(), [], []
    o_cnt, o_bug, o_ok = Counter(), [], 0
    for r in rows:                                      # step 4: Tesseract vote on REVIEW rows of scanned documents
        truth = (r.get("label") or {}).get("truth")
        if truth not in ("BUG", "OK") or r.get("live") != "REVIEW" or not O2.available():
            continue
        s = src_of(r["case_id"], r["document"])
        if not s or not s[2]:
            continue
        row = {"field": r["field"], "expected_from_document": r["expected"], "shown_in_nexus": r["shown"], "result": "REVIEW", "note": ""}
        if O2.recheck([row], *s):
            o_cnt[f"{truth} REVIEW->PASS"] += 1
            if truth == "BUG":
                o_bug.append(_brief(r))
            else:
                o_ok += 1
        else:
            o_cnt[f"{truth} unchanged"] += 1
    for r in rows:
        truth = (r.get("label") or {}).get("truth")
        if truth not in ("BUG", "OK") or r.get("live") not in ("FAIL", "REVIEW") or BR.field_key(r["field"]) is None:
            continue
        s = src_of(r["case_id"], r["document"])
        if not s:
            continue
        row = {"field": r["field"], "expected_from_document": r["expected"], "shown_in_nexus": r["shown"], "result": r["live"], "note": ""}
        if BR.recheck([row], *s):
            cnt[f"{truth} {r['live']}->{row['result']}"] += 1
            (bug_lowered if truth == "BUG" else ok_lowered).append(_brief(r) | {"to": row["result"]})
        else:
            cnt[f"{truth} unchanged"] += 1
    return {"counts": dict(cnt), "bug_lowered": bug_lowered[:40], "ok_lowered": len(ok_lowered),
            "ocr2": {"available": O2.available(), "counts": dict(o_cnt), "bug_lowered": o_bug[:40], "ok_lowered": o_ok}}


def render_replay(x: dict, old: dict) -> str:
    L = ["", "## Step 2 replay: three-source verdict (verdict3) on the same rows", "",
         "| | old checker | new verdict |", "|---|---|---|",
         f"| Precision of FAIL (labelled) | {old['flag_precision']} (FAIL+REVIEW+KNOWN) | {x['fail_precision']} (FAIL only) |",
         f"| Real bugs flagged as FAIL | {old['outcomes'].get('caught', 0)} | {x['bug_caught_as_fail']} (+{x['bug_as_needs_look']} as NEEDS LOOK) |",
         f"| Real bugs passed / not checked | {old['outcomes'].get('missed bug', 0)} | {x['bug_missed']} |",
         f"| False alarms raised as FAIL | {old['outcomes'].get('false alarm', 0)} | {x['false_fails']} (+{x['ok_as_needs_look']} as NEEDS LOOK) |",
         f"| Unlabelled rows now FAIL / NEEDS LOOK | | {x['unlabelled_fail']} / {x['unlabelled_needs_look']} |",
         f"| Old PASS/INFO rows that become FAIL (unlabelled) | | {x['new_fail_on_old_pass']} |", "",
         "False FAILs left, by rule: " + (", ".join(f"{k} {v}" for k, v in sorted(x["false_fail_rules"].items(), key=lambda kv: -kv[1])) or "none"),
         "", "NEEDS LOOK, by rule: " + (", ".join(f"{k} {v}" for k, v in sorted(x["needs_look_rules"].items(), key=lambda kv: -kv[1])) or "none"),
         "", f"### Last run ({x['last_run']['day']}): what a person would have to look at", "",
         f"- old checker: {x['last_run']['old_flags']} FAIL/REVIEW shown",
         "- new verdict on the same rows: " + ", ".join(f"{k} {v}" for k, v in sorted(x["last_run"]["new"].items())), ""]
    L += [f"  - FAIL {m['case_id']} {m['document']} · {m['field']}: bill '{m['expected'][:50]}', Nexus '{m['shown'][:40]}' "
          f"({m['rule']}; golden truth: {m['truth']})" for m in x["last_run"]["new_fail_list"]]
    L += ["", "### Labelled bugs the new verdict does not FAIL", ""]
    L += [f"- {m['case_id']} {m['ipa']} {m['document']} · {m['field']}: bill '{m['expected'][:60]}', Nexus '{m['shown'][:40]}' -> "
          f"{m['v3']} ({m['rule']})" for m in x["missed"]] or ["- none"]
    L += ["", "### False FAILs left (distinct, first 40)", ""]
    L += [f"- {m['case_id']} {m['document']} · {m['field']}: bill '{m['expected'][:60]}', Nexus '{m['shown'][:40]}' ({m['rule']}). "
          f"{m['why'][:80]}" for m in x["false_fail_examples"]] or ["- none"]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- report
def render(b: dict, queue_n: int, labels_path: Path) -> str:
    o = b["outcomes"]
    L = [f"# Checker golden set: baseline accuracy ({datetime.now():%Y-%m-%d %H:%M})", "",
         "Read-only: saved field results (runs/_reports/*_data_*.csv) and the local bug store; nothing in Nexus was opened.",
         "No data was modified in Nexus or Quadance.", "",
         "## Headline", "",
         f"- Findings counted (one per field reading per pre-alert): **{b['units']}**; flagged by the checker (FAIL / REVIEW / KNOWN): "
         f"**{b['flagged']}**, of which labelled: **{b['flagged_labelled']}**.",
         f"- **Flag precision** (labelled flags that are real Nexus bugs): **{b['flag_precision']}** "
         f"({o.get('caught', 0)} real, {o.get('false alarm', 0)} false alarms).",
         f"- Same, counting only flags a person still saw (not silenced as KNOWN): **{b['flag_precision_visible']}**.",
         f"- Distinct findings (each reading once, however many pre-alerts showed it): {b['distinct']['caught']} real bugs flagged, "
         f"{b['distinct']['false alarm']} false alarms, {b['distinct']['missed bug']} missed bugs.",
         f"- Bug recall on labelled bugs: {b['bug_recall']} ({o.get('caught', 0)} caught, {o.get('missed bug', 0)} missed). This is an "
         "upper bound: almost every labelled bug came from the checker's own flags, so bugs it never flagged are mostly unknown.",
         f"- Re-checks of the same pre-alert that flipped between PASS and FAIL: **{b['flaky_rechecks']}**.",
         f"- Unlabelled flagged findings in the review queue: **{queue_n}** (label them in {labels_path.name}).", "",
         "## Why the false alarms happened", "", "| Cause | False alarms (per pre-alert) | Distinct findings |", "|---|---|---|"]
    total = sum(b["false_alarm_causes"].values()) or 1
    total_d = sum(b["false_alarm_causes_distinct"].values()) or 1
    for c in CAUSES:
        n, d = b["false_alarm_causes"].get(c, 0), b["false_alarm_causes_distinct"].get(c, 0)
        L.append(f"| {c.replace('_', ' ')} | {n} ({100 * n / total:.0f}%) | {d} ({100 * d / total_d:.0f}%) |")
    cols = ("caught", "missed bug", "false alarm", "correct pass", "not judged", "unlabelled")
    for title, key in (("Per document", "per_document"), ("Air vs Sea", "air_vs_sea"), ("Per label source", "per_label_source")):
        L += ["", f"## {title}", "", "| | " + " | ".join(cols) + " | flag precision |", "|---" * (len(cols) + 2) + "|"]
        for k, v in b[key].items():
            prec = _pct(v.get("caught", 0), v.get("caught", 0) + v.get("false alarm", 0))
            L.append(f"| {k} | " + " | ".join(str(v.get(c, 0)) for c in cols) + f" | {prec} |")
    L += ["", "## Missed bugs (Nexus wrong, checker said PASS)", ""]
    L += [f"- {m['case_id']} {m['ipa']} {m['document']} · {m['field']}: document '{m['expected']}', Nexus '{m['shown']}' "
          f"({m['day']}). {m['why']}" for m in b["missed_bugs"]] or ["- none among the labelled bugs"]
    L += ["", "## Limits of this baseline", "",
          "- Correct passes are under-counted: PASS rows get a label only when verified by hand, so recall is measured on the "
          "labelled bugs only.",
          "- 'decided' labels come from earlier triage (bug store); 'rule' labels are flagged values equal after folding. The 'verified' "
          "rows are the strictest set.",
          "- The cause column for decided rows is inferred from the decision note and the values; verified rows carry their own cause.",
          "- The Auto-forwarding checker (fw_validate.py in the LIN folder) is not in these CSVs and is not measured here."]
    return "\n".join(L) + "\n"


def run(cfg, out=print, day: str | None = None, do_replay: bool = False) -> Path:
    rows_all = read_results(cfg.runs_dir / "_reports")
    rows, flaky = latest_per_ipa(rows_all)
    labels_path = cfg.root / "config" / "checker_truth.yaml"
    label_rows(rows, load_verified(labels_path), load_decisions(cfg.state_dir / "agent.db"))
    b = baseline(rows, flaky)
    queue = review_queue(rows)
    dest = cfg.runs_dir / "_checker_golden" / (day or datetime.now().strftime("%Y-%m-%d"))
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "baseline.json").write_text(json.dumps(b, indent=1, ensure_ascii=False), encoding="utf-8")
    md = render(b, len(queue), labels_path)
    if do_replay:
        x = replay(rows)
        x["boxread"] = box_replay(cfg, rows)
        (dest / "replay.json").write_text(json.dumps(x, indent=1, ensure_ascii=False), encoding="utf-8")
        md += render_replay(x, b)
    (dest / "baseline.md").write_text(md, encoding="utf-8")
    with (dest / "golden_set.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["fp", "case_id", "ipa", "document", "field", "expected", "shown", "checker", "truth", "label_source", "outcome",
                    "cause", "why"])
        for r in sorted(rows, key=lambda r: (r["case_id"], r["document"], r["field"], r["ipa"])):
            if r.get("label"):
                lab = r["label"]
                o = outcome(r)
                w.writerow([r["fp"], r["case_id"], r["ipa"], r["document"], r["field"], r["expected"], r["shown"], r["result"],
                            lab["truth"], lab["source"], o, cause_of(r, lab) if o == "false alarm" else "", lab["why"]])
    if queue:
        with (dest / "review_queue.csv").open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(queue[0].keys()))
            w.writeheader()
            w.writerows(queue)
    out(md)
    out(f"written: {dest}")
    return dest
