# Execute commands (no Claude needed)

Complete list of every command and flag: [docs/COMMANDS.md](../docs/COMMANDS.md). Zoho daily update: `./nx post-update --file state/zoho_update.md`.

Always start from the project folder. `./nx` and `./run_regression.sh` always use the project's own Python, so they work
from any terminal. **Whatever you run is really sent** (a preview needs `--dry-run`).

```bash
cd /home/unifo/Downloads/nexus_agent
```

## Most used (the daily routine)
```bash
./run_regression.sh REG-001 --validate    # 1. THE full run: send -> wait for Nexus -> mapping check -> Master, House, Manifest, Invoice, Packing List data checks (every field printed) -> bug candidates
./nx validate-master                      # 2. Re-check the Master data of what is ALREADY in Nexus (no send). Defaults to REG-001
./nx validate-house                       #    ... the House data
./nx validate-docs                        #    ... Manifest, Invoice and Packing List (add --only invoice to check one)
./nx validate                             #    ... the mapping (which document sits under Master / House / Manifest)
./nx bugs                                 # 3. Decide on the bug candidates: y = add to the UAT bug sheet, n = not a bug, s = skip
./nx history                              #    Internal bug history: bugs found, how often each came back (per pre-alert), status, sheet row
./nx casedoc                              #    Write every validation of REG-001/REG-002 into a new tab of the test-case Excel (backup first)
./nx log "what we changed or decided"     # 4. Add a note to today's entry in docs/PROGRESS_LOG.md
./nx login                                # 5. Nexus session expired: log in by hand once (log in, then close the window)
./run_regression.sh REG-001               #    Send only, no UI check
```
**Before every run:** delete the old pre-alerts of that case in Nexus. Otherwise the new email is linked to the old
pre-alert and lands in *Others* as a duplicate. (Nothing is deleted automatically yet.)

## What `./run_regression.sh <CASE> --validate` does (time counted from sending, T)
| When | What |
|---|---|
| T+0:00 | the case's emails are sent (the Nexus login is checked first; if it expired, nothing is sent) |
| T+3:00 | buffer over: first look in Nexus (countdown printed meanwhile) |
| T+3:00 to T+7:00 | polls every 20 s until the pre-alert appears and its job progress is 100% |
| then | **mapping check**, then the **Master, House, Manifest, Invoice and Packing List data checks**: every field is printed as `field : value` with the count and compared with the source PDF |
| at the end | the FAIL/REVIEW findings are saved as **bug candidates** ("BUG CANDIDATES: n new ... Review them with ./nx bugs") |
| T+7:00 | still nothing in Nexus: the case is reported NOT_RECEIVED |

The browser is always visible. Several cases: each is sent, validated, then the next one is sent.
Timing is in `config/settings.yaml` -> `validation:` (`initial_wait_seconds`, `poll_seconds`, `max_wait_seconds`).

