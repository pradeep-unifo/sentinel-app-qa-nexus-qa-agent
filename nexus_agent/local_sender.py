"""Knowledge-base flow. Consolidated PDFs are screened and mailed unchanged (one email each);
files in individual/<REF>/ are mailed one email per file."""
from __future__ import annotations

import base64
import os
import logging
import re
import shutil
import time
from datetime import datetime
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

from .config import Config
from .gmail_forwarder import GmailForwarder
from .models import PreAlert
from .pdf_split import detect_parts, find_hawbs, page_texts
from .store import Store

log = logging.getLogger(__name__)


@dataclass
class Screening:
    ref: str
    pages: int
    found: list[str]                       # e.g. ["MBL pages 1", "MANIFEST pages 2", "HBL pages 3"]
    types: set[str]
    ordered: list[str]                     # types in page order, no duplicates
    missing: list[str]
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing and not any(w.startswith("scanned") for w in self.warnings)


@dataclass
class Item:
    ref: str
    path: Path
    subject: str
    screening: Screening | None = None
    case: str | None = None
    paths: list[Path] | None = None          # 'as received' mode: every document of the case in ONE email


def build_message(path, to_addr: str, subject: str, ref: str, priority: str = "", org_line: str = "") -> EmailMessage:
    """org_line (e.g. 'org : LJP') is the first line of the body: every tenant shares one mailbox and Nexus routes by it.
    `path` is one file, or a list of files sent together in one email ('as received': a real pre-alert carries all its documents)."""
    paths = list(path) if isinstance(path, (list, tuple)) else [path]
    msg = EmailMessage()
    msg["Message-ID"] = make_msgid()
    msg["To"] = to_addr
    msg["Subject"] = subject
    if priority.lower() == "high":
        msg["X-Priority"] = "1 (Highest)"
        msg["Importance"] = "High"
    names = ", ".join(p.name for p in paths)
    msg.set_content((f"{org_line}\n\n" if org_line else "") + f"Pre-alert {ref}\n\nAttached document{'s' if len(paths) > 1 else ''}: {names}\n")
    for p in paths:
        pdf = p.suffix.lower() == ".pdf"
        msg.add_attachment(p.read_bytes(), maintype="application", subtype="pdf" if pdf else "octet-stream", filename=p.name)
    return msg


def send_gate_path(cfg: Config) -> Path:
    """ONE gate for every tenant: India, Japan and Dubai send to the same pre-alert mailbox (Nexus routes by the 'org :' body line), and
    Nexus groups emails by arrival time, so emails of parallel tenant runs must also stay `gap` seconds apart (27 Nov 2026)."""
    return Path(os.getenv("NEXUS_SEND_GATE_DIR") or cfg.path("state")) / "send_gate.json"


class _SendGate:
    """Emails go out one by one even when several regression runs are active at once (parallel tenants, or a run waiting for an approval and
    a second run for the approved case): a lock file shared by ALL tenants serialises the sends and keeps at least `gap` seconds between
    any two emails of any process."""
    def __init__(self, cfg: Config, gap: int):
        self.path = send_gate_path(cfg)
        self.tenant = cfg.tenant
        self.gap = max(int(gap or 0), 30)

    def __enter__(self):
        import fcntl
        if os.getenv("NEXUS_NO_SEND_GATE"):                        # the tests send nothing for real
            self.fh = None
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path.with_suffix(".lock"), "w")
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        try:
            last = float(self.path.read_text() or 0)
        except Exception:
            last = 0.0
        wait = last + self.gap - time.time()
        if wait > 0:
            log.info("[%s] another run (any tenant) sent an email %ds ago: waiting %ds (one by one, never in parallel)",
                     self.tenant, int(time.time() - last), int(wait))
            time.sleep(wait)
        return self

    def __exit__(self, *exc):
        import fcntl
        if self.fh is None:
            return
        self.path.write_text(str(time.time()))
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


