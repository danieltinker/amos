# Runbook: test environment, staging rehearsal, settings and symptoms

Scope: synthetic data. Section 1 is the isolated `test` environment on a developer machine. Section 3 is a staging rehearsal without containers, for checking a change. Installing a real staging server is [DEPLOYMENT.md](DEPLOYMENT.md). `TIK_ENV` accepts `test` and `staging`; `production` is refused at startup.

## 1. Test environment quickstart

Requirements: Python 3.12 and Git. The repository includes the prebuilt frontend, so Node is optional unless rebuilding it. For OCR of scans and photos, install `tesseract` with the `heb`, `eng` and `osd` language data (Debian/Ubuntu: `tesseract-ocr tesseract-ocr-heb tesseract-ocr-eng tesseract-ocr-osd`). Without it, text PDFs are still read, and scans are kept for staff with the reason.

```bash
git clone https://github.com/danieltinker/amos.git
cd amos
python3 scripts/start_test.py --port 8000
```

Open `http://127.0.0.1:8000`. The first run creates `.venv` and installs `requirements.txt`; the server then starts with an in-process worker. Stop it with Ctrl+C. This was run from a fresh checkout on 29 November 2026 ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §4).

If a failed first install left a partial `.venv`, repair it with `.venv/bin/python -m pip install -r requirements.txt` before restarting; the launcher only checks that the interpreter exists.

Linux is the tested platform. macOS follows the same commands but has not been tried. Windows can use `py -3.12`; native-Windows file durability has not been validated (`storage.py` uses POSIX directory fsync).

### Test identities and data

| Role | Access |
| --- | --- |
| Office employee | On the sign-in page open **כניסת בדיקה**, then one of four test employees (they count as administrators) |
| Synthetic client Maya | `0500000001` |
| Synthetic client Noam | `0500000002` |
| Synthetic client Dana | `0500000003` |

The test environment shows the client's sign-in code on screen. No SMS or email is sent. Each client has grants for synthetic 2025 and 2024 cases. Do not replace these seed values with real names, IDs, contacts or documents.

### Walkthrough

1. Sign in as a test employee. The home screen is **דואר נכנס** (inbox) with three tabs: **מחכים לך**, **לבדיקה ואישור**, **טופלו**.
2. **הוספת מסמכים** → **במייל** → choose `fixtures/he/provident-dana-2025.pdf` and `fixtures/he/106-unknown-person-2025.pdf`. Each line goes from saved to "reading" to its result: the provident certificate is filed to Dana's 2025 case (**לבדיקה ואישור**); the unknown ID gets a "new client" suggestion in **מחכים לך**.
3. Add `fixtures/he/106-maya-2025-employer-a.pdf`: it is filed automatically to Maya's 2025 106 line, which expects employer `EMPLOYER-A`. Then add `fixtures/he/106-maya-2025.pdf` (another employer): it waits in **מחכים לך**, because the list has a 106 from another issuer; staff choose the existing line or add a line for the second employer ([AGENT_HANDOFF.md](AGENT_HANDOFF.md) §6, issuer rule).
4. Open a filed document: the original beside "מה זיהינו" with the reasons. Tick the completeness box and approve. Received and approved are counted separately.
5. Mark the flyer `fixtures/he/irrelevant-flyer.pdf` as not relevant (**לא רלוונטי**), then undo it from the message, or restore it from **טופלו**.
6. **הוספת מסמכים** → **במייל** → `fixtures/email/several-with-unsupported.eml`: two attachments are stored, the Word file is skipped with a Hebrew reason.
7. **הגדרות וכלים** → test tools: send a WhatsApp test message. A 106 or an unrecognised file arrives **restricted** and is never filed automatically.
8. The 0.1.0 flow still works: open Maya's 2025 case, upload `fixtures/106.pdf` and `fixtures/provident.pdf` there (exact-hash fixtures), approve both, prepare and approve the annual packet, and run it through the Liram **simulator**, including a simulated lost response and read-back.
9. Sign out; sign in as a client (`0500000001`) with the on-screen code; the portal shows that client's missing and received items only.

