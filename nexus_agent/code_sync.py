"""Daily Nexus code sync (read-only): keeps a copy of the Sentinel/Nexus source pinned to what is DEPLOYED, and says what changed.

Why: our checks and root-cause notes must refer to the code that runs on the environment we test, not to an old clone. The developers merge
every day, but code only reaches UAT when they tag a release (v.uat.1.0.N; PROD: v.prod.1.0.N). So, per repo:
  1. fetch   `git fetch --tags` (download only; nothing is changed in the Sentinel repos)
  2. pin     the newest v.<env>.* tag is checked out in a separate read-only copy: <source root>/_pinned/<env>/<repo> (git worktree, detached)
  3. stamp   runs/_code_sync/stamp.txt -> the run report says which code version the run was validated against
  4. diff    when a tag moved since the last sync: commits, changed files, which of OUR checks those files affect (settings area_map),
             bug references in the commit messages (India Sl 54, dubai-uat-46, IPA/124 row 26, ...) = re-test leads
  5. watch   rules our checker takes from the code (settings code_sync.watch, each with repo + path): changed file -> 'check again'
Rules: fetch + checkout of a deploy tag only; no commit, push, build or running Sentinel code; file CONTENTS are never read here (only names,
commit subjects and stats); secret-like file names are left out of the report; the code stays on this machine.
A failed fetch never stops a regression run: the report says the copy is stale and from when.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
from datetime import datetime
from pathlib import Path

from .config import Config

log = logging.getLogger(__name__)

SECRET_NAME = re.compile(r"(^|/)(\.env[^/]*|[^/]*secret[^/]*\.json|[^/]*credential[^/]*|[^/]*\.pem|[^/]*\.key|id_[rd]sa[^/]*)$", re.I)
TEST_FILE = re.compile(r"(\.test\.|\.spec\.|(^|/)tests?/|(^|/)__tests__/|(^|/)test_[^/]+\.py$)", re.I)
BUG_REF = [
    (re.compile(r"\b(india|dubai|japan)[\s_-]*(?:uat[\s_-]*|prod[\s_-]*)?(?:sl[\s_-]*)?(\d{1,3})\b", re.I), lambda m: f"{m.group(1).title()} Sl {m.group(2)}"),
    (re.compile(r"\bIPA[\s/_-]*(\d{2,5})\b", re.I), lambda m: f"IPA/{m.group(1)}"),
    (re.compile(r"\brow\s*(\d{1,4})\b", re.I), lambda m: f"row {m.group(1)}"),
    (re.compile(r"\b(NW|SN)-I?(\d{1,4})\b"), lambda m: f"{m.group(1)}-{m.group(2)}"),
]


def settings(cfg: Config) -> dict:
    return cfg.settings.get("code_sync") or {}


def _git(repo: Path, *args: str, timeout: int = 60) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout, check=True).stdout.strip()


def tag_key(tag: str) -> tuple:
    """'v.uat.1.0.496' -> (1, 0, 496): numeric order, so 1.0.100 sorts after 1.0.99."""
    return tuple(int(x) for x in re.findall(r"\d+", tag)) or (0,)


def latest_tag(tags: list[str], env: str) -> str | None:
    mine = [t for t in tags if t.startswith(f"v.{env}.")]
    return max(mine, key=tag_key) if mine else None


def bug_refs(text: str) -> list[str]:
    out: list[str] = []
    for rx, fmt in BUG_REF:
        for m in rx.finditer(text):
            ref = fmt(m)
            if ref not in out:
                out.append(ref)
    return out


def areas_for(path: str, area_map: list[dict]) -> list[str]:
    out = [a["area"] for a in area_map if re.search(a["match"], path, re.I)]
    return list(dict.fromkeys(out))


def env_for(cfg: Config) -> str:
    return "prod" if str(cfg.profile).lower().startswith("prod") else "uat"


def _state_path(cfg: Config) -> Path:
    return cfg.state_dir / "code_sync.json"


def load_state(cfg: Config) -> dict:
    try:
        return json.loads(_state_path(cfg).read_text())
    except (OSError, ValueError):
        return {}


def sync_repo(repo: Path, env: str, pinned_root: Path, fetch: bool = True) -> dict:
    """Fetch tags, find the newest deploy tag of env, pin it in a worktree. Returns {tag, sha, date, fetched, error}."""
    r = {"repo": repo.name, "fetched": False, "error": ""}
    if fetch:
        try:
            _git(repo, "fetch", "--quiet", "--tags", "--prune", "origin", timeout=180)
            r["fetched"] = True
        except Exception as exc:                                      # offline / no access: work with the copy we have, say so
            r["error"] = f"fetch failed ({type(exc).__name__}): using the tags already on this machine"
    tag = latest_tag(_git(repo, "tag", "-l", f"v.{env}.*").splitlines(), env)
    if not tag:
        r["error"] = (r["error"] + "; " if r["error"] else "") + f"no v.{env}.* tag"
        return r
    r["tag"] = tag
    r["sha"] = _git(repo, "rev-list", "-n", "1", tag)[:10]
    r["date"] = _git(repo, "log", "-1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M", tag)
    wt = pinned_root / env / repo.name
    try:
        if not (wt / ".git").exists():
            wt.parent.mkdir(parents=True, exist_ok=True)
            _git(repo, "worktree", "prune")
            _git(repo, "worktree", "add", "--quiet", "--detach", str(wt), tag, timeout=300)
        elif _git(wt, "rev-parse", "HEAD")[:10] != r["sha"]:
            _git(wt, "checkout", "--quiet", "--detach", tag, timeout=300)
        r["pinned"] = str(wt)
    except Exception as exc:
        r["error"] = (r["error"] + "; " if r["error"] else "") + f"pinning failed ({type(exc).__name__}: {str(exc)[:120]})"
    return r


def changes(repo: Path, old: str, new: str, area_map: list[dict], watch: list[dict]) -> dict:
    """What changed between two tags: commits (subject + bug refs), files (names + line counts, secret-like names hidden), areas, watch hits."""
    commits = []
    for line in _git(repo, "log", "--no-merges", "--format=%h%x09%ad%x09%s", "--date=short", f"{old}..{new}").splitlines():
        sha, day, subject = (line.split("\t", 2) + ["", ""])[:3]
        commits.append({"sha": sha, "date": day, "subject": subject, "refs": bug_refs(subject)})
    merges = _git(repo, "log", "--merges", "--format=%s", f"{old}..{new}").splitlines()
    branch_refs = [ref for m in merges for ref in bug_refs(m.split(" from ", 1)[-1])]
    files, hidden = [], 0
    for line in _git(repo, "diff", "--numstat", old, new).splitlines():
        add, rem, path = (line.split("\t", 2) + ["", ""])[:3]
        if SECRET_NAME.search(path):
            hidden += 1
            continue
        files.append({"path": path, "add": add, "del": rem, "test": bool(TEST_FILE.search(path)), "areas": areas_for(path, area_map)})
    areas: dict[str, list[str]] = {}
    for f in files:
        if not f["test"]:
            for a in f["areas"] or ["(not mapped to a check yet)"]:
                areas.setdefault(a, []).append(f["path"])
    hits = [w for w in watch if w.get("repo") == repo.name and any(f["path"].startswith(w["path"]) for f in files)]
    refs = list(dict.fromkeys([r for c in commits for r in c["refs"]] + branch_refs))
    return {"from": old, "to": new, "commits": commits, "files": files, "hidden_files": hidden, "areas": areas, "watch_hits": hits, "refs": refs}


def _md(res: dict) -> str:
    L = [f"# Nexus code sync {res['when']}  (env: {res['env']})", "",
         "Read-only: git fetch + checkout of the deploy tag in a separate copy. Nothing was changed in the Sentinel repos or in Nexus.", "",
         "| Repo | Deployed tag | Tag date | Previous sync | Status |", "|---|---|---|---|---|"]
    for r in res["repos"]:
        prev = r.get("previous") or "-"
        status = r.get("error") or ("NEW CODE since the last sync" if r.get("changes") else "no change")
        L.append(f"| {r['repo']} | {r.get('tag', '-')} | {r.get('date', '-')} | {prev} | {status} |")
    for r in res["repos"]:
        ch = r.get("changes")
        if not ch:
            continue
        code = [f for f in ch["files"] if not f["test"]]
        L += ["", f"## {r['repo']}: {ch['from']} -> {ch['to']}  ({len(ch['commits'])} commits, {len(code)} code files, "
              f"{len(ch['files']) - len(code)} test files)", ""]
        if ch["watch_hits"]:
            L.append("**CHECK AGAIN - rules our checker takes from this code changed:**")
            L += [f"- {w['rule']}  (`{w['path']}`)" for w in ch["watch_hits"]]
            L.append("")
        if ch["refs"]:
            L += ["**Bug references in the commits (re-test leads):** " + ", ".join(ch["refs"]), ""]
        L.append("**Our checks affected:**")
        for area, paths in sorted(ch["areas"].items()):
            L.append(f"- {area}: " + ", ".join(f"`{p}`" for p in paths[:6]) + (f" (+{len(paths) - 6} more)" if len(paths) > 6 else ""))
        L += ["", "**Commits:**"]
        L += [f"- {c['date']} `{c['sha']}` {c['subject']}" + (f"  [{', '.join(c['refs'])}]" if c["refs"] else "") for c in ch["commits"]]
        if ch["hidden_files"]:
            L.append(f"\n({ch['hidden_files']} file(s) with secret-like names left out of this report.)")
    return "\n".join(L) + "\n"


def stamp_text(res: dict) -> str:
    parts = [f"{r['repo'].replace('nexus-', '')} {r.get('tag', '?')}" for r in res["repos"]]
    stale = [r["repo"] for r in res["repos"] if r.get("error")]
    return (f"Nexus code ({res['env'].upper()}, synced {res['when']}): " + " · ".join(parts)
            + (f"  [stale/failed: {', '.join(stale)}]" if stale else ""))


def run(cfg: Config, env: str | None = None, fetch: bool = True, out=print, quiet: bool = False) -> int:
    st = settings(cfg)
    if not st.get("enabled", True):
        out("code sync is switched off (settings code_sync.enabled)")
        return 0
    env = env or env_for(cfg)
    root = Path(str(st.get("source_root", "~/Downloads/nexus_app_source"))).expanduser()
    repos = [root / name for name in st.get("repos", ["nexus-prealert-service", "nexus-email-service", "nexus-extract", "nexus-app"])]
    area_map, watch = st.get("area_map") or [], st.get("watch") or []
    state = load_state(cfg)
    last = state.get(env, {})
    baseline = (st.get("baseline") or {}).get(env, {})
    now = datetime.now()
    res = {"when": now.strftime("%Y-%m-%d %H:%M"), "env": env, "repos": []}
    for repo in repos:
        if not (repo / ".git").exists():
            res["repos"].append({"repo": repo.name, "error": f"no clone at {repo}"})
            continue
        r = sync_repo(repo, env, root / "_pinned", fetch=fetch)
        prev = (last.get(repo.name) or {}).get("tag") or baseline.get(repo.name)
        r["previous"] = prev
        if r.get("tag") and prev and prev != r["tag"]:
            try:
                r["changes"] = changes(repo, prev, r["tag"], area_map, watch)
            except Exception as exc:
                r["error"] = (r.get("error", "") + "; " if r.get("error") else "") + f"diff {prev}..{r['tag']} failed ({type(exc).__name__})"
        res["repos"].append(r)
    folder = cfg.runs_dir / "_code_sync" / now.strftime("%Y-%m-%d") / now.strftime("%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    md = _md(res)
    (folder / "code_sync.md").write_text(md, encoding="utf-8")
    (folder / "code_sync.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    (cfg.runs_dir / "_code_sync" / "latest.md").write_text(md, encoding="utf-8")
    stamp = stamp_text(res)
    (cfg.runs_dir / "_code_sync" / "stamp.txt").write_text(stamp + "\n", encoding="utf-8")
    for r in res["repos"]:                                              # remember only what was really synced
        if r.get("tag"):
            last[r["repo"]] = {"tag": r["tag"], "sha": r.get("sha"), "date": r.get("date"), "synced": res["when"]}
    state[env] = last
    state.setdefault("history", []).append({"when": res["when"], "env": env, "tags": {r["repo"]: r.get("tag") for r in res["repos"]}})
    state["history"] = state["history"][-200:]
    _state_path(cfg).write_text(json.dumps(state, indent=1))
    moved = [r for r in res["repos"] if r.get("changes")]
    out(stamp)
    if moved:
        hits = sum(len(r["changes"]["watch_hits"]) for r in moved)
        refs = [ref for r in moved for ref in r["changes"]["refs"]]
        out(f"NEW Nexus code since the last sync in {len(moved)} repo(s): "
            + ", ".join(f"{r['repo']} {r['previous']} -> {r['tag']} ({len(r['changes']['commits'])} commits)" for r in moved)
            + (f"; {hits} checker rule(s) to check again" if hits else "")
            + (f"; bug refs: {', '.join(refs[:12])}" if refs else ""))
    elif not quiet:
        out("no new deployed code since the last sync")
    out(f"report: {folder / 'code_sync.md'}")
    if moved:
        try:
            from .devlog import append_log
            append_log(cfg.path("docs/PROGRESS_LOG.md"), "code sync: " + stamp.split(": ", 1)[-1]
                       + "; new: " + ", ".join(f"{r['repo']} {r['previous']}->{r['tag']}" for r in moved))
        except Exception as exc:
            log.warning("progress-log line not written: %s", exc)
    return 1 if any(r.get("error") for r in res["repos"]) else 0


def stamp_for_report(runs_dir: Path) -> str:
    """The line the run report shows; '' when no sync has run yet."""
    try:
        return (runs_dir / "_code_sync" / "stamp.txt").read_text().strip()
    except OSError:
        return ""
