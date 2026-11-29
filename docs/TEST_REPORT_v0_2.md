# Test evidence — release 0.2.0

29 November 2026. Scope: the independent application with synthetic clients and documents, in the `test` environment and in a `staging` rehearsal without containers. No office database, customer mailbox, WhatsApp number, SMS or SMTP service, Claude account, ClamAV daemon or Liram installation was connected. The 0.1.0 record is [TEST_REPORT.md](TEST_REPORT.md); it is kept unchanged as history.

Every claim below names the test, the rehearsal step or the report it comes from. "Not run" means not run.

## 1. Environment

| Item | Value |
| --- | --- |
| Machine | Linux container, 2 vCPU |
| Python | 3.12, virtualenv with `requirements.txt` and `requirements-dev.txt` |
| OCR | tesseract 5.3.4 with `heb`, `eng` and `osd` data (so the OCR tests ran for real, not skipped) |
| PostgreSQL | 16.2 from the `pgserver` 0.1.4 wheel. PostgreSQL 17, which the staging stack and CI use, was not available |
| Node | 22 (frontend typecheck and build) |
| Docker | CLI only, no daemon: no image was built and no container started |
| Browser | headless Chrome driven by playwright-core (UI walkthrough) |

## 2. Automated checks

Commands, run from the repository root:

```bash
.venv/bin/python -m pytest -q
TIK_TEST_POSTGRES=1 .venv/bin/python -m pytest -q
npm ci && npm run typecheck && npm run build
```

| Run | Code | Result |
| --- | --- | --- |
| SQLite, by the integrator | `d9ada0f` (backend final) | **824 passed, 6 skipped**, 2 warnings, 149 s |
| PostgreSQL 16.2, by the integrator | `d9ada0f` | **828 passed, 2 skipped**, 3 warnings, 312 s |
| SQLite, re-run by the documentation pass | `c8931b3` (after the UI merge) | **824 passed, 6 skipped**, 2 warnings, 153 s |
| PostgreSQL 16.2, re-run by the documentation pass | `c8931b3` | **828 passed, 2 skipped**, 3 warnings, 283 s |
| `npm run typecheck`, `npm run build`, by the documentation pass | `c8931b3` | passed; the rebuilt `dist/` was byte-identical to the committed one (`git status` clean) |

The UI merge `c8931b3` changed only `frontend/`, `dist/`, `package*.json`, `scripts/build.mjs`, `tsconfig.json`, `.gitignore` and `docs/USER_GUIDE_HE.md`, so the backend results above apply to it.

**Skips.** On SQLite, the six PostgreSQL-only tests in `tests/test_backup_postgres.py`. On PostgreSQL, the two SQLite file-copy tests in `tests/test_backup.py`. OCR tests skip with a reason when tesseract is missing; here they ran.

**Warnings.** Starlette's httpx `TestClient` deprecation and a pypdf helper used to build an active-content test PDF (`add_js`); on PostgreSQL one more, `RuntimeDirWarning` from `platformdirs` (no `XDG_RUNTIME_DIR` in the container). None affects a result.

**Baseline.** The 49 tests of 0.1.0 (`tests/test_system.py` 47, `tests/test_backup.py` 2) are unmodified: `git diff 3fb82a2 -- tests/test_system.py tests/test_backup.py` is empty, and `tests/test_auth_admin_tools.py::test_baseline_tests_are_untouched` checks it.

### What the 830 tests cover

