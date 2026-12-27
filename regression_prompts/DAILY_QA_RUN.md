# Execute DAILY_QA_RUN

The QA lead's daily run (goals of 27-Dec-2026). Fixed plan: `regression_prompts/DAILY_QA_PLAN.md`. Do not change this prompt or the plan
unless the QA lead changes them.

**Saying "Execute DAILY_QA_RUN" IS the go for the day.** It covers:
- every delete of a pre-alert holding our samples in India UAT (UNI) and Dubai UAT (LAE);
- every send.

Nothing stops for permission until the final confirmation (step 7).

## Scope

| Part | Where | What |
|---|---|---|
| Re-tests | per bug tab | Every row the developers marked Resolved / Development Completed / Ready for Retesting / Fixed / Deployed with a blank Re-test Status. **India, Japan and LIN PROD tab rows run on India UAT (UNI); Dubai UAT, Dubai PROD and Dubai PROD demo rows run on Dubai UAT (LAE).** PROD rows first. |
| India regression | India UAT, UNI | `daily_scope` (16 cases) |
| Japan regression | India UAT, UNI (profile `japan_uni`, reported separately) | all 21 cases in two waves |
| Dubai regression | Dubai UAT, LAE | `daily_scope` (16 cases) |
| LIN PROD Auto-forwarding | LIN PROD, **read-only** | document vs UI vs GET API vs Nanonets, with its own round tools in the Auto-forwarding folder; never change or touch PROD |

**Out of scope:**
- the Japan UAT tenant (LJP), until the QA lead confirms;
- anything sent to Dubai PROD or LIN PROD.

## RULE: our samples belong only to the regression in UAT

Before any send (re-test or regression), every pre-alert in India UAT / Dubai UAT that holds one of our samples is deleted, **whoever
sent it**:
- **What counts:** its bill numbers match the sample, or it carries our case subject.
- **No permission is asked,** and the run never stops for an existing sample.

**How the tools apply it:**
- `delete --any-sender` and `suite --clear-samples` (used by `./nx daily`) do the clearing.
- **Kept:** jobs protected in `nightly_cleanup.protect_ipas`, and rows that only name our case without carrying the sample's bill (not
  our document). Both are listed instead.
- **Logged:** every deleted job goes to `runs/.../<date>/_cleared_samples.csv` and into the final report (IPA, sender, received, case).

The rule never applies to LIN PROD, Dubai PROD or the Japan LJP tenant (the tools refuse it there).

## Order (never stop between steps)

1. `./nx daily go`, then `./nx daily morning`: health, every re-test row of every tab (PROD first), today's plan.
2. **Re-test pass, all tenants, one row after another.** For each row:
   1. Read the row: issue, job, attachments, developer / QA comments.
   2. Reproduce on its environment. When a resend is needed, clear the sample first (`./nx [--tenant t] delete --any-sender <case>`),
      then send.
   3. Verdict first: **RESOLVED / NOT RESOLVED / BLOCKED / PENDING**, with Expected vs Actual and outlined evidence (the field in red,
      the correct value in green).
   4. Append the row to `runs/_daily/<date>/retest_results.json`. Fields: tab, sl, tenant, issue, verdict, expected, actual,
      evidence [paths], job, needs.

   Then go on to the next row:
   - A row that needs the QA lead (Re-classify by hand, a decision) gets **PENDING**, with the exact step in `needs`.
   - A row that cannot run gets **BLOCKED**, with the reason in `needs`.
   - **Nothing is written to the bug sheet during the run.**
3. `./nx daily retest-report`: the simple re-test report (below). Show its first line and the "Needs you" list in chat. Do not wait.
4. **Regression, without stopping:** `./nx daily run`. It runs, one after another: India → Japan (wave A, delete A except SEA-JPN-010 /
   JPN-AIR-001, wave B) → Dubai → LIN import → consolidated report. In each tenant step:
   - our samples are cleared (any sender);
   - all cases are sent one by one, ≥ 30 s apart, and the pre-send check never holds a case;
   - every case is checked in 2 read-only windows.

   A failed step is recorded and the next one starts.

   The **LIN PROD round** runs in parallel with its own tools: `Auto-forwarding_Pre-alerts_LIN_India_Tenant/runs/<date>/lin_prod_round<N>/`,
   following its README (GET only). It must be finished before `daily run` reaches its `lin` step. Otherwise that step says "no results",
   and `./nx daily lin` is run again afterwards.
5. **Triage, offline:**
   - Every FAIL / REVIEW is verified against the PDF (the field's own box, outlined evidence).
   - Each finding is matched against the bug tabs and the local bug store ("existing bug Sl N, still open"; never logged as new).
   - Each finding gets a root cause and owner: Development team (Nexus) / Technical team (Nanonets) / business rule / mapping / review.
   - New candidates use the short bug template.
6. `./nx daily report` (rebuilt after triage). Upload the evidence to Drive (`./nx upload-evidence`) and publish the report artifact.
7. **STOP: one confirmation from the QA lead.** Send one message with the findings report and:
   - the re-test verdicts proposed for the sheet (per row: status, comment, evidence chips, colour);
   - the new bug candidates (verified, with owner);
   - the pre-alerts deleted under the sample rule (by sender);
   - any PENDING / BLOCKED rows that still need the QA lead.

   **Only after the QA lead confirms**, per row:
   - write the bug sheet: Re-test Status / Re-test By / Comments appended with chips kept; chips checked after 65 s; row colour red /
     yellow / green;
   - log the confirmed bugs;
   - post to Cliq (short 6-line form);
   - send the daily update ("Hi team, today's QA update:").

## Re-test report (simple, after the re-test pass)

`runs/_daily/<date>/retest_report.html` (+ `.md`). One page:
- **First line:** "Re-tested N rows: R resolved · X not resolved · B blocked · P pending (needs you)".
- **One short table per tenant:** Sl · Issue (one line) · Verdict · What we saw (Expected · Actual) · Evidence.
- **"Needs you":** each PENDING row with its exact step, and each BLOCKED row with its reason.
- Nothing else: no logs, no code paths.

## Never

- Write to the bug sheet, log a bug or post to Cliq before the QA lead's confirmation in step 7.
- Change or touch anything on LIN PROD (GET + reading the HITL page only), or send anything to Dubai PROD.
- Mark a blocked or incomplete case PASS; doubt is REVIEW.
- Start while India UAT is busy with another tester's run, unless the QA lead says to go.
- Print or store credentials.

Every report states what was changed in Nexus: the deletes, with sender, and the new pre-alerts. LIN PROD reports state "No data was
modified in Nexus or Quadance."
