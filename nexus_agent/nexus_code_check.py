"""Nexus code-level check (user rule 16-Dec-2026).

After the Nanonets (HITL) step has classified a mismatching Master / House row, this step names the Nexus code that decides
that field, read from the PINNED deployed source (./nx code-sync keeps <source_root>/_pinned/<env>/<repo> on the deployed
v.<env>.* tag). The rules live in config/nexus_code_rules.yaml:

* Nexus issue    (Nanonets matches the document): the code path that turns the correct Nanonets value into the wrong one;
* Nanonets issue (Nanonets is wrong): the Nexus fallback for that field, or the fact that there is none.

Every pointer is verified at run time: the rule's symbol must exist in the file at the pinned tag. If it does not, the row says
"code path moved" so the rule gets re-checked instead of being trusted. Read-only: it only reads local files and `git describe`.
"""
from __future__ import annotations

import logging
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import yaml

log = logging.getLogger(__name__)

WHEN = {"Nexus issue": "nexus_issue", "Nanonets issue": "nanonets_issue",
        "Nanonets value not found": "nanonets_issue"}            # not extracted at all: still name the Nexus fallback (16-Dec)


def load_rules(path: Path) -> list[dict]:
    try:
        return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("rules") or []
    except (OSError, yaml.YAMLError) as exc:
        log.warning("nexus code rules not read (%s): %s", path, exc)
        return []


@lru_cache(maxsize=16)
def _tag(repo: str) -> str:
    try:
        return subprocess.run(["git", "-C", repo, "describe", "--tags", "--always"], capture_output=True, text=True,
                              timeout=20).stdout.strip() or "untagged"
    except (OSError, subprocess.SubprocessError):
        return "untagged"


@lru_cache(maxsize=64)
def _locate(file: str, symbol: str) -> int:
    """1-based line of the symbol in the file, 0 when the file or the symbol is gone."""
    try:
        for i, line in enumerate(Path(file).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if symbol in line:
                return i
    except OSError:
        pass
    return 0


def matches(rule: dict, row: dict, cls: str) -> bool:
    when = rule.get("when", "any")
    if when != "any" and WHEN.get(cls) != when:
        return False
    if cls not in WHEN:
        return False
    text = f"{row.get('section', '')} {row.get('label') or row.get('field', '')}"
    return re.search(rule.get("field", "$^"), text, re.I) is not None


def refs_for(row: dict, rules: list[dict], pinned: Path) -> list[str]:
    """'nexus-app v.uat.1.0.234 lib/jobs-view/partyDumpDetail.ts:201 - <explain>' for every rule that applies to the row."""
    out = []
    for rule in rules:
        if not matches(rule, row, row.get("defect_class", "")):
            continue
        repo = pinned / rule["repo"]
        line = _locate(str(repo / rule["file"]), rule["symbol"])
        tag = _tag(str(repo)) if repo.exists() else "not synced"
        where = f"{rule['repo']} {tag} {rule['file']}:{line}" if line else \
            f"{rule['repo']} {tag} {rule['file']}: code path moved or not synced (rule {rule['id']} to re-check)"
        out.append(f"{where} - {' '.join(str(rule.get('explain', '')).split())}")
    return out


def pinned_root(cfg) -> Path:
    from .code_sync import env_for, settings
    return Path(str(settings(cfg).get("source_root") or "~/Downloads/nexus_app_source")).expanduser() / "_pinned" / env_for(cfg)


def annotate(cfg, rows: list[dict]) -> int:
    """Adds nexus_code (and a note) to every row the Nanonets step classified. Never raises. Returns rows annotated."""
    if not (cfg.settings.get("validation") or {}).get("nexus_code_check", True):
        return 0
    try:
        rules = load_rules(cfg.path("config/nexus_code_rules.yaml"))
        pinned = pinned_root(cfg)
        n = 0
        for r in rows:
            if r.get("defect_class") not in WHEN:
                continue
            refs = refs_for(r, rules, pinned)
            if refs:
                r["nexus_code"] = " || ".join(refs)
                r["note"] = (r.get("note") or "") + " | Development team (Nexus), code: " + r["nexus_code"]
                n += 1
        return n
    except Exception as exc:                                         # evidence must never break a check
        log.warning("nexus code check failed: %s", str(exc).splitlines()[0][:160])
        return 0
