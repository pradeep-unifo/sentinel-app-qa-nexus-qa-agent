# Nexus Daily QA Plan (the fixed daily pipeline), detailed edition

**Version 2.0 — 27-Dec-2026 — owner: QA lead (Vigneshwaran S)**

**Change rule:** this plan is fixed. Nothing in it changes unless the QA lead changes it: not the order, scope, cases, checks, gates,
outputs or times. Every change gets a new version and a line in the change log (section 16). The agent may only *propose* changes.
How to run it: **`regression_prompts/DAILY_QA_RUN.md` ("Execute DAILY_QA_RUN")**; command reference: `DAILY_MORNING_E2E.md`.

---

## 1. Purpose and principles

Every working day, one coordinated run gives a complete, comparable and honest picture of Nexus quality:

1. **Re-tests first, all tenants, one seamless pass.** Every bug row the developers marked fixed, across all tabs, is verified before any
   regression; the pass never stops (rows needing the QA lead become PENDING). PROD bug rows come first. A simple re-test report follows.
2. **Same coverage every day.** The same cases and checks run daily, so results compare day to day and nothing silently drops out.
3. **Read-only where it matters.** LIN PROD is compared without changing or touching anything. Dubai PROD is never sent to.
   In UAT our regression samples belong only to the regression: any pre-alert holding them is deleted, whoever sent it (RULE 27-Dec).
4. **Every finding is real and owned.** Each FAIL is verified against the PDF, matched against the bug tabs, and classed by owning
   team: Development team (Nexus) or Technical team (Nanonets).
5. **Nothing is hidden.** A case that cannot run is reported with its reason. Doubt is REVIEW, never FAIL. Blocked is never PASS.

## 2. Roles

| Who | Responsibility in the daily run |
|---|---|
| **QA lead** | Starts the day with "Execute DAILY_QA_RUN" (that is the go); does any **Re-classify** by hand (PENDING rows); gives **one confirmation at the end** for the bug-sheet writes, new bugs, Cliq posts and the daily update; owns every change to this plan. |
| **Agent** (nexus_agent + the Auto-forwarding round tools) | Runs the brief, re-tests, regressions, LIN PROD comparison, triage and report; never writes to a sheet, posts or deletes outside the gates. |
| **Pradeep** | When he runs a regression on India UAT, the agent waits. (LIN PROD bug rows are now re-tested by the agent on India UAT.) |
| **Developers** (Vignesh Kumar R, Sarathkumar S, …) | Receive verified bugs (sheet + Cliq), fix them, mark them Resolved, after which they enter the next morning's re-test list. |

## 3. Environments

| Part | Nexus | Org | Mailbox | Tenant / profile | Lock |
|---|---|---|---|---|---|
| India | uat.sentinel.unifo.in | UNI | uat.prealert.nexus@unifo.in (org line in body) | `india` | allowed any time |
| Japan | uat.sentinel.unifo.in | UNI | same | `japan_uni` (Japan cases, samples, rules; own state/runs) | allowed while India is |
| Dubai | uat.sentinel.unifo.in | LAE | same | `dubai` | look-only before the go, writes after it, only inside `./nx daily` |
| LIN PROD | sentinel.unifo.in | LIN | — (nothing is sent) | Auto-forwarding round tools (not nexus_agent) | GET only + login; never change or touch |
| Dubai PROD | — | — | — | — | never sent to; its bug rows run on Dubai UAT |

## 4. The daily timeline (IST, Monday–Saturday)

