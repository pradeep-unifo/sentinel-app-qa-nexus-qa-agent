# Change notes: what was changed on this machine (20 Nov to 1 Dec 2026)

A plain-language record of the important changes made in the working sessions with Claude Code. It is a log for people, not a framework document.
Everything here refers to the repository folder `sentinel-app-qa-nexus-qa-agent` on the `ej` machine.

## 1. Git: branches and GitHub

| What | State now |
|---|---|
| Working branch | `pradeep-unifo-dev`. Created from `main`; it holds all the upstream code. |
| Local `main` | At commit `233c300` (merge of upstream pull request #1, "framework-hardening"). Identical to `upstream/main`. |
| Your fork `origin/main` | Force-updated from the old commit `5cdcbbb` ("New Changes Reg -update") to `233c300`, at your explicit request. The old commit is no longer on GitHub, and the local backup tag for it was deleted at your request. |
| Upstream `vigneshQA21` | Pulled (31 new commits). **Push is blocked** (push URL set to `DISABLED_NO_PUSH`). |
| Your fork `origin` | Push URL is enabled again, because you asked to push. |
| `push.default` | Set to `nothing`: a bare `git push` does nothing, so every push must name its branch. |
| Stashes kept | `pre-merge: six run-output files` (your local versions of six run-output files that conflicted with upstream), plus two older stashes recovered after being cleared by mistake (dated 10 and 11 Nov; one of them is your original). |

**Rules agreed** (also saved in Claude's memory):
- Pushes go to `pradeep-unifo-dev` by default. `main` is pushed only when you say so explicitly.
- Claude asks before it views or changes anything on your PC.

**GitHub login:** `gh auth login` was completed as `pradeep-unifo` (stored in the system keyring). Log out with `gh auth logout` if you want pushes from this machine to stop.

## 2. Environment

- `.venv` was empty, so it was rebuilt on Python 3.14.4 with everything in `requirements.txt`, and Playwright Chromium was installed.
- A second folder, `.venv-1`, now sits next to `.venv`. It is probably the old broken environment. This is not verified, and it can be deleted once you are happy that `.venv` works.
- Earlier notes said the old environment was moved to `old_venv_bak`. That was wrong: no such folder exists.
- `state/` was recreated empty after the reset removed the old database, so the agent's send history before 20 Nov is gone.

## 3. Credentials and logins (nothing is committed; these folders are git-ignored)

- `secrets/gmail_credentials.json` is a copy of your Google OAuth client file (the original is kept).
- `secrets/gmail_token.json` and `secrets/google_bugs_token.json` were created when you approved the Google consent pages (Gmail send, Sheets and Drive).
- `state/nexus_session.json` holds the saved Nexus login. It expires after a few days; renew it with `./nx login`.

## 4. The REG-001 run (20 Nov)

- One real email was sent to `test.prealert.nexus@unifo.in` and Nexus created `IPA/3016/2026-27`. Mapping check: PASS.
- Data checks: Master 42 PASS / 1 REVIEW, House 43 PASS / 2 FAIL / 2 REVIEW, Manifest 8 PASS, Invoice 14 PASS, Packing List 11 PASS.
- 5 bug candidates were created. **None were logged** to the bug sheet.
- Before the run, a colleague's pre-alert row for the same shipment (`IPA/2984/2026-27`) blocked it. You deleted it, preflight turned CLEAR, and the send went ahead.
- The framework uploads evidence to Google Drive in the background after each command. One report PDF (`Automated test report 2026-11-20.pdf`) went to the Drive evidence folder for that date. It is still there.

## 5. Test-case files

- **Your Nov 23 export** (latest) is saved as `knowledge_base/testcases/Test coverage and Test suite (AIR and SEA) .LOCAL_export_20261123.xlsx`.
  - The Job Report sheet has **41 cases**.
  - One ID was fixed from `R-033` to `JR-033`. A copy before that fix sits next to it (`...before_JR033_fix.xlsx`).
- **Upstream's pull moved the test-case files** into `knowledge_base/india/testcases/` (there are also `dubai` and `japan` folders now).
- **New file `knowledge_base/india/testcases/Job_Report_Cases.xlsx`**, in the layout of `Direct_BL_Air_New_Cases_DRAFT.xlsx`:
  - 61 cases: JR-001 to JR-043 (41) and 20 enhancement cases (NE-12, NE-23).
  - Status as in the export: 38 Pass, 2 Fail (JR-002, JR-033), 1 Pending (JR-036), 20 Not Executed.
  - The Feature groupings are my own labels. The source sheet has none.
  - JR-039 and JR-042 are missing from the source sheet.

## 6. Job Report documents

All the Job Report documents were copied (not moved) into `knowledge_base/india/job_report/`, 13 files in total. The originals in `/home/ej/Documents/Job Report/` are untouched.
- 7 Job Report spreadsheets and CSVs at the top level.
- `JR_Report_Doc_AIR_Mutiple PO number/`: a Job Report plus a consolidated Air PDF (MAWB 157-39465392 with 6 Houses).
- `MOT Check/` and `Nexus_JR_Automation/`: a Job Report and its pre-alert PDF in each.

The Job Report spreadsheets have not been opened or analysed yet.

## 7. Things worth knowing

- `knowledge_base/`, `runs/` and `samples/` are in `.gitignore` (real shipping documents and run output stay out of GitHub), but upstream already committed some files in them, which is why they conflicted during merges.
- The agent only reads Nexus. It never edits, approves or pushes anything in Nexus.
- No Job Report automation exists yet. A plan was proposed (a `jobreport.py` module modelled on `directbl.py`) and is waiting on your answers about how Nexus receives Job Reports.
- `git status` may show `main` ahead or behind `origin/main`, depending on which remote it tracks. After the force-push, `main` and `origin/main` are the same commit.
