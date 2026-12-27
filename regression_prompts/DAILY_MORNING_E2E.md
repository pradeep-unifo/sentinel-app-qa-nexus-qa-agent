# Execute DAILY_MORNING_E2E

**The daily run is now `regression_prompts/DAILY_QA_RUN.md` ("Execute DAILY_QA_RUN", 27-Dec); fixed plan: `DAILY_QA_PLAN.md` v2.0. This file is the step-by-step command reference. Change none of them without the QA lead.**

The daily morning E2E run (user spec + decisions, 24-Dec-2026). Order: India UNI -> Japan suite on UNI -> Dubai UAT -> LIN PROD
Auto-forwarding (read-only) -> one consolidated report. Each tenant part targets <= 70 min (send-first + 2 read-only check windows).

## Steps
1. `./nx daily morning` - read-only brief (runs/_daily/<date>/morning_brief.md): health per section, bug rows waiting for a re-test
   (all tabs, PROD rows first), today's plan, and what the go would delete (our own agent-tagged pre-alerts only). Show it to the QA lead.
2. Wait for the QA lead's **go**, then `./nx daily go`. One go per day covers today's deletes of our own agent-tagged pre-alerts and all
   sends. It is valid until midnight. Pre-alerts made by other people are never deleted without a separate yes (the pre-send check holds
   those cases and lists them in state/<tenant>/pending_approval.json).
3. Re-tests first (rule 22-Dec): the waiting rows are listed by each tenant step; re-test each row (Expected vs Actual, outlined evidence,
   verdict RESOLVED / NOT RESOLVED / BLOCKED / PENDING). Re-classify steps are done by the QA lead by hand. **Sheet writes only after a
   yes per row** (status, comment, chips checked after 65 s, row colour).
4. `./nx daily india` - delete our own pre-alerts of the scope (config/settings.yaml daily_scope), then
   `./run_regression.sh --send-first <scope>` (all emails one by one, >= 30 s apart; then 2 read-only check windows).
5. `./nx daily japan` - Japan suite on UNI (profile japan_uni), both halves every day: delete yesterday's -> wave A -> delete wave A
   (keep SEA-JPN-010, JPN-AIR-001) -> wave B (JPN-AIR-002 = follow-up Debit Note to JPN-AIR-001's job).
6. `./nx daily dubai` - Dubai UAT (org LAE; also covers the Dubai PROD bug rows). Dubai opens only inside the daily run: a look before
   the go, deletes / sends after it (safety.yaml daily_tenants). Nothing is ever sent to Dubai PROD.
7. LIN PROD Auto-forwarding, read-only (RULE: UI + GET API comparison, + Nanonets when the HITL button is there, never change or touch
   PROD). It runs with its OWN tools in the Auto-forwarding folder (that project's rule: no nexus_agent code runs against Nexus for it):
   Auto-forwarding_Pre-alerts_LIN_India_Tenant/runs/<date>/lin_prod_round<N>/ (see its README: list -> poll -> workers.py (3) ->
   pdf_fetch -> fw_validate -> hitl_capture -> compare4). Then `./nx daily lin` only READS its lin_autoforward.json (offline).
8. `./nx daily report` - consolidated HTML report (runs/_daily/<date>/daily_report.html). Publish the report artifact, upload to Drive.
   Daily update + Cliq posts are drafted in the short forms and posted only after the QA lead's go.
9. `./nx daily status` at any time; `--dry-run` on any step prints the commands and gates and opens nothing; `--force` repeats a step.

## Rules kept
Headed browser, write guard on, verdict first, Development team (Nexus) / Technical team (Nanonets) wording, OCR uncertainty = REVIEW,
blocked / incomplete never PASS, India and Japan never mixed. Report states what was changed in Nexus (deletes + new pre-alerts only).
