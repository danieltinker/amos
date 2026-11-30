# Test evidence — release 0.2.0

30 November 2026, final code commit `820e6f4`; later commits on the branch change documents only (the release plus five fix rounds and the UI rounds after three independent verifications, section 8; the rebuilt Claude reader, the go-live kit and the first CI runs, section 9; the fourth verification and its fixes, section 10; the fifth verification, its fixes and its re-check, and the last reader commit `b7236bf`, section 11). Scope: the independent application with synthetic clients and documents, in the `test` environment and in a `staging` rehearsal without containers. No office database, customer mailbox, WhatsApp number, SMS or SMTP service, Claude account, ClamAV daemon or Liram installation was connected. The 0.1.0 record is [TEST_REPORT.md](TEST_REPORT.md); it is kept unchanged as history.

Every claim below names the test, the rehearsal step or the report it comes from. "Not run" means not run.

## 1. Environment

| Item | Value |
| --- | --- |
| Machine | Linux container, 2 vCPU |
| Python | 3.12, virtualenv with `requirements.txt` and `requirements-dev.txt` |
| OCR | tesseract 5.3.4 with `heb`, `eng` and `osd` data (so the OCR tests ran for real, not skipped) |
| PostgreSQL | 16.2 from the `pgserver` 0.1.4 wheel locally; PostgreSQL 17 only in CI (section 9) |
| Node | 22 (frontend typecheck and build) |
| Docker | CLI only, no daemon here; images were built and the stack run only in CI (section 9) |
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
| SQLite, by the integrator after fix round 1 | `8dc6f80` | 848 passed, 6 skipped |
| PostgreSQL 16.2, by the integrator after fix round 1 | `8dc6f80` | 852 passed, 2 skipped |
| SQLite, by the integrator after fix round 2 | `cc4fb7c` | 897 passed, 7 skipped |
| PostgreSQL 16.2, by the integrator after fix round 2 | `cc4fb7c` | 902 passed, 2 skipped |
| SQLite, documentation pass | `cc4fb7c` | 897 passed, 7 skipped, 3 warnings, 179 s |
| PostgreSQL 16.2, documentation pass | `cc4fb7c` | 902 passed, 2 skipped, 4 warnings, 326 s |
| SQLite, by the integrator after fix round 3 | after `a0670c5` | 905 passed, 7 skipped |
| PostgreSQL 16.2, by the integrator after fix round 3 | after `a0670c5` | 910 passed, 2 skipped |
| SQLite, by the integrator after fix round 4 and its follow-up | `2c01d0c` | 929 passed, 7 skipped |
| PostgreSQL 16.2, by the integrator after fix round 4 and its follow-up | `2c01d0c` | 934 passed, 2 skipped |
| SQLite, documentation pass | `2c01d0c` | 929 passed, 7 skipped, 3 warnings, 187 s |
| PostgreSQL 16.2, documentation pass | `2c01d0c` | 934 passed, 2 skipped, 4 warnings, 349 s |
| SQLite, by the integrator after fix round 5 | `4dd2e0f` | 939 passed, 7 skipped |
| PostgreSQL 16.2, by the integrator after fix round 5 | `4dd2e0f` | 944 passed, 2 skipped |
| SQLite, documentation pass | `4dd2e0f` | 939 passed, 7 skipped, 3 warnings, 200 s |
| PostgreSQL 16.2, documentation pass | `4dd2e0f` | 944 passed, 2 skipped, 4 warnings, 376 s |
| SQLite, CI run 46328935088 | `660588a` | 1045 passed, 7 skipped |
| PostgreSQL 17, CI run 46328935088 | `660588a` | 1049 passed, 3 skipped |
| SQLite, documentation pass | `660588a` | 1045 passed, 7 skipped, 3 warnings, 211 s |
| PostgreSQL 16.2, documentation pass | `660588a` | 1050 passed, 2 skipped, 4 warnings, 368 s |
| SQLite, coordinator's run | `e8695bd` | 1055 passed, 7 skipped, 189 s |
| PostgreSQL 16.2 (pgserver), coordinator's run | `e8695bd` | 1060 passed, 2 skipped, 404 s |
| CI runs 46334697593 (push) and 46334701523 (pull request) | `e8695bd` | all five jobs green |
| SQLite, coordinator's run | `323a4f6` | 1099 passed, 7 skipped, 221 s |
| PostgreSQL 16.2 (pgserver), coordinator's run | `323a4f6` | 1104 passed, 2 skipped, 452 s |
| CI runs 46338659100 (push) and 46338664763 (pull request) | `98cbc90` | all five jobs green |
| **SQLite, final** | `820e6f4` | **1106 passed, 7 skipped**, 241 s (coordinator's run) |
| **PostgreSQL 16.2 (pgserver), final** | `820e6f4` | **1111 passed, 2 skipped**, 396 s (coordinator's run) |
| `npm run typecheck`, `npm run build`, by the documentation pass | `c8931b3` | passed; the rebuilt `dist/` was byte-identical to the committed one (`git status` clean) |

The rows for `c8931b3` are the release as first integrated; the two bold rows are the state to rely on. The UI merge `c8931b3` changed only `frontend/`, `dist/`, `package*.json`, `scripts/build.mjs`, `tsconfig.json`, `.gitignore` and `docs/USER_GUIDE_HE.md`, so the backend results above apply to it.

**Skips.** On SQLite, the six PostgreSQL-only tests in `tests/test_backup_postgres.py` and, since fix round 2, the PostgreSQL-only streamed-restore test in `tests/test_integration_round2.py`. On PostgreSQL, the two SQLite file-copy tests in `tests/test_backup.py`. OCR tests skip with a reason when tesseract is missing; here they ran.

**Warnings.** Starlette's httpx `TestClient` deprecation and a pypdf helper used to build an active-content test PDF (`add_js`); on PostgreSQL one more, `RuntimeDirWarning` from `platformdirs` (no `XDG_RUNTIME_DIR` in the container). Since fix round 2, one more on both databases: `PytestReturnNotNoneWarning` because `test_integration_round2.py::test_v3_taken_line_is_reported_not_offered_as_assign` returns a value (it still asserts; the return value is ignored). None affects a result.

**Baseline.** The 49 tests of 0.1.0 (`tests/test_system.py` 47, `tests/test_backup.py` 2) are unmodified: `git diff 3fb82a2 -- tests/test_system.py tests/test_backup.py` is empty, and `tests/test_auth_admin_tools.py::test_baseline_tests_are_untouched` checks it.

### What the 1113 tests cover (at `820e6f4`)

| Area | Files (tests) | What they exercise |
| --- | --- | --- |
| 0.1.0 baseline | `test_system.py` (47), `test_backup.py` (2) | As in [TEST_REPORT.md](TEST_REPORT.md), now on both databases |
| Settings, app, worker | `test_foundation_config.py` (12), `test_foundation_app.py` (15), `test_foundation_worker.py` (8), `test_deploy_settings.py` (9) | Staging refuses missing settings; `production` refused; `test` refuses a public `https://` address; blank values count as unset; `.env.staging.example` lists exactly the settings the app reads; routes per environment; worker steps, heartbeat and logging by exception type; the image copies what the runtime needs |
| Migrations | `test_migrations.py` (7) | `0001` equals the 0.1.0 schema; a populated 0.1.0 database (made by the old `create_all`) is stamped and upgraded to `0004` with correct backfills and defaults; models and migrations agree; downgrade and re-upgrade; on SQLite and PostgreSQL |
| Intake pipeline and filing | `test_intake_pipeline.py` (76), `test_intake_malware.py` (9), `test_triage_api.py` (30), `test_triage_followup.py` (13) | Ingest fields, the scope table, owner resolution, the restricted rule, automatic filing conditions, every suggestion action, the gate's four rules, assign/unassign/dismiss/restore/reanalyze with version checks, history, malware scan before parsing, connection-card counts |
| Clients and contacts | `test_clients_api.py` (17), `test_clients_requests.py` (5) | Client list and detail, editing with versions, new cases, contacts and grants, a client's "I don't have it" request and its resolution |
| Local analyzer | `test_analysis_*.py` (208 in six files) | Hebrew order, facts, kind rules, hostile files, OCR, and every sample in `fixtures/he/` (24) against `expected.json` |
| Email | `test_email_parse.py` (53), `test_email_ingest.py` (31), `test_email_poll.py` (29) | MIME parsing and hostile messages, ingest and idempotency, the `.eml` endpoint, IMAP polling against a simulated `imaplib.IMAP4_SSL` |
| WhatsApp | `test_whatsapp_webhook.py` (35), `test_whatsapp_fetch.py` (44) | Handshake, signatures, every message type, media download over `httpx.MockTransport` with retries, host rules, token pause, concurrency |
| Staff access | `test_auth_*.py` (115 in five files) | Password hashing and policy, RFC 6238/4226 vectors, lockout per account and address, throttling, sessions, forced steps, user administration, CLI, bootstrap, SMTP delivery against a fake server |
| Malware and backup | `test_malware.py` (9), `test_backup_postgres.py` (6) | clamd protocol against a fake daemon; PostgreSQL backup and restore, refusal to overwrite, tamper detection |
| End to end | `test_e2e_upload.py` (24), `test_e2e_channels.py` (7), `test_e2e_gate.py` (11), `test_e2e_staging.py` (3) | Section 3 below |
| Security fixes | `test_integration_security.py` (16) | Section 6 below |
| Fix rounds | `test_integration_fixround.py` (16), `test_integration_round2.py` (47), `test_integration_round3.py` (8), `test_integration_round4.py` (24), `test_integration_round5.py` (10) | Section 8 below |
| Go-live preparation | `test_claude_reader.py` (125), `test_analysis_isolation.py` (24), `test_make_env.py` (16), `test_worker_health.py` (7) | Section 9 below |

## 3. What the end-to-end tests prove, against spec §13

These tests use the real analysis engine (not hand-built results) on the synthetic samples in `fixtures/he/` and `fixtures/email/`.

| Spec §13 item | Proof |
| --- | --- |
| 1. The test environment's baseline passes | `tests/test_system.py`, unchanged, on both databases |
| 2. Staging refuses to start without its settings, has no `/api/test/*`, never returns a sign-in code, needs a real staff sign-in | `test_e2e_staging.py::test_staging_end_to_end` checks every response body and header for the emailed code, 404 for test routes and API docs, 401 before sign-in, the `Secure` cookie, then an upload processed by the worker with analysis in a child process; `::test_staging_refuses_to_start_without_its_settings`; `::test_test_employee_sessions_and_test_behaviour_are_unreachable_in_staging`. Also the rehearsal in section 4 |
| 3. A Hebrew 106 added as email, WhatsApp or paper is recognised (client, form, year) and filed as received, with reasons | `test_e2e_upload.py::test_hebrew_106_is_found_and_filed_for_review[paper/email/whatsapp]`: document `review`, requirement `received` (never `approved`), `assigned_by=auto`, kind and year evidence, identifier, `owner_basis`. Also `::test_hebrew_106_stored_in_visual_order_is_filed`. The test first adds the employer's 106 requirement, as an office would (see the issuer rule in [AGENT_HANDOFF.md](AGENT_HANDOFF.md) §6). Since fix round 2, `test_integration_round2.py::test_seeded_demo_files_the_employer_a_106_automatically` also files the new sample `106-maya-2025-employer-a.pdf` automatically against the unchanged seeded line |
| 4. Unresolved documents get a suggestion; one action files them; nothing is filed to a client the document does not name | `test_e2e_upload.py`: unknown ID → `new_client`, then one `assign`; two known IDs → `choose_client`; unrecognised → no suggestion; no requirement → `add_requirement`; no case for the year → `open_case`; same kind from another issuer says so; a valid number without an ID label never suggests `new_client`; `::test_no_sample_is_ever_filed_to_a_client_it_does_not_name[3 channels]` (every non-OCR sample, with a misleading staff hint and sender). `test_e2e_channels.py::test_a_mail_from_an_authorised_contact_files_only_what_the_document_names` (forged From) |
| 5. A saved `.eml` and a mocked IMAP mailbox deliver into the same inbox; a WhatsApp event plus mocked media does too; failures are visible | `test_e2e_channels.py::test_saved_eml_and_imap_mailbox_deliver_into_the_same_inbox`, `::test_email_failures_are_visible`, `::test_whatsapp_authorised_provident_is_filed_106_restricted_stranger_suggestion`, `::test_whatsapp_download_failures_are_visible`, `::test_an_unavailable_scanner_keeps_the_message_for_later`, `::test_an_attachment_the_scanner_rejects_is_reported_as_skipped` |
| Scans through OCR | `test_e2e_upload.py::test_scans_are_read_through_ocr[5 files]`, `::test_a_scanned_provident_certificate_is_filed`, `::test_a_photo_missing_its_second_page_waits_for_staff`; `::test_without_tesseract_scans_are_kept_with_a_reason` simulates a machine without tesseract |
| 6. No document bytes reach an external provider unless the gate allowed it first | `test_e2e_gate.py` (plus `::test_unclassified_documents_stay_local_by_default` and `::test_unclassified_documents_go_out_only_when_the_owner_opts_in` since fix round 1): deliveries over portal, paper, manual email, manual WhatsApp, saved `.eml`, IMAP and the WhatsApp connector with a recording external reader; the exact allowed set; every call preceded by an allowing route decision for the same file; `external_called` in the audit; ID cards on every channel; five closed-gate variants; a channel subset; the real `ClaudeExtractor` over `httpx.MockTransport` sends exactly one request, for the allowed document |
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

**Rehearsal on `cc4fb7c`** (documentation pass, port 8184, pgserver PostgreSQL 16.2, synthetic data, everything stopped afterwards): `manage migrate` printed revision `0005 (head 0005)`; `/api/ready` 503 without the worker, then 200 with `checks.disk = {ok: true, free_mb, min_mb: 1024}`; one HSTS value, `max-age=31536000`; 404 for the test routes and API docs. Uploads as paper: `106-maya-2025-employer-a.pdf` was filed automatically to Maya's seeded line with `filed_reasons` (ID, form, tax year, issuer); `106-maya-2025.pdf` waited with `explanation_code: other_issuer`, and a plain `assign` answered `409 choose_requirement` listing the seeded line; the unknown ID waited with `owner_unknown` / `new_client`; the same `employer-a` file sent again was a duplicate with `duplicate_of`. A streamed backup (`backup.py backup - --work-dir …`) printed `backup verified: database + 3 original files (revision 0005)` and restored with `restore verified`. Logs had no traceback, password or secret.

**Defect found in that rehearsal, fixed in fix round 3:** approving the automatically filed `106-maya-2025-employer-a.pdf` was refused (`409 השיוך סותר את המסמך`) until an `override_reason` was sent, because approval compared the issuer exactly while filing used the issuer-in-text rule. Round 3 made approval use the same rule (`tests/test_integration_round3.py`). Checked again by the documentation pass on `2c01d0c` in the test environment (port 8185, fresh data): the sample was filed automatically to `demo-maya-2025-106` and approved with no reason (200). No full staging rehearsal was repeated on `2c01d0c`.

## 5. Browser walkthrough

From the UI package's report; headless Chrome against the real backend, screenshots kept outside the repository (`b01-signin-staging` … `b16`).

**Test environment** (port 8121, fresh data): signed in as test employees; added `fixtures/he/` documents through **הוספת מסמכים** as email with a sender (Maya's 106, the unknown ID, the flyer, and Dana's scanned provident certificate, which was read by OCR and filed), as WhatsApp (Maya's 867 and the scanned 106 photo with its "2 pages / 1 page" note) and as paper (the joint 867 showing "choose a client", the ambiguous car insurance, the pension and the reserve-duty certificate); watched each go from saved to being read to its result; filed one with **הוספה לרשימת החומרים ושיוך**; opened the panels for an unknown ID, "choose a client", WhatsApp and an unrecognised document; dismissed a document, undid it from the toast, dismissed it again and restored it from **טופלו**; approved a filed document; uploaded `fixtures/email/several-with-unsupported.eml` (two attachments saved, one Word file skipped with the server's Hebrew reason); added the year 2026, a contact and edited details on Maya's page; answered Dana's client request; opened every settings screen; in the portal at 390 px, Dana sent "אין לי את המסמך" and the trace showed on both sides.

**Staging** (port 8122, SQLite with `TIK_ALLOW_SQLITE=1`, admin from `create-admin`): the slim **סביבת ניסיון** strip; no client tab, no test sign-in, no test tools; `/api/test/staff-login` 404; a wrong password gave the generic message; real sign-in; a client and two documents created, one filed automatically; a user created; the authenticator set up by scanning the QR, with the code computed by the walk script, and sign-in with the code; the new user was sent to the forced password screen, changed it, and then saw settings without the users screen; portal off at 390 px.

After each later round the UI package walked both environments again in headless Chrome against the real backend (UI report: fix rounds 2 and 4, and a final check on the round-4 backend). The final check covered, among others: a portal upload naming another client (warning, move with a reason, the uploader's neutral "התקבל במשרד"); an unlabelled-ID scan of another client's 867 (warning, reason asked); filing in another person's name (reason asked); undoing a filing that created a line (line removed); hint-only documents; upload from a line; an office copy of a dismissed portal upload accepted; and a client not seeing, and getting 403 for, an office-filed document that was not yet approved. Two backend notes from that check were fixed in the round-4 follow-up (a line's `document_id` hidden from clients who may not open it; `storage_full` not retriable). This documentation pass did not run the browser.

Not covered: real phones, keyboard-only and screen-reader use, a real authenticator app.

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

Later fixed: unexpected errors no longer reach the user or the log as a bare 500 with a traceback (fix round 5: `server_error` with a request id, `hide_parameters`, no tracebacks outside `test`; section 8); the page preview now renders in the isolated child in staging, and a staff dismissal reason is staff-only (fix round 1, section 8). Accepted and not fixed: no rate limit on the webhook itself (unsigned requests are refused after a constant-time check over at most 1 MiB, without a database write); `/api/ready` is public (booleans, schema revision, worker age, queue depth); staff sign-in and portal code endpoints rely on `SameSite=Strict`, the `Sec-Fetch-Site` check and JSON content type instead of a CSRF token.

## 7. Explicitly unproven

- **A public certificate.** The CI stack used Caddy's internal certificate for `tik.localhost`. No certificate from a real certificate authority on a real domain has been issued; the real server's DNS, provider firewall and Let's Encrypt are untried.
- **The real server.** `deploy/bootstrap.sh` ran on a GitHub runner with Docker already present and the firewall left alone (`--skip-firewall --no-update`); the Docker install and ufw parts, and a restore drill on the real host, have not run.
- **The Claude reader against the real API.** Every reader test uses a mock transport; the owner's first `python -m app.manage check-reader` with his key will be the first real call. Reply format on real Hebrew PDFs and photos, latency, token counts, the exact error shapes for an exhausted balance, and accuracy are unknown.
- **Real mail.** No real IMAP server or mailbox, no OAuth (Microsoft 365 cannot connect), no real client mail, no real SMTP for portal codes.
- **Real WhatsApp.** No Meta app, number or token: not the real handshake, signature behind a proxy, Graph lookup, media host, the 7-day media window, or volume.
- **ClamAV.** Only a fake clamd and monkeypatched scans; the CI stack ran without the `clamav` profile.
- **Real documents.** The analyzer's 24/24 on `fixtures/he/` proves code paths on invented, clean layouts. It says nothing about real payroll printouts, bank statements, phone photos or ID cards ([DOCUMENT_ANALYSIS.md](DOCUMENT_ANALYSIS.md) lists the likely failures).
- **Not confirmed by an independent verifier:** fix round 5 and the last UI touches (`4dd2e0f`, `2918aff`); the bootstrap's three checks (`3fb501f`) and the shared readiness limit (`54fcfa4`), which rest on the builders' tests and on CI runs 46334697593 and 46334701523 (the stack job runs `deploy/bootstrap.sh`), not on a verifier; The fifth pass's fixes (`cad654f`) were re-checked independently (section 11). The rebuilt reader and the go-live kit were covered by the fourth pass against a mock of the API (section 10), and the reader merge rule of `eb4a1b1` by the fifth (section 11).
- **CI on the final commit.** CI is green on `98cbc90`, which contains the fifth pass's fixes (runs 46338659100 and 46338664763); before that on `e8695bd` (46334697593, 46334701523); the first green run with the container stack was 46328935088 on `660588a`. The last code commit, `b7236bf` (merged as `820e6f4`), had not been run in CI at the time of writing; the workflow runs on every push, so the run for the branch's latest commit under the repository's "Actions" tab is the one that counts.
- **The last reader commit** (`b7236bf`: S8, and the self-test's `API said:` line) was checked by the verifier on `820e6f4` against a mock of the API (section 11): S8 confirmed fixed, the API's text confirmed to stay on the operator's terminal, and two small flaws in how that line is cleaned (S10, S11) found and left open. What a real API error body looks like is unproven.
- **What the re-check of the fifth pass could not reach:** a client named by an authorised email sender (the demo contacts have phone numbers only), S4, a rendered browser check, a real API call.
- **People and devices.** No test with the four employees or with clients on their own phones; no accessibility audit; no real authenticator app.
- **Load and time.** No sustained load, long-running worker, large mailbox or provider rate limits.
- **Accounting.** No posting, tax calculation, official report, submission or payment. The Liram part is a simulator.

## 8. Independent verification

Independent verifiers re-ran the suite, drove the screens in headless Chrome and the API with curl, in `test` and in a local staging rehearsal (SQLite), and read the riskiest code. Their reports are kept outside the repository. Neither pass covered Docker, Caddy, PostgreSQL in the rehearsal, backup and restore, real connectors, keyboard or screen-reader use, or real phones.

**First pass (`c8931b3`).** Verdict: fit for a protected staging trial with synthetic or test documents; not for real client documents. 19 findings: 8 major (V1–V8), 9 minor, 2 polish. The three to fix first: a client's upload of another person's document could be suggested, filed and approved under the uploader (V1); the employer had to match exactly and one click added a second line (V2, V4: no way to undo an approval); a received document led to a button that always failed, and a resent filed file became a new item (V3, V5). Fix rounds 1 and 2 answered them:

| Finding | Fixed in | Proof |
| --- | --- | --- |
| V1 another person's document | round 2 (then round 4, below) | `test_integration_round2.py::test_v1_*` |
| V2 issuer had to match exactly | rounds 1, 2 and 3 | `test_integration_fixround.py`; `::test_seeded_demo_files_the_employer_a_106_automatically`; `test_integration_round3.py` (approval uses the same rule) |
| V3 taken line | round 2 | `::test_v3_*` (5) |
| V4 no way back from an approval | round 2 (`reopen`) | `::test_v4_*` (2) |
| V5 resent file became a new item | round 2 (then round 4) | `::test_v5_*` (2) |
| V6 reasons gone after filing | round 2 (`filed_reasons`) | `::test_v6_*` (2) |
| V7 previews in the web process | round 1 (isolated child) | `test_integration_fixround.py` |
| V8 documentation described 0.1.0 | documentation passes | this document and the guides |
| V9 unknown kinds could go out; model-only kind could file | rounds 1 and 2 | `test_e2e_gate.py` (2), `::test_v9_*` |
| V10–V17, V19 | round 2 | `::test_v10_*` … `::test_v19_one_hsts_value` |
| V18 Hebrew and RTL polish | UI rounds | UI report |

**Second pass (`a0670c5`).** Verdict: staging trial with test documents, yes; real client documents, no. Of V1–V19: **11 fixed** (V2, V3, V4, V6, V7, V9, V10, V12, V15, V16, V19), **7 partly or mostly fixed** (V1, V8, V11, V13, V14, V17, V18), V5 fixed but causing a new problem, none made worse. Three major findings about identity and visibility stood in the way:

1. **V1 / N3:** the identity check counted only IDs with a label, so a scan whose label OCR could not read (the repository's own `867-maya-2025-scan.png`) was filed and approved under another client with no reason asked; typing the document's own ID as "on the name of" also passed with nothing recorded.
2. **N2:** choosing the wrong client under "I know whose it is" stored the upload straight in that client's case, and that client could download it before anyone filed it.
3. **N1:** a client's upload of another person's document blocked every later office copy as "already in that client's case", and the portal copy could not be moved.

Minor: N4 (a line created by a mistaken filing stayed), N5 (line owners of any kind made a client a candidate), N6 (no next step for a portal upload of another client), N7 (two-character reasons accepted). Fix rounds 3 and 4 answered them:

| Finding | Fixed in | Proof |
| --- | --- | --- |
| Approval of the `employer-a` sample refused (known since the `cc4fb7c` rehearsal) | round 3: one issuer rule for filing and approval, `analysis.issuer_match` | `test_integration_round3.py`; re-checked on `2c01d0c` (section 4) |
| Stale suggestions; `choose_requirement` wording | round 3: `live_suggestion`, `line_free`, singular/plural wording | `test_integration_round3.py` |
| V1a / N3 unlabelled IDs | round 4: identity evidence (`app/identity.py`), override kept visible after filing and approval, `identity_note` | `test_integration_round4.py::test_a_scan_whose_id_has_no_label_is_still_checked` (real OCR), `::test_an_unlabelled_known_number_counts_as_evidence`, `::test_no_evidence_is_not_blocked_and_says_so` |
| V1b / N5 another person's name; line owners as candidates | round 4: `other_owner_reason`, same kind and year only | `::test_a_new_line_for_another_owner_needs_a_reason`, `::test_an_existing_line_for_another_owner_needs_no_reason`, `::test_an_existing_line_with_that_owner_files_without_questions`, `::test_a_line_of_another_kind_does_not_make_its_case_a_candidate`, `::test_a_line_of_the_same_kind_and_year_is_a_hint_not_a_candidate` |
| N2 what a client can see | round 4: `client_may_open`, hints held out of the case; follow-up: a line's `document_id` hidden | `::test_a_staff_hint_is_not_visible_to_the_client_until_filed_and_approved`, `::test_the_portal_lists_only_own_uploads_and_approved_filed_documents`, `::test_a_lines_document_id_is_hidden_unless_the_client_may_open_it` |
| N1 / N6 copies and moving | round 4: `_office_copy`, `move_reason` | `::test_a_clients_wrong_upload_does_not_block_the_offices_copy`, `::test_a_dismissed_copy_does_not_block`, `::test_an_unfiled_office_copy_still_counts`, `::test_staff_move_a_portal_upload_with_a_reason` |
| N4 created line | round 4: `created_line`, `remove_created_line` | `::test_a_line_created_by_filing_can_be_removed_on_unassign` |
| N7 short reasons | round 4: at least 5 characters | `::test_recorded_reasons_need_five_characters` |
| V11 sentences, V13, V14, V17 storage, V18 | round 4 (and UI rounds) | `::test_one_named_client_with_a_staff_hint_is_not_several`, `::test_page_note_agrees_with_the_explanation`, `::test_gif_wording_and_email_without_attachment_is_not_retriable`, `::test_an_upload_from_a_line_answers_with_its_case`, `::test_uploads_refuse_when_storage_is_full`, `::test_storage_full_is_not_retriable_and_says_who_frees_space`, `::test_not_on_list_sentence_and_neutral_sectors` |

Against the commit before each round, the new tests failed first: round 2, 45 of 46; round 3, 5 of 8; round 4, 19 of 22 (the rest are guard rails that must keep passing).

Still open after round 4, by design or by decision: the account-wide lockout backstop at 50 failures (the verifier estimated about 4,800 guesses a day from many addresses; see the trial restriction in [DEPLOYMENT.md](DEPLOYMENT.md) §3.7); no alert on low disk (readiness and the 507 refusal only); after a staff filing, "why" names only who filed; a joint document is filed for one client only. These are in [NEXT_STEPS.md](NEXT_STEPS.md).

**Third pass (`2c01d0c`).** Verdict: **a protected staging trial with test documents, yes; nothing found blocks it. Real client documents: not yet.**

Confirmed fixed, in every route the verifier tried in staging-equivalent conditions:
- **Identity (V1 / N3).** `409 identity_mismatch` and a reason of at least 5 characters for: the unlabelled-ID scan `867-maya-2025-scan.png` filed to Dana; an unlabelled ID on another client's line via `requirement_id`; direct approval through `review`; `replace: true`; approval after a reasoned filing; re-approval after reopen. A 4-character reason is refused; typing the document's own ID as owner gives `409 other_owner`; the recorded reason stays visible after filing. No false blocking: the joint 867 files to one client without a prompt, and a document without an ID files with `identity_note: no_id_found`.
- **Client visibility (N2).** A staff hint is not in the hinted client's list, and `/content` and `/preview` answer 403; a staff-filed unapproved document answers 403; the other client sees a moved document only after approval.
- **Copies and moving (N1).** A client's portal upload no longer blocks the office copy; a later copy is a duplicate of the office copy; a client re-uploading a file approved in another case learns nothing; moving needs `move_reason`.
- N4–N7 fixed; V11, V13, V14, V17 and V18 (partly fixed in the second pass) now fixed; the `employer-a` approval fixed. V8 was "partly fixed" because the documents at `2c01d0c` still carried two stale lines; both were corrected in the documentation delta merged after that commit.

Found:

| id | sev | What |
| --- | --- | --- |
| F1 | major | "מסמך נוסף" for a second document from the **same issuer** (a second 867 from the same bank) ended in HTTP 500, shown to the clerk as English "Internal Server Error"; the unique key on requirements refused the second line, and the server log's traceback printed the SQL parameters, including the client's ID number |
| F2 | minor, test environment only | Documents read by the test-only fixture extractor stored no ID numbers, so the identity check did not apply to them (a simulator sample of Maya's was filed and approved under Noam without a reason). Staging does not run that extractor |
| F3 | minor | A completion request on a document filed under an identity override reaches the client named in the case (who is then asked to complete another person's document), without a warning to staff |
| F4 | polish | "זוהי תמונת GIF … אפשר לשמור **אותו** כ־PDF" |

The verifier's owner-only list: a real mailbox test (IMAP, and OAuth where needed); a Meta WhatsApp test number with a real media download; SMTP code delivery if the portal is on; the Docker, Caddy and TLS build on the target server with PostgreSQL 17 and a real backup and restore drill; the accountant's review of the catalog, the employer and issuer rules and the profit rule; a decision on who may see what in the portal; a trial with the four staff and real phones. Not verified by that pass: Docker, Caddy, TLS, PostgreSQL in the rehearsal, backup and restore, real connectors, the WhatsApp connector with mocked media outside the test suite, real phones and assistive technology.

**Fix round 5 (`4dd2e0f`)**, in answer to the third pass:

| Finding | Change | Test (`tests/test_integration_round5.py` unless named) |
| --- | --- | --- |
| F1 second line from one issuer | Migration `0006`: `requirements.occurrence` (existing rows 1); the unique key becomes `(case_id, kind, owner_identifier, issuer, occurrence)`; `new_line` takes the next number and the label shows it from 2 on (`אישור בנק 867 (2)`); copying a case keeps every line and occurrence; `occurrence` is in every requirement view and option | `test_a_second_line_from_the_same_issuer_is_allowed_and_numbered`, `test_copying_a_case_keeps_both_lines`, `test_every_requirement_view_carries_occurrence`; `test_migrations.py` on both databases |
| F1 no bare 500 | An outermost middleware turns any unexpected exception into `500 {code: server_error, message: <Hebrew>, request_id}` and logs only `Request <id> failed (<ExceptionType>)` | `test_unexpected_errors_are_contained` |
| F1 no values in logs | The engine is created with `hide_parameters=True`; tracebacks at DEBUG only in the test environment, because PostgreSQL's own error text quotes the failing row, which `hide_parameters` cannot remove | `test_the_engine_hides_parameters`, `test_database_errors_never_print_values`, `test_no_tracebacks_in_logs_outside_the_test_environment` |
| F2 fixture readings | A fixture-read document uses its proposal's `owner_identifier` as identity evidence | `test_a_fixture_reading_counts_as_identity_evidence` |
| F4 Hebrew | Feminine agreement for images; archives say to extract the files | `test_gif_refusal_uses_feminine_agreement` |
| `.env` comment | `TIK_MIN_FREE_MB` says uploads and incoming files are refused below it | `test_min_free_comment_says_uploads_are_refused` |

F3 has no backend change. Two UI touches for this stage landed after `4dd2e0f`, in commits `0f9582e` and `2918aff` (the rebuilt `dist/`): every error now reads in plain Hebrew whatever the server sends, and the document panel warns staff and asks for a deliberate confirm before a completion request goes out for a document filed with an identity override. They were walked by the UI builder in headless Chrome against the test environment only (staging was not walked for them). The backend at those commits is the one tested at `4dd2e0f`; the frontend typecheck and build pass and the rebuilt `dist/` matches the committed one.

**Round 5 was checked by the builders' tests and the documentation pass's own run of both suites (section 2), not by the independent verifier.** The nine original round-5 tests failed against the commit before the round; the tenth (no tracebacks outside the test environment) was added afterwards.

## 9. CI and the first container runs

The branch was pushed with the owner's approval; pull request #1 (`deploy-readiness` → `main`) is open and `main` is unchanged. GitHub Actions (`.github/workflows/ci.yml`) has five jobs: Python tests on SQLite, Python tests on a PostgreSQL 17 service, the frontend typecheck and build, compose/shell/image build, and "Staging stack end to end (Docker Compose)".

| Run | Commit | Result |
| --- | --- | --- |
| 46323999082 | `d1a30c3` | First CI run. **Both image targets (`staging`, `test`) built**, the first build of the image anywhere; the frontend job passed. Two machine-dependent tests failed in both Python jobs: the isolated analysis memory-limit test and the byte comparison of the email samples. Fixed in `dfaa070` (one documented failure contract with stable reason codes for the isolated child, `tests/test_analysis_isolation.py`; the email samples compared by structure and decoded content) |
| 46327235861 | `3dda5f7` | First real container run. The stack job failed inside `deploy/bootstrap.sh`: `docker compose up --wait` refused the worker because its health check was disabled. Fixed with a real worker health check, `python -m app.worker check` (healthy when the schema is at head and this host's heartbeat is recent, about 280 s with default settings; `tests/test_worker_health.py`), used by `compose.staging.yaml` |
| 46328935088 | `660588a` | **All five jobs green.** Python on SQLite: 1045 passed, 7 skipped. Python on PostgreSQL 17: 1049 passed, 3 skipped. The stack job on GitHub's `ubuntu-24.04` runner: `scripts/make_env.py` wrote a mode-600 env file; `deploy/bootstrap.sh --skip-firewall --no-update` built the `staging` image and brought PostgreSQL 17.12, app, worker and Caddy (internal certificate for `tik.localhost`) up healthy; migrations reached head; an admin was created through the CLI; sign-in worked (`scripts/smoke_staging.py`); `provident-dana-2025.pdf` was filed automatically and `provident-dana-2025-scan.pdf` was read by OCR inside the container with isolation on; the test and documentation routes answered 404; a backup was taken, verified and restored into a fresh database; a second bootstrap run and a restart of app and worker left the stack healthy. Per the deployment report the job also checks the http→https redirect, security headers, both trial-restriction examples in the real Caddy, and that no generated secret or traceback appears in the logs |
| 46334697593 (push), 46334701523 (pull request) | `e8695bd` | All five jobs green, including the stack job with the new bootstrap checks (`3fb501f`), the shared readiness limit (`54fcfa4`) and the reader merge rule (`eb4a1b1`) |

Local runs of the documentation pass on `660588a` (Python 3.12, tesseract 5.3.4, pgserver PostgreSQL 16.2): SQLite **1045 passed, 7 skipped**, 3 warnings, 211 s; PostgreSQL **1050 passed, 2 skipped**, 4 warnings, 368 s. With the CI rows above, the suite has now passed on PostgreSQL 16.2 (locally) and 17 (CI).

The reader tests (`tests/test_claude_reader.py`, 65) cover the request shape, reply validation, guards, retries, the pause, usage records, the merge rules and `check-reader`, all over a mock transport. `tests/test_make_env.py` (16) covers the env generator, including that its output passes `Settings.prepare()` in staging. CI's stack job runs `check-reader` with no key and expects exit 2 (not configured).

## 10. Fourth independent verification (reader and go-live kit, `660588a`)

**What it covered.** The external reader through the real pipeline with every reader setting on, the real `ClaudeExtractor` wired to a mock of the Messages API (no key, nothing left the machine): the gate (what is kept back and what is sent), the request content (no client names, ID numbers, staff names, file names or addresses outside the file), hostile replies (extra keys, `target_code`, refusals, truncation, oversized lists, instructions inside strings), retries, the pause, logs and stored data free of the key and document text, and `check-reader`. The go-live kit by reading `docs/GO_LIVE.md` against `deploy/bootstrap.sh`, `scripts/make_env.py` and the compose and entrypoint files, and by running `make_env.py`. Not covered: a real API call, a public certificate on a real domain, `ufw` and Docker installation on a fresh server, an anonymous clone of the repository, the provider's firewall.

**Verdict.** The reader is safe to switch on for a trial with test documents; the checklist can be followed as written. Two things to fix before the morning: with the trial settings a model reply could make a document file itself when the local reading alone would have held it (R1), and the bootstrap's readiness check of its own public name (K2).

| id | sev | Finding | Status |
| --- | --- | --- | --- |
| R1 | major | The joint 867 (two known IDs) filed itself to the client the model named; without the model it waits for a choice | Fixed in `eb4a1b1`: automatic filing is decided from the local reading alone. `tests/test_claude_reader.py::test_r1_the_model_never_chooses_between_several_people_in_the_document` |
| R2 | major | A year only the model supplied filed a 106 that has no printed year | Fixed in `eb4a1b1`. `::test_r2_a_year_only_the_model_found_never_files` |
| R3 | major | An issuer only the model supplied chose the line | Fixed in `eb4a1b1`. `::test_r3_an_issuer_only_the_model_found_never_chooses_the_line` |
| R4 | minor | The document-reading card said "connected" while the reader was paused | Fixed in `eb4a1b1`: the card shows `error` ("יש תקלה") during a pause. `::test_r4_a_paused_reader_is_a_warning_state_on_the_card` |
| R5 | minor, trial only | With `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes` (the trial value) an unrecognised ID card would be sent | Disclosed and accepted for test documents; set `no` before real documents ([GO_LIVE.md](GO_LIVE.md)) |
| K1 | minor | GO_LIVE's "what stands in the way" listed only F3 | Fixed in this documentation delta |
| K2 | minor | The bootstrap checked `https://<domain>/api/ready` from the server itself, which fails without hairpin NAT | Fixed in `3fb501f`: three checks on the loopback address (app, proxy, certificate); a missing certificate ends with "NOT DONE YET" and exit 3 |
| K3 | polish | The model id `claude-sonnet-5-5` was not confirmed against the API | Open; `check-reader` with the real key is the proof |

Also added in `eb4a1b1`: `::test_a_disagreeing_reply_stops_a_filing_the_local_reading_would_make` (`model_disagrees`), `::test_an_agreeing_reply_does_not_change_a_local_filing`, and `tests/test_intake_pipeline.py::test_model_owner_present_in_local_text_still_does_not_file`. `54fcfa4` (readiness uses the worker check's limit): `tests/test_worker_health.py::test_readiness_uses_the_same_limit_as_the_worker_check`.

## 11. Fifth independent verification (the merge rule, `e8695bd`) and its re-check (`323a4f6`)

**Scope.** A narrow pass on the rule of `eb4a1b1`, that automatic filing is decided from the local reading alone. It used pass 4's harness: the real app in the test environment with every reader setting on, the real `ClaudeExtractor` on a mock of the Messages API, and the real local analyzer; no key, no real API call. It ran a differential test: 30 samples (the 24 in `fixtures/he/` plus 6 crafted files), two database setups, each sample processed with the reader off and then once per crafted reply (owners, years, kinds, issuers, ID lists, pages, printed fields and random combinations). It also re-ran R1–R4, other ways in (a line chosen at upload, the portal, `.eml`, a second line of one issuer), the disagreement path, pre-filled suggestions, and the go-live walkthrough with the reader off, with agreeing replies and with careless replies.

**Result.** 1,808 runs; the reader accepted 1,406 replies and the merge ran on them (240 were held back by the gate, 162 rejected as invalid). **No document filed with the reader on that did not file with it off, and none filed to a different client, year or line.** 384 runs that filed with the reader off were held with it on, all with `model_disagrees`; each such document needed one click and no reason to file, then a normal approval. R1–R4 confirmed fixed. A spot-check of the local analyzer on 8 samples matched `expected.json`.

| id | sev | Finding | Status |
| --- | --- | --- | --- |
| S1 | major | With the trial settings, an honest `kind: null` reply on a document the local reader could not classify crashed the merge: the flyer of walkthrough step 6 showed "העיבוד נכשל" instead of "not recognised" | Fixed in `cad654f`: a null kind on both sides keeps the local result (`unrecognised`), and any failure while merging restores the local outcome with a note (`analysis.external.outcome: merge_failed`). `tests/test_claude_reader.py::test_s1_the_flyer_with_an_honest_null_reply_is_unrecognised_as_with_the_reader_off`, `::test_a_failure_while_merging_keeps_the_local_outcome`, `::test_a_reply_never_leaves_a_document_worse_off_than_the_local_reading` |
| S2 | minor | The reader's owner replaced a person's choice in the pre-filled suggestion (a line chosen at upload; the portal client's own case), with reasons about another client underneath | Fixed in `cad654f`: the reader's owner pre-fills only when no person chose another client and the local reading names no one else. `::test_s2a_the_reader_owner_never_replaces_the_line_staff_chose`, `::test_s2b_the_reader_owner_never_replaces_the_portal_clients_own_case`, `::test_s2_the_reader_owner_never_goes_against_other_local_id_numbers`, `::test_s2_a_pre_fill_carries_no_reason_about_another_client`, `::test_s2_the_reader_owner_pre_fills_when_no_person_is_named_and_nobody_chose` |
| S3 | minor | A year only the reader found got a high-confidence pre-fill | Fixed in `cad654f`: any line-deciding value from the reader caps confidence at low. `::test_s3_a_line_deciding_value_from_the_reader_means_low_confidence` |
| S4 | polish | After a staff filing of a pre-fill whose owner came only from the reader, the document shows "no ID found" although the reader reported one | Open ([NEXT_STEPS.md](NEXT_STEPS.md)); not re-checked |
| S5 | polish, docs | Walkthrough step 5 said "does not guess"; with the reader on the suggestion can be pre-filled | Fixed in [GO_LIVE.md](GO_LIVE.md) (step 5) |
| S6 | polish, docs | With a careless model, steps 1–3 are held with `model_disagrees`, so step 3's "line already taken" does not happen | Fixed in [GO_LIVE.md](GO_LIVE.md): a rehearsal with `arnona-noam-2025.pdf` before the client arrives, and step 3 now says to file step 2 first if it was held |

**Could not verify:** printed-field replies (the harness's field objects carried an extra key and were rejected, so field handling and box codes in the merge were not exercised); unclassified documents in the differential run (it used `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=no`; with replies they were covered only in the walkthrough and portal runs, where S1 appeared); a rendered browser check (the frontend was read, not rendered; the client page only as HTTP 200); the identity check after a reader pre-fill on the unknown-person 106; email from an authorised contact address; any real API call.

**Re-check on `323a4f6`.** The verifier re-ran the pass on the fix: S1, S2 (both variants) and S3 confirmed fixed, and the unknown-person case keeps its "new client" suggestion. 1,748 further differential runs with the trial settings (`TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes`, channels paper, email, portal): every reply accepted; four unclassified samples sent on every run (232 runs) with null-kind, all-null and every catalog-kind replies; printed-field replies (with and without box codes, on missing pages, up to 200 fields) and deliberately awkward replies (all null, empty strings, repeated IDs, a 5,000-character issuer, control characters). **No filing the local reading would not make, no different line, no `processing_failed`, no HTTP 500; a null kind always stayed `unrecognised`; no printed field filed or moved anything.** New, open, no code change:

| id | sev | Finding | Status |
| --- | --- | --- | --- |
| S7 | minor | When the reader's owner is refused as a pre-fill (the unknown-person 106 with a reply naming Maya; a portal upload with a reply naming another client), the explanation still says `model_owner` ("the owner was proposed by the external reading") next to a suggestion that is not the reader's; without the reader it is `owner_unknown` / `weak_hint` | Open ([NEXT_STEPS.md](NEXT_STEPS.md)) |
| S8 | minor, errs on the safe side | A reply that labels 20 or more numbers as personal IDs loses its own owner to the 20-number cap, and the truncated list then speaks against the owner: a filing the local reading would make is blocked (`identity_conflict`) | Fixed in `b7236bf` (the reply's own person ID takes the last slot): `tests/test_claude_reader.py::test_s8_the_replys_own_person_id_is_always_part_of_its_evidence`, `::test_s8_twenty_other_numbers_do_not_stop_a_local_filing`. Confirmed by the verifier's check on `820e6f4` (below) |
| S9 | polish, docs | With careless replies step 2 waits, so step 3's line is still free and the scan is offered it instead of "line taken"; step 4 shows the disagreement explanation but still suggests "new client" | Fixed in [GO_LIVE.md](GO_LIVE.md) (steps 3 and 4) |

The re-check could not reach: a client named by an authorised email sender (the demo contacts have phone numbers only), S4, a rendered browser check, a real API call.

**After the re-check: `b7236bf` (merged as `820e6f4`).** Two changes. S8 is fixed (above). `check-reader` now prints, when the API refuses the call, a line `API said: <type>: <message>` (the API's own error, one line, at most 300 characters, keys replaced by `[key]`), gives a 404 its own sentence (the model id was not found) and, on a timeout, says to run it once more because the first call with a new reply format can be slow. That text reaches only the operator's terminal: `::test_check_reader_prints_the_apis_own_error`, `::test_check_reader_explains_a_404_and_a_timeout`, `::test_the_apis_message_never_reaches_the_log_the_database_or_the_document`. The same night the request was re-read against the official documentation (structured outputs, API versioning) and matched it ([DOCUMENT_ANALYSIS.md](DOCUMENT_ANALYSIS.md), "Reading with Claude"); that is a documentation check, not a call. No real API call has succeeded yet.

**Check on `820e6f4`.** The verifier then checked that commit (same harness, a mock of the API). S8: the five samples that file locally now file with the reader on, to the same line, when the reply carries the local owner plus 20 other personal numbers; lists of 20, 21 and 40 numbers with the owner first, last, absent, duplicated or invalid never raised and never exceeded the cap. The differential with the trial settings (30 samples, 1,748 runs): no violations, no `processing_failed`, no HTTP 500; compared with the run on `323a4f6`, only the 20-number case changed. The self-test was given 400, 404, 413 and 529 answers with a 1,500-character message carrying control and right-to-left characters, the configured key and a key-shaped string: one line of at most 300 characters was printed, with the key and the key-shaped string shown as `[key]`. A document processed while the mock answered 400 with that body kept its local filing, and no fragment of the message was found in the log output, the document's JSON, the connections cards, the audit rows or any stored analysis, proposal, suggestion or explanation. New, open:

| id | sev | Finding | Status |
| --- | --- | --- | --- |
| S10 | minor | `describe_api_error` masks keys before it removes invisible characters, so a key that the API echoed with an invisible character inside it (a zero-width space, a joiner) is printed partly or wholly. Operator's terminal only, and it needs the API to echo a key in that form | Open ([NEXT_STEPS.md](NEXT_STEPS.md)) |
| S11 | polish | A newline in the API's message is removed, not turned into a space, so two words run together | Open ([NEXT_STEPS.md](NEXT_STEPS.md)) |

That check could not reach: real API error bodies, and the command run from a shell (it called `selftest.run`, the code path the command uses).