## Bugs and the Google sheet (nothing is added without your y)
```bash
./nx bugs --list          # only list the candidates (nothing is asked, nothing is written)
./nx bugs                 # one by one: shows what the document says, what Nexus shows, the screenshot and the two-line bug
                          #   [y] add to the UAT bug sheet   [n] not a bug (remembered, never asked again)   [s] skip for now   [q] quit
./nx bugs --check-sheet   # read-only: connects to the sheet and Drive, shows the tab, the columns and how they are filled,
                          #   and whether the evidence folder accepts files. Run it after any Google change.
```
What a **y** does (backend `auto` = Google sheet once `--check-sheet` has succeeded, otherwise a paste file):
1. Adds one row at the **end** of the *UAT Functionality Bugs* tab, in the team's format: next Sl.no, Nexus job (IPA), MOT, File Name, bug text, Priority, Date `dd/mm/yyyy`, Reported By, QA Team, Status. Existing rows are never changed.
2. Uploads the screenshot and the source PDF to Drive: `UAT Bugs > Regression testing > Reg - Air & Sea > <dd-mm-yyyy>` (today's folder is created if missing) and writes the **File Name cell as two chips** (evidence, then `Doc:` and the PDF), like the team's own rows.
3. If Drive fails, the bug row is still saved and the message says "evidence NOT linked".

Priority and status default to `High` / `Not Taken`; to log with another value (for example Medium and *Discussion needed*), say so and the agent sets it for that bug.
Settings: `config/settings.yaml` -> `bugsheet:` (`spreadsheet_id`, `tab_gid`, `evidence_folder_id`, `evidence_path`, `reported_by`, `defaults`, `backend`).

### One-time Google setup (already done on 2026-10-24)
1. In the Google Cloud project: enable the **Google Sheets API** and the **Google Drive API**.
2. Run `./nx bugs --check-sheet` and click **Allow** (one login covers Sheets and Drive; saved in `secrets/google_bugs_token.json`).
3. The Google account needs edit access to the bug sheet and the evidence folder.

### If something goes wrong
| Message | What to do |
|---|---|
| `Nothing was sent. Nexus session expired ...` | `./nx login`, log in, close the window, run again |
| `Google Sheets API has not been used in project ...` (403) | Enable the Sheets API (or the Drive API) in the Cloud console, wait 2 minutes, run `./nx bugs --check-sheet` |
| `NO permission to add files to it` | Give the Google account edit access to the evidence folder |
| `evidence NOT linked` | The bug row is saved; check Drive access, then tell the agent to attach the evidence |
| `no pre-alert for REG-001 in Nexus` | Not there after 7 minutes, or it went to the *Others* tab as a duplicate: delete the old pre-alert first |
| Differences that look odd | Someone may have edited the pre-alert in Nexus after it was created; re-run on a fresh one |

## Several cases / the daily tag AIR_SINGLE_HOUSE_DAILY (15 emails)
```bash
./run_regression.sh REG-001 REG-002 --validate     # per case: send -> validate -> next
./run_regression.sh air-daily --validate           # REG-001, 002, 005, 009 validated (006, 007 are sent; their UI checks are not built yet)
./run_regression.sh air-daily                      # send only, 5-minute gap between cases
./run_regression.sh --send-first india-all         # SEND-FIRST (24-Dec): all 16 India cases sent first (28 emails, one by one, >= 30 s apart),
                                                   #   then checked in 2 read-only windows in parallel (validate-run, same run ID); target ~1 h
./run_regression.sh --send-first --windows 3 REG-001 REG-002 SEA-REG-001   # any case list; --dry-run shows the send list and the window split
```
Cases with samples: REG-001, 002, 005, 006, 007, 009. REG-003 is excluded (same shipment as REG-007); REG-016 is a hypothetical case with no sample (not executable). REG-011 uses a sample split from FJ-0001012 plus a dummy unclassified document (its own shipment, no collision with other cases): `./run_regression.sh REG-011 --validate`.

## Known-issue baseline and bug history
- A finding that is already logged in the bug sheet (or marked "not a bug") is shown as **KNOWN**: visible, but it does not fail the case. Only NEW differences fail. If a logged bug's field matches the document again, the run prints "possibly FIXED".
- Every finding is also counted in the **bug history** (one occurrence per Nexus pre-alert; re-checking the same pre-alert is not a repeat). `./nx history` shows the totals, the bugs that came back and how many times.
- `./nx casedoc` writes the full validation list (mapping + every field, expected, last result, baseline, bug-sheet row) into the tab "Validations REG-001 & REG-002" of `Air_Single_House_Daily_Regression.xlsx`.

## Screenshots (every check, nothing overwritten)
- Every check saves the **Pre-Alerts page** (`prealerts_list.png`) and the **expanded row** with Shipment Details (`prealert_expanded.png`), plus the viewer and data screenshots, in `runs/<date>/<case>/`.
- Each screenshot is also copied to `runs/<date>/<case>/archive/<run time>_<IPA>_<name>.png`, so a later run never overwrites an earlier one (e.g. a pre-alert you delete afterwards).

## Trace of every check (pick the exact screenshot for a bug) and root cause
- Each check writes ONE trace per case and pre-alert: `runs/<date>/<case>/trace_<run time>_<IPA>/` with the screenshots numbered in the order they were taken (Pre-Alerts page, row expanded, each viewer parent with Unmatched/Unclassified open, each other linked document opened in the viewer such as SHIPPERDOC and DELIVERYNOTE, the row's "Unresolved Documents" block when it has one, the Others tab, then the data panels) and an **`index.html`** that shows them all with captions. Open the index in a browser.
- The index starts with **Probable root cause**, and the mapping report prints the same lines (`PROBABLE ROOT CAUSE: ...`): wrong house number read by Nexus, documents left Unmatched, a Master received as its own pre-alert, follow-ups in the Others tab, a document not classified anywhere. They are hints for the tester, not a verdict.
- A document counts as Unmatched only if it is linked under no parent (a parent's Unmatched list repeats documents linked elsewhere).

## Scanned documents (OCR)
- A page without a text layer (a scan) is read with OCR when it is CHECKED (never when sending): the right orientation is found, the text is cached in `state/ocr_cache/` (first read ~10 s per page, then instant).
- Every value Nexus shows is looked up in the OCR text (dates printed as `08AUG`, units printed as `K`, numbers, 75% of the words of a name or address). Found = PASS; not found = **REVIEW** ("look at the scan by eye"). OCR can misread characters, so a scan never produces a FAIL or a bug candidate on its own.
- Documents a case does not list (e.g. no Invoice in REG-009) are skipped instead of reported as errors.

## Where to look afterwards
| What | Where |
|---|---|
| Send report | `runs/_reports/suite_<time>.csv` |
| Mapping report | `runs/_reports/validate_<time>.csv` |
| Data reports (every field, expected vs Nexus) | `runs/_reports/master_data_`, `house_data_`, `manifest_data_`, `invoice_data_`, `packing_data_<time>.csv` |
| Screenshots | `runs/<date>/<case>/` (copies named for the bug in `runs/evidence/`) |
| What was sent | Gmail Sent, search `"Regression testing"` |
| What we did and what is next | `docs/PROGRESS_LOG.md` |

## Flags (`run_regression.sh`)
| Flag | Meaning |
|---|---|
| `--validate` | after each case is sent: buffer, polling, mapping check and the five data checks (headed) |
| `--no-wait` | no 5-minute gap between cases (send only; `--validate` spaces cases itself) |
| `--no-force` | skip cases that fail screening (REG-002 and REG-009 would be skipped) |
| `--dry-run` | preview only, sends nothing |
| `--tenant <name>` | run for that tenant only (default `india`: today's `config/`, `state/`, `runs/`). Another tenant needs `config/<name>/settings.yaml` with `tenant: <name>` and its own `state/<name>/`, `runs/<name>/` and session file, else nothing runs |

**Golden gate** (after a regression run, needs no Nexus): `./nx golden --day yyyy-mm-dd` compares that day's reports with the frozen baseline in `runs/golden/`. FAIL = something that passed in the baseline fails or was not checked now (blocks); INCOMPLETE = only not-received / read errors (re-run those cases); PASS otherwise. Exit codes 0 / 1 / 3; CSV in `runs/_reports/golden_*.csv`.

Every `./nx` command takes the same `--tenant <name>` before the command: `./nx --tenant dubai validate --cases ...`.
`./nx validate`, `validate-master`, `validate-house` and `validate-docs` also take `--cases REG-002 ...`, `--wait <seconds>` and `--headless`.

## Occasionally
```bash
./nx cases                                   # list the cases and how many samples each has
./nx ingest                                  # file downloads from samples/_inbox/ under their case
.venv/bin/python scripts/check_session.py    # LOGGED IN / SESSION EXPIRED (Nexus)
.venv/bin/python -m pytest -q                # run the tests (86)
```

## Good to know
- The data checks treat the PDF in `samples/<CASE>/` as the source of truth. Master and House are read from the air waybill by position;
  Invoice, Packing List and Manifest have no fixed layout: key fields are read from the document by label, every other value Nexus shows must appear on the
  document, and an empty field whose value is on the document is a FAIL.
- Verdicts: PASS, FAIL, REVIEW (partly matches, e.g. Nexus adds words to a name: look by eye), INFO (data Nexus holds itself, e.g. Party ID),
  NOT_VERIFIABLE (could not be read from the document).
- The Shipment Details row is checked too: Bill No. = the PDF's AWB number, Branch = destination airport (MAA = Chennai), Job Type = New Job, Status = CW Sync Pending.
- Party addresses are compared with the document (a different place = FAIL, same place with different wording = REVIEW).
- The check looks in Nexus's **Pre-Alerts** tab only. A duplicate in *Others* shows as NOT_RECEIVED.
- Same flow with Claude: say "Execute AIR_SINGLE_HOUSE_DAILY" (uses many more tokens; see `air/AIR_SINGLE_HOUSE_DAILY.md`).
- Full flow in nine steps (clean up, preflight, send, validate, compare, re-test, candidates, report, approvals): say "Execute FULL_DAILY_REGRESSION" (see `FULL_DAILY_REGRESSION.md`).

_Last updated 2026-10-26: trace folders, root cause, baseline, bug history, case documentation, default mapping._

## Run report (today's run only)
`./nx runreport [--date yyyy-mm-dd]` prints observations per case, the bugs found in the run, raised bugs still there, and previously raised bugs that passed in this run. `run_regression.sh` prints it automatically at the end of every run (not on `--dry-run`) and saves `runs/_reports/runreport_<date>_<time>.md`.

## Live view of a run
No browser tab opens during a run any more. The live status page is still written (**runs/_live/index.html**, same text in `runs/_live/live.log`): open it yourself if you want to follow a run. Turn it off with `NEXUS_NO_LIVE=1`.

## Automated test report (one browser launch per run)
`./nx runreport [--date yyyy-mm-dd]` writes **runs/_reports/runreport_<date>.html** and opens it ONCE; `run_regression.sh` does this at the end of every run. Individual `validate*` / `suite` commands only write the file (path printed), they no longer open tabs. The page has the Nexus logo and the heading "Automated test report" and **consolidates every run of the day**: summary tiles, a timeline of all runs of the day (sends, mapping checks, Master / House / Manifest / Invoice / Packing List checks), the latest result per case, and per case: all attempts of the day, mapping, what Nexus holds, root causes, the fields that did not match, every field checked (collapsible per document), screenshots and the bug sections. Nothing is added to the bug sheet from it. `NEXUS_NO_LIVE=1` stops it opening.

## Sea single house (send, then validate one case at a time)
- Cases: `SEA-REG-001` to `SEA-REG-009` (009 = DAP-FJ-0002952: House Incoterm must show DAP) in `knowledge_base/testcases/Sea_Single_House_Daily_Regression.xlsx`; samples in `samples/SEA-REG-00x/`.
- Preview, nothing sent: `./run_regression.sh sea-daily --dry-run --no-wait` (one case: `./run_regression.sh SEA-REG-002 --dry-run`).
- Send (only on request, after the old pre-alerts are deleted): `./run_regression.sh SEA-REG-002`. The subject is `SEA-REG-002 | QA agent trigger ... | Pre-Alert FJ-0001497 | CONSOLIDATED (MASTER+HOUSE)`.
- `--validate` in the suite is still refused for Sea; run the checks after sending, one case at a time: `./nx validate --cases SEA-REG-001`, then `validate-master`, `validate-house`, `validate-docs` with the same `--cases`.
- Sea data checks (`nexus_agent/sea_check.py`): every Nexus field is looked up in the text of its own bill (MBL pages for the Master, HBL pages for the House); PASS = printed on the document, FAIL = not printed, REVIEW = partly, or a scan read with OCR. Invoice / Packing List use the usual docs check on the Sea parts.
- Screening reads Sea bills with `pdf_split_sea` (config): the carrier form is the MASTER, a bill starting with the forwarder reference is the HOUSE; scanned pages are read with OCR (about 2 minutes for SEA-REG-005).
- Source bill: the Sea check uses the bill that prints the bill number Nexus shows (not the first screened bill), so a sample with two bills (SEA-REG-006) is compared page by page against the right one. Dates are read as `21/07/2026`, `Jul.21,2026`, `21 JUL 2026`, `dd/mm/yy` and others.
- Same shipment already in Nexus: a resent or repeated shipment can be absorbed into the existing pre-alert (SEA-REG-005: IPA/2332 grew from 15 to 30 pages; SEA-REG-006 first send created nothing). Delete the older pre-alert (you do it, the agent never deletes) before sending; if no new pre-alert appears after 7 minutes, look for it in the old one.
- Resend after the pre-alert was deleted: `./nx suite --cases SEA-REG-005 --resend --force` (`run_regression.sh` has no `--resend`).
- Expectations changed by the user: SEA-REG-006 maps the Debit Note to the Master (Master + House + Debit Note).
- Results are recorded in the Sea workbook (columns Last Known Nexus Job, Daily Result, Nexus Job (today), Tester / Remarks), today's run report (`./nx runreport`), the bug sheet (on your yes, with the screenshots and the pre-alert PDFs) and `docs/PROGRESS_LOG.md`.
- Findings you confirmed as not a bug (party-master names/addresses/postal codes, carrier name, Pol/Pod codes, freight payment, FCL/LCL, volume and unit reviews) are marked NOT_A_BUG and shown as KNOWN in later runs.

## Japan: debit notes, split documents, Master Document XML (26-Nov-2026)
- Rule (Japan sheet Sl 19): a document titled INVOICE with a LOGISTEED party on it (or starting with LOGISTEED) is a Debit Note -> Master. Config: `config/japan/settings.yaml` `pdf_split_sea.agent_bill_to` / `agent_bill_starts`. Nexus does not do it yet: Invoice under House is reported KNOWN (`validation.agent_debit_note_gap: known`; set `fail` once Nexus has the feature).
- Split documents (Japan sheet Sl 20): every mapping check reports FAIL when a document type is linked AND has more pages in Unmatched Documents (e.g. 1 page linked, 3 unmatched).
- Debit Note in the CargoWise Master Document XML: after a Push, save the pushed XML files in `samples/japan/<CASE>/xml/` and run `./nx --tenant japan check-doc-xml --cases SEA-JPN-002` (or `--xml <folder>`). Reads the PDFs inside every 'NEXUS PUSH DOC' file of the Consol: a Debit Note there = FAIL. Nothing is pushed by the agent.
- XML validation, phase 1 (offline): `./nx --tenant japan validate-xml --xml <files or folder> --label "IPA/122 Sl 53"`. Reads every .xml / .txt UniversalShipment file given, finds the Consol and its SubShipments (Direct BL = a SubShipment with the Consol's waybill) and checks the tenant's `xml_rules:` (config/<tenant>/settings.yaml). Japan: Sl 53 SubShipment ShipmentType Code = STD on a Direct BL (Consol ShipmentType shown as INFO), waybills agree; Master Document XML files ('NEXUS PUSH DOC') also get the Sl 19 Debit Note check. CSV in runs/<tenant>/<date>/XML/. Nothing is pushed or opened.
- Reference only (never sent): `knowledge_base/japan/reference/debit_note_scenarios/` (grouped copies of the LOGISTEED-invoice shipments).

## Daily update (team format, rule 27-Nov-2026)
- Format: one short paragraph, e.g. "Hi team, I have worked on date difference (reports) and custom description char length (export) testing." plus a one-line version. No headings or tables.
- The automatic draft of `./nx post-update` is a raw list: write the message in the team format to `state/zoho_update.md` and post it with `./nx post-update --file state/zoho_update.md` (`--dry-run` to preview). Nothing is posted without your yes.

## Dubai (LAE) cases and sample gaps (27-Nov-2026)
- 16 cases in `knowledge_base/dubai/testcases/Dubai_Regression.xlsx` (Air `DXB-0nn`, Sea `SEA-DXB-0nn`), samples in `samples/dubai/<CASE>/`.
- Scenario "As Received": one email with every document of the case attached (like the real pre-alert). Send: `./run_regression.sh --tenant dubai DXB-004 ...`.
- Cases already in Nexus under another subject are validated in place by IPA: `validation.case_ipa` in `config/dubai/settings.yaml`.
- Validate: `./nx --tenant dubai validate|validate-master|validate-house|validate-docs --cases <ids> --wait 420`.
- Scenarios blocked by missing samples (all tenants) and what to request: `docs/SAMPLE_GAPS.md`.

## Evidence in Google Drive
`./nx upload-evidence [--date yyyy-mm-dd]` (also run by `run_regression.sh` at the end of every run) puts the day's evidence in `Regression testing / Nexus Automated Test Evidence / <yyyy-mm-dd> /`: `01 Test runs/<CASE> - <IPA>/` (screenshots), `02 Bugs/` (evidence of bugs logged that day) and `03 Report/` (the Automated test report as PDF). Bugs are therefore separated by date. Earlier bug evidence stays in `Reg - Air & Sea / dd-mm-yyyy`.

### Japan Air (JPN-AIR-nnn, 27 Nov 2026)
Air cases live in the Japan workbook next to the Sea cases (`id_pattern ^(SEA-JPN-\d{3}|JPN-AIR-\d{3})$`), scenario `As Received` (all files of the case in one email).
- JPN-AIR-001: MAWB + HAWB + Manifest (first email of the the forwarder pre-alert); JPN-AIR-002: the agent's LOGISTEED invoice = Debit Note (second email, Sl 19 rule).
- Send + validate: `./run_regression.sh --tenant japan JPN-AIR-001 JPN-AIR-002 --validate` (JPN-AIR-002 after 001, case interval 300 s).
- Delete before a resend: `./nx --tenant japan delete JPN-AIR-001 JPN-AIR-002`.

### False-alarm guard (27 Nov 2026)
Every field check (Master, House, Sea, Invoice / Packing List / Manifest / Debit Note) runs `nexus_agent/false_alarm.py` `guard()` just before its verdict.
A FAIL / REVIEW whose document value the checker could not read reliably becomes NOT_VERIFIABLE (listed for a check by eye, never a bug, never a pass);
a difference that is not a data difference becomes INFO / PASS. The reason is in the row's note as `[checker guard: ...]`.
Rules: text from another box (clauses, labels, cargo block), placeholders ('Select', 'AGENT'), rotated / letter-by-letter print, workflow status,
'no value found in the document', flight / voyage number after a place name, one of several containers on the document, several candidate values,
a name box that ran into the address, location code vs name (table `LOCATION_CODES` + `validation.location_codes`; a code of ANOTHER place stays FAIL).
A blank document value (no reading, e.g. a scan) is never decided by the guard. Unresolved rows remarked 'duplicate ...' after a follow-up email are expected.
New false alarm -> add a rule + a test from the real row (tests/test_false_alarm.py) and replay the LOGGED bugs of all tenants: none may become INFO / PASS.

**verdict3 (live from 24-Dec-2026, checker plan step 1).** At the end of `guard()` every row is re-judged by `nexus_agent/verdict3.py`
`apply_live()` (named rules: folding, numbers, look-alike letters, flight carrier prefix, box over-read, document words, party master ...).
The live mapping only LOWERS a flag (FAIL -> REVIEW / PASS / NOT_VERIFIABLE, REVIEW -> PASS / NOT_VERIFIABLE); the one raise is a flight
number missing the carrier prefix that another segment has (PASS -> FAIL, India Sl 27/59). REVIEW is never raised to FAIL (OCR rule), a flag
where Nexus shows nothing is never lowered, and KNOWN / ERROR / Party Master rows are left alone. A changed row keeps the old verdict in
`result_v1` and says `[verdict3: OLD -> NEW; why]` in its note. Off switch: `NEXUS_VERDICT3=0`.
Measure every checker change with `./nx checker-baseline --replay` ("live" block in replay.json: before vs after on the labelled rows).

**Nanonets on every field (live from 24-Dec-2026, checker plan step 2).** `validation.nanonets_hitl_all: true` (config/settings.yaml): the
Verify (HITL) page is read for EVERY Master / House (also with no mismatch; read-only, left by URL), and each field gets
`nanonets_field / nanonets_value / nanonets_agree` (yes / no / n/a; n/a = not a fair pair: codes vs names, units, a leg field vs an
unsegmented Nanonets field, day-only dates). Rule A: bill not read (INFO / NOT_VERIFIABLE), Nexus blank, Nanonets has a value printed on
the document -> REVIEW, 'Nexus issue' (Nexus dropped it), with a HITL screenshot. Rule B: a FAIL that Nanonets classifies 'Passed' (and
Nexus is not blank) -> REVIEW, never PASS. Field CSVs have two new columns: `nanonets_agree`, `result_v1` (verdict before verdict3 / Nanonets).
Off: `nanonets_hitl_all: false` (back to FAIL / REVIEW rows only).

**Ruled-box reader (live from 24-Dec-2026, checker plan step 3).** `validation.boxread: true`: after the Nanonets step, FAIL / REVIEW rows of
box fields (Shipper / Consignee / Notify name + address, Vessel, Port of Loading / Discharge, Place of Receipt / Delivery, Final Destination)
are re-read by `nexus_agent/boxread.py`: the label is found on the page, the cell is taken from the PDF's own drawn lines (a label strip ->
the cell below), and only the words inside are read. If that box holds the Nexus value: FAIL -> REVIEW, REVIEW -> PASS, note
`[boxread: ...]`. Never raises a row; skips scans (no lines), blank Nexus values and ambiguous labels (found in more than one box).
`./nx checker-baseline --replay` re-runs it on the golden set ('boxread' block: real bugs lowered must be 0).
Rule A (step 2) does not apply to Place of Delivery / Final Destination (a blank one is accepted, project rule).

**Second OCR engine (live from 24-Dec-2026, checker plan step 4).** `validation.ocr2: true`: on a scanned Master / House / Sea bill,
REVIEW rows are looked up again in the **Tesseract** text of the same page (`nexus_agent/ocr2.py`; Tesseract 5 = system package
`tesseract-ocr`, wrapper `pytesseract`; free, local). Same look-up as `ocr_adjust` does on the RapidOCR text (`_found_in_scan`:
spaces dropped, dates, numbers, look-alike letters, 75% of name / address words): found -> PASS with `[ocr2: ...]` in the note.
Only specific values (>= 6 letters/digits with a letter) or rows RapidOCR did not find at all; units and Nexus codes (KGS, VIR_WW)
are never looked up; FAIL and blank-Nexus rows are untouched; nothing is raised. No Tesseract installed = no-op.
Tesseract text is cached in state/ocr_cache/<hash>_<page>_tess.txt. Golden replay: 'ocr2' block in checker-baseline --replay.

### Field evidence in the run itself (27 Nov 2026)
Every check run (all tenants, all validate commands, `--validate` runs) captures each FAIL / REVIEW left after the false-alarm guard on the spot:
the field is found inside its own section box, outlined red and screenshotted with the document beside it
(`runs/<tenant>/<date>/<case>/<doc>_field_<Section>_<Label>.png`, max 15 per panel); the bug candidate uses that file as its evidence.
No second visit to Nexus for screenshots. Unresolved Documents rows are read one by one with their remark ('duplicate MBL', 'Duplicate' badge, 'Not yet linked ...').

### Nanonets extraction validation through Verify (HITL) (13 Dec 2026)
- Master and House only (MAWB, HAWB, MBL, HBL). After the field screenshots, every Master / House field still FAIL / REVIEW is
  looked up on the viewer's **Verify (HITL)** page (Nanonets "Final Results") in the same browser pass, and classified:
  **Nanonets issue** (Nanonets differs from the document), **Nexus issue** (Nanonets matches the document, the Nexus UI does not),
  **Passed** (all three agree). Never for Invoice, Packing List, Manifest or other documents, and never for Quadance PROD.
- Where: `nexus_agent/nanonets_hitl.py`, called from the Master, House and Sea (MBL/HBL) checks. Results go into the row's note and the
  CSV columns `nanonets_field`, `nanonets_value`, `nanonets_class`; screenshots `<master|house|mbl|hbl>_hitl_*.png` in the case folder.
  PASS/FAIL verdicts are not changed. Switch: `validation.nanonets_hitl` (default true).
- Read-only: only the Verify (HITL) button is clicked (a page navigation). Inside the Nanonets page nothing is clicked or typed;
  the page is left by URL. **Approve File, Exit, Close/Back and the "Mark this data as correct" ticks make Nexus resync = write: never.**
- LIN auto-forwarding comparison: `Auto-forwarding_Pre-alerts_LIN_India_Tenant/runs/2026-11-29/fw_validation_2026-12-10/_tools/hitl_capture.py`
  (pre-open check 100% and unchanged >= 10 min, post-check unchanged; report `hitl_2026-12-13/nanonets_hitl_report.html`).

### Parallel runs: all tenants at once (27 Nov 2026)
`./run_parallel.sh india:air-daily "japan:JPN-AIR-001 JPN-AIR-002" "dubai:DXB-004 SEA-DXB-012"` (preview: `--dry-run` first).
- One runner per tenant, started 1 minute apart; cases inside a tenant stay sequential. Air cases: sent + validated case by case;
  Sea cases: sent, then `validate`, `validate-master`, `validate-house`, run report and Drive upload.
- Emails of ALL tenants go out one by one, >= 30 s apart: one send gate for every tenant (`state/send_gate.json`), because they share the
  pre-alert mailbox (Nexus groups emails by arrival time). PROGRESS_LOG writes are locked.
- Logs: `runs/_parallel/<stamp>/<tenant>.log`; combined live page `runs/_parallel/<stamp>/index.html` (opens at the start).
- Nothing asks mid-run: a case whose sample is already in Nexus is not sent and waits in `state/<tenant>/pending_approval.json`.
- Logins: India and Dubai share `NEXUS_USER` (smoke test 27 Nov: both organisations at once work); Japan uses `NEXUS_USER_JAPAN`.
  A tenant gets its own login by adding `NEXUS_USER_<TENANT>` / `NEXUS_PASSWORD_<TENANT>` to `.env`.

### Run IDs and the result collector (stage 1 of the reporting redesign, 27 Nov 2026)
- Every execution is ONE run: `<TEN>-<yyyymmdd>-<nnn>` (IND / JPN / DXB), folder `runs/<tenant>/<date>/<RUN-ID>/` (India: `runs/<date>/<RUN-ID>/`).
- `run_regression.sh` and `run_parallel.sh` start it (`./nx run-start`), export `NEXUS_RUN_ID`, and every ./nx command of that tenant inside
  joins it; the runner finalises it ONCE (`./nx run-finalise <RUN-ID>`), also on Ctrl+C / kill (state INTERRUPTED, results kept).
  A command started on its own owns a fresh run and finalises it when it ends.
- Lifecycle in `manifest.json`: INITIALISED -> RUNNING -> FINALISING -> COMPLETED | FAILED (run crashed) | INTERRUPTED.
- Steps per case: Pre-send check, Email sent, Pre-alert in Nexus, Document mapping, Master / House / Manifest / Invoice / Packing List /
  Debit Note / Shipper Document fields (+ NOT_EXECUTED for core checks after an early stop). `results.jsonl` (append-only, file-locked).
- Statuses: PASSED (a check in Nexus ran and passed), FAILED (mapping / field FAIL, NOT_RECEIVED), BLOCKED (sample already in Nexus,
  screening failed), SKIPPED (not sent / sent but not checked in this run), ERROR (automation / send error). REVIEW and NOT_VERIFIABLE rows
  are a 'needs a look' count. Pass rate = PASSED / (scenarios - SKIPPED).
- Output: `data.json`, `report/summary.csv` (one row per case), `report/details.csv` (one row per step). Finalising again with the same
  results changes nothing; a report error is recorded in the manifest and never changes the results. Existing CSVs / daily report unchanged.

### One report, one browser, one tab per run (stage 2, 27 Nov 2026)
- `report/index.html` in the run folder: the run's one HTML report (summary first: outcome banner, counts, pass rate + basis, 'need a look'
  count; then the cases by Air / Sea with status filters and search; a case opens its steps with expected / actual / reason / evidence links).
  Teal with the Nexus logo, self-contained (no CDN), evidence links relative to the run folders ('not available' instead of a broken link).
- One browser per run: `suite --validate` opens one Chromium for the preflight AND every case's checks (Air and Sea); `./nx validate-run
  --cases ...` checks already-sent cases (mapping, Master, House, documents) in one browser. The old validate-* commands are unchanged.
- One tab: the live page opens once per run (not once per command); inside a runner the daily report is not reopened and the run report
  opens once at `run-finalise` (`--no-open` to skip). `run_parallel.sh` shows every tenant on its combined page and links the run reports there.
- The daily report (runreport HTML + Drive PDF) is built once per run: at the end of the runner, or once by a command started on its own.
- Guard: a document title read as a value ('INVOICE') and a value the checker could not read while Nexus shows one -> NOT_VERIFIABLE
  (check by eye); blank on both sides stays a finding.

### Unified dashboard: India, Dubai, Japan on one page (stage 3, 28 Nov 2026)
`./nx dashboard` (today) / `--date 2026-11-27` / `--runs DXB-20261128-001 JPN-20261128-001` / `--tenants dubai japan` / `--no-open`.
- Overall counts (scenarios, passed, failed, review needed, blocked, skipped, automation errors), then one collapsible section per tenant
  with its counts and pass rate (passed / (scenarios - skipped)); a tenant without a run in the period says **Not executed**.
- Inside a tenant: run picker, cases by module (failures first); a case opens into the step list (left, ✓ / ✕ / ! / ○, 📎 = evidence) and the
  selected step's expected / actual / reason / time / evidence (right), plus logged bugs and items that need discussion.
- REVIEW NEEDED (orange, bold): a case with a finding marked **[d] needs discussion** in `./nx bugs` (note required; every decision is
  appended to `state/<tenant>/review_history.jsonl`). Failures stay FAILED; review items never count as passed.
- Filters: status, tenant, module, search (case, task, scenario, module, tenant, run, reason); expand / collapse all; 'Compare with previous
  run' (same tenant: newly failed, still failing, resolved, newly passed, not executed in this run).
- Output: `runs/consolidated/<date>/SET-<hash>/report/index.html` + data.json + evidence-index.json; the same selection is written once,
  a new selection gets a new folder. Days before run IDs show as 'day results (before run IDs)', rebuilt read-only from the CSVs.
- `run_parallel.sh` ends with one dashboard of its tenants' runs.

## Nightly cleanup (India UNI UAT only, approved 15-Dec-2026)
- `./nx nightly-cleanup --dry-run` lists what would be deleted (read-only); `./nx nightly-cleanup` uses `nightly_cleanup.mode` in config/settings.yaml (`dry_run` until the QA owner confirms a list, then `execute`).
- Deletes developer/teammate copies of our regression samples (found by the samples' bill numbers, FJ refs and earlier job ids) and the agent's own rows of days whose evidence is in Drive. Keeps: jobs named in open rows of the India / UAT Functionality bug tabs, `protect_ipas`, anything not matching a sample.
- Refuses (exit 2) unless tenant india / org UNI / uat / the configured URL, safety.yaml locked to [india], no regression command running and no unfinished India run today. More than `max_deletes` qualifying jobs = nothing deleted (exit 3).
- Logs: runs/_cleanup/<date>/<time>/cleanup.log, cleanup.csv, cleanup.json, screens/ (identified / deleted / skipped with reason / failed). Summary line in docs/PROGRESS_LOG.md.
- Timer: `deploy/systemd/install_nightly_cleanup.sh` (Mon-Sat 17:00 IST since 27-Dec, window 16:45-23:59, user systemd, headed; a missed evening is not replayed). Stop: `systemctl --user disable --now nexus-nightly-cleanup.timer`.

## Party Master validation (added 16-Dec-2026, applies to Regression and Auto-forwarding)
The original document is the source of truth. Shipper / Consignee Party Master values in the Nexus UI are compared with the party's own
block on the document (`nexus_agent/party_check.py`):
| Field | Rule | Priority | Result when it differs |
|---|---|---|---|
| Pincode | must match the pincode printed in the block (P.O. Box, phone, tax ids, street / room numbers ignored) | High | FAIL |
| Party Name | partial match allowed (abbreviations, spelling, legal form, short form on the document) | Medium | FAIL only if significant |
| Address | partial match allowed | Low | REVIEW |
Not printed on the document: blank in Nexus = PASS, a Party Master value = INFO. Block not found = NOT_VERIFIABLE (never a false mismatch).
- Regression: runs inside validate-master / validate-house / Sea / validate-docs automatically; rows carry `Party Master <field> (<priority>)`
  in the note, bug candidates get the priority as Severity; the run report has a "Party Master validation" section (document value,
  Party Master value, result, priority, field screenshot).
- Auto-forwarding (LIN folder stays read-only): after a run,
  `./nx --tenant india party-check-autoforward Auto-forwarding_Pre-alerts_LIN_India_Tenant/runs/<date>/fw_validation_<date>`
  -> runs/_party_check/autoforward/<run>/party_master.{csv,md,html}. Offline: reads the run's saved values and downloaded PDFs only.

## Checker golden set and baseline accuracy (read-only, added 16-Dec-2026)
`./nx --tenant india checker-baseline` measures whether the field checker is RIGHT, not whether a run changed (that is `./nx golden`).
- Truth labels: `config/checker_truth.yaml` (hand-verified against the bill/PDF, strongest), then the bug store (LOGGED = Nexus wrong,
  NOT_A_BUG = Nexus right, except notes pointing to a logged sheet row), then a folding rule for flagged values that are equal
  after case/space/punctuation/&=AND/trailing-zero folding.
- Counts one finding per field reading per pre-alert (re-checks of the same IPA once, newest verdict).
- Output `runs/_checker_golden/<date>/`: `baseline.md/.json` (flag precision, missed bugs, false-alarm causes, per document, Air vs Sea),
  `golden_set.csv` (every labelled row), `review_queue.csv` (flagged findings with no label yet: verify, then add to the YAML).
- `--replay` (step 2): re-scores every saved row with `nexus_agent/verdict3.py` (three-source verdict: bill reading, Nanonets when
  present, Nexus; named rules such as carrier prefix Sl 27 / Sl 59, blank Place of Delivery, party master) and prints old vs new:
  FAIL precision, bugs caught/missed, false FAILs, NEEDS LOOK load, and the last run's list. The live checkers are NOT switched yet.
- Nothing in Nexus is opened. No data is modified in Nexus or Quadance.

## Nexus code sync (read-only, added 16-Dec-2026)
Keeps a copy of the Nexus source pinned to what is DEPLOYED, so results and root-cause notes refer to the code that actually runs.
- `./nx code-sync` - `git fetch --tags` of the 4 repos in `~/Downloads/nexus_app_source`, newest `v.uat.*` tag (PROD profile: `v.prod.*`)
  checked out in `~/Downloads/nexus_app_source/_pinned/<env>/<repo>`; report `runs/_code_sync/latest.md`: commits, changed files, which of our
  checks they affect (settings `code_sync.area_map`), bug references in commit messages (re-test leads), checker rules to check again (`code_sync.watch`).
- Runs automatically at the start of every `run_regression.sh` (never stops a run; a failed fetch is reported as stale) and every morning
  Mon-Sat 09:00 (`deploy/systemd/install_code_sync.sh`). The run report shows "Validated against Nexus code (UAT ...): prealert-service v.uat.1.0.N ...".
- Options: `--env uat|prod`, `--no-fetch` (offline), `--quiet`. Only fetch + checkout of deploy tags; file contents are not read by the sync,
  secret-like file names are left out, the code never leaves this machine.

## Report page with evidence (16-Dec-2026)
After a run is verified, write `runs/<tenant>/<date>/_report/findings.json` (bugs / repeated with case, kind, field, expected, actual, compare, cause), then:
`./nx --tenant <tenant> report-artifact --date <YYYY-MM-DD>`. It builds `runs/<tenant>/_reports/artifact_<date>/`: each bug shows its root cause
(Nanonets / Nexus code / Not confirmed + why), its outlined field screenshot, the Nanonets (HITL) proof and an "Open trace" link to the case's full
trace (one self-contained page per trace). Publish that folder as the run's Claude artifact. Without findings.json the page lists every FAIL/REVIEW, marked unverified.

## Party IDs vs the UAT twin (17-Dec)
`./nx --tenant lin_prod party-ids-vs-uat` - compares every Shipment Details Shipper ID / Consignee ID in the tenant's latest field reports with the UAT
twin (settings `uat_twin`, default india). PROD empty + UAT filled = FAIL. Output runs/<tenant>/_reports/party_ids_vs_uat_<time>.csv. Offline.
The Master check now fails an empty Master Consignee ID when the consignee is LOGISTEED / FLYJAC (expected LIN_IN<branch>).


## Daily morning E2E: offline pieces built 24-Dec-2026 (plan: India -> Japan on UNI -> Dubai UAT -> LIN PROD Auto-forwarding -> one report)
- **Japan suite on UNI:** `--tenant japan_uni` (config/japan_uni/: Japan cases, samples, rules; Org UNI; own state/runs/staging; run prefix JUN).
  Allowed exactly while India is allowed (safety.yaml `tenant_lock.uni_profiles`); `allowed_tenants` stays `[india]` for the nightly cleanup.
  Example: `./run_regression.sh --tenant japan_uni --send-first --dry-run SEA-JPN-001 SEA-JPN-002`.
  NOTE: SEA-JPN-00x and SEA-JPN-10x are the same shipments (consolidated vs individual): never both in one run (shared-sample rule).
- **LIN PROD read-only exception (RULE 24-Dec: UI + GET API comparison, never change or touch PROD):** lin_prod stays frozen; a session opens
  only with `NEXUS_PURPOSE=autoforward` (safety.yaml `tenant_lock.read_only_exceptions`), and then the write guard is STRICT: GET / HEAD /
  OPTIONS + sign-in only (no read-only POST, no commanded write; a session asking for any write is refused). Sends are always refused.
- **Consolidated report:** `./nx daily-report [--date yyyy-mm-dd]` -> runs/_daily/<date>/daily_report.html (+ .json): one section per
  environment (re-tests, Passed/Failed/Review/Blocked/Error, completion %, new candidates by root-cause class, high priority, pending
  developer actions; LIN PROD: document / UI / GET API / Nanonets and counts per class). Reads runs/_daily/<date>/retests_<section>.json
  and lin_autoforward.json when the daily steps wrote them.
- **Daily runner (27-Dec):** `./nx daily morning | go | india | japan | dubai | lin | report | status` (prompt: regression_prompts/
  DAILY_MORNING_E2E.md). india / japan / dubai need today's go (`./nx daily go`, valid until midnight); `--dry-run` opens nothing;
  a step done today is not repeated without `--force`. State in runs/_daily/<date>/ (<step>.json, morning_brief.md, retests_<section>.json).
  Scopes: config/settings.yaml + config/dubai/settings.yaml `daily_scope`, config/japan_uni `daily_waves`.
  New flags: `suite --follow-up-cases X`, `run_regression.sh --follow-up-case X` (only X skips the 'already in Nexus' stop).
  Dubai daily lock: safety.yaml `daily_tenants: [dubai]` (look before the go, writes after it, only inside ./nx daily).
- **Daily QA run (27-Dec, "Execute DAILY_QA_RUN" -> regression_prompts/DAILY_QA_RUN.md):** re-test pass across all tabs first (LIN PROD rows
  on India UAT; results in runs/_daily/<date>/retest_results.json), `./nx daily retest-report` (simple page), then `./nx daily run`
  (go + india -> japan -> dubai -> lin -> report, never stopping; a failed step is recorded and the next starts).
  UAT sample RULE: `./nx [--tenant india|japan_uni|dubai] delete --any-sender <cases>` also deletes OTHER senders' pre-alerts holding the
  sample (bill match or our case subject; protect_ipas and rows without the sample's bill are kept and listed), logged in
  runs/.../<date>/_cleared_samples.csv; refused for lin_prod / dubai_prod / japan. `suite --clear-samples` / `run_regression.sh
  --clear-samples`: a case whose sample exists is cleared and sent, never held (no pending_approval stop).
