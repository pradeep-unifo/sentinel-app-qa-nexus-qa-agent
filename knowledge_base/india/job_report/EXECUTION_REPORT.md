# Job Report upload: execution status report

Report date: 2 Dec 2026. Written for the tester (Pradeep). Covers what was done and what has not been run yet.

## Summary

| Area | Status |
|---|---|
| Job Report email sent to Nexus UAT | **Done** (1 Dec 2026), accepted by Gmail |
| Upload-and-check script `jr_upload_check.py` | **Written** |
| Script offline tests | **Passed** (13 of 13) |
| Script run against real Gmail and Nexus | **Not run yet** |
| Check that the uploaded Job Report shows in the Others tab | **Not done yet** (no result) |

## 1. Email upload (manual send, 1 Dec 2026)

| Field | Value |
|---|---|
| Gmail message ID | `1a2313507c855c2e` (label SENT) |
| From | pradeep.e@unifo.in |
| To | uat.prealert.nexus@unifo.in |
| Subject | LOGISTEED INDIA PRIVATE LIMITED - LOGISTEED INDIA PRIVATE LIMITED | CHENNAI - (UNI) - PreAlert AI Not Uploaded (Daily) Shipment Profile Report |
| Attachment | Cargowise-Job-report- Air_Logisteed_Single_.xlsx, 10,469 bytes, from `air/Nexus_JR_Automation/` |
| Body | Empty (org code to be added later) |

- A first send attempt failed before anything was sent (the file had moved into `air/`). No duplicate went out.
- The file was changed after the 10,475-byte version first approved. You confirmed the 10,469-byte copy before it was sent.
- A LibreOffice lock file was next to the file at send time, so unsaved edits, if any, were not included.
- "Sent" only means Gmail accepted it. Nexus processing is **not yet confirmed**.

## 2. Automation script

File: `knowledge_base/india/job_report/jr_upload_check.py` (Playwright, read-only in Nexus, runs without Claude).

Flow: send the xlsx, read the Gmail send time, wait 2 minutes, open the Others tab with the saved login, find the newest row with the Job Report subject, and compare its Received time with the mail time. It retries 3 more times, 60 seconds apart, then reports NOT FOUND.

Tests: `test_jr_upload_check.py`, 13 passed. They cover the subject rule, date parsing (12-hour and 24-hour), the time-zone conversion, the "latest, not older than the mail" rule, earlier uploads being ignored, the minute tolerance, the organisation check, message building and dry-run. No network and no browser were used.

## 3. Not yet run, and why

- The script has not been run against Gmail or Nexus, so there is no FOUND or NOT FOUND result.
- Not yet confirmed: that the Job Report appears in the **Others** tab, that its Received time is the mail time, that the Nexus clock is India time, and that the Email Subject filter works. The first real run will show these.
- Nexus session: it expires after a few days. Check with `.venv/bin/python scripts/check_session.py`. If it says SESSION EXPIRED, run `./nx login`.

## 4. How to get the missing result

Check the mail already sent (nothing is sent, Nexus is only read):

```
.venv/bin/python knowledge_base/india/job_report/jr_upload_check.py --message-id 1a2313507c855c2e
```

The script prints `RESULT: FOUND` or `RESULT: NOT FOUND - <reason>`, and saves screenshots, `result.json` and `run.log` in `job_report/output/<date_time>/`. Exit code 0 = found, 1 = not found, 2 = could not run.

## 5. Other open items

- The README and change notes still need the 1 Dec send and the script recorded in `docs/CHANGE_NOTES.md` (not yet added).
- The Set-1/2/3 and Logisteed Set Job Report files are no longer at the top level of `job_report/` and are not under `air/`. The originals should be in `/home/ej/Documents/Job Report/`.
- Nothing has been committed or pushed. `docs/CHANGE_NOTES.md` is still untracked, and the new script files are in a git-ignored folder (`knowledge_base/`).
