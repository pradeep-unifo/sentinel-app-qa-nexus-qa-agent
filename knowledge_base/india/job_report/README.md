# Job Report testing: step-by-step execution

How to run a Job Report test case, from choosing the case to recording the result.
**Status today:** the Job Report cases are run **by hand**. The agent automates the pre-alert side (send, wait, read Nexus), but it has no Job Report check yet.
Steps marked **(to confirm)** are not verified yet.

## 0. Quick start: every run command (no Claude needed)

### Shortest way: one command each (works from any folder)

Open a terminal and paste one line. `J` is the folder of this README:

```
J=/home/ej/Documents/Nexus_Automation/sentinel-app-qa-nexus-qa-agent/knowledge_base/india/job_report

$J/run_tests.sh                       # offline tests (nothing sent), expect: 35 passed
$J/run_phase1.sh --dry-run            # Phase 1 plan only, nothing sent
$J/run_phase1.sh                      # Phase 1: asks you to type yes, then sends the mail, waits 2 min, checks the Others tab
$J/run_phase1.sh --yes                # same, no question
$J/run_phase1.sh --message-id <id>    # check a mail that was already sent (nothing is sent)
$J/run_phase2.sh                      # Phase 2 (read-only): Job Number dropdown of Master and House, then the MOT filter check
$J/run_phase2.sh --headed             # same, with a visible browser window
$J/run_phase2.sh --with-phase1 --yes  # Phase 1 (sends a real mail) and then Phase 2
$J/run_phase2.sh --help               # all options
```

Each one prints `RESULT: ...` at the end, rewrites `EXECUTION_REPORT.html` and ends with exit code 0 (FOUND / PASS), 1 (NOT FOUND / REVIEW / FAIL) or 2 (could not run).
If a script says "permission denied", run `chmod +x $J/run_*.sh` once. Phase 2 needs a Phase 1 FOUND from the last 24 hours and a valid Nexus login (`./nx login` in the project folder).
Tested on 2 Dec 2026 from a different folder: tests (35 passed), `run_phase1.sh --dry-run`, and `run_phase2.sh` (PASS, exit 0).

The longer form of every command (with the full Python path and all options) follows below.

All commands run from the **project folder**. Open a terminal and start with:

```
cd /home/ej/Documents/Nexus_Automation/sentinel-app-qa-nexus-qa-agent
```

Use the project's Python, `.venv/bin/python` (do not use the system `python`).
The Job Report file used in these examples is `knowledge_base/india/job_report/air/Nexus_JR_Automation/Cargowise-Job-report- Air_Logisteed_Single_.xlsx`. Close it in Excel / LibreOffice before you use it.

### A. Once, or when it expires (every few days)

| Step | Command | Good result |
|---|---|---|
| Log in to Nexus (a window opens: log in by hand with Org Code UNI, then **close the window**) | `./nx login` | `Session saved ... Organisation checked: UNI` |
| Check the saved Nexus login | `.venv/bin/python scripts/check_session.py` | `LOGGED IN` |
| Gmail login | already saved in `secrets/gmail_token.json`; nothing to run | |

### B. Run the tests (nothing is sent, Nexus is not opened)

```
.venv/bin/python -m pytest knowledge_base/india/job_report -q
```
Expect `35 passed`.

### C. Phase 1: send the Job Report mail and check the Others tab

```
# 1. Show the plan only (sends nothing)
.venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --file "knowledge_base/india/job_report/air/Nexus_JR_Automation/Cargowise-Job-report- Air_Logisteed_Single_.xlsx" --dry-run

# 2. Send, wait 2 minutes, check the Others tab (asks you to type yes before it sends)
.venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --file "knowledge_base/india/job_report/air/Nexus_JR_Automation/Cargowise-Job-report- Air_Logisteed_Single_.xlsx"

# 3. Same, with no question asked (for unattended runs)
.venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --file "knowledge_base/india/job_report/air/Nexus_JR_Automation/Cargowise-Job-report- Air_Logisteed_Single_.xlsx" --yes

# 4. Check a mail that was ALREADY sent (nothing is sent). Use the Gmail message id printed by an earlier run.
.venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --message-id <Gmail message id>
```
Good result: `RESULT: FOUND - IPA/xxxx/2026-27 ...` and exit code 0.
Every real send creates a new Job Report row in the shared UAT. It cannot be unsent.

