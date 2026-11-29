# Prioritized implementation backlog

This is the execution queue for a fresh agent, updated for release 0.2.0 (29 November 2026) including four fix rounds after two independent verifications (release candidate `2c01d0c`). Continue the existing implementation; do not restart from screenshots or rebuild an unrelated demo. Scope and owner inputs are in [AGENT_HANDOFF.md](AGENT_HANDOFF.md); evidence is in [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md).

## 1. Done in 0.2.0 (from the 0.1.0 backlog)

| Old item | Done | Evidence |
| --- | --- | --- |
| A1 migrations | Alembic `0001`–`0005`; a populated 0.1.0 database upgrades | `test_migrations.py` on SQLite and PostgreSQL |
| A1 PostgreSQL path | Full suite on PostgreSQL 16.2, including concurrency and idempotency | [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §2 |
| A1 separate worker | `python -m app.worker` with heartbeat, `/api/ready`, SIGTERM handling, logging by exception type | `test_foundation_worker.py`; rehearsal step 4 |
| A1 coordinated backup/restore | `scripts/backup.py` (PostgreSQL dump plus originals, hashes, refuses to overwrite) | `test_backup_postgres.py`; rehearsal steps 8–10 (on the build machine) |
| A2 staff identity | Password sign-in, lockout, throttling, authenticator, forced steps, admin users screen, CLI; test routes not registered in staging | `test_auth_*`; staging walkthrough |
| A2 contacts and grants | Contacts per client with viewing rights; new cases copy grants; client editing, new year; client requests answered by staff | `test_clients_*` |
| A3 gate before external calls | `routing.decide_route` before any external call, for every channel | `test_e2e_gate.py` |
| A3 file safety (part) | Malware scan hook before parsing; analyzer in an isolated child process; body limits including chunked uploads; safe file names | `test_intake_malware.py`, `test_integration_security.py`, `test_analysis_hostile.py` |
| A3 provenance | Audit records provider, engine, version, route, owner basis, `external_called` | `test_intake_pipeline.py` |
| B1 WhatsApp connector (code) | Handshake, signed events, media download with retries, host allow-list, token pause | `test_whatsapp_*` over a mock transport |
| B3 UX (part) | Frontend split into modules with typed API; inbox-first screens; no `prompt()`; forced-step screens; history as sentences; undo for "not relevant" | Typecheck, build, headless-Chrome walkthrough |
| New | Local analyzer (PDF text, Hebrew OCR, rules); email intake (`.eml` and IMAP); suggestions with one-click filing; deployment package and CI workflow | See the test report |
| Verifier V1–V19 (fix rounds 1 and 2) | Identity check with recorded override; issuer choice and issuer-in-text rule; replace or new line for a taken line; reopen an approval; office-wide duplicates; reasons kept after filing; unclassified documents stay local; a model-only kind never files; isolated previews; staff-only dismissal reasons; true explanation sentences; problem codes and acknowledge; per-cause upload errors; one meaning for card counts; free-space readiness; streamed backups; lockout per account and address; one HSTS value; a seeded-case Hebrew 106 sample | `tests/test_integration_fixround.py`, `tests/test_integration_round2.py`; [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §8 |
| Second verification (fix rounds 3 and 4) | One issuer rule for filing and approval; suggestions read against the line's current state; identity evidence includes unlabelled known numbers (scans); a reason for a new line in another person's name; clients open only their own uploads and approved filed documents; staff hints held out of the case until filed; a client's wrong upload no longer blocks the office's copy; moving a portal upload with a reason; removing a line created by a mistaken filing; reasons of at least 5 characters; candidates versus hints; uploads refused when storage is low; UI for all of these | `tests/test_integration_round3.py`, `tests/test_integration_round4.py`; UI final check |

## 2. Gates before real client documents go in

Nothing below has been done. Each needs a named person, a date and a written result. Until all are passed, staging holds synthetic documents only.

### 2a. Owner and operator gates (decisions and real accounts; no code)

1. **Independent verification of the release candidate.** The third pass on `2c01d0c` ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §8) must report no open major finding about identity or visibility.
2. **The Docker image built and run** on the staging host: build the `staging` image (CI defines it; it has never been built), start `compose.staging.yaml` with a real domain, and go through [DEPLOYMENT.md](DEPLOYMENT.md) §3.6: certificate, `/api/ready` 200 including `disk`, test routes 404, the read-only filesystem and dropped capabilities working, the worker reading a scan with OCR inside the container, PostgreSQL 17.
3. **Backups off the host and a restore drill there.** Nightly backups running, copied off the server encrypted to a target the office chose, with an agreed retention; one drill of [DEPLOYMENT.md](DEPLOYMENT.md) §9.2 passed, counts compared.
4. **Access during the trial.** The office decides between an office IP allow-list and a shared trial password (both are commented in `deploy/Caddyfile`, [DEPLOYMENT.md](DEPLOYMENT.md) §3.7), or decides in writing to go without; the chosen block is enabled and tried from outside. Without it the account-wide lockout backstop (50 failures from many addresses) is the only limit on guessing.
5. **A real mailbox test.** A dedicated test mailbox at a provider with IMAP and app passwords; synthetic PDFs, an unsupported attachment, a forwarded message and an oversize message from real mail clients (Outlook, Gmail, a phone app); check the inbox, the problems list, the "מייל" card and that mail is only marked read.
6. **A Meta test number.** A separate WhatsApp Business test number and app ([WHATSAPP_INTAKE.md](WHATSAPP_INTAKE.md) §3): real handshake and signature behind Caddy, a PDF and a photo downloaded, a text message shown as "no file", a revoked token shown on the card. Confirm the media host and the 7-day media window from Meta's current pages.
7. **The accountant's review of the catalog and the analyzer** on **authorised real samples** in a controlled setting: catalog labels and client hints (`app/contracts.py`), kind rules (`app/analysis/rules.py`), and the open points in [DOCUMENT_ANALYSIS.md](DOCUMENT_ANALYSIS.md) (payroll 106 layouts, pension 106, 806 versus 857, Bituach Leumi titles, combined insurance statements); results per document type, with critical misfiles and identity-check misses counted separately from coverage.
8. **The privacy decision about the external reader**: whether it may be used at all, for which channels and kinds, under which written provider terms. Until then `TIK_EXTERNAL_EXTRACTOR=none`; if yes, measure it on the same samples first.
9. **Device tests with the four employees**, each on their own machine and browser, with the authenticator app on their phone; clients' portal on their phones if the portal is enabled (needs SMTP). Record what confused them.
10. **Virus scanning on, or declined in writing**, a person named to watch `/api/ready` (disk) and the certificate mail, and the rest of the checklist in [DEPLOYMENT.md](DEPLOYMENT.md) §13.

## 3. Software work, re-prioritised

### Priority 1 — helps the gates above

- **Real-sample evaluation harness.** Run the analyzer and the identity evidence over an authorised folder outside the repository and produce a per-type table (kind, year, identifiers, issuer, identity evidence found) without storing page text or committing samples.
- **Alerting on low disk.** `/api/ready` reports `disk` and uploads are refused with `507 storage_full` below `TIK_MIN_FREE_MB`, but nothing alerts by itself; an uptime monitor or a small script that mails the operator is needed.
- **The "why" after a person files.** For automatic filing `filed_reasons` lists the evidence; after a staff filing it says only who filed it. Keep the analyzer's evidence beside the staff action.
- **A hostile file through the isolated preview** in staging (intake refuses malformed files first, so this was never exercised end to end).

### Priority 2 — before a wider trial

- **OAuth for mailboxes that refuse passwords** (Microsoft 365, and Google Workspace tenants without app passwords). Until then such offices add mail by hand.
- **One joint document for two clients** (a joint bank 867): filed for one client only today; linking the same original to a second case is a product decision.
- **Asking a client for a missing document** beyond "העתקת הודעה ללקוח" (which only copies a ready text): sending it, or a portal link, is a product decision (no autonomous reminders).
- **Portal for email-only contacts** (`request-code` looks contacts up by phone only); SMTP delivery tested against a real server.
- **HEIC conversion, multi-page photo grouping, mixed-document PDFs** with page lineage.
- **Private versioned object storage** and orphan reconciliation between files and SQL.
- **Webhook rate limiting at the proxy**, and a decision whether `/api/ready` stays public.
- **A stronger sign-in limit than the account-wide backstop** (about 4,800 guesses a day from many addresses) if the site stays open to the internet: for example the trial restriction permanently, or single sign-on.
- **WhatsApp acknowledgments**, only if wanted: fixed wording after durable storage, under Meta's messaging rules.
- Keyboard, screen-reader and phone layout tests; review of the UI copy by the office.

### Priority 3 — product completeness (old A2/B3/C items still open)

- Typed entity relationships (spouse, representative, company), separate VAT category, capital-declaration flag, license meaning, periodic cases.
- Office-specific import reconciliation beyond names, with provenance and conflict decisions; never automatically remove absent clients.
- Business duplicates beyond file hashes (invoice versus payment, credit versus original).
- Complete the requirement catalog for the office's full list with year rules (the 23 catalog kinds exist; their wording and rules are drafts).

## 4. Milestone C — accounting preparation without Liram writes

- Add periodic cases and ledger-document proposals: invoice, receipt/payment, combined document, credit and other evidence, with source/lineage.
- Implement accountant-owned, dated account/VAT rules and correction/closed-period behavior. Do not create input VAT from receipt labels or assume every tax invoice is deductible.
- Add books-readiness and P&L snapshot prerequisites to annual readiness. Distinguish internal finished work from actual submission evidence.
- Define versioned BookkeepingBatch and real target-mapping contracts. Keep target codes unverified until professional/vendor validation.
- Build final artifact storage/lineage surfaces using explicitly nonofficial test artifacts; never fabricate an official-looking tax return to demonstrate success.

Acceptance: accountant-reviewed expected packets, period/correction tests and evidence traceability. The simulator proves orchestration only, not legal or accounting correctness.

## 5. Milestone D — client acceptance before vendor integration

Record a named release and dataset, complete/partial workflows, measured performance, recovery evidence, four-user behavior, security review and open limitations. UI approval alone is insufficient. Obtain client acceptance for the independent product before moving into office systems. Only after acceptance may the `production` refusal in `app/config.py` be lifted, by a deliberate code change.

## 6. Milestone E — Liram custom development and disconnected copy

Use [LIRAM_CUSTOM_INTERFACE_SOW_HE.md](LIRAM_CUSTOM_INTERFACE_SOW_HE.md). Ask for a fixed-scope price covering stable case resolution, P&L, validation, bulk tax/bookkeeping writes, calculation, operation status/read-back, artifact export and supported corrections. Separate licenses/support/version compatibility from the development fee.

After the appropriate authorization, establish a licensed disconnected copy with IT/vendor help, masked/permitted data and a reproducible baseline. Verify each operation's actual saved values, calculation and artifacts against professional reference results. Test stale destination state, concurrent vendor edits, partial failures, lost responses and retries. A supplied import format alone is insufficient if staff must still finish every operation in dashboards.

No direct DB writes, office access, supplier message, procurement or hidden RPA substitution is authorized by this backlog.

## 7. Milestone F — specifically approved live pilot

One real permitted case, one reviewed packet, the same proven vendor route, an explicit target/period, backup and a supported correction procedure. Observe, read back and retain evidence. No autonomous submission/payment. Expand case/document types only after their own acceptance.

## Completion report expected from each future agent

State the concrete behavior changed, code revision, tests run (both databases) and environment, UI evidence when applicable, remaining gaps and the next actionable item. Distinguish implemented source, simulated behavior, measured provider behavior and verified vendor behavior. Update the handoff when decisions change; do not silently promote an untested recipe to a ready deployment.