| Area | Files (tests) | What they exercise |
| --- | --- | --- |
| 0.1.0 baseline | `test_system.py` (47), `test_backup.py` (2) | As in [TEST_REPORT.md](TEST_REPORT.md), now on both databases |
| Settings, app, worker | `test_foundation_config.py` (12), `test_foundation_app.py` (15), `test_foundation_worker.py` (8), `test_deploy_settings.py` (9) | Staging refuses missing settings; `production` refused; `test` refuses a public `https://` address; blank values count as unset; `.env.staging.example` lists exactly the settings the app reads; routes per environment; worker steps, heartbeat and logging by exception type; the image copies what the runtime needs |
| Migrations | `test_migrations.py` (7) | `0001` equals the 0.1.0 schema; a populated 0.1.0 database (made by the old `create_all`) is stamped and upgraded to `0004` with correct backfills and defaults; models and migrations agree; downgrade and re-upgrade; on SQLite and PostgreSQL |
| Intake pipeline and filing | `test_intake_pipeline.py` (70), `test_intake_malware.py` (9), `test_triage_api.py` (30), `test_triage_followup.py` (13) | Ingest fields, the scope table, owner resolution, the restricted rule, automatic filing conditions, every suggestion action, the gate's four rules, assign/unassign/dismiss/restore/reanalyze with version checks, history, malware scan before parsing, connection-card counts |
| Clients and contacts | `test_clients_api.py` (17), `test_clients_requests.py` (5) | Client list and detail, editing with versions, new cases, contacts and grants, a client's "I don't have it" request and its resolution |
| Local analyzer | `test_analysis_*.py` (207 in six files) | Hebrew order, facts, kind rules, hostile files, OCR, and every sample in `fixtures/he/` against `expected.json` |
| Email | `test_email_parse.py` (53), `test_email_ingest.py` (31), `test_email_poll.py` (29) | MIME parsing and hostile messages, ingest and idempotency, the `.eml` endpoint, IMAP polling against a simulated `imaplib.IMAP4_SSL` |
| WhatsApp | `test_whatsapp_webhook.py` (35), `test_whatsapp_fetch.py` (44) | Handshake, signatures, every message type, media download over `httpx.MockTransport` with retries, host rules, token pause, concurrency |
| Staff access | `test_auth_*.py` (113 in five files) | Password hashing and policy, RFC 6238/4226 vectors, lockout, throttling, sessions, forced steps, user administration, CLI, bootstrap, SMTP delivery against a fake server |
| Malware and backup | `test_malware.py` (9), `test_backup_postgres.py` (6) | clamd protocol against a fake daemon; PostgreSQL backup and restore, refusal to overwrite, tamper detection |
| End to end | `test_e2e_upload.py` (24), `test_e2e_channels.py` (7), `test_e2e_gate.py` (9), `test_e2e_staging.py` (3) | Section 3 below |
| Security fixes | `test_integration_security.py` (16) | Section 6 below |

## 3. What the end-to-end tests prove, against spec §13

These tests use the real analysis engine (not hand-built results) on the synthetic samples in `fixtures/he/` and `fixtures/email/`.

