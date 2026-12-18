"""Re-test evidence for bugs the developers marked as done (user, 15-Dec-2026: "build it").

field_shots captures FAIL / REVIEW fields only, so a bug that turns out FIXED left no screenshot and needed a second visit to Nexus
(India Sl 55, 15-Dec). settings.yaml `retest_watch` lists, per bug row, the case(s), the check (master / house / invoice / ...) and the
fields that prove it. While that row is still waiting for QA in its bug sheet (Status = a developer-done value, Re-test status blank or
'Development Completed'), each such field that PASSes is outlined GREEN and screenshotted in the same pass, one picture per section.

The sheet is read once per process, read-only. When it cannot be read, the watched fields are captured anyway (a screenshot is harmless).
"""
from __future__ import annotations

import fnmatch
import logging

log = logging.getLogger(__name__)

DEV_DONE = {"resolved", "development completed", "fixed"}         # the developer says it is done
QA_OPEN = {"", "development completed"}                            # QA has not re-tested it yet

_cache: dict[str, list[dict]] = {}


def _norm(s) -> str:
    return " ".join(str(s or "").split()).lower()


def pending(status: str, retest: str) -> bool:
    """A row waits for QA: the developer marked it done and QA has not written a re-test result."""
    return _norm(status) in DEV_DONE and _norm(retest) in QA_OPEN


def _read_rows(cfg, entries: list[dict]) -> dict[tuple[str, str, str], bool] | None:
    """(sheet, tab, Sl) -> waiting for QA. None when the sheets cannot be read."""
    try:
        from . import bugs as B
        svc = B.sheets_service(cfg)
    except Exception as exc:
        log.warning("re-test watch: bug sheet not readable (%s); watched fields are captured anyway", str(exc)[:120])
        return None
    out: dict[tuple[str, str, str], bool] = {}
    for sid, tab in {(e["sheet"], e["tab"]) for e in entries}:
        try:
            v = svc.spreadsheets().values().get(spreadsheetId=sid, range=f"'{tab}'!A1:P2000").execute().get("values", [])
        except Exception as exc:
            log.warning("re-test watch: tab '%s' not readable (%s)", tab, str(exc)[:120])
            continue
        hdr = [_norm(h) for h in (v[0] if v else [])]
        col = lambda *names: next((hdr.index(n) for n in names if n in hdr), None)
        i_sl, i_st, i_rt = col("sl.no", "sl no", "s.no"), col("status"), col("re-test status")
        if None in (i_sl, i_st, i_rt):
            continue
        cell = lambda r, i: r[i] if i < len(r) else ""
        for r in v[1:]:
            out[(sid, tab, str(cell(r, i_sl)).strip())] = pending(cell(r, i_st), cell(r, i_rt))
    return out


def active(cfg) -> list[dict]:
    """The watch entries whose bug row still waits for QA (cached per process)."""
    if cfg is None:
        return []
    entries = [e for e in (cfg.settings.get("retest_watch") or []) if e.get("cases") and e.get("fields")]
    if not entries:
        return []
    key = str(id(cfg.settings))
    if key not in _cache:
        rows = _read_rows(cfg, [e for e in entries if e.get("sheet") and e.get("tab")])
        keep = []
        for e in entries:
            k = (e.get("sheet"), e.get("tab"), str(e.get("sl", "")).strip())
            if rows is None or k not in rows or rows[k]:       # unreadable / not found: capture anyway
                keep.append(e)
        _cache[key] = keep
        log.info("re-test watch: %d of %d bug(s) waiting for QA: %s", len(keep), len(entries), ", ".join(e.get("bug", "?") for e in keep) or "none")
    return _cache[key]


def match(entries: list[dict], case_id: str, check: str, row: dict) -> str | None:
    """The bug label when this result row is a watched field of this case and check (patterns like 'Segment 2 · *')."""
    field = row.get("field") or f"{row.get('section', '')} · {row.get('label', '')}"
    field = " ".join(str(field).split())
    for e in entries:
        if case_id.upper() not in {c.upper() for c in e["cases"]}:
            continue
        if _norm(e.get("check", "")) != _norm(check):
            continue
        if any(fnmatch.fnmatchcase(field.lower(), " ".join(p.split()).lower()) for p in e["fields"]):
            return e.get("bug") or "re-test"
    return None
