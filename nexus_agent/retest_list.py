"""Bug rows waiting for a QA re-test, read from the bug spreadsheet (read-only; daily morning E2E step 0, 24-Dec-2026).

A row waits for a re-test when the developers marked it done (Status: Resolved / Development Completed / Ready for Retesting / Fixed /
Deployed) and the Re-test Status is still blank. Rows are grouped by the daily section that re-tests them (user rules 16-Dec / 23-Dec):
  India tab -> india (UNI); Japan tab -> japan_uni (UNI); Dubai UAT + Dubai PROD + Dubai PROD demo tabs -> dubai (Dubai UAT);
  LIN PROD tab -> india (re-tested on India UAT UNI with the same samples; nothing is opened on LIN PROD; user 27-Dec-2026).
Nothing is written to the sheet here: every re-test write still needs the QA lead's yes per row."""
from __future__ import annotations

import re

SHEET = "1hB7HAfvRMvMVPLBUIv-o5AYIeeMQ550qFGVaL2weiEI"
SECTION_OF = {
    "india tenant bug list": "india",
    "japan tenant bug list": "japan_uni",
    "dubai_uat_tenant_bug tracker": "dubai",
    "dubai_logisteed_prod_bug": "dubai",
    "dubai_unifo_prod_demo_bug": "dubai",
    "lin_logisteed_prod_bug": "india",          # 27-Dec: LIN PROD rows are re-tested on India UAT (UNI), never on LIN PROD
}
DONE = re.compile(r"resolv|development completed|ready for re-?test|fixed|deployed", re.I)
PROD_TABS = ("dubai_logisteed_prod_bug", "lin_logisteed_prod_bug", "dubai_unifo_prod_demo_bug")


def _f(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def pending_rows(values: list[list], tab: str) -> list[dict]:
    """Rows of one tab waiting for a re-test (pure: the sheet values in, the rows out)."""
    hi = next((i for i, r in enumerate(values[:6]) if any("re-test" in _f(c).lower() for c in r)), None)
    if hi is None:
        return []
    h = [_f(c).lower() for c in values[hi]]
    ix = lambda p: next((i for i, c in enumerate(h) if c.startswith(p)), None)    # noqa: E731
    st, rt = ix("status"), ix("re-test status")
    sl = ix("sl") if ix("sl") is not None else 0                 # some tabs show 'e' in the first header cell
    issue = next((i for i, c in enumerate(h) if any(k in c for k in ("issue", "description", "title"))), None)
    job = ix("job")
    out = []
    for n, r in enumerate(values[hi + 1:], start=hi + 2):
        g = lambda i: _f(r[i]) if i is not None and i < len(r) else ""   # noqa: E731
        if not g(sl) or st is None or rt is None:
            continue
        if DONE.search(g(st)) and not g(rt):
            out.append({"tab": tab, "sl": g(sl), "row": n, "dev_status": g(st)[:60], "job": g(job), "issue": g(issue)[:160],
                        "section": SECTION_OF.get(tab.lower(), ""), "prod": tab.lower() in PROD_TABS, "verdict": "PENDING"})
    return out


def read_all(cfg) -> list[dict]:
    """Every waiting row of every bug tab, PROD rows first (rule 22-Dec: PROD bugs are first priority)."""
    from . import bugs as B
    S = B.sheets_service(cfg)
    meta = S.spreadsheets().get(spreadsheetId=SHEET, fields="sheets.properties.title").execute()
    rows: list[dict] = []
    for t in [s["properties"]["title"] for s in meta["sheets"]]:
        if t.lower() not in SECTION_OF:
            continue
        vals = S.spreadsheets().values().get(spreadsheetId=SHEET, range=f"'{t}'!A1:Q500").execute().get("values", [])
        rows += pending_rows(vals, t)
    return sorted(rows, key=lambda r: (not r["prod"], r["section"], r["tab"]))