| Spec §13 item | Proof |
| --- | --- |
| 1. The test environment's baseline passes | `tests/test_system.py`, unchanged, on both databases |
| 2. Staging refuses to start without its settings, has no `/api/test/*`, never returns a sign-in code, needs a real staff sign-in | `test_e2e_staging.py::test_staging_end_to_end` checks every response body and header for the emailed code, 404 for test routes and API docs, 401 before sign-in, the `Secure` cookie, then an upload processed by the worker with analysis in a child process; `::test_staging_refuses_to_start_without_its_settings`; `::test_test_employee_sessions_and_test_behaviour_are_unreachable_in_staging`. Also the rehearsal in section 4 |
| 3. A Hebrew 106 added as email, WhatsApp or paper is recognised (client, form, year) and filed as received, with reasons | `test_e2e_upload.py::test_hebrew_106_is_found_and_filed_for_review[paper/email/whatsapp]`: document `review`, requirement `received` (never `approved`), `assigned_by=auto`, kind and year evidence, identifier, `owner_basis`. Also `::test_hebrew_106_stored_in_visual_order_is_filed`. The test first adds the employer's 106 requirement, as an office would (see the issuer rule in [AGENT_HANDOFF.md](AGENT_HANDOFF.md) §6) |
| 4. Unresolved documents get a suggestion; one action files them; nothing is filed to a client the document does not name | `test_e2e_upload.py`: unknown ID → `new_client`, then one `assign`; two known IDs → `choose_client`; unrecognised → no suggestion; no requirement → `add_requirement`; no case for the year → `open_case`; same kind from another issuer says so; a valid number without an ID label never suggests `new_client`; `::test_no_sample_is_ever_filed_to_a_client_it_does_not_name[3 channels]` (every non-OCR sample, with a misleading staff hint and sender). `test_e2e_channels.py::test_a_mail_from_an_authorised_contact_files_only_what_the_document_names` (forged From) |
| 5. A saved `.eml` and a mocked IMAP mailbox deliver into the same inbox; a WhatsApp event plus mocked media does too; failures are visible | `test_e2e_channels.py::test_saved_eml_and_imap_mailbox_deliver_into_the_same_inbox`, `::test_email_failures_are_visible`, `::test_whatsapp_authorised_provident_is_filed_106_restricted_stranger_suggestion`, `::test_whatsapp_download_failures_are_visible`, `::test_an_unavailable_scanner_keeps_the_message_for_later`, `::test_an_attachment_the_scanner_rejects_is_reported_as_skipped` |
| Scans through OCR | `test_e2e_upload.py::test_scans_are_read_through_ocr[5 files]`, `::test_a_scanned_provident_certificate_is_filed`, `::test_a_photo_missing_its_second_page_waits_for_staff`; `::test_without_tesseract_scans_are_kept_with_a_reason` simulates a machine without tesseract |
| 6. No document bytes reach an external provider unless the gate allowed it first | `test_e2e_gate.py`: deliveries over portal, paper, manual email, manual WhatsApp, saved `.eml`, IMAP and the WhatsApp connector with a recording external reader; the exact allowed set; every call preceded by an allowing route decision for the same file; `external_called` in the audit; ID cards on every channel; five closed-gate variants; a channel subset; the real `ClaudeExtractor` over `httpx.MockTransport` sends exactly one request, for the allowed document |
| 7. Both databases; a populated 0.1.0 database upgrades | The two full runs in section 2; `test_migrations.py` on both dialects through `0004` |
| 8. UI typecheck, build, browser walkthrough | Section 5 |
| 9. Documentation | This pass; see `docs/` |

## 4. Staging rehearsal (no containers)

Run by the integrator on 29 November 2026 on ports 8161 and 8162, synthetic data only, everything stopped afterwards. It executes the commands the container entrypoint runs, directly on the machine. Steps and output (from the integration report):

1. PostgreSQL 16.2 (pgserver) with two empty databases, `tik` and `tik_restore`.
2. Environment: `TIK_ENV=staging`, a PostgreSQL `DATABASE_URL`, a 42-character `TIK_SECRET_KEY`, `TIK_PUBLIC_URL=http://localhost:8161`, `TIK_DATA_DIR`, `TIK_WORKERS=0`, `TIK_SEED=1` (synthetic demo clients).
3. `python -m app.manage migrate` printed `Database schema at revision 0004 (head 0004)`. `create-admin --username admin.one` with the password on stdin printed `Admin "admin.one" created.`; `list-users` showed it.
4. `uvicorn app.main:app --port 8161 --proxy-headers`. `/api/ready` answered **503** (worker not running). After `python -m app.worker` started, it answered **200** within 2 s.
5. Sign-in with curl: wrong password `401 {code: invalid}`; right password 200 with `Set-Cookie … HttpOnly; SameSite=strict; Secure` and HSTS; `/api/me` showed the admin.
6. After adding Maya's employer 106 requirement, six `fixtures/he/` files were uploaded over HTTP (email, paper, paper, WhatsApp, paper, email). Within about 12 s the worker had processed them: `106-maya-2025.pdf` and `provident-dana-2025.pdf` filed automatically (`review`); `provident-dana-2025-scan.pdf` → `assign` (read by OCR; the slot was already taken by the text PDF), `106-unknown-person-2025.pdf` → `new_client`, the joint 867 → `choose_client`, `irrelevant-flyer.pdf` → no suggestion.
7. 404 for `POST /api/test/staff-login`, `/api/test/process-jobs`, `/api/test/whatsapp`, `GET /api/test/fixtures`, `/docs`, `/redoc`, `/openapi.json`. `/api/config` showed `test_login: false`, `portal_enabled: false`; `request-code` answered `404 portal_disabled` (no SMTP).
8. `scripts/backup.py --pg-bin <pgserver bin> backup` printed `backup verified: database + 6 original files (revision 0004)`; the tar file is mode 600.
9. Restore into the empty `tik_restore` and a new data directory printed `restore verified`. A second restore into the now non-empty database was refused (exit 1).
10. The app on port 8162 against the restored copy: the old session gave 401 (sessions are not restored); a fresh sign-in worked; inbox counts were identical (`todo 4, review 2`); the downloaded original's SHA-256 matched the stored one.
11. Both servers and PostgreSQL stopped; the worker logged `Worker stopped` on SIGTERM. No traceback, password or secret in the web or worker logs.