class LocalSender:
    def __init__(self, cfg: Config, store: Store, forwarder: GmailForwarder | None = None):
        self.cfg = cfg
        self.ld = cfg.settings["local_docs"]
        self.store = store
        self.fwd = forwarder
        self.root = cfg.path(self.ld["root"])
        self.case_for_path: dict[Path, str] = {}     # staged file -> test case id (set by the test suite)
        self.one_email: set[str] = set()              # individual folders sent as ONE email with every file attached ('as received')
        self.results: list[dict] = []                # one entry per email handled by send_all

    def _subject(self, template: str, path: Path, **kw) -> tuple[str, str | None]:
        """Formats the subject; a test case id goes at the very start so testers can trace the email."""
        case = self.case_for_path.get(path)
        subject = template.format(tag=self.ld["subject_tag"], **kw)
        if case:
            subject = f"{case} | {subject}"
        org = str(self.cfg.settings.get("nexus", {}).get("organisation_code") or "").strip()
        if self.ld.get("subject_org_code") and org:          # every tenant shares one mailbox: Nexus routes the email by the Org Code in the subject
            subject = subject + str(self.ld.get("subject_org_format") or " | {org}").format(org=org)   # e.g. ' | org : LJP'
        return subject, case

    def org_line(self) -> str:
        """The body line that routes the email to this tenant's organisation, e.g. 'org : LJP' ('' when switched off)."""
        org = str(self.cfg.settings.get("nexus", {}).get("organisation_code") or "").strip()
        if not (self.ld.get("body_org_code") and org):
            return ""
        return str(self.ld.get("body_org_format") or "org : {org}").format(org=org)

    def _dir(self, key: str) -> Path:
        return self.root / self.ld[key]

    # --- screening (read only: the PDF is never modified or split) ------------
    def screen(self, pdf: Path) -> Screening:
        case = self.case_for_path.get(pdf)
        if case and case.upper().startswith("SEA-"):
            return self.screen_sea(pdf)
        texts = page_texts(pdf.read_bytes())
        parts = detect_parts(texts, self.cfg.settings["pdf_split"]["keywords"])
        hawbs = find_hawbs(texts, parts, self.cfg)
        warnings = []
        if hawbs:
            ref = hawbs[0]
            if len(hawbs) > 1:
                warnings.append(f"{len(hawbs)} HAWBs found {hawbs}; subject uses the first")
        else:
            m = re.search(self.cfg.settings["references"]["job_pattern"], pdf.stem, re.IGNORECASE)
            ref = m.group(1).upper() if m else pdf.stem.upper()
            warnings.append(f"no HAWB found in the PDF text, using file name reference {ref}")
        if not sum(len(t) for t in texts):
            warnings.insert(0, "scanned PDF: no text layer, contents cannot be checked")
        types = {p.label for p in parts}
        required = self.cfg.settings.get("screening", {}).get("required_types", [])
        missing = [t for t in required if t not in types] if sum(len(t) for t in texts) else list(required)
        ordered = list(dict.fromkeys(p.label for p in parts if p.label != "OTHER"))
        return Screening(ref, len(texts), [f"{p.label} pages {p.page_range}" for p in parts], types,
                         ordered, missing, warnings)

    def screen_sea(self, pdf: Path) -> Screening:
        """Sea screening: master / house bills told apart by their layout; the subject reference is the FJ number of the file."""
        from .pdf_split import detect_parts_sea, page_texts_layout
        sea = self.cfg.settings["pdf_split_sea"]
        texts = page_texts_layout(pdf.read_bytes(), ocr=bool(sea.get("ocr_scanned")))
        parts = detect_parts_sea(texts, sea)
        m = re.search(self.cfg.settings["references"]["job_pattern"], pdf.stem, re.IGNORECASE)
        ref = m.group(1).upper() if m else pdf.stem.upper()
        types = {p.label for p in parts}
        required = self.cfg.settings.get("screening", {}).get("required_types_sea", ["MBL", "HBL"])
        missing = [t for t in required if t not in types]
        ordered = list(dict.fromkeys(p.label for p in parts if p.label != "OTHER"))
        warnings = [f"sea file: reference taken from the file name ({ref})"]
        if sum(1 for p in parts if p.label == "HBL") > 1:
            warnings.append("more than one House bill found: not a single-house sample?")
        return Screening(ref, len(texts), [f"{p.label} pages {p.page_range}" for p in parts], types, ordered, missing, warnings)

    def label(self, doc_type: str) -> str:
        return self.ld["doc_labels"].get(doc_type, doc_type)

    def individual_type(self, path: Path, ref: str) -> str:
        """Type of an individual file: from its file name, else from the PDF text."""
        stem = path.stem.upper()
        if stem.startswith(ref.upper()):
            stem = stem[len(ref):]
        toks = [t for t in re.split(r"[^A-Z0-9]+", stem) if t]
        for i, tok in enumerate(toks):
            for cand in ((tok + toks[i + 1]) if i + 1 < len(toks) else "", tok):   # 'DEBIT NOTE' = DEBITNOTE, 'PACKING LIST' = PACKINGLIST
                if cand and cand in self.ld["filename_types"]:
                    return self.ld["filename_types"][cand]
        if path.suffix.lower() == ".pdf":
            try:
                for lb in detect_parts(page_texts(path.read_bytes()), self.cfg.settings["pdf_split"]["keywords"]):
                    if lb.label != "OTHER":
                        return lb.label
            except Exception as exc:
                log.warning("could not read %s: %s", path.name, exc)
        return "OTHER"

    # --- what is waiting to be sent ---------------------------------------------
    def pending(self, refs: list[str] | None = None, force: bool = False,
                only: set[Path] | None = None) -> list[Item]:
        wanted = {r.upper() for r in refs} if refs else None
        skip_off = force or not self.ld.get("skip_already_sent", False)     # True = do not check "already sent"
        items: list[Item] = []
        cons = self._dir("consolidated_dir")
        for pdf in sorted(cons.glob("*.pdf")) if cons.is_dir() else []:
            if only is not None and pdf not in only:
                continue
            sc = self.screen(pdf)
            if (wanted and sc.ref.upper() not in wanted) or (
                    not skip_off and self.store.was_doc_sent(sc.ref, pdf.name)):
                continue
            types = "+".join(self.label(t) for t in sc.ordered) or "UNCLASSIFIED"
            subject, case = self._subject(self.ld["consolidated_subject_template"], pdf, ref=sc.ref, types=types)
            items.append(Item(sc.ref, pdf, subject, sc, case))
        ind = self._dir("individual_dir")
        for folder in sorted(p for p in ind.iterdir() if p.is_dir()) if ind.is_dir() else []:
            if wanted and folder.name.upper() not in wanted:
                continue
            if folder.name in self.one_email:                   # 'as received': all documents of the case in one email, like the real pre-alert
                files = [x for x in sorted(folder.iterdir()) if x.is_file() and not x.name.startswith(("_", "."))
                         and (only is None or x in only) and (skip_off or not self.store.was_doc_sent(folder.name, x.name))]
                if files:
                    types = "+".join(dict.fromkeys(self.label(self.individual_type(x, folder.name)) for x in files))
                    tpl = self.ld.get("email_subject_template") or "{tag} | Pre-Alert {ref} | AS RECEIVED ({types})"
                    subject, case = self._subject(tpl, files[0], ref=folder.name, types=types)
                    items.append(Item(folder.name, files[0], subject, None, case, paths=files))
                continue
            for f in sorted(x for x in folder.iterdir() if x.is_file() and not x.name.startswith(("_", "."))):   # no helper files (_pages.json)
                if only is not None and f not in only:
                    continue
                if not skip_off and self.store.was_doc_sent(folder.name, f.name):
                    continue
                case_id = self.case_for_path.get(f, "")
                same = (self.ld.get("same_subject_cases") or {}).get(case_id)
                if same:                                        # every email of this case carries ONE subject (consolidated wording; ref and types fixed in settings)
                    subject, case = self._subject(self.ld["consolidated_subject_template"], f, ref=same.get("ref", folder.name), types=same["types"])
                else:
                    doc = self.label(self.individual_type(f, folder.name))
                    subject, case = self._subject(self.ld["subject_template"], f, ref=folder.name, doc=doc)
                items.append(Item(folder.name, f, subject, None, case))
        return items

    def send_all(self, dry_run: bool = False, refs: list[str] | None = None,
                 force: bool = False, only: set[Path] | None = None, resend: bool = False) -> list[PreAlert]:
        sent: list[PreAlert] = []
        to = self.cfg.settings["gmail"]["forward_to"]
        if not dry_run and (self.cfg.unset(to) or "@" not in str(to)):
            raise RuntimeError(f"no recipient mailbox for tenant '{self.cfg.tenant}' (gmail.forward_to = '{to}'): nothing was sent")
        gap = int(self.ld.get("email_gap_seconds", 0))
        reply_cases = {str(c).upper() for c in (self.ld.get("reply_cases") or [])}
        first_of: dict[str, dict] = {}         # reply case -> its first email (subject, threadId, Message-ID): later emails reply to it
        sent_one = False                       # emails go strictly one by one: Nexus groups them wrongly when they arrive together
        for it in self.pending(refs, force or resend, only):
            sc = it.screening
            row = {"path": it.path, "paths": list(getattr(it, "paths", None) or [it.path]), "ref": it.ref, "subject": it.subject, "case": it.case, "status": "",
                   "sent_at": "", "screening": "", "warnings": ""}
            self.results.append(row)
            if sc:
                row["screening"] = "; ".join(sc.found)
                row["warnings"] = "; ".join(sc.warnings + ([f"missing {', '.join(sc.missing)}"] if sc.missing else []))
                log.info("SCREENING %s: %d page(s): %s", it.path.name, sc.pages, "; ".join(sc.found) or "nothing detected")
                for w in sc.warnings:
                    log.info("    WARNING: %s", w)
                if sc.missing:
                    log.info("    MISSING required: %s", ", ".join(sc.missing))
                if not sc.ok and not force:
                    log.warning("    SCREENING FAILED: %s not sent (fix the file or use --force)", it.path.name)
                    row["status"] = "SCREENING_FAILED"
                    continue
            parent = first_of.get((it.case or "").upper()) if (it.case or "").upper() in reply_cases else None
            if parent:                         # a true reply: 'Re: <first subject>', same Gmail thread, In-Reply-To / References set
                it.subject = row["subject"] = "Re: " + parent["subject"]
            pa = PreAlert(ref=it.ref, subject=it.subject, attachment_count=len(it.paths or [it.path]))
            row["status"] = "DRY_RUN" if dry_run else "SENT"
            if dry_run:
                log.info("[dry-run] would send '%s' (%s) to %s%s", it.subject, ", ".join(p.name for p in (it.paths or [it.path])), to,
                         " as a REPLY in the thread of the case's first email" if parent else "")
                if (it.case or "").upper() in reply_cases and not parent:
                    first_of[(it.case or "").upper()] = {"subject": it.subject, "thread": "", "msgid": ""}
            else:
                wait = int((self.ld.get("case_email_gap_seconds") or {}).get(it.case, gap))     # a case can need a longer gap than the default
                if sent_one and wait:
                    log.info("waiting %ds before the next email (one by one, never in parallel)", wait)
                    time.sleep(wait)
                self.fwd = self.fwd or GmailForwarder(self.cfg, self.store)
                users = self.fwd.svc.users()
                msg = build_message(it.paths or it.path, to, it.subject, it.ref, self.ld.get("priority", ""), self.org_line())
                if parent and parent["msgid"]:
                    msg["In-Reply-To"] = parent["msgid"]
                    msg["References"] = parent["msgid"]
                try:
                    with _SendGate(self.cfg, gap):
                        resp = self._send_once(users, msg, it.subject, thread_id=(parent or {}).get("thread") or None, case=it.case)
                except Exception as exc:  # one failed email must not stop the other cases
                    log.error("SEND FAILED for '%s': %s", it.subject, exc)
                    row["status"] = "SEND_FAILED"
                    row["warnings"] = f"send failed: {exc}"
                    continue
                pa.gmail_id = resp["id"]
                if (it.case or "").upper() in reply_cases and not parent:
                    first_of[(it.case or "").upper()] = {"subject": it.subject, "thread": resp.get("threadId", ""),
                                                          "msgid": self._message_id(users, resp["id"]) or msg.get("Message-ID", "")}
                elif parent:
                    log.info("sent as a reply (thread %s, In-Reply-To %s)", resp.get("threadId", parent["thread"]), parent["msgid"])
                try:
                    users.messages().modify(userId="me", id=resp["id"],
                                            body={"addLabelIds": [self.fwd._label_id()]}).execute()
                except Exception as exc:  # label is cosmetic; the mail is already sent
                    log.warning("could not label sent mail: %s", exc)
                sent_one = True
                row["sent_at"] = datetime.now().isoformat(timespec="seconds")
                for p_ in (it.paths or [it.path]):
                    self.store.mark_doc_sent(pa, p_.name)
                if self.ld.get("archive_after_send", False):
                    self._archive(it)
                log.info("Sent '%s' to %s (message id %s)", it.subject, to, pa.gmail_id)
            sent.append(pa)
        return sent

    @staticmethod
    def _message_id(users, gmail_id: str) -> str:
        """The Message-ID header Gmail gave the sent email ('' when it cannot be read): a reply's In-Reply-To must name it."""
        try:
            got = users.messages().get(userId="me", id=gmail_id, format="metadata", metadataHeaders=["Message-ID"]).execute()
            return next((h["value"] for h in got.get("payload", {}).get("headers", []) if h["name"].lower() == "message-id"), "")
        except Exception as exc:
            log.warning("could not read the Message-ID of %s: %s", gmail_id, exc)
            return ""

    def _send_once(self, users, msg: EmailMessage, subject: str, attempts: int = 3, thread_id: str | None = None,
                   case: str | None = None) -> dict:
        """Send, retrying on timeouts. A timed-out send may still have gone out, so look in Sent
        for the subject before every retry to avoid a duplicate in Nexus. thread_id: send into that Gmail thread (a reply)."""
        self.cfg.assert_send_allowed(case)                # tenant lock (config/safety.yaml): no email to a locked tenant
        body = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
        if thread_id:
            body["threadId"] = thread_id
        for n in range(1, attempts + 1):
            try:
                return users.messages().send(userId="me", body=body).execute()
            except Exception as exc:
                log.warning("send attempt %d/%d failed: %s", n, attempts, exc)
                time.sleep(5 * n)
                q = f'in:sent newer_than:1h subject:"{subject}"'
                # the Sent lookup can hit the same dropped connection (SSL EOF / broken pipe, 29 Nov 2026: 3 cases lost on attempt 1):
                # retry it with growing waits; if Sent still cannot be read, stop rather than risk a duplicate in Nexus
                found, looked = [], False
                for k in range(4):
                    try:
                        found = users.messages().list(userId="me", q=q, maxResults=1).execute().get("messages", [])
                        looked = True
                        break
                    except Exception as exc2:
                        log.warning("Sent lookup %d/4 failed: %s", k + 1, exc2)
                        time.sleep(10 * (k + 1))
                if not looked:
                    raise exc
                if found:
                    log.warning("the timed-out email is already in Sent; not sending again")
                    return found[0]
                if n == attempts:
                    raise
        raise RuntimeError("unreachable")

    def _archive(self, it: Item) -> None:
        dest = self._dir("sent_dir") / it.ref
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / it.path.name
        if target.exists():
            target = dest / f"{it.path.stem}_{int(it.path.stat().st_mtime)}{it.path.suffix}"
        parent = it.path.parent
        shutil.move(str(it.path), str(target))
        if parent.parent == self._dir("individual_dir"):
            try:
                parent.rmdir()
            except OSError:
                pass