### D. Phase 2: is the Job Report in the Job Number dropdown of Master and House?

```
# 1. Random pre-alert job with the SAME MOT as the uploaded Job Report (the report is an Air job: only Air pre-alerts), browser in the background
.venv/bin/python knowledge_base/india/job_report/jr_phase2.py

# 2. Same, but watch it in a visible browser window
.venv/bin/python knowledge_base/india/job_report/jr_phase2.py --headed

# 3. Only if you want another MOT on purpose (--mot SEA, or --any-mot for every MOT): the Air job must NOT be listed,
#    so PASS means it is correctly hidden. This is NOT the normal check.
.venv/bin/python knowledge_base/india/job_report/jr_phase2.py --headed --mot SEA

# 5. A pre-alert you choose, or a repeatable random pick (still the Job Report's MOT)
.venv/bin/python knowledge_base/india/job_report/jr_phase2.py --ipa IPA/3273/2026-27
.venv/bin/python knowledge_base/india/job_report/jr_phase2.py --seed 7

# 6. Phase 1 (sends the mail!) and then Phase 2, in one go
.venv/bin/python knowledge_base/india/job_report/jr_phase2.py --with-phase1 --yes --headed \
    --file "knowledge_base/india/job_report/air/Nexus_JR_Automation/Cargowise-Job-report- Air_Logisteed_Single_.xlsx"

# 7. Save the row and dropdown details, if the Nexus page changed and a check stops working
.venv/bin/python knowledge_base/india/job_report/jr_phase2.py --headed --explore
```
Good result: `RESULT: PASS (Master: PASS; House: PASS)` and exit code 0. Phase 2 refuses to start unless a Phase 1 run was FOUND in the last 24 hours (`--skip-gate` overrides this; `--with-phase1` does Phase 1 for you).
Phase 2 only reads Nexus. It types into the dropdown's search box to filter, and never selects an option.

### E. See the result

- **HTML report:** open `knowledge_base/india/job_report/EXECUTION_REPORT.html` in a browser. It is rewritten after every run and reloads itself every 30 seconds, so keep it open while a run is going.
- **Evidence of each run:** `knowledge_base/india/job_report/output/<date_time>/` (Phase 1) and `output/phase2_<date_time>/` (Phase 2): screenshots, `result.json`, `run.log`.
- **Exit codes:** 0 = FOUND / PASS, 1 = NOT FOUND / REVIEW / FAIL, 2 = the run could not start or finish (read the last lines of the output).

### F. If something goes wrong

| Message | What to do |
|---|---|
| `the saved Nexus login has expired` or `organisation '(unknown)'` | `./nx login`, then run again |
| `no Phase 1 check has been recorded` / `last Phase 1 ... NOT FOUND` / `older than 24 h` | Run Phase 1 (C) first, or use `--with-phase1` |
| `Phase 1: NOT FOUND` | Nexus may be slow: check again later with `--message-id <id>` (C4) |
| `no Consol ID / Shipment ID (job number) column found` | The Job Report file has different headers; add the names to `HEADERS` at the top of `jr_phase2.py` |
| `no Job Number control on this row` or `NOT VERIFIABLE` | The Nexus page changed: run D7 (`--explore`) and send the `output/phase2_*` folder to whoever maintains the script |
| `Gmail token not found` | The Gmail login is missing: re-authorise Gmail for the project |
| `not a terminal: add --yes` | You ran a send from a scheduler or script: add `--yes` |

### G. Safety rules

- Phase 1 sends a real email and adds a Job Report row to the shared UAT; send only what you mean to send.
- Always send a **copy** of the Job Report, closed in Excel.
- Phase 2 never selects, saves, pushes or approves anything in Nexus.
- Do not put your Nexus password anywhere in these commands: you type it only in the `./nx login` window.