Also checked by the integrator, without Docker: `sh -n deploy/entrypoint.sh`; `docker compose config -q` for `compose.yaml`, `compose.staging.yaml` and `compose.staging.yaml --profile clamav`. `shellcheck` was run by the deployment package (0.11.0, clean), not by the integrator.

The documentation pass repeated steps 1–9 with three uploads (see [RUNBOOK.md](RUNBOOK.md) §3 for the results), and separately ran the test-environment quick start (`python3 scripts/start_test.py --port 8181` from a fresh checkout): it installed the pinned packages, `/api/ready` reported revision `0004` and a live worker, and four `fixtures/he/` files uploaded as email gave a filed provident scan (OCR), `new_client`, `add_requirement` (the Hebrew 106 against the seeded `EMPLOYER-A` requirement) and an unrecognised flyer.

## 5. Browser walkthrough

From the UI package's report; headless Chrome against the real backend, screenshots kept outside the repository (`b01-signin-staging` … `b16`).

**Test environment** (port 8121, fresh data): signed in as test employees; added `fixtures/he/` documents through **הוספת מסמכים** as email with a sender (Maya's 106, the unknown ID, the flyer, and Dana's scanned provident certificate, which was read by OCR and filed), as WhatsApp (Maya's 867 and the scanned 106 photo with its "2 pages / 1 page" note) and as paper (the joint 867 showing "choose a client", the ambiguous car insurance, the pension and the reserve-duty certificate); watched each go from saved to being read to its result; filed one with **הוספה לרשימת החומרים ושיוך**; opened the panels for an unknown ID, "choose a client", WhatsApp and an unrecognised document; dismissed a document, undid it from the toast, dismissed it again and restored it from **טופלו**; approved a filed document; uploaded `fixtures/email/several-with-unsupported.eml` (two attachments saved, one Word file skipped with the server's Hebrew reason); added the year 2026, a contact and edited details on Maya's page; answered Dana's client request; opened every settings screen; in the portal at 390 px, Dana sent "אין לי את המסמך" and the trace showed on both sides.

**Staging** (port 8122, SQLite with `TIK_ALLOW_SQLITE=1`, admin from `create-admin`): the slim **סביבת ניסיון** strip; no client tab, no test sign-in, no test tools; `/api/test/staff-login` 404; a wrong password gave the generic message; real sign-in; a client and two documents created, one filed automatically; a user created; the authenticator set up by scanning the QR, with the code computed by the walk script, and sign-in with the code; the new user was sent to the forced password screen, changed it, and then saw settings without the users screen; portal off at 390 px.

Not covered: real phones, keyboard-only and screen-reader use, a real authenticator app, the server's Hebrew `notes` field (the UI translates the analyzer's warnings itself, in `frontend/src/lib/warnings.ts`).

## 6. Security read-through

The integrator checked every route's caller (public, any session, client with grant, staff, admin, test-only), CSRF on every mutating route (`test_every_mutating_route_needs_the_csrf_token`, and statically `test_every_mutating_handler_goes_through_the_session_check`) and client-visible fields (`test_client_sessions_never_see_staff_only_fields`). The route table is in [RUNBOOK.md](RUNBOOK.md) §6. Findings, all fixed with a test:

| # | Finding | Fix | Test |
| --- | --- | --- | --- |
| S1 | The size limit read only `Content-Length`; a chunked upload was spooled without limit, and the webhook had no limit | Middleware counts the streamed body and answers 413; the webhook accepts at most 1 MiB | `test_a_chunked_upload_without_a_length_is_stopped_at_the_limit`, `test_the_webhook_accepts_only_small_bodies` |
| S2 | Portal codes were limited per phone only | Also 30 requests and 30 wrong codes per address per 15 minutes | `test_portal_code_requests_are_limited_per_address`, `test_portal_code_guesses_are_limited_per_address` |
| S3 | File names kept control and bidi-override characters on the WhatsApp and manual paths | `pipeline.safe_filename` on every channel | `test_file_names_are_made_safe_on_every_channel` |
| S4 | `TIK_ENV` defaults to `test`; a deployment started by hand could expose the test routes | `test` refuses a public `https://` `TIK_PUBLIC_URL`; the entrypoint refuses an unset `TIK_ENV` | `test_the_test_environment_refuses_a_public_https_address` |
| S5 | An older authenticator code was accepted after a newer one | Migration `0004`: `staff_users.totp_last_step`, compare-and-set | `test_an_older_code_is_refused_after_a_newer_one` |
| S6 | An unreachable scanner made email attachments disappear | The message is kept and retried | `test_e2e_channels.py::test_an_unavailable_scanner_keeps_the_message_for_later` |
| S7 | The malware scan ran after our parsers had read the bytes | Scan first, on every channel | `tests/test_intake_malware.py` |
| S8 | `httpx` logged media URLs at INFO | `httpx`/`httpcore` loggers at WARNING | `test_httpx_request_lines_are_not_logged` |

Accepted and not fixed: no rate limit on the webhook itself (unsigned requests are refused after a constant-time check over at most 1 MiB, without a database write); `/api/ready` is public (booleans, schema revision, worker age, queue depth); the page preview renders in the web process, not the isolated child; a staff dismissal reason is visible to the client in the portal for documents in the client's own case; staff sign-in and portal code endpoints rely on `SameSite=Strict`, the `Sec-Fetch-Site` check and JSON content type instead of a CSRF token.

## 7. Explicitly unproven

- **Containers.** No image was built or run: not the entrypoint inside the image, tini, the read-only root filesystem, dropped capabilities, the networks, the `compose.yaml` port, or the Debian package names (`tesseract-ocr-heb`, `tesseract-ocr-osd`, `postgresql-client-17`). Caddy was not run (certificates, headers, log filtering). CI defines the image builds but has not been seen running here.
- **PostgreSQL 17.** Only 16.2 was tested.
- **Real mail.** No real IMAP server or mailbox, no real client mail (Outlook, Apple Mail, phone apps, scanners), no TLS validation against a real server, no real SMTP for portal codes.
- **Real WhatsApp.** No Meta app, number or token: not the real handshake, signature behind a proxy, Graph lookup, media host, status codes, the 7-day media window, or volume.
- **Claude.** No Anthropic call; the adapter ran over a mock transport only. Its accuracy, latency and data handling are unknown.
- **ClamAV.** Only a fake clamd and monkeypatched scans.
- **Real documents.** The analyzer's 23/23 on `fixtures/he/` proves code paths on invented, clean layouts. It says nothing about real payroll printouts, bank statements, phone photos or ID cards ([DOCUMENT_ANALYSIS.md](DOCUMENT_ANALYSIS.md) lists the likely failures).
- **People and devices.** No test with the four employees or with clients on their own phones; no accessibility audit; no real authenticator app.
- **Load and time.** No sustained load, long-running worker, large mailbox or provider rate limits.
- **Restore on the real host.** The restore drill ran on the build machine, not on a staging server.
- **Accounting.** No posting, tax calculation, official report, submission or payment. The Liram part is a simulator.
