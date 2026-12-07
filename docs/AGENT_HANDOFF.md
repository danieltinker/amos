# Full handoff for an agent with no previous context

Handoff updated 29 November 2026 for application release **0.2.0**, including the five fix rounds that followed three independent verifications, the rebuilt Claude reader, the go-live kit, the first green CI runs and the fixes after the fourth and fifth verifications of the reader, and `b7236bf` (S8; the self-test shows the API's own error) (final commit `820e6f4`, 30 November 2026). The 0.1.0 baseline was implemented and originally tested on 11 November 2026; 0.2.0 was built on 29 November 2026 against [plan/V0_2_SPEC.md](plan/V0_2_SPEC.md). Read this document as an engineering handoff, not a production-readiness certificate.

## 1. What we are building and why

Amos is the repository name. **תיק / Tik** is the Hebrew product name. The customer is an Israeli accounting and tax advisory office with **four employees working concurrently**, mostly nontechnical clerks and tax advisers. Customers currently bring physical material, send it by email or WhatsApp, and the office compares yearly customer lists manually. The product should reduce collection, sorting, missing-material reminders, retyping and repeated work in accounting dashboards.

The eventual experience is: a customer sees exactly what is missing, uploads from a simple portal, an eligible WhatsApp conversation or email, receives a truthful saved confirmation, and the office reviews proposed data next to the original. An authorized employee approves a complete packet. A supported Liram interface then performs bulk entry, calculation and exports, with verified results returned to this CRM.

The product is not a new tax engine. Liram remains the intended system for ledger entries, official tax calculation and official report generation. The CRM owns workflow, material, evidence, human decisions and saved report lineage.

Release 0.2.0 makes the independent application deployable to a protected **staging** environment: real staff sign-in, PostgreSQL with migrations, a local document analyzer, email and WhatsApp Business intake, a deployment package and an inbox-first office UI.

## 2. Decisions that override earlier ideas

1. **Build and prove outside the office first.** Access to the office database is reported to exist, but is not needed now. The early idea of trying a live write before completing the product was superseded.
2. Finish the independent application and measured test environment; obtain client acceptance; then agree Liram's exact interface and test it in a disconnected, licensed copy; only then run a specifically approved live pilot.
3. A **fixed-scope, one-time-price custom development engagement with Liram** is preferred to dashboard automation. Licensing, upgrades, support and future-year compatibility are separate commercial questions. No supplier engagement or payment has happened.
4. Client intake channels: the portal, one office WhatsApp Business number and email. Staff uploads remain available for everything that arrives on paper or before a connector is switched on. (Gmail was deferred in 0.1.0; email intake came back into scope on 29 November 2026, below.)
5. The core workflow is deterministic. A model may propose document classification and extracted fields; it does not execute actions or run an autonomous agent inside the CRM.
6. Incoming material may be processed immediately. The annual vendor operation waits for all required material to be reviewed and the books to be ready. Periodic bookkeeping is independent and need not wait for the annual case.
7. Start with simple individual/self-employed cases. Partnerships and companies follow dedicated implementation and tests. A dropdown containing those entity types does not mean they are supported end to end.
8. A capital-declaration requirement is only a manual flag in initial scope. The complete declaration workflow is deferred.

**Changed on 29 November 2026 at the owner's instruction** (spec §0):

9. **Email intake is back in scope**: a saved `.eml` upload and an IMAP mailbox connector. WhatsApp and the portal are unchanged.
10. **A `staging` environment exists** (`TIK_ENV=staging`): internet-deployable and protected, with no test routes. The `test` guard stays, and `production` is still refused at startup until client acceptance.
11. **A local analyzer reads arbitrary documents** on our own server (PDF text, Hebrew OCR, rule-based classification). The exact-hash fixture extractor remains, in `test` only. The Claude adapter is an **opt-in external reader behind the pre-extraction gate**, off by default.

**Decided by the owner for the first trial** (30 November 2026): a Linux server with Docker Compose (`deploy/bootstrap.sh`, [GO_LIVE.md](GO_LIVE.md)); test documents only; his own Anthropic key on the server; the trial settings switch the reader on for `paper,email,portal` (WhatsApp left out) and send unclassified documents too (`TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes`), to be set back to `no` before any real document. The branch is on GitHub with pull request #1 open; `main` is untouched.

Still not authorised: office DB access, office WhatsApp number cutover, customer-data transfer, Liram contact, financial posting, filing, payment. Connectors ship switched off; which mailbox or number is connected, and with which data, is the owner's decision at deploy time.

## 3. Context about the office and vendor

User-reported installed products: Ramplus/Ram Management/Ram Documents, Hatzharonit, Costapp (temporary), Hisulit, Atzmait, Conto, Bizibox, Hashavim, Michpal and Oketz. These are contextual system names, not verified available APIs or an instruction to integrate every product.

The last reported Ram Management version was `4.9.5.30-71`, with an update planned. Workstations use a cloud-hosted office server through Terminal. The user reports that the databases are under the office's control. Database engine, schemas, permissions, licensing and supported write mechanisms remain unknown. Do not infer that DB access permits correct business writes.

Ram Management reportedly exports a `.dat` transmission file to a chosen folder. That is not proof of submission. The office employee performs the actual tax-authority upload/submission. Earlier conversation called the individual annual return “1031”; the product brief corrected the intended form to **1301**. Actual tax-year fields and exports must be verified with the professional/vendor before use.

There is no vendor SDK, contract implementation, office connection string or customer database in this repository.

## 4. Readiness, precisely

Evidence is in [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) (tests, rehearsal, walkthrough) unless stated otherwise.

| Capability | Evidence for 0.2.0 | Not proven / remaining |
| --- | --- | --- |
| CRM, cases, requirements, clients, contacts | API tests (`test_clients_*`, `test_system.py`); browser walkthrough | Entity relationships (spouse, company), periodic cases, office-specific import reconciliation |
| Staff sign-in | `test_auth_*` (113 tests); staging rehearsal steps 3 and 5; staging walkthrough incl. authenticator | Real phone authenticator, SSO, SMTP for portal codes, the per-address limit behind the real proxy |
| Client portal | Baseline tests; portal walkthrough at 390 px in `test` | Real SMTP delivery (staging portal is off without it); email-only contacts cannot request a code; device and accessibility tests |
| Upload, storage, malware hook | Tests for every channel; scan before parsing; size limits incl. chunked bodies | Real ClamAV; managed object storage; HEIC; mixed-document splitting; preview not isolated |
| Local analysis | `test_analysis_*` (207); 23/23 synthetic Hebrew samples; e2e tests with the real engine | **No real document read**; rules and catalog wording unreviewed by the accountant |
| Filing and suggestions | `test_intake_pipeline.py`, `test_triage_*`, `test_e2e_upload.py`, `test_integration_fixround.py`, `test_integration_round2.py`, `test_integration_round3.py`, `test_integration_round4.py` (identity evidence and overrides, issuer rule, replace, reopen, copies, moves, client visibility); UI walked through these flows against the real backend (UI report, final check) | Calibration on real samples; the accountant's view of which suggestions are safe; fix round 5 has not been independently verified |
| External reader (Claude) | Gate tests over every channel; the adapter, merge rules, pause and self-test in `tests/test_claude_reader.py` (125) over a mock transport; CI runs `check-reader` unconfigured (exit 2); independent passes 4 (gate, request content, hostile replies, no leaks) and 5 (1,808 differential runs, then 1,748 more on the fix `cad654f`: the reader never made a document file) against a mock of the API | Any real call (the owner's first `check-reader`); accuracy on real documents; provider terms; S4 and S7 open ([NEXT_STEPS.md](NEXT_STEPS.md)); S8 fixed in `b7236bf` and confirmed by the verifier's check on `820e6f4`, which found S10 and S11 (open) |
| Email intake | 113 email tests; simulated IMAP; `.eml` upload in the walkthrough | Any real mailbox or provider; Microsoft 365 (no OAuth) |
| WhatsApp intake | 79 WhatsApp tests over `httpx.MockTransport` | Any Meta account: handshake, signature, Graph, media host, 7-day media window |
| PostgreSQL and migrations | Full suite on PostgreSQL 16.2 (local) and 17 (CI run 46328935088); populated 0.1.0 upgrade to head; migrations ran inside the container in CI | — |
| Backup and restore | `test_backup_postgres.py`; rehearsals; in CI's stack job a backup taken, verified and restored into a fresh database | A drill on the real staging host; backups off the host |
| Deployment package | CI run 46328935088: the `staging` image built and the stack (PostgreSQL 17.12, app, worker, Caddy with an internal certificate) started healthy through `deploy/bootstrap.sh` on a GitHub runner; sign-in, automatic filing and OCR inside the container; test routes 404; a second bootstrap and a restart stayed healthy | A real server and domain: public certificate, the Docker install and firewall steps, provider firewalls |
| Office UI | Typecheck and build; headless-Chrome walkthroughs in `test` and staging after each round (final check on the round-4 backend); two independent verifiers' walkthroughs (`c8931b3`, `a0670c5`) | The four employees on their own machines; keyboard and screen-reader tests; real phones |
| v0.3 wet-test measurements (reader mode `verify`, judge, run rows, corrections, notes, F3, importer, analytics, learning report with per-kind `fallback` evidence, "בקרה ולמידה") | `tests/test_v03_judge_runs.py`, `tests/test_wet_office.py`, `tests/test_v03_integration.py` (analytics, CSV and report read the real `pipeline_runs` rows; every backend code has Hebrew in `codes.ts`), `tests/test_frontend_dist.py`; migrations 0001–0008 on SQLite and PostgreSQL, including a populated 0.2.0 database upgraded to 0008; headless-Chrome walkthrough of the whole flow on the test environment (integration report, `integ3`) | Real documents; a real Claude call inside the measurements (simulated only); the CI run for this build. Sixth independent verification: first pass, re-check and final check (W1–W18, [TEST_REPORT_v0_3.md](TEST_REPORT_v0_3.md)); final suites on `9608475` SQLite 1231 passed, PostgreSQL 1236 passed; open: W16, W17 (blocking for `fallback`), W18; the `reader_unavailable` rule not seen by the verifier; CI: the latest run for the deployed commit |
| Annual packet and Liram | Baseline simulator tests | Book-readiness gate, target mappings, real vendor execution and reports |
| Income/expenses and VAT | Product requirements and boundaries only | Period models, accounting proposals, professional rules and vendor operations |
| Production | `TIK_ENV=production` refused at startup | Every gate in [NEXT_STEPS.md](NEXT_STEPS.md) plus named client sign-off |

The 0.1.0 test report is [TEST_REPORT.md](TEST_REPORT.md) and the repository-import checks are in [REPOSITORY_IMPORT_VERIFICATION.md](REPOSITORY_IMPORT_VERIFICATION.md). Both are historical; do not rewrite them.

## 5. Where to look in the code

| Path | Responsibility |
| --- | --- |
| `app/config.py` | Every setting (`Settings`), environment checks in `prepare()`; `APP_VERSION` |
| `app/main.py` | App factory: settings, runtime (migrates to head), seed, bootstrap admin, optional in-process worker thread, body-size limit, security headers, routers, static UI |
| `app/api/` | Routers: `auth` (portal code, staff sign-in, password, authenticator), `staff` (user admin), `cases`, `clients`, `documents` (detail, preview, review, triage), `intake` (add documents, inbox), `email` (`.eml` upload), `whatsapp` (webhook), `health` (health, ready, config, capabilities, catalog), `connections`, `history`, `imports`, `packets`, `testing` (test only); `deps.py`, `serializers.py` |
| `app/db.py` | SQLAlchemy models, `run_migrations`, engine and session factory, audit helper |
| `migrations/` | Alembic: `0001_baseline` (the 0.1.0 schema), `0002_v0_2`, `0003_client_request`, `0004_totp_last_step`, `0005_round2` (`documents.explanation_code`, `intakes.acknowledged_at`), `0006_requirement_occurrence` (`requirements.occurrence`; the line key becomes `case_id, kind, owner_identifier, issuer, occurrence`) |
| `app/pipeline.py` | `ingest()` (scan, inspect, store, rows) and `process_job()` (fixture, local analysis, owner, gate, external call, filing or suggestion, audit) |
| `app/filing.py` | Scope table, owner resolution, restricted rule, issuer rule, slot finding, suggestions |
| `app/routing.py` | The pre-extraction gate `decide_route` |
| `app/analysis/` | Local analyzer: `engine`, `reading` (PDF text, OCR), `bidi`, `rules`, `facts`, `_child` (isolated process); `types.py` and `__init__.py` are verbatim from the spec |
| `app/extraction.py` | `FixtureExtractor` (test only), `NullExtractor`, `ClaudeExtractor`, `external_from_settings` |
| `app/triage.py` | Staff actions: assign (with replace, new line, identity check), unassign, dismiss, restore, reopen, reanalyze (compare-and-set on versions) |
| `app/explanations.py` | Stable `explanation_code` values and one true Hebrew sentence each |
| `app/identity.py` | Identity evidence: the numbers in a document that speak about known people |
| `app/senders.py`, `app/contacts.py` | Sender normalisation and resolution; contact grants |
| `app/connectors/email.py`, `app/connectors/whatsapp.py` | Connectors: parse/ingest/poll/status; media fetch/status |
| `app/worker.py` | Worker loop (jobs, email poll, WhatsApp fetch, heartbeat); `python -m app.worker` |
| `app/manage.py` | `python -m app.manage` with `migrate`, `seed-demo`, `create-admin`, `reset-password`, `list-users` |
| `app/security.py`, `app/otp_delivery.py` | Sessions, CSRF, passwords, authenticator, forced steps, grants; portal codes by SMTP |
| `app/malware.py`, `app/storage.py` | ClamAV client; content checks and hash-addressed originals |
| `app/warnings_he.py` | Hebrew `notes` for staff from analyzer warning codes |
| `app/contracts.py` | `CATALOG` (23 kinds), `KINDS`, the proposal/review schemas, the simulator-only packet |
| `app/importer.py`, `app/integration.py`, `app/seed.py` | Client-list import; Liram simulator; synthetic demo clients |
| `frontend/` | React/TypeScript UI: `src/api.ts` (only server calls), `src/pages/`, `src/components/`, `src/lib/`, `src/styles/`; `src/mock/` is linked only by `npm run build:mock` |
| `dist/` | Built UI, tracked for the quickstart |
| `fixtures/` | English hash-pinned PDFs (`manifest.json`), `he/` (23 synthetic Hebrew samples, `expected.json`), `email/` (six `.eml` samples) |
| `tests/` | about 1,180 tests; `conftest.py` selects PostgreSQL with `TIK_TEST_POSTGRES=1`; `e2e_support.py` |
| `Dockerfile`, `compose.yaml`, `compose.staging.yaml`, `deploy/`, `.env.staging.example`, `.github/workflows/ci.yml` | Deployment package ([DEPLOYMENT.md](DEPLOYMENT.md)) |
| `scripts/` | `start_test.py`, `dev.py`, `backup.py` (PostgreSQL), `backup_test.py` (SQLite), `make_env.py` (writes a fresh `.env.staging`), `smoke_staging.py` (outside-in check), fixture generators, `build.mjs` |
| `deploy/bootstrap.sh` | One-command server setup: Docker, firewall, checkout, env file, build, start, readiness ([GO_LIVE.md](GO_LIVE.md)) |
| `app/claude_reader.py`, `app/reader_state.py`, `app/selftest.py` | The external reader adapter; its pause and usage records; `check-reader` |
| `app/judge.py` | The judge between reading and filing: deterministic checks, the model check, `HOLD_CODES`; it can only hold |
| `app/corrections.py`, `app/analytics.py`, `app/api/analytics.py`, `app/api/notes.py` | Staff corrections; summary, drill-down, CSV and the anonymised learning report; staff notes ([MONITORING.md](MONITORING.md)) |
| `frontend/src/pages/Learning.tsx`, `frontend/src/apiV03.ts`, `frontend/src/lib/codes.ts`, `frontend/src/components/ReportProblem.tsx` | "בקרה ולמידה", its API module, every code in Hebrew (one place), "דיווח על בעיה" |
| `docs/openapi.json` | API snapshot generated from the test-environment app (includes `/api/test/*`) |

## 6. Behaviour worth understanding before editing

### Intake

Every channel ends in `pipeline.ingest()`: malware scan (when `TIK_CLAMAV_HOST` is set) **before** any parsing, then `storage.inspect` (type by content, size, pages, no encrypted or active PDFs), a safe file name, the immutable original saved by hash, then document, intake and job rows in one commit. A receipt exists only after that commit. File objects and SQL are separate stores: an object can be orphaned if the SQL transaction fails; there is no cleanup service.

Fields: `source` is who delivered the bytes (`portal`, `office`, `whatsapp`, `email`); `channel` is how it reached the office (`portal`, `paper`, `email`, `whatsapp`); `entry` is `portal`, `manual`, `connector` or `test`. A staff upload marked "WhatsApp" has `source=office`, `channel=whatsapp`.

**Already-received copies** (`pipeline._office_copy`). Deduplication is by content hash. A portal upload deduplicates only within the client's own case, so a client learns nothing about other clients' files. For a staff or connector upload, the earlier copy that makes it "already received" is, in this order: a copy in the same case; else a copy filed to a line that is under review or approved (a client's portal copy only once it is approved); else an unfiled office or connector copy. A dismissed copy, and a client's own unapproved portal upload, never block. The staff upload answer then carries `duplicate_of {document_id, status, client, year}`.

**Upload hint.** A staff "I know whose it is" choice (`client_id` + `year`, or `requirement_id` from a line) is stored as `meta.hint_case_id` with `case_id = null` until the document is filed, so the client cannot see it meanwhile; it is matched only against that case. The upload answer carries a top-level `case_id` (the hinted case). After reading, a chosen line is used only when the identity check passes (below) and the kind is unknown or matches; otherwise the document waits with `identity_conflict`, `not_on_list` or `slot_taken`.

**Low disk.** Below `TIK_MIN_FREE_MB` free, `ingest` refuses before storing anything: `507 {code: storage_full, retriable: false}` (an IMAP mail stays unread, a WhatsApp download is retried).

**Refused files** answer `422 {code, message, retriable: false}` with a per-cause code (`unsupported_type` naming the detected type, `empty`, `too_large`, `too_many_pixels`, `corrupt_pdf`, `encrypted_pdf`, `too_many_pages`, `active_content`); every 413 is JSON with `code: too_large`.

The worker claims a job with a compare-and-set and a 180-second lease, at most three attempts; an exception leaves the original and puts the document in `needs_matching`.

### Processing a document (`process_job`)

1. In `test` only, the exact-hash fixture lookup; a hit is the proposal (`provider=fixture`).
2. Otherwise the local analyzer (inline in `test`, an isolated child process in staging) produces kind, year, identifiers, issuer, declared pages and warnings.
3. Owner resolution, then the gate, then (only if allowed) the external reader, then filing or a suggestion, then the audit entry with `provider`, `engine`, `engine_version`, `route`, `owner_basis`, `external_called`.

Every waiting document carries `explanation_code` (stable, from `app/explanations.py`) and `explanation` (one true Hebrew sentence for it, safe for the portal: none names a client or a number). A filed document keeps `filed_reasons` (for example the ID found, the form title, the tax year, the issuer; or "filed by <name>"), so the person who approves sees why.

### Scope table (`filing.scope_for`)

| Situation | Candidate cases | Automatic filing |
| --- | --- | --- |
| `case_id` set at upload (portal, or staff inside a case) | that case | yes |
| `contact_id` set (authorised contact on a connector) | cases granted to the contact | yes, unless restricted |
| `source == 'office'` without a case (staff "add documents") | all open cases | yes |
| connector document from a sender who is not an authorised contact | all open cases | **no, suggestion only** |

### Owner resolution

The owner is the one identifier found in the document that is an `owner_identifier` of a requirement, or a client identifier, in the candidate cases (`owner_basis=identifier_in_document`). None or several means no owner. Any 9-digit token counts here, whatever its label. A `new_client` suggestion is stricter: only an identifier labelled as a personal ID (`person_id` context) with a valid check digit.

### Identity rules (who a document belongs to)

These are what the code checks; a person can override most of them with a recorded reason. They are not a guarantee that nothing is misfiled.

- **Evidence** (`app/identity.py`, `evidence`): every 9-digit number found in the document, whatever its label, that is a client's identifier or the owner of any requirement in the office, plus numbers labelled as a personal ID with a valid check digit even when nobody knows them. A scan whose ID label OCR could not read still counts when the number is known. A document with no evidence is not blocked; staff see `identity_note: "no_id_found"` ("no ID found, check by eye").
- **When a reason is required.** Filing (`assign`, a line chosen at upload) and approval check the line owner against the evidence (`triage.check_identity`). If the document has evidence and the owner is not in it, the answer is `409 identity_mismatch {identifiers}` unless `override_reason` (5–500 characters) is sent. The override is audited (`identity_override`), stored in `analysis.identity_override`, and shown in `identity_warning.override {reason, by, by_name, at}` after filing and after approval. Automatic filing never overrides.
- **Lines in another person's name.** Creating a new line whose owner is not the case's client (for example a spouse's 106 in the client's case) needs `other_owner_reason`, otherwise `409 other_owner`; it is audited as `other_owner_line`. A line that already exists with that owner files without a question, automatically too. A line owner makes a client only a `line_owner` hint, and only for the same kind and year.
- **Candidates and hints.** `suggestion.candidates` are only clients whose own ID is in the document; "several clients" is said only for two or more. Sender, staff hint, line owner and a name in the text are `hints` (with `only_hints` when there is no candidate). A joint document can be filed for one client only.
- **What a client can see and open** (`serializers.client_may_open`): its own uploads, and documents filed to a line, **approved**, in a case where the contact's grant has `can_view_documents`. Nothing else appears in the case lists, and `/content` and `/preview` answer 403. A line's `document_id` is `null` in the client view unless the client may open that document (the line's status is still shown). Staff-only data (`suggestion`, `analysis`, `meta`, `sender`, `proposal`, `identity_warning`, the dismissal reason) never reaches a client session.
- **Moving a portal upload** to another client's case needs `move_reason` (5–500 characters), otherwise `409 move_needs_reason`; the identity check still applies and the move is audited as `document_moved`. The uploader's portal keeps a neutral receipt (status `moved`).
- **Undoing a filing that created a line**: the detail shows `created_line` while the line holds nothing else; `unassign` with `remove_created_line: true` deletes it (`409 line_in_use` otherwise; audited `requirement_removed`).
- **Reasons** (override, other owner, move, dismiss, reopen, review override) need at least 5 characters.

### Issuer rule and the choice staff get

Automatic filing, suggestions, `assign` **and approval** share `filing.issuer_compatible`: a requirement without an issuer accepts any document; otherwise the issuers must be equal after Hebrew normalisation, or the requirement's issuer text (at least 3 characters, normalised) must appear in the document's own text. Filing records how it matched in `analysis.issuer_match {requirement_id, basis: exact | in_text | staff}`; approval honours a recorded match only for the same requirement, so a document moved to another line is judged again. When the list has the same kind only from another issuer, nothing is created silently: the suggestion carries `requirement_options` and the document's issuer, and `assign` answers `409 choose_requirement {options}` until staff pick a line (`requirement_id`) or ask for `new_line: true` (a second employer). The seeded demo 106 lines expect `EMPLOYER-A`; `fixtures/he/106-maya-2025-employer-a.pdf` is filed automatically and approved without a reason, `106-maya-2025.pdf` gets the choice.

### A line that already holds a document

Suggestions are read against the line's current state (`serializers.live_suggestion`): a line another document now holds shows `slot_taken` with `existing {document_id, filename, status, created_at}`; a line that became free shows `assign` (`explanation_code: line_free`). On a taken line `assign` needs `replace: true` (an unapproved earlier document is `superseded` at once; an approved one stays approved, the new one waits in review on that line and approving it supersedes the old one; the answer carries `replaced`) or `new_line: true`. Without either, `409 slot_taken`.

### Reopening an approval

`POST /api/documents/{id}/reopen {version, reason}` (staff) puts an `approved` document back to `review` and its line to `received`, marks prepared packets of the case stale, and records `proposal.reopened` and an audit entry; the original approval entry stays.

### Automatic filing

Requires: scope allows it; kind, year, owner and issuer taken from the local reading only (values only the external reader supplied never file: `model_kind`, `model_owner`, or the local reason such as `year_unknown`; a contradiction gives `model_disagrees`); `owner_basis` `identifier_in_document` or `fixture`; all pages readable and the declared page count consistent; exactly one candidate requirement (case year, kind, owner, compatible issuer, not `not_required`); a free slot (compare-and-set). Result: requirement `received`, document `review`, `assigned_by=auto`. Never `approved`.

### Restricted rule

A document with `source == 'whatsapp'` (the connector, and the test simulator) whose kind is unknown or in `TIK_WHATSAPP_RESTRICTED_KINDS` (default `106,867,id`) becomes `restricted`: never filed automatically, never sent out, still with a suggestion. Restoring a dismissed WhatsApp document of such a kind returns it to `restricted`. A staff upload marked "WhatsApp" is not restricted (staff have seen it), but the gate still keeps it from the external reader unless `whatsapp` is an allowed channel and its kind is not restricted.

### Suggestions

When a document is not filed it gets a `suggestion`: `assign`, `add_requirement`, `open_case`, `choose_client`, `new_client` or `slot_taken`, with `high`/`medium`/`low` confidence, Hebrew reasons, `candidates` and `hints` (see the identity rules). High means identifier in the document plus kind and year. A sender or a name in the text alone is `low` and never files. Staff actions: `assign` (from `needs_matching`, `restricted`, `review`, `needs_completion`, `dismissed`; may create the case or requirement), `unassign`, `dismiss` (keeps the original; the reason is staff-only in `meta.dismiss_reason`, the client sees a fixed neutral sentence), `restore`, `reopen`, `reanalyze`.

### What a portal contact sees

See "What a client can see and open" under the identity rules above. A contact without `can_view_documents` sees only its own uploads.

### The gate (`routing.decide_route`)

Document bytes go to the external reader only when **all** hold: `TIK_EXTERNAL_EXTRACTOR=claude`, an API key and `TIK_CLAUDE_MODEL` set, `TIK_PROVIDER_PRIVACY_APPROVED=yes`; the channel is in `TIK_EXTERNAL_CHANNELS` (empty by default); not WhatsApp with an unknown or restricted kind; not an ID card on any channel; and not unclassified (`kind` unknown) unless `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes` (reason `unclassified_not_allowed`). It reads only settings, the channel and the local classification. The decision is stored in `analysis.route` and the audit. After the gate, a reader pause or a guard can still keep the file local.

### The Claude reader as built (`app/claude_reader.py`, `app/reader_state.py`)

- **Request.** One Messages API call per document with the file (a PDF up to 32 MB and `TIK_CLAUDE_MAX_PAGES` pages, default 20; a photo downscaled in memory) and fixed instructions with the catalog; the reply must match a JSON schema (`output_config.format`, structured output). No client names, ID numbers or database lists are sent. Encrypted PDFs and other types are not sent.
- **Failures.** Timeout `TIK_CLAUDE_TIMEOUT_SECONDS` (default 120); no redirects; retries only on 429, 529 and 5xx (3 attempts, honouring `retry-after` up to 30 s). A rejected key, permission or billing error pauses the reader for 30 minutes, keyed by a fingerprint of the key; the pause ends when the 30 minutes pass, when a different key is configured, or on the next successful call (a `check-reader` PASS). While it lasts the document-reading card on the connections page shows the warning state (`error`, "יש תקלה"). On any failure the local result stands and staff get a Hebrew note.
- **Usage.** Each call writes an `external_read` audit row (model, outcome, request id, tokens, seconds), in its own transaction; the analysis connection card shows on/off/paused, documents read today and this week, and token totals (technical detail for admins only).
- **Merge rules (since `eb4a1b1`).** Automatic filing is decided from the **local reading alone** (`outcome.filing` in `app/pipeline.py`); the reply never causes a filing. It can do two things. (1) **Pre-fill what staff see**: a kind, year, issuer or owner that only Claude found goes into the shown proposal and the suggestion, marked "נמצא בקריאה הנוספת ולא נמצא בשרת עצמו"; an owner only Claude named pre-fills the suggestion with that client (`filing.prefer_reader_owner`), but only when no person chose another client (a line or client chosen at upload, the portal client's own case, an authorised sender's client) and the local reading found no person's number or this one among several; otherwise the suggestion stays as without Claude, plus one reason that the additional reading found another number. Any line-deciding value (kind, year, owner) from Claude makes the suggestion low confidence. The identity check still applies when staff click. (2) **Stop a filing**: when the reply contradicts the local kind, year or owner, the document waits with `model_disagrees` ("הקריאה הנוספת לא התאימה לקריאה בשרת…") and both values in the suggestion's reasons; a kind only Claude found gives `model_kind`, an owner the local reading did not find at all gives `model_owner`, and a year or issuer only Claude found files nothing (the local result decides, for example `year_unknown`). The ID numbers Claude reads (up to 20, always including the reply's own person ID since `b7236bf`) are kept in `analysis.external.identifiers` and count **only against** a filing (`identity_conflict`, and `assign`/approval need an override reason); they never lift a local conflict or add candidates. Completeness and readable pages come from the local reading; printed box codes are kept as `source_code`, `target_code` is always empty. **Never worse off (since `cad654f`):** nothing in a reply, and no failure while merging it, leaves a document worse off than the local reading alone; a null kind on both sides stays `unrecognised`, and if the merge raises, the local outcome is restored with a note and `analysis.external.outcome = merge_failed` (the log line carries the exception type).
- **Self-test.** `python -m app.manage check-reader [--file PATH] [--channel CHANNEL]` sends the built-in synthetic sample (`app/samples/reader-check-106.pdf`) or a file through the gate and the adapter and prints PASS (exit 0), FAIL (1, with a plain reason) or NOT CONFIGURED (2); it never prints the key and masks ID numbers of a `--file`. Since `b7236bf`, when the API refuses the call, it also prints `API said: <type>: <message>` (one line, at most 300 characters, keys replaced by `[key]`; terminal only, never logged or stored), a 404 sentence (the model id was not found) and, on a timeout, a hint to run it once more.
- Never run against the real API; tests use a mock transport. Details: [DOCUMENT_ANALYSIS.md](DOCUMENT_ANALYSIS.md), "Reading with Claude".

### Forced sign-in steps

For a real staff user, `security.session_for` enforces, after the CSRF check: `must_change_password` allows only `GET /api/me`, `POST /api/auth/logout` and `POST /api/auth/staff/password`; then, with `TIK_REQUIRE_MFA=1` and no authenticator, additionally the authenticator setup and enable calls. Anything else answers `403 password_change_required` or `mfa_enrollment_required`. Password first. A bootstrap admin and users created or reset by an admin must change their password; `manage create-admin` does not force it (the operator typed the password). Lockout: five failures for one user name from one network address lock that address out of that account for 15 minutes (`423 locked`; other addresses are unaffected, so a stranger cannot lock staff out); 50 failures from all addresses lock the account itself; unknown and inactive names behave the same. An authenticator code is accepted once and never after a newer one. Details: [STAFF_ACCESS.md](STAFF_ACCESS.md).

### Connector retry rules

- **Email (IMAP)**: at most 20 messages per poll; `\Seen` only after the documents are committed; a message failing three times becomes a visible problem and stays unread; an oversize message is recorded and skipped; poll back-off interval × 2ⁿ⁻¹ up to one hour. An unreachable configured scanner aborts the message without counting toward the three strikes (it stays unread and is retried); a saved `.eml` answers `503 scanner_unavailable`. An attachment the scanner rejects is skipped with reason `malware`. [EMAIL_INTAKE.md](EMAIL_INTAKE.md).
- **WhatsApp**: the webhook stores one row per message (`awaiting_media`) and answers 200; the worker claims one row at a time with a 5-minute lease; retries after 30 s, 2 min, 10 min and 1 h, then `failed` after the fifth attempt; unsupported type, oversize, invalid file, scanner detection and media gone fail at once; a rejected token pauses all downloads for 15 minutes. Meta's media page gives a webhook media id a **7-day** download window. [WHATSAPP_INTAKE.md](WHATSAPP_INTAKE.md).
- **Problems** (failed or empty intakes of the last 14 days) carry a `reason` code and a Hebrew `reason_text`; staff clear one with `POST /api/intake/{id}/acknowledge`. The channel cards count, for email and WhatsApp alike: documents that arrived through the channel by any entry today and this week, the channel's documents still waiting (plus, for WhatsApp, files still to download), and open problems.

### Errors and logs

An outermost middleware (`main.ServerErrors`) turns any unexpected exception into `500 {"detail": {"code": "server_error", "message": <Hebrew>, "request_id": <8 hex>}}` and logs only `Request <id> failed (<ExceptionType>)`; nothing reaches uvicorn's traceback printer. The database engine is created with `hide_parameters=True`, so SQLAlchemy error messages carry no bound values. PostgreSQL's own error text (its DETAIL line) still quotes the failing row, which `hide_parameters` cannot remove, so tracebacks are written at DEBUG only in the test environment (`config.debug_tracebacks()`); the application never logs those messages elsewhere.

### Several lines of one kind from one issuer

A line is identified by `(case_id, kind, owner_identifier, issuer, occurrence)`. `assign` with `new_line: true` takes the next `occurrence`, and the label shows it from 2 on (`אישור בנק 867 (2)`): two accounts at one bank, or two employers with one name. Copying a case to a new year keeps every line and its occurrence.

### The judge, the run rows and the corrections (v0.3)

- `_apply` files only where the local-only rule would file **and** the verdict is `pass`. A reply that contradicts the local kind, year or owner holds (`model_disagrees`); with `TIK_JUDGE_ENFORCE=yes` the first failed deterministic check (`judge.HOLD_CODES`) holds a filing the local rule was about to make, or one into a line chosen at upload (`_judge_chosen_line`, W2), with a `judge_*` explanation code. A check with `ok: null` did not apply (no owner, no printed page count) and is not a failure anywhere (analytics, CSV, report).
- `owner_context` (W13): the analyzer's `employer` label context, plus `deductions_file` and `company`; the check fails, and holds as `judge_owner_context` under enforcement, only when the owner's number appears *exclusively* in such contexts (the strict form held 2 clean scans whose OCR lost the label). An unlabelled number (`unknown`) passes: W17, stopped only by the second reading. A reply listing the owner's number under a non-person category is a model disagreement (`owner_role`). Several stated tax years give `several_years`.
- `judge.reader_check`: in `verify` with enforcement on, for a document the gate allowed, a filing (automatic or into a line chosen at upload) needs `analysis.external.outcome == 'ok'`; otherwise the check `reader_available` fails with the outcome as detail and the hold is `reader_unavailable`. Enforcement off, `fallback` and gate-kept documents are unchanged.
- Unassign and move clear the upload choice (`hint_*` in `meta`, W8), so a re-reading does not file there again.
- `judge.seal` makes the recorded verdict `hold` whenever a check failed, even when enforcement was off and the document filed (`filed: true`, `judge_verdict: hold`). A document that waited for another reason with no failed check is `pass` ("the judge did not stop it"); the screen says so.
- `verify` is the default and the wet test's mode (verification 6, W1: in `fallback` a confidently misread document filed with no second look). Every run row has `local.sufficient`; `analytics.fallback_evidence` turns the `verify` calls made while sufficient into per-kind "only confirmed" against "caught a difference" (and staff corrections after a confirmation), shown on the page and in the report; `learning_report` writes per-kind counts below 3 as "<3" (`suppress_small_cells`, W9), `learning_report_exact` is for use on the server. `fallback` mode asks the reader only when `judge.sufficient` is false. The seeded demo IDs fail the check digit on purpose, so in the demo every seeded document still asks; use a client with a valid ID (000000018) to see `local_sufficient`.
- `RunRecorder` writes one row per attempt; the claim sweep writes one for an exhausted retry budget. Reader outcomes `paused` and `skipped_*` sent nothing and are not counted as calls (`pipeline.READER_NOT_SENT`).
- `corrections.record` freezes the system's proposal at the first staff action (`analysis.system_proposal`) so later moves compare with the system, not with the first person.

### Worker health

`python -m app.worker check` is the worker container's health check: healthy when the schema is at head and this host's heartbeat is newer than about 280 s (the OCR budget plus `TIK_CLAUDE_TIMEOUT_SECONDS` plus a margin); the job loop refreshes the heartbeat after each document. `/api/ready` uses the same limit (`health_max_age`, since `54fcfa4`) and reports it as `checks.worker.max_age_seconds`.

### Previews and readiness

`GET /api/documents/{id}/preview` renders the page in the same isolated child process as the analysis when `TIK_ANALYSIS_ISOLATION=process` (the staging default), with a 30 s limit (`504 preview_timeout`, `422 preview_failed`); the test environment renders inline. `/api/ready` also fails when the data directory has less than `TIK_MIN_FREE_MB` free (default 1024), and below that limit uploads are refused with `507 storage_full`. Nothing alerts by itself.

### Client and import limitations

Contacts and grants are administered from the client page; `enroll_contact` on a new client creates a contact without viewing rights. A phone on a client row is a hint, not a grant. The portal looks contacts up by phone only. The importer uses the active XLSX sheet, a small Hebrew alias set, keeps leading zeroes, previews name changes and absent rows and never deletes. `entity_type` is metadata on one Client row; spouse/partner/company relationships do not exist. `needs_capital` is not a finished workflow.

### Packet semantics (unchanged)

Preparation requires every current requirement to be `approved` or `not_required`, and no unresolved attached documents (`dismissed` counts as resolved). `mapping_version` is `UNVERIFIED-LIRAM-MAPPING`, the packet environment is `simulator`, target codes are refused. A simulated lost response creates `unknown_outcome`; read-back resolves the same operation. Verified historical operations do not validate a later-changed case.

## 7. UX rules to preserve

- Hebrew RTL, large clear actions, every status as icon plus words, colour only reinforcing. "Received" is never shown in the green used for "checked and approved".
- Three navigation entries: דואר נכנס, לקוחות, הגדרות וכלים. Technical tools live under settings; test tools only in `test`.
- Keep the customer flow to login, missing documents, upload and confirmation. Do not expose tax codes, confidence values or integration internals to customers.
- Office review shows the original beside values, with the reasons ("למה? …"). Multiple pages and previous years stay visible.
- Received, reviewed, posted, generated and filed are distinct. Never use a green “all good” for an upload that has not been saved.
- “Not applicable” from the customer requests a staff decision; it does not waive a requirement.
- The profit rule is **strictly greater than ₪70,000 annual profit**, not turnover or a statutory threshold. Staff choose relevant missing expense requests.
- All four employees see server-backed state; stale actions fail visibly. A successful single-user demo is not the concurrency acceptance test.
- Avoid in the main screens: חבילה, סימולטור, חילוץ, fixture, webhook.

## 8. Next work and acceptance

Start with [NEXT_STEPS.md](NEXT_STEPS.md). The v0.3 build is for the owner's wet test with real documents on his own server ([GO_LIVE.md](GO_LIVE.md) W1–W6, [MONITORING.md](MONITORING.md)); after it, the learning report drives the next deterministic rules. Otherwise the immediate milestone is a real staging installation with synthetic documents (image built, restore drill on the host), then the gates before real client documents listed there, then a measured trial with authorised samples.

Client acceptance must name the release, permitted dataset, tested workflows, measurements and known limitations. Measure critical identity/year/amount accuracy separately from automatic coverage. Include four employees and nontechnical clients on their actual devices. The prior suggested usability target was at least four of five test clients completing login/upload without coaching; agree the final target with the client.

After acceptance, use [the Hebrew Liram scope](LIRAM_CUSTOM_INTERFACE_SOW_HE.md) to agree bulk operations, target-code mappings, validation, read-back and report exports. Minimize repeated dashboard actions without bypassing professional approval.

## 9. Questions that need real owners

| Owner | Decision/input |
| --- | --- |
| Office | Whether one joint document (a joint bank 867) should be filed for both clients; whether the site is restricted to office addresses or a trial password during the trial; where backups are copied off the server and for how long they are kept; whether and how the office asks clients for missing documents beyond copying a message; who may write identity overrides and how they are reviewed; the portal visibility policy (who may see what, and whether an identity override should change it); which channels and documents go into staging; verified contacts and viewing grants; spouse/representative relationships; who approves; whether dismissal reasons may be visible to clients |
| Accountant | Catalog wording and hints; the analyzer rules on authorised real samples (106 layouts, pension 106, 806 vs 857, Bituach Leumi titles, combined insurance statements); which suggestions are safe; tax-year mappings; books-readiness criteria |
| Product/client | Definition and provenance of annual profit, license meaning, acceptance measurements, correction workflows |
| IT | The staging host and its location; DNS and TLS; restore targets and the drill; who reads certificate mail and logs; whether `/api/ready` stays public |
| Mail provider | A dedicated mailbox with IMAP and an app password; whether Microsoft 365 (OAuth) is needed |
| WhatsApp provider | A separate test number; token and app; allowed document classes; later office-number coexistence and rollback plan |
| Model provider | Whether to use an external reader at all; exact model, retention/region terms, permitted channels; measured quality |
| Liram | Supported operations, stable IDs, semantics, versions, licensing, fixed-price scope and acceptance evidence |

These decisions do not block independent code, synthetic tests or documentation. Do not invent their answers, send messages to the parties, or purchase services under the guise of completing a local build.

## 10. Provenance and delivery

The implementation was recovered from `Tik_CRM_Test_Implementation_v0_1_0.zip`, SHA-256 `47fa888f4f2164aa07e497b03af6f8312c1ea0736882b94b550fee5094da430a`, 179,562 bytes. All original file hashes were checked before repository preparation. Its original local commit was `eafd9b14402866ae11c0ef15cc9616c5fb9893de`; that hash is provenance, not a promise that its Git object is present in this repository.

The original manifest is retained under `docs/releases/`. Repository preparation added this handoff, diagrams, runbook, backlog and agent entry instructions, and adapted the README. Release 0.2.0 was built in parallel work packages (foundation, analysis, deployment, email, WhatsApp, staff access, UI) on branch `deploy-readiness`, then integrated; the package boundaries no longer apply. The public source contains synthetic fixtures only. It does not include original customer spreadsheets, office data, private account links, API keys or a runtime database.