## 1. What is in this folder

| Path | What it is |
|---|---|
| `jr_upload_check.py`, `test_jr_upload_check.py`, `output/` | The upload-and-check script, its tests and its run evidence (see 1a) |
| `air/` | Air Job Report sets (moved here since 1 Dec) |
| `air/JR_Report_Doc_AIR_Mutiple PO number/` | A Job Report plus the consolidated Air PDF (MAWB 157-39465392, 6 Houses, several PO numbers) |
| `air/MOT Check/` | A Job Report plus a consolidated Air PDF, for the Air / Sea / Unknown MOT filtering cases |
| `air/Nexus_JR_Automation/` | The single Job Report used for the upload test (`Cargowise-Job-report- Air_Logisteed_Single_.xlsx`) plus its consolidated Air PDF |
| `sea/` | Sea Job Report sets (empty for now) |

The Set-1/2/3 and Logisteed Set files that were at the top level are no longer there; check `air/` or the originals in `/home/ej/Documents/Job Report/`.

**Where the test cases are:** `knowledge_base/india/testcases/Job_Report_Cases.xlsx` (61 cases: JR-001 to JR-043 and the enhancement cases NE-12 and NE-23).
Each case has: Test Case ID, Name, Steps, Preconditions, Expected Result, Test Data, Automation, Status, Remarks.

## 1a. Automated upload check: `jr_upload_check.py` (runs without Claude)

A Playwright script that uploads a Job Report by email and checks that it shows in the **Others** tab of Nexus UAT. It only **reads** Nexus.
Files (all in this folder): `jr_upload_check.py` (the script), `jr_report.py` (writes the HTML report), `EXECUTION_REPORT.html` (the report, refreshed every run), `test_jr_upload_check.py` (15 offline tests), `output/<date_time>/` (created by each run: screenshots, `result.json`, `run.log`) and `output/run_history.json`.

**What it does, in order**
1. Sends the `.xlsx` from the saved Gmail login to `uat.prealert.nexus@unifo.in`, subject `LOGISTEED INDIA PRIVATE LIMITED - LOGISTEED INDIA PRIVATE LIMITED | CHENNAI - (UNI) - PreAlert AI Not Uploaded (Daily) Shipment Profile Report`, empty body. The phrase **PreAlert AI Not Uploaded (Daily) Shipment Profile Report** is compulsory; the script refuses any other subject.
2. Reads the **mail timestamp** from Gmail (the time Gmail recorded for the sent message) and converts it to the Nexus clock (India time).
3. **Waits 2 minutes** (`WAIT_SECONDS = 120`).
4. Opens Nexus UAT in a background browser with the saved login, goes to the **Others** tab, filters by Email Subject, and reads every row with the Job Report subject.
5. **Latest-upload rule:** the newest matching row must have a Received time **not older than the mail timestamp** (1 minute of tolerance, because the list shows minutes only). Older rows with the same subject are earlier uploads: they are listed in the result but never count as this upload.
6. Not there yet? It looks again every 60 seconds, 3 more times, then reports NOT FOUND.
7. Saves a screenshot of the Others tab for each look, `result.json` and `run.log`.
8. **Rewrites the HTML report `EXECUTION_REPORT.html` after every run** (success, not found or error; not after `--dry-run`). Open it in a browser; it reloads itself every 30 seconds, so it shows the newest run without you doing anything. It lists the last run in detail (looks, rows seen, screenshot) and the run history. Data: `output/run_history.json`; code: `jr_report.py`.

**Before you run it (once, or when it expires)**
1. Nexus login saved: `./nx login`, log in by hand, close the window. Check: `.venv/bin/python scripts/check_session.py` says `LOGGED IN`.
2. Gmail login saved: `secrets/gmail_token.json` exists (it already does on this machine).
3. Work on a **copy** of the Job Report, closed in Excel/LibreOffice (an open file may be half-saved).

