# Prioritized implementation backlog

This is the execution queue for a fresh agent, updated for release 0.2.0 (29 November 2026) including five fix rounds after three independent verifications, the rebuilt Claude reader and the go-live kit (final commit `660588a`, CI run 46328935088 green). Continue the existing implementation; do not restart from screenshots or rebuild an unrelated demo. Scope and owner inputs are in [AGENT_HANDOFF.md](AGENT_HANDOFF.md); evidence is in [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md).

## 1. Done in 0.2.0 (from the 0.1.0 backlog)

| Old item | Done | Evidence |
| --- | --- | --- |
| A1 migrations | Alembic `0001`–`0006`; a populated 0.1.0 database upgrades | `test_migrations.py` on SQLite and PostgreSQL |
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
| Third verification (fix round 5) | A second line of one kind from one issuer (`occurrence`, migration `0006`); no bare 500 (`server_error` with a request id); no values or tracebacks in logs outside `test`; fixture readings count as identity evidence; Hebrew agreement in refusals | `tests/test_integration_round5.py`; not yet independently verified |
| Go-live preparation | Claude reader on structured output with guards, retries, pause, usage and merge rules, `check-reader`; `make_env.py`, `bootstrap.sh`, `smoke_staging.py`, [GO_LIVE.md](GO_LIVE.md); worker health check; CI with the staging stack end to end | `tests/test_claude_reader.py`, `tests/test_make_env.py`, `tests/test_worker_health.py`; CI run 46328935088 ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §9) |
| Fourth verification (R1–R4, K2) and readiness | Automatic filing decided from the local reading alone (`eb4a1b1`); paused reader shown as a warning (`eb4a1b1`); bootstrap checks app, proxy and certificate on loopback, exit 3 for a missing certificate (`3fb501f`); `/api/ready` uses the worker check's heartbeat limit (`54fcfa4`, closing the 120 s versus about 280 s item) | [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §10 |
| Fifth verification and its re-check (S1–S3, S5, S6, S9) | A reply never leaves a document worse off than the local reading (a null kind on both sides stays `unrecognised`; a merge failure restores the local outcome); the reader's owner pre-fills only when nobody chose another client and the local reading names no one else; reader-only line values give low confidence (`cad654f`); walkthrough rehearsal and wording in GO_LIVE | [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §11 |
| S8 and the self-test's error line (`b7236bf`) | The reply's own person ID is always part of its evidence, whatever the 20-number cap; `check-reader` prints the API's own error (`API said: …`, operator terminal only), a 404 sentence and a hint to retry a first-call timeout | `tests/test_claude_reader.py`; the verifier's check on `820e6f4` ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §11) |

## 1b. Built for the v0.3 wet test (6 December 2026; sixth independent verification with a re-check and a final check, four fix rounds, head `d09c751`; [TEST_REPORT_v0_3.md](TEST_REPORT_v0_3.md))

| Item | Done | Evidence |
| --- | --- | --- |
| Reader mode | `TIK_EXTERNAL_MODE=verify` (default, wet test) asks Claude about every allowed document as a second opinion; `fallback` asks only when the local reading is not sufficient (stricter since W1: a denied or competing kind, or a second valid personal ID, is not sufficient). Every run records `local.sufficient`; the report's per-kind table says when `fallback` could be switched on | `tests/test_v03_judge_runs.py`, `tests/test_v03_integration.py` |
| The judge | `app/judge.py`; it can only hold; `TIK_JUDGE_ENFORCE=yes` holds an automatic filing, or a filing into a line chosen at upload (W2), on a failed deterministic check (`judge_*` codes); the recorded verdict is never `pass` with a failed check; the issuer check uses the filing rule (W3); `owner_context` holds a form where the client's number appears only as employer or deductions file (`judge_owner_context`, W13); several tax years read `several_years` (W15); in `verify` with enforcement on, no agreeing second reading means no automatic filing (`reader_unavailable`) | `tests/test_v03_judge_runs.py` |
| Records | `pipeline_runs` (0007) for every attempt, including failures and an exhausted retry budget; `corrections` and `staff_notes` (0008); `clients.file_number` | `tests/test_v03_judge_runs.py`, `tests/test_wet_office.py`, `tests/test_v03_integration.py` |
| F3 (was 2a.2) | The server refuses a completion request on a document filed under an identity override (`409 identity_override_blocks_request`) unless the request carries its own reason | `tests/test_wet_office.py`; checked in the browser and by a direct API call |
| S7, S10, S11 (were 2a.4, 2a.5) | Fixed in `fd3e327` | `tests/test_claude_reader.py` |
| Importer | Header row within 15 non-empty rows, Hebrew ID and name headers (typographic quotes too), file numbers, sheet choice, bad rows skipped with reasons, `invalid_check_digit` rejected in staging, two ID columns refused unless one is chosen, empty formatted rows ignored, staff-renamed names flagged (W5–W7, W10, W11) | `tests/test_wet_office.py`; browser walkthrough with a two-sheet synthetic workbook |
| Measurements | Analytics API, CSV, "בקרה ולמידה", "דיווח על בעיה", anonymised learning report; one list of codes with a test | [MONITORING.md](MONITORING.md) |