Successful reading of these samples proves the code paths, not accuracy on real documents. The simulator's success is contract logic only, not a Liram entry or a tax report.

## 2. Development and automated checks

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest -q                       # SQLite: 1106 passed, 7 skipped (at 820e6f4)
TIK_TEST_POSTGRES=1 .venv/bin/python -m pytest -q   # PostgreSQL 16 via pgserver: 1111 passed, 2 skipped (at 820e6f4)
npm ci
npm run typecheck
npm run build
```

`TIK_TEST_POSTGRES=1` starts one PostgreSQL (the `pgserver` wheel) for the session and gives each test a fresh database. To use an existing server instead, set `TIK_TEST_POSTGRES_URL` (and `TIK_PG_BIN` to the folder with `pg_dump`/`pg_restore` for the backup tests), as CI does. The OCR tests skip with a reason when tesseract is missing. Counts and skips are explained in [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md).

`npm run build:mock` builds a UI against an in-browser mock server into `dist-mock/` (ignored by Git); `npm run serve:mock` serves it on 127.0.0.1:8129. The production `dist/` never contains the mock.

Fixtures: `fixtures/*.pdf` are hash-pinned in `fixtures/manifest.json` (do not regenerate them); `fixtures/he/` is generated by `scripts/generate_he_fixtures.py` (needs `requirements-dev.txt`); `fixtures/email/` by `fixtures/email/build.py`. `scripts/generate_fixtures.py` needs ReportLab.

## 3. Staging rehearsal without containers

This runs what the container entrypoint runs, directly on a machine, against a local PostgreSQL. It is how 0.2.0 was rehearsed ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §4); the documentation pass repeated it on `cc4fb7c` (port 8184; results in [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §4, including a streamed backup), and before that on `c8931b3` (pgserver PostgreSQL 16.2, port 8183) with these results: revision `0004`, 503 then 200 from `/api/ready`, `Secure` cookie and HSTS, 404 for the test routes, a Hebrew 106 → `add_requirement`, an unknown ID → `new_client`, the flyer unrecognised, `backup verified` with 3 files, `restore verified`, a second restore refused, and clean logs. Use synthetic data only.

1. A PostgreSQL with two empty databases, `tik` and `tik_restore` (for example from `pgserver`, or any local server).
2. Settings (a throwaway secret; never reuse it):

   ```bash
   export TIK_ENV=staging
   export DATABASE_URL='postgresql+psycopg://postgres@/tik?host=/path/to/socket-dir'
   export TIK_SECRET_KEY=<at least 32 characters>
   export TIK_PUBLIC_URL=http://localhost:8183
   export TIK_DATA_DIR=/tmp/tik-rehearsal/data
   export TIK_WORKERS=0
   export TIK_SEED=1          # synthetic demo clients; staging defaults to 0
   ```

3. Schema and first admin:

   ```bash
   .venv/bin/python -m app.manage migrate          # Database schema at revision 0006 (head 0006).
   printf '%s\n' "$ADMIN_PASSWORD" | .venv/bin/python -m app.manage create-admin --username admin.one --display-name "Admin One"
   .venv/bin/python -m app.manage list-users
   ```

4. Web, then worker:

   ```bash
   .venv/bin/uvicorn app.main:app --port 8183 --proxy-headers &
   curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8183/api/ready   # 503: no worker heartbeat yet
   .venv/bin/python -m app.worker &
   curl -s http://127.0.0.1:8183/api/ready                                    # 200 within seconds
   ```

5. Sign in with `POST /api/auth/staff-login {username, password}`: a wrong password gives `401 {code: invalid}`; the right one sets a cookie with `HttpOnly; SameSite=strict; Secure` and an HSTS header.
6. `POST /api/test/staff-login`, `/docs`, `/openapi.json`, `/api/test/fixtures` all answer 404; `/api/config` shows `test_login: false` and `portal_enabled: false`.
7. Upload `fixtures/he/` files with `POST /api/intake/uploads` (`file`, `upload_id`, `channel`, the cookie and the `X-CSRF-Token` from the sign-in response) and read `GET /api/inbox?tab=todo` and `?tab=review`.
8. Backup and restore:

   ```bash
   .venv/bin/python scripts/backup.py --pg-bin <folder with pg_dump> backup /tmp/tik-rehearsal/tik.tar
   .venv/bin/python scripts/backup.py --pg-bin <folder> restore /tmp/tik-rehearsal/tik.tar \
       --database-url 'postgresql+psycopg://postgres@/tik_restore?host=/path/to/socket-dir' \
       --data-dir /tmp/tik-rehearsal/restored
   ```

   Backup prints `backup verified: database + N original files (revision …)` and writes a mode-600 tar. `backup -` streams the tar to standard output instead (`--work-dir` holds only the database dump); this is what `deploy/backup-staging.sh` uses. Restore prints `restore verified: …`; a second restore into the same database is refused with exit 1.
9. Stop uvicorn and the worker (the worker logs `Worker stopped` on SIGTERM) and PostgreSQL. Check the logs contain no traceback, password or secret.

A rehearsal with `TIK_ALLOW_SQLITE=1` and a SQLite `DATABASE_URL` also starts, for a quick UI check; staging refuses SQLite otherwise.

## 4. Settings

All application settings are read in `app/config.py`; blank values count as unset. `.env.staging.example` lists exactly these (a test fails when they drift), plus the deployment-only names in the second table. This is the one complete table; other documents link here.

| Setting | Default | Notes |
| --- | --- | --- |
| `TIK_ENV` | `test` | `test` or `staging`; `production` refused. `test` refuses a public `https://` `TIK_PUBLIC_URL`. The container entrypoint refuses an unset value |
| `TIK_DATA_DIR` | `.data` in the project | Originals (`objects/`), the test SQLite file and the test session key |
| `DATABASE_URL` | test: SQLite in the data directory | Staging: required, PostgreSQL (`postgresql+psycopg://…`) |
| `TIK_ALLOW_SQLITE` | off | Staging accepts SQLite only with `1`, for a local rehearsal |
| `TIK_SECRET_KEY` | test: generated `session-key` file | Staging: required, at least 32 characters. Also keys the authenticator-secret encryption; changing it invalidates enrolled authenticators |
| `TIK_PUBLIC_URL` | empty | Staging: required, `https://…` or `http://localhost`/`http://127.0.0.1` |
| `TIK_WORKERS` | `1` | `1` runs the worker in the web process; `0` when a separate `python -m app.worker` runs |
| `TIK_SEED` | test `1`, staging `0` | Synthetic demo clients |
| `TIK_SESSION_SECONDS` | `3600` | Session lifetime |
| `TIK_MAX_UPLOAD_MB` | `20` | Largest single file (MiB). PDFs are limited to 50 pages (not a setting) |
| `TIK_MIN_FREE_MB` | `1024` | Below this free space (MiB) in the data directory, `/api/ready` answers 503 and uploads are refused with `507 storage_full` |
| `TIK_PORTAL_ENABLED` | test `1`; staging `1` only with SMTP | Explicit `1` in staging without SMTP refuses to start |
| `TIK_REQUIRE_MFA` | `0` | `1` forces every staff user to enrol an authenticator |
| `TIK_BOOTSTRAP_ADMIN_USERNAME`, `TIK_BOOTSTRAP_ADMIN_PASSWORD` | empty | Create one admin when no staff user exists; that admin must change the password |
| `TIK_ANALYSIS_ISOLATION` | test `inline`, staging `process` | `process` runs the analyzer in a limited child process |
| `TIK_OCR` | `auto` | `auto` uses tesseract when installed; `off` |
| `TIK_OCR_LANGS` | `heb+eng` | tesseract languages |
| `TIK_EXTERNAL_EXTRACTOR` | `none` | `none` or `claude` (gate rule 1) |
| `ANTHROPIC_API_KEY` | empty | Secret |
| `TIK_CLAUDE_MODEL` | empty | No default model |
| `TIK_PROVIDER_PRIVACY_APPROVED` | empty | Must be `yes` for any external call |
| `TIK_EXTERNAL_CHANNELS` | empty | Comma list from `portal,paper,email,whatsapp`; empty means nothing goes out |
| `TIK_CLAUDE_TIMEOUT_SECONDS` | `120` | One external reading may take at most this long (10–600) |
| `TIK_CLAUDE_MAX_PAGES` | `20` | PDFs with more pages are not sent; they keep the local reading (1–100) |
| `TIK_EXTERNAL_ALLOW_UNCLASSIFIED` | `no` | `yes` or `no` (anything else refuses to start). With `no`, a document the local analyzer could not classify never goes out (gate rule 5) |
| `TIK_EXTERNAL_MODE` | `verify` | `verify`: every document the gate allows is read by the reader as a second opinion (it can only hold); `fallback`: only when the local reading is not sufficient (`judge.sufficient`). Wet test: `verify`; choose `fallback` only on the report's per-kind evidence ([MONITORING.md](MONITORING.md) §3a) |
| `TIK_JUDGE_ENFORCE` | `no` | `yes`: a failed deterministic check holds an automatic filing (`judge_*` codes). The judge only holds, never files. Wet test: `yes` |
| `TIK_WHATSAPP_RESTRICTED_KINDS` | `106,867,id` | WhatsApp kinds that are never filed automatically or sent out |
| `TIK_IMAP_HOST`, `TIK_IMAP_USER`, `TIK_IMAP_PASSWORD` | empty | All three switch the email connector on |
| `TIK_IMAP_PORT` | `993` | IMAP over TLS only |
| `TIK_IMAP_FOLDER` | `INBOX` | One folder |
| `TIK_IMAP_POLL_SECONDS` | `60` | At least 5 is used |
| `TIK_IMAP_MARK_SEEN` | `1` | `0` opens the folder read-only |
| `TIK_EMAIL_MAX_MB` | `25` | Largest message (MiB) |
| `WHATSAPP_APP_SECRET` | test: falls back to the session key | Staging: the webhook answers 503 until set |
| `WHATSAPP_VERIFY_TOKEN` | empty | Handshake only |
| `WHATSAPP_ACCESS_TOKEN` | empty | With `WHATSAPP_GRAPH_VERSION`, switches media downloads on |
| `WHATSAPP_PHONE_NUMBER_ID` | empty | When set, events for other numbers are ignored |
| `WHATSAPP_GRAPH_VERSION` | empty, **no default** | `vNN.N` from the Meta app. Until it is set, files sent to the number are not downloaded: they wait, and the WhatsApp card shows the connection is not complete |
| `WHATSAPP_GRAPH_BASE` | `https://graph.facebook.com` | |
| `WHATSAPP_MEDIA_HOSTS` | `lookaside.fbsbx.com` | Comma list; exact host or dot-suffix |
| `TIK_SMTP_HOST`, `TIK_SMTP_FROM` | empty | Both needed for portal codes by email outside `test` |
| `TIK_SMTP_PORT` | `587` | 465 uses TLS, otherwise STARTTLS is required |
| `TIK_SMTP_USER`, `TIK_SMTP_PASSWORD` | empty | Login when the user is set |
| `TIK_CLAMAV_HOST` | empty | When set, every file is scanned and uploads are refused while the scanner is unreachable (outside `test`) |
| `TIK_CLAMAV_PORT` | `3310` | |
| `TIK_LOG_LEVEL` | `INFO` | Read by `python -m app.worker` |

Lines starting with `#trial` in `.env.staging.example` are the first-trial values that `scripts/make_env.py` switches on: `TIK_EXTERNAL_EXTRACTOR=claude`, `TIK_CLAUDE_MODEL=claude-sonnet-5-5`, `TIK_EXTERNAL_CHANNELS=paper,email,portal` and `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes` (the owner's decision for a session with test documents only; set it back to `no` before any real document). The privacy approval and the key are never `#trial` lines. Both `app` and `worker` read these settings at start.

Deployment-only names (read by Compose, Caddy, scripts or tests, not by the app):

| Name | Used by |
| --- | --- |
| `TIK_DOMAIN`, `TIK_ACME_EMAIL`, `TIK_PROXY_MAX_BODY` (default `28MB`) | Caddy in `compose.staging.yaml` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | the `db` container; the app's URL is built from them unless `DATABASE_URL` is set |
| `TIK_EDGE_SUBNET` (default `172.30.240.0/24`), `FORWARDED_ALLOW_IPS` | the edge network and uvicorn's trusted proxies |
| `TIK_IMAGE` (default `tik:staging`) | the image to run (rollback) |
| `TIK_TEST_DB_PASSWORD` | the isolated test stack, `compose.yaml` |
| `PORT` | `scripts/dev.py` (default 3000; `--port` overrides), the entrypoint and the health check (default 8000) |
| `TIK_DEV_DEPENDENCIES` | optional extra Python path for `scripts/dev.py` |
| `TIK_TEST_POSTGRES`, `TIK_TEST_POSTGRES_URL`, `TIK_PG_BIN` | the test suite and `scripts/backup.py` |

Size limits: a request body may be at most `max(TIK_MAX_UPLOAD_MB, TIK_EMAIL_MAX_MB)` plus 2 MB, including chunked bodies; the WhatsApp webhook at most 1 MiB; a client-list import 5 MiB; Caddy `TIK_PROXY_MAX_BODY`.

## 5. Commands

| Command | What it does |
| --- | --- |
| `python -m app.manage migrate` | Applies migrations to the head (`0008`), stamping a 0.1.0 database first; creates the bootstrap admin when configured. Idempotent. The web app also migrates at startup; the worker never does |
| `python -m app.manage seed-demo` | Adds the synthetic demo clients to an empty database |
| `python -m app.manage create-admin --username NAME [--display-name TEXT]` | Creates an admin; the password is prompted twice on a terminal or read from the first line of stdin. There is no `--password` option. Does not force a password change |
| `python -m app.manage reset-password --username NAME [--reset-mfa]` | Sets a new password (the user must change it at sign-in), ends sessions, clears lockout; optionally removes the authenticator |
| `python -m app.manage list-users` | Lists staff users |
| `python -m app.manage check-reader [--file PATH] [--channel CHANNEL]` | Live self-test of the external reader through the gate (`CHANNEL` is `paper`, `email`, `portal` or `whatsapp`): PASS (exit 0), FAIL (1, with a reason), NOT CONFIGURED (2). Never prints the key; a `--file` has its ID numbers masked |
| `python -m app.manage learning-report --out PATH` | The anonymised learning report (v0.3): `PATH.json` and `PATH.md`, or `learning-report.*` inside `PATH/` when it ends with `/` or is a directory. Codes and counts only ([MONITORING.md](MONITORING.md)) |
| `python -m app.worker check` | The worker container's health check: exit 0 when the schema is at head and this host's heartbeat is recent (about 280 s) |
| `python -m app.worker` | The background worker: jobs, email poll, WhatsApp media, heartbeat. Waits for the schema head, never migrates; stops cleanly on SIGTERM |
| `python scripts/backup.py backup FILE` / `backup -` / `restore FILE` | PostgreSQL plus originals, with hashes; `--database-url`, `--data-dir` (default from the environment), `--pg-bin`, `--work-dir` (for `-`). `-` streams to stdout. Restore refuses a non-empty database or directory |
| `python scripts/backup_test.py backup .data FILE` / `restore FILE DIR` | The local SQLite test layout only, with the app stopped |
| `python3 scripts/make_env.py` | Writes a fresh `.env.staging` (mode 600, never overwrites): random secrets, asks for the domain, URL and certificate e-mail, applies the `#trial` lines of `.env.staging.example`, asks for the privacy approval and the API key without showing it |
| `sudo bash deploy/bootstrap.sh --ref main --commit SHA [--skip-firewall] [--no-update]` | Server setup: Docker (only when missing), ufw, checkout (detached at the pinned `--commit`, which must be on `--ref`), `make_env.py` when no env file exists, build, `up --wait`, readiness; safe to run again (backs up first). See [GO_LIVE.md](GO_LIVE.md) |
| `python3 scripts/smoke_staging.py --base-url URL --username NAME` | Outside-in check of a running staging server: readiness, config, 404 for test and docs routes, sign-in; ends with `SMOKE TEST PASSED` |
| `python3 scripts/start_test.py --port N`, `python3 scripts/dev.py --port N` | Test environment launcher; development server |

In the container image these are reached through the entrypoint (`web`, `worker`, `migrate`, `manage …`, `backup …`); see [DEPLOYMENT.md](DEPLOYMENT.md).

## 6. API boundaries

Mutating authenticated calls need the session's `X-CSRF-Token`. New v0.2 endpoints return errors as `{"detail": {"code", "message"}}`; older ones keep string details. The full schema is `docs/openapi.json` (generated from the test environment) or `/docs` in `test`; staging serves no schema.

| Who may call | Routes |
| --- | --- |
| Public | `GET /api/health`, `/api/config`, `/api/capabilities`, `/api/catalog`, `/api/catalog/details`, `/api/ready`; `POST /api/auth/request-code`, `/api/auth/verify` (404 `portal_disabled` when the portal is off); `POST /api/auth/staff-login`; `GET`/`POST /api/whatsapp/webhook` (verify token / HMAC signature) |
| Any session | `GET /api/me`, `POST /api/auth/logout` |
| Client with a grant, or staff | `GET /api/cases`, `/api/cases/{id}`, `POST /api/cases/{id}/uploads`, `POST /api/requirements/{id}/not-required` (from a client: a request to staff), `GET /api/documents/{id}/content` and `/preview` (client needs `can_view_documents` on the document's case) |
| Staff | Everything else under `/api/`: clients and contacts, `POST /api/intake/uploads`, `POST /api/intake/email-file`, `GET /api/inbox`, documents and triage (`assign`, `unassign`, `dismiss`, `restore`, `reanalyze`, `review`, `reopen`), `POST /api/intake/{id}/acknowledge` (clear a problem), history and audit, imports, packets, connections; `POST /api/auth/staff/password`, `/api/auth/staff/mfa/{setup,enable,disable}` |
| Admin | `GET`/`POST /api/staff-users`, `PATCH /api/staff-users/{id}` |
| `test` only | `POST /api/test/staff-login`, `/api/test/whatsapp`, `/api/test/process-jobs`, `GET /api/test/fixtures[/…]` (not registered in staging) |

`/api/health` is liveness only. `/api/ready` is readiness: database, schema at head, storage write, free space at least `TIK_MIN_FREE_MB`, worker heartbeat within the shared limit (`app.worker.health_max_age`, about 280 s by default), queue depth; 503 when a check fails. It is public by decision.

## 7. Data and local recovery (test environment)

The SQL data and the original files must be preserved together. Do not commit `.data/`. Use a new `TIK_DATA_DIR` for a clean synthetic run instead of deleting unknown data. With the application stopped, and using unused destinations outside the repository:

```bash
.venv/bin/python scripts/backup_test.py backup .data ../amos-local-backup.zip
.venv/bin/python scripts/backup_test.py restore ../amos-local-backup.zip ../amos-restored
TIK_DATA_DIR=../amos-restored python3 scripts/dev.py --port 8001
```

Backup refuses an existing output; restore refuses an existing directory; both check hashes; sessions and challenges are removed, so a restored run needs a fresh sign-in. Startup migrates an older test database automatically. For PostgreSQL use `scripts/backup.py` (section 3 step 8, and [DEPLOYMENT.md](DEPLOYMENT.md) §9).

## 8. Common symptoms

| Symptom | Meaning / next action |
| --- | --- |
| UI missing | Confirm `dist/index.html`; run `npm ci` and `npm run build` if needed |
| Startup error naming settings | Staging needs `TIK_SECRET_KEY` (≥ 32), `DATABASE_URL` (PostgreSQL) and `TIK_PUBLIC_URL`; `test` refuses a public `https://` address; the message names the variable |
| `/api/ready` answers 503 | The JSON names the failing check: database, schema not at head (run `manage migrate`), storage not writable, `disk` (free space below `TIK_MIN_FREE_MB`: free space or move old backups off the server), or no worker heartbeat (start `python -m app.worker`, or `TIK_WORKERS=1`) |
| A document stays in **מחכים לך** | Open it and read the sentence (`explanation_code` and `explanation`, from `app/explanations.py`) and the reasons. Common causes: the list has this kind from another issuer (choose the line or add a line); the line already holds a document (`slot_taken`: replace it, or add a new line); not on the list; no case for that year; two clients' IDs in one document; no ID found; the document names another client than the one it came in for (identity warning); a page missing or extra; a kind found only by the external reader; a connector document from a sender who is not an authorised contact (suggestion only); a WhatsApp 106/867/ID (restricted). "Reading…" for long means the worker is not running |
| "בקרה ולמידה" missing from the navigation, or `403 admin_only` | The page, the analytics API and the notes list are for admins only; any staff member can still send "דיווח על בעיה" |
| The learning page counts fewer documents in its lists than "מסמכים נכנסו" | Documents with no run row (received before the v0.3 upgrade, or still queued) are counted in the first number only; the page says how many |
| A document that would have filed itself waits with a `judge_*` sentence | `TIK_JUDGE_ENFORCE=yes` and one of the server's own checks failed (check digit, year, second person, duplicate file, issuer). File it by hand after checking; the check is recorded in the run row |
| `409 identity_override_blocks_request` on "בקשת השלמה מהלקוח" | The document was filed under another person's identity with an override; the request would go to the wrong client. Send it only with its own `override_reason` (the panel's "בכל זאת לבקש") |
| `409 identity_mismatch` when filing or approving | The document's identity evidence (known clients' or line owners' numbers, labelled or not, and labelled valid IDs) does not include the line owner. Check the document; to continue anyway, send `override_reason` (at least 5 characters; audited as `identity_override` and shown after filing and approval) |
| An approval was wrong | `POST /api/documents/{id}/reopen {version, reason}` puts it back to review and the line to received; both events stay in the history |
| The same file sent again | A staff or connector upload is "already received" when the same bytes are in the same case, or filed to a line (a client's portal copy only once approved), or still unfiled from the office or a connector; staff see `duplicate_of` (client and year). A dismissed copy or a client's unapproved portal upload never blocks. Portal uploads deduplicate only within the client's case |
| `409 other_owner` | A new line in another person's name (for example a spouse) needs `other_owner_reason`; an existing line with that owner does not |
| `409 move_needs_reason` | Moving a client's portal upload to another client's case needs `move_reason`; the identity check still applies |
| `507 storage_full` | Free space is below `TIK_MIN_FREE_MB`; nothing was stored. Free space on the server; retrying does not help |
| Scanned file not read | tesseract or its `heb` data is missing, or `TIK_OCR=off`; the document says so. Install tesseract, then re-run the reading with `POST /api/documents/{id}/reanalyze {version}` (the office UI has no button for it yet) |
| A mail brought nothing | Look at the inbox problems list (each has a `reason` code and a Hebrew `reason_text`; acknowledge it once handled): the attachments were unsupported (Word, HEIC, archive…), too large, damaged, rejected by the scanner, or the message had no attachment. For IMAP also check the "מייל" card for a connection error, the folder, and that the worker runs. An unreachable scanner keeps the mail unread and retries; a saved `.eml` answers 503 `scanner_unavailable`. [EMAIL_INTAKE.md](EMAIL_INTAKE.md) §6 |
| A WhatsApp download failed | The problems list gives the reason. After 5 attempts (30 s, 2 min, 10 min, 1 h) the row is `failed`: ask the sender to send again (Meta keeps media for 7 days). A red card "token rejected" pauses downloads for 15 minutes: replace the token. A host outside `WHATSAPP_MEDIA_HOSTS` is shown by name. [WHATSAPP_INTAKE.md](WHATSAPP_INTAKE.md) §7 |
| WhatsApp messages arrive but card says not connected | `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_GRAPH_VERSION` must both be set; there is no default version |
| Webhook answers 503 | `WHATSAPP_APP_SECRET` is not set (staging) |
| A staff account is locked (`423 locked`) | Five wrong attempts for one user name **from one network address** lock that address out of that account for 15 minutes; other addresses can still sign in. 50 failures from all addresses together lock the account itself. An admin resets the password (screen or `PATCH /api/staff-users/{id}`), or on the server `python -m app.manage reset-password --username NAME`; either clears the lockout. `429 throttled` is the per-address limit (20 failures in 15 minutes, any user names) and ends by itself |
| Every call answers 403 `password_change_required` / `mfa_enrollment_required` | The user must change the password, or enrol an authenticator when `TIK_REQUIRE_MFA=1`; the UI shows only that screen |
| Lost authenticator | Admin: `PATCH /api/staff-users/{id} {reset_mfa: true}`, or `reset-password --reset-mfa` |
| Created client cannot sign in to the portal | Add an authorised contact on the client page; a phone on the client row is not a grant. In staging the portal needs SMTP and a contact email |
| Requirement remains missing after another-year upload | Correct separation; inspect year/owner/issuer |
| Packet preparation returns 409 | Resolve missing/unapproved requirements or extra documents; do not bypass the gate |
| Approval returns 409 | State/version changed or identity/completeness conflicts; reload and review |
| Simulator shows unknown outcome | Reconcile the same operation by read-back; do not create another packet merely to retry |
| A document waits with `model_disagrees` ("הקריאה הנוספת לא התאימה לקריאה בשרת…") | The Claude reader read a different kind, year or owner than the server's own reading; automatic filing stopped. Both values are in the suggestion's reasons. Compare them with the document and file it (one click files with the server's values, or change them first) |
| A document's notes say the additional reading failed ("קריאה נוספת לא הצליחה כרגע; נשארה הקריאה מהשרת") although the call succeeded (`analysis.external.outcome` is `merge_failed`) | The reply arrived but merging it raised; the local result was kept untouched, so the document is exactly as with the reader off. For the developer collect the document id, `analysis.external.request_id` (from the document detail) and the log line `Merging the external reading of document <id> failed (<ExceptionType>)` (`tik logs worker`). Never send the document itself |
| A suggestion reason says "נמצא בקריאה הנוספת ולא נמצא בשרת עצמו" | A value only the Claude reader found; it pre-fills the suggestion and never files. Check it in the document before filing |
| The document-reading card on the connections page shows "יש תקלה" (`error`) while the local reading works | The Claude reader is paused for 30 minutes after a rejected key, a permission or a billing error. Documents are still read on the server. Fix the key or the balance, `tik up -d` if `.env.staging` changed, then `check-reader`: a PASS ends the pause, as does a different key or the 30 minutes passing |
| `deploy/bootstrap.sh` ends with "NOT DONE YET" (exit 3) | The app and Caddy answer on the server, but there is no valid public certificate yet. Check that the DNS record points at the server and that ports 80 and 443 are open in the provider's firewall, then `tik logs caddy --tail 50`. Caddy keeps retrying; carry on and check the padlock in a browser. Exit 1 ("STOPPED") is any other failure, with the service named |
| `check-reader` says FAIL or NOT CONFIGURED | NOT CONFIGURED lists the missing settings (extractor, key, model, approval, channels). FAIL names the cause, for example a rejected key (401), which also pauses the reader for 30 minutes until a different key is set. When the API refused the call, a line `API said: <type>: <message>` precedes it (the API's own error, at most 300 characters, keys replaced by `[key]`, shown only on the terminal): copy it and the FAIL line for the developer. A 404 means the model id was not found (check `TIK_CLAUDE_MODEL`); a timeout on the first run can be the reply format being prepared on the API's side, so run it once more. Both `app` and `worker` read the settings at start: after editing `.env.staging`, `tik up -d` |
| The worker shows "unhealthy" | `python -m app.worker check` fails: the schema is not at head, or the heartbeat stopped (a stuck job). Look at `tik logs worker` |
| `500` with `code: server_error` and a `request_id` | An unexpected error. The log line `Request <id> failed (<ExceptionType>)` with the same id names the exception type; the log never holds values. Report the id and the type |
| Upload refused 503 with a scanner message | `TIK_CLAMAV_HOST` is set but ClamAV is unreachable; uploads fail closed outside `test` |

No public deployment, real office connection or automatic supplier contact is part of this runbook.