**Run it** (from the project folder, `sentinel-app-qa-nexus-qa-agent`)

| What you want | Command |
|---|---|
| See the plan only, send nothing | `.venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --file "<path to .xlsx>" --dry-run` |
| Send and check, asks you to type `yes` first | `.venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --file "<path to .xlsx>"` |
| Send and check, no question (unattended) | add `--yes` |
| Check only an email that was already sent (nothing is sent) | `.venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --message-id <Gmail message id>` |
| Watch the browser | add `--headed` |
| Org code in the mail body (later) | add `--org-code <CODE>` |

**Reading the result**
- `RESULT: FOUND - IPA/xxxx/2026-27 | ... | received ...` and exit code 0: the latest upload is in the Others tab.
- `RESULT: NOT FOUND - <reason>` and exit code 1: no row at or after the mail time. Check `output/<run>/others_tab_look*.png`; Nexus may need longer (`--retries 6`).
- Exit code 2: the run could not start or finish (expired Nexus login, wrong organisation, Gmail problem, bad file). The message says what to do.

**Run the tests (no network, nothing sent):** `.venv/bin/python -m pytest knowledge_base/india/job_report/test_jr_upload_check.py -q`

**Settings** are at the top of `jr_upload_check.py`: recipient, subject, wait time, retries, tolerance, and the Nexus clock's time zone (`Asia/Kolkata`).

**Not yet confirmed:** that the Job Report row really appears in the **Others** tab, and that its Received time is the mail time. The first real run will show it. If the row is elsewhere or the time differs, the script reports NOT FOUND with the reason, and the screenshot shows where the row is.

## 1b. Phase 2: is the Job Report in the Job Number dropdown? `jr_phase2.py`

Phase 1 (1a) proves the Job Report mail reached the **Others** tab. Phase 2 checks that the uploaded Job Report is usable from a real pre-alert. It only **reads** Nexus: it never selects an option, saves, pushes or approves.

**What it does, in order**
1. **Gate:** the last Phase 1 run must be FOUND and less than 24 hours old. If not, it stops and says why (`--skip-gate` ignores this).
2. Reads the uploaded Job Report `.xlsx` (default: `air/Nexus_JR_Automation/Cargowise-Job-report- Air_Logisteed_Single_.xlsx`): its job numbers and the MOT (Air or Sea) of each. The Master's job number is the **Consol ID** column, the House's is the **Shipment ID** column, and the MOT is the **Mode** column (if that cell is empty, any cell of the row that says AIR or SEA is used). If these columns are not found it stops and prints the first rows of the file; add the column names to `HEADERS` at the top of `jr_phase2.py`.
3. Opens the **Pre-Alerts** tab and picks a **random** pre-alert job (Job Report mails are left out). Its MOT is read from the list's **Mode of Transport** column (Air or Sea). By default only pre-alerts of the **same MOT as the uploaded Job Report** are picked (an Air report: Air pre-alerts only). `--mot SEA` picks another MOT on purpose and `--any-mot` allows all, to test that the other MOT's job is hidden. `--ipa IPA/xxxx/2026-27` chooses one yourself, `--seed 7` makes the random pick repeatable.
3a. **Screening (before any dropdown is clicked).** Each candidate pre-alert is expanded and checked: it must have a **Master row and a real House row** (a "House draft" from a manifest does not count), and **neither Job Number column may already hold a job number**. A job number that is chosen, or locked after a push, cannot be clicked, so its list cannot be viewed. Pre-alerts that fail are skipped and another random one is tried (up to 8, `--max-tries`). Every decision is logged ("screening IPA/xxxx: Master free | House free -> usable") and listed in the HTML report. `--include-assigned` turns the screening off.
4. Expands that pre-alert. On its **Master** row and then its **House** row, it clicks the **Job Number** control (a dropdown table of Job Report records: Consol ID, Shipment ID, Booking ID, Consignor ...). For each job number to look for it types the number into the dropdown's own search box (this only filters the list), reads the matching rows, takes a screenshot and closes it with Escape. No row is ever selected.
5. Compares the options with the job numbers in the Job Report that have the **same MOT**:

| Result | Meaning |
|---|---|
| PASS | every expected job number is in the dropdown |
| REVIEW | some are missing, or jobs of the other MOT are also shown (the MOT filter should hide them) |
| FAIL | none of them is in the dropdown, or it says there is no data |
| NOT VERIFIABLE | the control or the options could not be read |

6. Saves screenshots, `result.json` and `run.log` in `output/phase2_<date_time>/` and refreshes `EXECUTION_REPORT.html` (Phase 2 section, with the dropdown screenshots).

**Run it** (from the project folder)

| What you want | Command |
|---|---|
| Phase 2 on a random pre-alert | `.venv/bin/python knowledge_base/india/job_report/jr_phase2.py` |
| Another MOT on purpose (the Air job must be hidden) | add `--mot SEA` |
| Phase 1 first (sends the mail), then Phase 2 | `... jr_phase2.py --with-phase1 --yes` |
| Save the row and dropdown HTML, to fix selectors if the page changed | add `--explore` |

Exit code: 0 = PASS, 1 = REVIEW or FAIL, 2 = could not run (gate, expired login, file problem).

**Confirmed on 2 Dec 2026 (first real run, Air pre-alert IPA/3273/2026-27):** the Job Number control and its dropdown were read correctly, and the uploaded record (Consol ID AUT1212121212, Shipment ID AUT32223232) was listed for both Master and House: PASS.
**Still to confirm with you:** (a) that Master = Consol ID and House = Shipment ID is the intended mapping; (b) that an Air job must be hidden on a Sea pre-alert. The script reports this as PASS when it is hidden and FAIL when it shows, so run once with `--mot SEA` to see it.

**Rule confirmed by the tester (2 Dec 2026): a job that has been chosen on one pre-alert is not offered in any other pre-alert's Job Number dropdown.** So each Job Report job can be used for the dropdown check only until somebody (or Nexus auto-match) assigns it. The job `AUT1212121212` / `AUT32223232` was already on the Master of `IPA/3273/2026-27` before the script touched it, which is why it is not listed on other pre-alerts. The script never selects anything.
What the script does about it: it **skips pre-alerts that already have a Job Number chosen** (`--include-assigned` tests them anyway), tries up to 8 random pre-alerts of the report's MOT (`--max-tries`), and reports "not listed" as **REVIEW** (the job may belong to another pre-alert), not FAIL.
**For a repeatable test, upload a Job Report with a NEW, unique Consol ID and Shipment ID each time (a copy of the file with new values), and run Phase 2 before anyone chooses that job.**

**Tests (no network):** `run_tests.sh`, or `.venv/bin/python -m pytest knowledge_base/india/job_report -q` (35 tests).

## 2. Before you start (once, or when it expires)

1. Log in to Nexus UAT. The saved session lasts a few days: run `./nx login`, log in by hand, close the window.
2. Check it: `.venv/bin/python scripts/check_session.py` should say `LOGGED IN`.
3. The Gmail login is already saved (`secrets/gmail_token.json`), so sending needs no extra click.
4. Work on **copies** of the Job Report files. Never edit the originals in this folder.

## 3. Steps for one test case