What remains before the owner's wet test: a green CI run (latest run under "Actions") on the deployed commit, and, on the server, a first `check-reader` PASS. The verifier's final check found no way to file a wrong document under the trial settings with an honest, complete reply; the `reader_unavailable` rule came after it and rests on its own tests. Open from verification 6:

- **W17 (minor in `verify`, blocking for `fallback`).** An employer-issued form whose client number has no readable label passes the judge; only the second reading stops it. Before any move to `fallback`: an owner number with no readable label must count as not sufficient. Until then the wet test stays in `verify`.
- **W16 (polish).** The sealed `hold` verdict also counts documents for which no filing was proposed; analytics' "judge held" is slightly high.
- **W18 (polish).** The report's per-kind token totals are exact; round them or suppress them below 3 calls.
- After a week of `verify`: a per-kind `fallback` setting, if the report shows some kinds are candidates and others are not (together with W17).

Known limits:

- **The judge's deterministic checks have only seen synthetic data.** `owner_check_digit` fails on every seeded demo ID by design, so the demo cannot show how often it fires on real documents.
- **No real Claude call has ever been measured** (tokens, outcomes, timings in the run rows come from a mock).

## 2. Gates before real client documents go in

The third independent verification (`2c01d0c`) found the system fit for a protected staging trial with test documents, and not yet for real client documents; the fourth (`660588a`, reader and go-live kit) found the reader safe for a trial with test documents once R1–R3 were fixed (they were, in `eb4a1b1`); the fifth (`e8695bd`) confirmed in 1,808 differential runs that the reader never makes a document file, and found S1–S6. Its remaining gates split into software work and owner-only work.

### 2a. Software (what is left)

1. **Independent check of what no verifier has confirmed.** Exactly: fix round 5 and the last UI touches (`4dd2e0f`, `2918aff`); the bootstrap's three checks and exit 3 (`3fb501f`) and the shared readiness limit (`54fcfa4`), which ran only in the builders' tests and CI (runs 46334697593 and 46334701523 on `e8695bd`). The fifth pass's fixes S1–S3 (`cad654f`, merged as `323a4f6`) were re-checked independently; that re-check could not reach a client named by an authorised email sender, a rendered browser check or a real API call. The reader merge rule of `eb4a1b1` was confirmed by the fifth pass ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §11). `b7236bf` (S8 and the self-test's `API said:` line) was checked by the verifier on `820e6f4`. A green CI run on the commit that is deployed is also required (`98cbc90` is green: run 46338659100).
2. **F3 — done in v0.3 (section 1b).** Kept for reference: The request reaches the client named in the case, who is then asked to complete another person's document. Since `2918aff` the document panel warns staff and asks for a deliberate confirm before sending it. The server does not enforce this: a direct API call still sends the request without a warning. A server-side rule is the remaining work.
3. **S4 (polish): the note after filing.** When staff file a pre-filled suggestion whose owner only the Claude reader found, the document afterwards shows `identity_note: no_id_found` ("no ID found") although the reader reported an ID. It should say the ID came only from the additional reading.
4. **S7 (minor): the explanation when a pre-fill is refused.** When the reader's owner is refused as a pre-fill, the explanation still says `model_owner` ("the owner was proposed by the external reading") although the suggestion is the local one; it should be the local explanation (`owner_unknown`, `weak_hint`), with the reader's number only in the reason line. Suggested fix: use `_model_owner_code` only when `prefer_reader_owner` actually pre-filled.
5. **S10 (minor) and S11 (polish): cleaning the self-test's `API said:` line.** `describe_api_error` in `app/claude_reader.py` masks keys before it removes invisible characters, so a key echoed by the API with an invisible character inside it would be printed partly unmasked (operator's terminal only), and a newline is removed instead of becoming a space. Fix: turn control whitespace into spaces, remove the other control and format characters, and only then mask; add a test with a zero-width space inside the key.
6. **Move the API version pin to `2026-10-21`** after one successful real call. The reader pins `anthropic-version: 2023-06-01`; the changes listed for the newer version do not touch its request (checked against the documentation on 30 November 2026, [DOCUMENT_ANALYSIS.md](DOCUMENT_ANALYSIS.md), "Reading with Claude"), so this is a one-line change followed by another `check-reader`.