| Time | Step | Duration | Command | Gate |
|---|---|---|---|---|
| 09:30 | 0. Morning brief | 10 min | `./nx daily morning` | none (read-only) |
| 09:30 | Go | — | "Execute DAILY_QA_RUN" = the go (`./nx daily go`) | **QA lead** starts the run |
| 09:45 | 1. Re-test pass, all tenants | per row | agent, row by row → `retest_results.json`; then `./nx daily retest-report` | never stops (PENDING / BLOCKED rows) |
| after re-tests | 2–4. India → Japan → Dubai | ≤ 70 / 75 / 70 min | `./nx daily run` (non-stop chain; samples cleared, any sender) | the start command |
| 09:45 (parallel) | 5. LIN PROD Auto-forwarding | ≤ 60 min processing | round tools (section 5.6), then `./nx daily lin` | read-only by construction |
| ~13:20 | 6. Triage | 20–40 min | agent, against the PDFs and bug tabs | none (offline) |
| ~13:45 | 7. Report | 10 min | `./nx daily report`, Drive upload, report artifact | none |
| end of run | 8. One confirmation | — | findings report → QA lead confirms → bug-sheet writes, bugs, Cliq, daily update | **QA lead confirmation** |
| 17:00 | 9. Evening cleanup | ~10 min | timer → `./nx nightly-cleanup` (India UNI) | window 16:45–23:59; dry run until the QA lead switches it to execute |