1. **Pick the case** in `Job_Report_Cases.xlsx` and read its Preconditions, Steps and Expected Result.
2. **Pick the files** for it from this folder: the Job Report and the pre-alert PDF that belong together (they sit in the same subfolder).
3. **Prepare the Job Report copy.** Set the columns the case needs: Master No., House No., Consol ID, MOT, HBL Date, Invoice or PO Number, shipper, consignee and route. Give the test rows **unique values** so a colleague's data in UAT can't match them.
4. **Check that the pre-alert isn't already in Nexus:** `./nx preflight <CASE>`. If it says BLOCKED, stop. Do not delete anyone else's row without asking its owner.
5. **Get the Job Report into Nexus** by email, with `jr_upload_check.py` (section 1a): address `uat.prealert.nexus@unifo.in`, subject containing **PreAlert AI Not Uploaded (Daily) Shipment Profile Report**, one `.xlsx`. The script then waits 2 minutes and checks the Others tab for the latest upload.
6. **Send the pre-alert** (the PDF). The agent can send the existing sample cases with `./run_regression.sh <CASE>`. A new JR case needs its own line in `config/settings.yaml` first. Until then, send the PDF to the pre-alert mailbox by hand with a subject that names the case.
7. **Wait** for the pre-alert to appear in the Nexus Pre-Alerts list. It usually takes about 3 minutes and sometimes 12.
8. **Open the job** and check what the case says, for example:
   - the Job Number (and Job Type) filled in automatically, or the right records in the Job Number dropdown;
   - the order, the filters (MOT, HBL Date) and the retention rule;
   - the Clear button and locked fields.
9. **Take screenshots** of the screen that proves the result (the dropdown, the filled Job Number, the error).
10. **Record the result** in `Job_Report_Cases.xlsx`: Status (Pass, Fail, Pending), Actual Result and Remarks (bug number, evidence file name).
11. **If it fails,** note it as a bug candidate. A bug is added to the UAT bug sheet only after the tester confirms it.

## 4. What the agent can and cannot do today

| Step | Agent | By hand |
|---|---|---|
| Preflight, send the pre-alert, wait, read the Nexus screens | Yes (`./nx preflight`, `./run_regression.sh`, `./nx validate*`) | |
| Upload the Job Report by email and check it in the Others tab | Yes (`jr_upload_check.py`) | |
| Read the Job Number dropdown and the auto-filled Job Number | Not built | Yes |
| Select or clear a Job Number, approve, push to CargoWise | Never (the agent is read-only in Nexus) | Yes |
| Retention cases (older than 1 or 2 weeks) | Not built | Needs old data or a scheduled re-check |
| Record results and log bugs | Bugs only after your yes | Yes |

## 5. Which cases fit automation first

The read-only cases are the best start: matching (JR-009 to JR-016), auto-fetch (JR-034, JR-035), multiple Houses (JR-037, JR-038, JR-040, JR-041), Job Type on auto-select (JR-025) and the dropdown filters (JR-001, JR-004 to JR-008, JR-021). The cases that need select, clear, approve or push stay manual.

## 6. Open questions (needed before automating)

1. How does Nexus receive a Job Report (address, subject, file type), and how long does it take to process?
2. Can Job Report rows be deleted after a test, and who cleans up UAT?
3. May the agent select or clear a Job Number on test jobs, or stay strictly read-only?
4. Which requirement documents define the matching order and the retention rule (Enhancements 12 and 23)?
5. Which sample PDFs may be reused for Job Report cases?

## 1c. Phase 4 and the full run (Phase 1 -> 2 -> 3)

Phase 3 uploads `FJ-0002594 - JR_Single_Consolidated.pdf` as a pre-alert (to `test.prealert.nexus@unifo.in`, first body line `Org:UNI`, subject `Job Report automation | Pre-Alert <ref> | CONSOLIDATED`), waits until the row reaches 100%, then checks:
1. the job is created (row in Pre-Alerts, 100%, Master row and House row present);
2. Master Job Number = the Job Report's Consol ID, House Job Number = its Shipment ID (matched by Master and House bill numbers).

Phase 3 only starts if the last Phase 2 was PASS within 24 hours.

```
./knowledge_base/india/job_report/run_all.sh --yes                 # Phase 1, 2, 3 in order (sends the mails)
./knowledge_base/india/job_report/run_phase3.sh --yes              # Phase 3 only (sends the PDF)
./knowledge_base/india/job_report/run_phase3.sh --message-id <id>  # check only, nothing is sent
./knowledge_base/india/job_report/run_phase3.sh --message-id <id> --accept-line-break
```

`--accept-line-break`: use it only when the Job Report cell deliberately has a line break after the job number. Nexus then shows `&#10;` after the number and that is accepted. Any other extra text is still a FAIL.