### 2b. Owner-only (decisions, accounts and infrastructure; no code)

Each needs a named person, a date and a written result. Until all are passed, staging holds synthetic documents only.

1. **A real mailbox test**: a dedicated test mailbox; synthetic PDFs, an unsupported attachment, a forwarded and an oversize message from real mail clients; inbox, problems list and "מייל" card checked, mail only marked read. If the office's provider refuses passwords, this waits for OAuth (§3).
2. **A Meta WhatsApp test number** with a real handshake, signature behind Caddy, and a real media download ([WHATSAPP_INTAKE.md](WHATSAPP_INTAKE.md) §3); the media host and the 7-day window confirmed from Meta's pages.
3. **SMTP code delivery**, if the portal is to be on, tested against the real server.
4. **The real server.** CI run 46328935088 proved the image builds and the stack (PostgreSQL 17, app, worker, Caddy) starts healthy, migrates, files a document, reads a scan by OCR inside the container and restores a backup, on a GitHub runner with an internal certificate. What only the real server shows: the domain and a **public certificate** from Let's Encrypt, the provider's firewall, the Docker install and ufw steps of `deploy/bootstrap.sh`, backups copied off the host, and **a restore drill on that host** (§9.2); and the trial access decision (§3.7). [GO_LIVE.md](GO_LIVE.md) is the checklist.
5. **The first real call to Claude**: the owner's `check-reader` with his key must print PASS; until then reading with Claude is unproven.
6. **The accountant's review** of the catalog, the employer and issuer rules, the reading rules and the profit rule, on **authorised real samples** in a controlled setting, with results per document type and identity-check misses counted separately ([DOCUMENT_ANALYSIS.md](DOCUMENT_ANALYSIS.md)).
7. **The portal visibility policy**: who may see what (today: own uploads, and approved filed documents with `can_view_documents`), and whether a staff identity override should change that.
8. **A trial with the four staff on their own devices and phones**, including the authenticator app; record what confused them.
9. Also before real documents: the privacy decision about the external reader for **real** documents (the trial's approval covers test documents only), `TIK_EXTERNAL_ALLOW_UNCLASSIFIED` set back to `no` unless the office decides otherwise in writing, virus scanning on or declined in writing, and the rest of [DEPLOYMENT.md](DEPLOYMENT.md) §13.

## 3. Software work, re-prioritised

### Priority 1 — helps the gates above

- **Real-sample evaluation harness.** Run the analyzer and the identity evidence over an authorised folder outside the repository and produce a per-type table without storing page text or committing samples.
- **Alerting on low disk.** `/api/ready` and `507 storage_full` exist; nothing alerts by itself.
- **The "why" after a person files.** After a staff filing, `filed_reasons` says only who filed it; keep the analyzer's evidence beside it.
- **One reason prompt per mismatch.** A clerk is asked for a reason at filing and again at approval for the same identity mismatch; correct but repetitive.
- **A hostile file through the isolated preview** in staging.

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
