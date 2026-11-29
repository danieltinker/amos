# Prioritized implementation backlog

This is the execution queue for a fresh agent, updated for release 0.2.0 (29 November 2026) including the two fix rounds after the independent verification (`cc4fb7c`). Continue the existing implementation; do not restart from screenshots or rebuild an unrelated demo. Scope and owner inputs are in [AGENT_HANDOFF.md](AGENT_HANDOFF.md); evidence is in [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md).

## 1. Done in 0.2.0 (from the 0.1.0 backlog)

| Old item | Done | Evidence |
| --- | --- | --- |
| A1 migrations | Alembic `0001`–`0004`; a populated 0.1.0 database upgrades | `test_migrations.py` on SQLite and PostgreSQL |
| A1 PostgreSQL path | Full suite on PostgreSQL 16.2, including concurrency and idempotency | 828 passed, 2 skipped |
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

## 2. Gates before real client documents go in

Nothing below has been done. Each needs a named person, a date and a written result. Until all are passed, staging holds synthetic documents only.

1. **The Docker image built and run.** Build the `staging` and `test` images (CI defines both; neither has been built), start `compose.staging.yaml` on the staging host with a real domain, and go through [DEPLOYMENT.md](DEPLOYMENT.md) §3.6: certificate, `/api/ready` 200, test routes 404, read-only filesystem and dropped capabilities working, the worker reading a scan with OCR inside the container, PostgreSQL 17.
2. **A restore drill on the real host.** Nightly backups running and copied off the server encrypted; one drill of [DEPLOYMENT.md](DEPLOYMENT.md) §9.2 passed, with the counts compared.
3. **A real mailbox test.** A dedicated test mailbox at a provider with IMAP and app passwords; synthetic PDFs, an unsupported attachment, a forwarded message and an oversize message sent from real mail clients (Outlook, Gmail, a phone app); check the inbox, the problems list, the "מייל" card and that mail is only marked read.
4. **A Meta test number.** A separate WhatsApp Business test number and app ([WHATSAPP_INTAKE.md](WHATSAPP_INTAKE.md) §3): real handshake and signature behind Caddy, a PDF and a photo downloaded, a text message shown as "no file", a revoked token shown on the card. Confirm the media host and the 7-day media window from Meta's current pages.
5. **The accountant's review of the catalog and the analyzer.** The catalog labels and client hints (`app/contracts.py`), the kind rules (`app/analysis/rules.py`), and the open points in [DOCUMENT_ANALYSIS.md](DOCUMENT_ANALYSIS.md) (payroll-system 106 layouts, pension 106, 806 versus 857, Bituach Leumi titles, combined insurance statements), checked on **authorised real samples** in a controlled setting, with kind/year/ID results recorded per document type. Critical misfiles counted separately from coverage.
6. **The privacy decision about the external reader.** Whether Claude (or any external reader) may be used at all, for which channels and kinds, under which written provider terms (retention, region, training). Until then `TIK_EXTERNAL_EXTRACTOR=none`. If yes: measure it on the same authorised samples before enabling.
7. **Device tests with the four employees.** Each employee on their own machine and browser: sign-in with the authenticator app on their phone, the inbox, add documents, the document panel, client page, settings. Clients' portal on their phones if the portal is enabled (needs SMTP). Record what confused them.
8. **Virus scanning on, or declined in writing**, and the rest of the checklist in [DEPLOYMENT.md](DEPLOYMENT.md) §13.

## 3. Remaining work, re-prioritised

### Priority 1 — needed for the gates above

- **Approval uses the old exact issuer comparison.** Filing accepts a line whose issuer text appears in the document, but approval (`_contradicts` in `app/api/documents.py`) still compares the issuer exactly, so the seeded-case sample `106-maya-2025-employer-a.pdf` is filed automatically and then refused at approval unless a reason is given (found in the final rehearsal, [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §4). Use `filing.issuer_compatible` there, with a test that approves the sample.
- **Re-verification of the final commit.** The independent verification ran on `c8931b3`; the fix rounds have their own tests but have not been re-verified independently.
- **The office UI for the round-2 backend features.** At `cc4fb7c` the UI does not yet use `filed_reasons`, `identity_warning` and the override on assign, `candidates`, `slot_taken` with replace/new line, `reopen`, `duplicate_of`, `explanation_code`, problem `reason_text` and acknowledge. Until it does, these exist only in the API. (A UI round is in progress.)
- **Real-sample evaluation harness.** A way to run the analyzer over an authorised folder outside the repository and produce a per-type table (kind, year, identifiers, issuer) without storing page text or committing samples.
- **Reanalyze from the UI.** The endpoint exists; the office UI has no button (useful after installing OCR or changing rules).
- **Off-host backups.** `deploy/backup-staging.sh` keeps backups on the same host. Copying them elsewhere, encrypted, needs a chosen target and a script or procedure, and a retention decision with the office.
- **Access during the trial.** `deploy/Caddyfile` has commented blocks for an office IP allow-list and a shared trial password. The office decides whether to use one; then it must be enabled and tested on the real host.

### Priority 2 — before a wider trial

- **OAuth for mailboxes that refuse passwords** (Microsoft 365, and Google Workspace tenants without app passwords): Entra/Google app registration and token refresh. Until then such offices add mail by hand.
- **One joint document for two clients** (a joint bank 867): today it is filed for one client only; linking the same original to a second case is a product decision.
- **"Request from the client" beyond copying a message**: today the office has no built-in way to ask a client for a missing document (the verifier's V14); a copyable request text or a sent reminder is a product decision (no autonomous reminders).
- **Portal for email-only contacts** (`request-code` looks contacts up by phone only); SMTP delivery tested against a real server.
- **HEIC conversion, multi-page photo grouping, mixed-document PDFs** with page lineage.
- **Private versioned object storage** and orphan reconciliation between files and SQL.
- **Webhook rate limiting at the proxy**, and a decision whether `/api/ready` stays public.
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