If India UAT is busy (another tester's regression), the agent waits for the QA lead's word before India / Japan.

## 5. Step by step

### 5.0 Morning brief (read-only)
- **Health per part:** config valid, saved Nexus session and its age, tenant-lock state, Google Sheets reachable, deployed Nexus
  versions (code sync at 09:00).
- **Re-test list:** every bug tab, rows with developer status Resolved / Development Completed / Ready for Retesting / Fixed / Deployed
  and a blank Re-test Status. Grouped by part (India tab → India; Japan tab → Japan; Dubai UAT / Dubai PROD / Dubai PROD demo → Dubai;
  LIN PROD tab → India, re-tested on India UAT). PROD rows first.
- **Today's plan:** the delete and send lists per part.
- **What the run will delete:** a dry run of each delete: every pre-alert holding our samples, whoever sent it (UAT sample rule).
  Protected jobs and rows that only name the case without the sample's bill are listed as kept.
- **Output:** `runs/_daily/<date>/morning_brief.md`, `morning.json`, `retests_<part>.json`.

### 5.1 The go
"Execute DAILY_QA_RUN" is the go for the day (`./nx daily go`). It covers every delete of a pre-alert holding our samples in India UAT
and Dubai UAT (any sender, RULE 27-Dec) and every send. It expires at midnight. Without it, every gated step stops with
"Nothing was deleted or sent".

### 5.2 Re-tests (one seamless pass across all tenants, before the regression)
For every waiting row of every tab, one after another, without stopping:
1. **Read the row.** Issue, job, attachments, and the comments by developers and QA.
2. **Reproduce on the right environment.** India / Japan / LIN PROD rows on UNI; Dubai PROD + Dubai UAT rows on Dubai UAT. Use the
   row's sample, or an equivalent from our samples. Before a resend, the sample is cleared in Nexus (any sender, UAT sample rule).
3. **Re-classify needed:** the row gets PENDING with the exact step for the QA lead, and the pass goes on (verified later, read-only).
4. **Verdict first:** RESOLVED / NOT RESOLVED / BLOCKED / PENDING, with Expected (document / requirement) vs Actual (Nexus) and outlined
   evidence (the field in red, the correct value in green).
5. **Record it** in `runs/_daily/<date>/retest_results.json` and prepare the sheet change (Re-test Status, Re-test By, Comment,
   evidence chips, row colour). It waits for the QA lead's confirmation at the end.
6. After the pass: `./nx daily retest-report`, the simple report (summary line, one short table per tenant, "Needs you").

### 5.3 India (UNI) — 16 regression cases
| Case | Mail | Documents | What it mainly covers |
|---|---|---|---|
| REG-001 | consolidated | Master + House + Manifest + Invoice + Packing List | Air consol: full set in one PDF, split and mapping |
| REG-002 | consolidated | Master + House + Manifest + Debit Note + Invoice + Packing List + PO | Debit Note under Master; PO handling |
| REG-005 | consolidated | Master + House + Manifest + Invoice + Shipper Document | Shipper Document mapping; flight legs / carrier prefix |
| REG-006 | individual (6 mails) | Master + House + Manifest + Debit Note + Invoice + Packing List | One mail per document; grouping into one job |
| REG-007 | individual (5 mails) | Master + House + Manifest + Delivery Note + Invoice | Delivery Note under House; LOGISTEED invoice = Debit Note |
| REG-009 | consolidated | Master + House + Manifest + unclassified page | Unclassified page not mapped; scanned House (OCR) |
| REG-011 | individual (4 mails, 60 s apart) | Master + House + Manifest + dummy document | Dummy document not mapped; ordering |
| SEA-REG-001 | consolidated | Master + House + Invoice + Packing List | Sea consol mapping; vessel / ports |
| SEA-REG-002 | consolidated | Master + House | Sea basic; party postcodes |
| SEA-REG-003 | consolidated | Master + House | Sea basic (second carrier) |
| SEA-REG-004 | consolidated | Master (multi-page) + House | Multi-page Master |
| SEA-REG-005 | consolidated | Master + House + Packing List | Packing List fields (gross weight) |
| SEA-REG-006 | consolidated | House + Invoice + Debit Note | House volume; Debit Note |
| SEA-REG-007 | consolidated | Master (scanned) + House | Scanned Master (OCR + Tesseract) |
| SEA-REG-008 | consolidated | Master + House (scanned page) | Scanned House page |
| SEA-REG-009 | consolidated | Master + two House bills | Multi-House Sea |

**Procedure:**
1. Delete every pre-alert holding these samples, whoever sent it (UAT sample rule).
2. Pre-send bill check.
3. Send all 28 mails one by one, at least 30 s apart (REG-011: 60 s).
4. Check every case in 2 read-only windows (section 6).

### 5.4 Japan (UNI, reported as Japan) — 21 cases in two waves
SEA-JPN-00x (consolidated) and SEA-JPN-10x (individual) are the **same shipments**, so they never run in the same wave.

| Shipment | Wave A case | Wave B case | Documents | Covers |
|---|---|---|---|---|
| JPN-REG-001 | SEA-JPN-001 | SEA-JPN-101 | Master + House + Invoice + Packing List | Sea full set |
| JPN-REG-002 | SEA-JPN-002 | SEA-JPN-102 | Master (3 p) + House (scanned) + Debit Note + unclassified | Scanned House, Debit Note, unclassified |
| JPN-REG-003 | SEA-JPN-003 | SEA-JPN-103 | Master (scanned, 4 p) + telex release | Scanned Master, unclassified |
| JPN-REG-004 | SEA-JPN-004 | SEA-JPN-104 | Master (draft) + House (check copy) | Draft documents |
| JPN-REG-005 | SEA-JPN-005 | SEA-JPN-105 | Master + House + Manifest + Debit Note | Manifest, Debit Note |
| JPN-REG-006 | SEA-JPN-006 | SEA-JPN-106 | Master (sea waybill) + Debit Note + Credit Note | Credit Note, Debit Note |
| JPN-REG-007 | SEA-JPN-007 | SEA-JPN-107 | Master (draft) only | Master-only job |
| JPN-REG-008 | SEA-JPN-008 | SEA-JPN-108 | House (sea waybill) + Debit Note × 2 | House-only job, two Debit Notes |
| JPN-REG-009 | SEA-JPN-009 | SEA-JPN-109 | Master only | Master-only job |
| JPN-REG-010 | SEA-JPN-010 | — | Master (waybill) + House + Debit Note × 2 | Debit Notes (LOGISTEED rule) |
| JPN-REG-201/202 | JPN-AIR-001 | JPN-AIR-002 (follow-up) | Air Master + House + Manifest; then the Debit Note mail | Air; follow-up mail joins the job |

**Procedure:**
1. Delete every pre-alert holding the Japan samples of both waves, whoever sent it.
2. Wave A: send all, check in 2 windows.
3. Delete wave A's own pre-alerts, keeping SEA-JPN-010 and JPN-AIR-001.
4. Wave B: send all (JPN-AIR-002 skips the "already in Nexus" stop), check in 2 windows.

Party IDs and branches come from UNI's master data. A Japan expectation tied to LJP master data is reported, not raised as a bug.

### 5.5 Dubai (Dubai UAT, LAE) — 16 cases
| Case | Documents | Covers |
|---|---|---|
| DXB-003 | Master (Direct Master) + Invoice | Air Direct Master |
| DXB-004 | Master + House + Invoice (scanned) | Scanned invoice |
| DXB-005 | House + Invoice (scanned) | House-only, scanned |
| DXB-006 | Master + Invoice (one scanned PDF) | Scanned combined PDF |
| DXB-007 | House | House-only |
| DXB-008 | Master + House + Invoice + Packing List | Air full set |
| DXB-009 | House + Invoice | House-only with invoice |
| DXB-010 | Master (Direct Master) + Invoice | Air Direct Master (2nd) |
| DXB-011 | House + Invoice (scanned) | Third-country (no Master), scanned |
| DXB-013 | Master + House + Manifest | Air Manifest |
| SEA-DXB-001 | Master + House × 2 | Sea multi-House |
| SEA-DXB-002 | Master + House (scanned) | Scanned House |
| SEA-DXB-012 | House + Debit Note + other document | Debit Note; duplicate MBL handling (Sl 45) |
| SEA-DXB-014 | House + Invoice + Packing List | House with supporting docs |
| SEA-DXB-015 | Direct BL + Invoice + Packing List + Shipper Doc | Direct BL; linking under the House (Sl 47/48) |
| SEA-DXB-016 | Master + House | Sea basic |

**Procedure:**
1. Delete every pre-alert holding these samples, whoever sent it (UAT sample rule).
2. Pre-send check.
3. Send all, one by one.
4. Check in 2 windows.

This also covers the Dubai PROD bug rows (rule 23-Dec).

### 5.6 LIN PROD Auto-forwarding (read-only, runs in parallel)
Built and run **outside nexus_agent**, in the Auto-forwarding folder (that project's rule: no nexus_agent code runs against Nexus for it).

**Where it runs:** `Auto-forwarding_Pre-alerts_LIN_India_Tenant/runs/<date>/lin_prod_round<N>/_tools/`

**The steps:**
1. `n_list_full.py --since <end of last round>`: job list (GET /emails).
2. `poll.py`: only jobs at 100% and unchanged ≥ 10 min are opened; the rest carry over to the next round.
3. `workers.py --workers 3`: per job, email + shipment + extraction records (GET) and the viewer panel (UI), by URL only.
4. `pdf_fetch.py`: the original documents.
5. `fw_validate.py`: document vs Nexus UI per field.
6. `hitl_capture.py`: all Nanonets fields of every Master / House with a Verify (HITL) button. Read only; left by URL; never Approve /
   Exit / Close.
7. `compare4.py`: **document vs UI vs GET API vs Nanonets**, root-cause class per finding.
8. `./nx daily lin` (nexus_agent, offline): reads the round's `lin_autoforward.json` and trace counts for the report.

**Safety:** the harness passes GET / HEAD / OPTIONS and the login only; everything else is aborted and logged. The trace log must show
GETs only. If a view appears to change a record, stop and report.

### 5.7 Triage
For every FAIL / REVIEW left after the checker:
1. **Verify against the PDF:** the field's own box, by viewer heading and column position, with outlined evidence.
2. **Cross-check the bug tabs and the local bug store:** a match is "existing bug Sl N, still open"; never logged as new.
3. **Root cause and owner:** from the Nanonets value (HITL), the GET API value (LIN PROD), and the Nexus code path at the deployed tag.
4. **New candidate:** short template (Priority, Issue, Steps, Environment, Expected, Actual, Test data, Note) with the sample PDFs and
   evidence. It waits for the QA lead's yes.

### 5.8 Report
`./nx daily report` gives one page (`runs/_daily/<date>/daily_report.html`) with one section per part. Evidence and the self-contained
HTML report go to Drive, and the report artifact is published.

### 5.9 Sheet and team
- **After each yes:** the row is written; chips are checked 65 s later; the row is coloured (red = Not Resolved, yellow = dev resolved /
  QA to test, green = QA Resolved).
- **Cliq:** the short 6-line form, Nexus issues → Development team, Nanonets issues → Technical team; only on the QA lead's go.
- **Daily update:** "Hi team, today's QA update:" with numbered one-line points, a count line and a pending-review line, after the go.

### 5.10 Evening cleanup (17:00, Mon–Sat)
`./nx nightly-cleanup`, India UNI only. It covers developer / teammate copies of our regression samples and our own rows of days whose
evidence is in Drive. It only runs between 16:45 and 23:59, with at most 40 deletes, protected jobs and a log in `runs/_cleanup/<date>/`.
Mode: **dry run** (lists only) until the QA lead switches it to execute.

## 6. What every case is checked for

| # | Check | Pass means |
|---|---|---|
| 1 | Pre-send bill check | The sample's bills / FJ are not already in Nexus. |
| 2 | Pre-alert created | A job appeared (time recorded); the first look is at 3 min, then polling until 7 min. |
| 3 | Document mapping | Every document is under the right parent and type; no unexpected or missing documents. |
| 4 | Master fields | Every field matches the document: numbers, parties, routing and legs, cargo, freight, dates. |
| 5 | House fields | Same as the Master, for each House. |
| 6 | Supporting documents | Invoice, Packing List, Manifest, Debit / Credit Note and Shipper Document fields match. |
| 7 | Party Master | Postcode must match (High); name partly (Medium); address partly (Low → REVIEW); IDs compared with the UAT twin. |
| 8 | Business rules | Debit Note rule, Direct BL / Direct Master, third-country branch, blank Place of Delivery accepted, carrier prefix, follow-up duplicates expected. |
| 9 | Nanonets (HITL) | Every Master / House field read from the HITL page; document vs Nanonets vs Nexus. |
| 10 | Root cause | Nanonets / Development / Business rule / Mapping / Review, with the Nexus code path for Development items. |
| 11 | Checker quality | Guard → verdict3 → Nanonets → box reader → Tesseract (each can only lower a flag); doubt = REVIEW. |
| 12 | Evidence | Pre-Alerts page + expanded row, each failing field outlined, sample PDFs, Nanonets proof, trace. |

## 7. Coverage matrix (daily)

| Area | India | Japan | Dubai | LIN PROD |
|---|---|---|---|---|
| Air consolidated / individual mails | ✓ / ✓ | ✓ (Air) / — | ✓ / — | live mail |
| Sea consolidated / individual mails | ✓ / — | ✓ / ✓ | ✓ / — | live mail |
| Master + House + Manifest | ✓ Air | ✓ Sea + Air | ✓ Air | ✓ |
| Invoice / Packing List | ✓ | ✓ | ✓ | ✓ |
| Debit Note / Credit Note | ✓ / — | ✓ / ✓ | ✓ / — | ✓ |
| Delivery Note / Shipper Doc / PO | ✓ / ✓ / ✓ | — | — / ✓ / — | ✓ |
| Scanned documents (OCR) | ✓ | ✓ | ✓ | ✓ |
| Multi-House | ✓ Sea | — | ✓ Sea | ✓ |
| Master-only / House-only jobs | — | ✓ / ✓ | — / ✓ | ✓ |
| Direct BL / Direct Master | — | — | ✓ / ✓ | ✓ |
| Third-country | — | — | ✓ (House only) | ✓ |
| Unclassified / dummy page | ✓ | ✓ | ✓ | ✓ |
| Follow-up mail to an existing job | — | ✓ | — | ✓ |
| Duplicate attachment in one mail | — | — | ✓ | ✓ |
| Nanonets (HITL) per field | ✓ | ✓ | ✓ | ✓ |
| UI vs GET API | — | — | — | ✓ |
| CargoWise push + Job XML | not daily | not daily | not daily | never (read-only) |

CargoWise push / XML is not part of the daily run. Adding it is a scope change for the QA lead to decide.

## 8. Verdicts and classes

| Verdict | Meaning |
|---|---|
| PASS | Nexus matches the document (after normalising format). |
| FAIL | Reliable document reading, Nexus differs, no rule explains it: a bug candidate. |
| REVIEW | Doubtful reading (scan, box) or a partial match: look by eye; never counted as a bug. |
| NOT_VERIFIABLE | The value can't be read from the document; never a pass. |
| INFO | A value Nexus holds itself, or nothing to compare. |
| KNOWN | Already logged, or decided "not a bug". |
| Re-test verdicts | RESOLVED / NOT RESOLVED / BLOCKED / PENDING. |
| Root-cause classes | Nanonets extraction (Technical team) · Development logic (Development team) · Business rule / configuration · Mapping · Review required. |

## 9. When something goes wrong

| Situation | What the run does |
|---|---|
| India UAT busy (another tester's run) | Waits; India / Japan start on the QA lead's word. |
| Nexus session expired / login fails | Stops before sending; logs in again; never retries a login more than twice (lockout). |
| Wrong organisation after login | Stops (org claim check); nothing is sent or opened further. |
| A case's sample is in someone else's pre-alert | Deleted under the UAT sample rule, then sent (no stop); kept only if protected or not our document (listed in the report). |
| Pre-alert not received in 7 min / stuck "Re-processing" | Case = NOT_RECEIVED / ERROR with time; re-checked once at the end; reported, never PASS. |
| A check crashes | That case = ERROR with the reason; the run continues. |
| LIN PROD job not stable | Carried over to the next round. |
| A blocked request other than "mark read" on LIN PROD | Stop and report. |
| Timer missed (laptop off at 17:00) | The cleanup skips that evening; it never runs into the morning. |
| Anything changed by mistake | Stop, report exactly (system, record, action, time); never undo it alone. |

## 10. Gates (never skipped)

1. No send and no delete without **today's go** (the start command).
2. **UAT sample rule (27-Dec):** in India UAT and Dubai UAT, every pre-alert holding our samples is deleted, whoever sent it, without asking;
   protected jobs and rows that only name the case (no sample bill) are kept and listed; every deleted job is reported. Never on LIN PROD,
   Dubai PROD or the Japan LJP tenant.
3. **Bug sheet:** written only after the QA lead's confirmation at the end of the run. QA edits only Re-test Status / Re-test By / Comments
   (appended, chips kept).
4. **Cliq and the daily update:** only after the QA lead's go, in the short forms.
5. **LIN PROD:** never change or touch; GET + HITL reading only; no Quadance.
6. **Dubai PROD:** never sent to.
7. Headed browser; write guard on; credentials only from their files, never printed.
8. **Every report states what was changed in Nexus** (our deletes + new pre-alerts). LIN PROD reports state "No data was modified in
   Nexus or Quadance."

## 11. Daily outputs (definition of done)

| # | Output | Where |
|---|---|---|
| 1 | Morning brief | `runs/_daily/<date>/morning_brief.md` |
| 2 | Re-test results (verdict, Expected vs Actual, evidence; sheet pending yes) | report + evidence folders |
| 3 | Regression per part: Passed / Failed / Review / Blocked / Error, completion % | `runs/…/<RUN>/report/`, daily report |
| 4 | LIN PROD: jobs checked / carried, findings per class, GET-only proof | round folder + daily report |
| 5 | Verified new bug candidates with owner | daily report; local bug store (PENDING) |
| 6 | Consolidated report + Drive evidence + report artifact | `runs/_daily/<date>/daily_report.html`, Drive |
| 7 | Draft daily update | chat, for the QA lead's go |
| 8 | Time per part (target check) | `runs/_daily/<date>/<step>.json` |

## 12. Measures tracked

| Measure | Target |
|---|---|
| Completion per part (cases run / in scope) | 100% (or stated reason per case) |
| Time per part | India ≤ 70 · Japan ≤ 75 · Dubai ≤ 70 · LIN ≤ 60 min |
| Re-test turnaround (Resolved → verdict) | next working morning |
| Checker FAIL precision (weekly golden-set replay) | ≥ 85%, rising; real bugs missed = 0 new |
| Bug-list accuracy (candidates confirmed by the QA lead) | ≥ 99% real |
| LIN PROD read-only proof | 0 non-GET requests sent |

## 13. Weekly (Friday, in addition)

- Pass-rate and bug trends per part for the week.
- `./nx checker-baseline --replay`: FAIL precision, missed bugs. Every new false alarm becomes a rule, a test and a golden-set label.
- Sample-gap review; new samples are added to the regression **only with the QA lead's yes (plan change)**.
- Code-sync review: Nexus versions deployed this week, and which logged bugs they may affect.

## 14. Known coverage gaps (samples needed, docs/SAMPLE_GAPS.md)

| Part | Not covered yet | Needed from |
|---|---|---|
| India | 7-document Air set (REG-016); Sea Manifest; Sea Delivery Note / Shipper Document; multi-House with per-House documents; Direct BL Sea variants | Logisteed India samples |
| Japan | Air with shipper CI / PL; Air multi-House; Air Direct Master / third-country; Sea Direct BL / third-country | LJP import team |
| Dubai | Air 1 Master + 3+ Houses; complete third-country set; Debit Note set with its MBL; courier; missing invoices of 5 sets | Dubai office |
| All | CargoWise push / Job XML in the daily run | QA lead decision |

## 15. Readiness

| Item | Status (27-Dec) |
|---|---|
| India / Japan / Dubai steps, gates, waves, send-first + 2 windows | Built, dry-run tested; first live morning waits for India UAT free + the go |
| LIN PROD round tools | Built, tested offline on round-6 data; needs the "Nexus PROD" login section + a first supervised round |
| Consolidated report, re-test list, evening cleanup at 17:00 | Built / active (cleanup in dry run) |
| 09:30 morning timer | Optional, not built; the run starts on "Execute DAILY_MORNING_E2E" |

## 16. Change log

| Version | Date | Change | By |
|---|---|---|---|
| 1.0 | 27-Dec-2026 | First fixed version: India, Japan on UNI (both halves daily), Dubai on Dubai UAT, LIN PROD read-only 4-way comparison, one report, one morning go. | QA lead |
| 1.1 | 27-Dec-2026 | Evening cleanup moved to 17:00 IST Mon–Sat (was 20:30); window 16:45–23:59. | QA lead |
| 1.2 | 27-Dec-2026 | Detailed edition: roles, environments, per-step procedures, per-case tables, coverage matrix, verdicts, failure handling, outputs, measures. No change to scope, order, gates or times. | QA lead |
| 2.0 | 27-Dec-2026 | QA lead's goals: one seamless re-test pass across all tabs at the start (LIN PROD rows on India UAT), simple re-test report, then a non-stop regression (`./nx daily run`); UAT sample rule: delete any sender's pre-alerts holding our samples, no permission; the start command is the go; one confirmation at the end. Japan LJP tenant out of scope. | QA lead |
