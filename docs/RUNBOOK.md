# Local test and verification runbook

Scope: synthetic data on an isolated developer machine. This is not a deployment guide for the office or a public server. The application rejects `TIK_ENV` values other than `test`.

## Quickstart from GitHub

Requirements: Python 3.12; Git. The initial repository includes the prebuilt frontend, so Node is optional unless rebuilding it.

```bash
git clone https://github.com/danieltinker/amos.git
cd amos
python3 scripts/start_test.py --port 8000
```

Open `http://127.0.0.1:8000`. First run creates a local `.venv` and installs pinned dependencies. Keep this process running during the test; stop it with Ctrl+C. No public preview/hosted service is included by cloning.

If a failed first dependency install left a partial `.venv`, repair it with `.venv/bin/python -m pip install -r requirements.txt` before restarting. The launcher currently detects the interpreter's presence rather than independently checking installation completeness.

Linux is the previously tested platform. macOS follows the same shell commands but needs its own smoke test. Windows can invoke Python through `py -3.12`; native-Windows file-durability behavior has not been validated. `storage.py` uses POSIX directory fsync. Use a separately verified WSL/container path or implement/test portability before promising native Windows support.

## Test identities and data

| Role | Access |
| --- | --- |
| Office employee | Choose **צוות המשרד**, then one of four test employees |
| Synthetic client Maya | `0500000001` |
| Synthetic client Noam | `0500000002` |
| Synthetic client Dana | `0500000003` |

The login flow exposes a test OTP/autofill helper. No SMS is sent. Each client has explicit grants for synthetic 2025 and 2024 cases. Use 2025 for the primary fixture walkthrough; defaults intentionally reflect the seeded test year, not today's calendar year.

Do not replace these seed values with real names, IDs, contacts or documents. Creating a new Client row does not create a Contact/Grant or give that person a working portal login.

## Reproduce the demonstrated workflow

1. Log in as a test employee; open Maya's 2025 case. Confirm annual profit is ₪82,500 and the office's missing-expense suggestions appear.
2. Upload `fixtures/106.pdf` and `fixtures/provident.pdf`. These are conspicuously invalid synthetic forms. Wait for two persisted receipts and worker processing.
3. Open the 106. Inspect the two-page original beside source values/codes. Observe that Liram destination codes are unverified.
4. Check owner, year, issuer, completeness and values; approve each document. Received and approved counts should differ until the human reviews finish.
5. Prepare the annual data packet, approve it, then execute through the simulator. Exercise the simulated lost-response option and read-back using the same packet.
6. Log out; enter the client portal with the test OTP. Confirm the 2025 materials persist after refresh, and switching to 2024 shows a separate incomplete case.
7. Upload the same bytes again: expect a duplicate receipt, not a second logical document. Try an old-year or other-person fixture and confirm it does not silently complete the current requirement.
8. In the office test area, inject WhatsApp fixture material. A 106/867/ID or unknown class remains restricted; an unrecognized sender cannot choose a customer automatically.

Arbitrary valid PDFs/photos remain available for manual review. Successful fixture extraction is not real OCR. The simulator's success means contract logic worked locally; it is not Liram entry or a generated tax report.

## Development and automated checks

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
npm run typecheck
npm run build
.venv/bin/python -m pytest -q
```

For recorded results, use `.venv/bin/python -m pytest -q --junitxml=test-results/api.xml`. There is no Playwright end-to-end suite in this baseline; the original browser walkthrough is separately documented. The suite creates temporary synthetic databases and does not need provider credentials.

Read `TEST_REPORT.md` for the original 11 November evidence and `REPOSITORY_IMPORT_VERIFICATION.md` for the repository-preparation checks. Do not upgrade pinned packages casually while establishing a reproducible baseline.

`scripts/generate_fixtures.py` needs ReportLab in addition to the runtime requirements. Regenerating a PDF changes its identity unless the bytes are identical. Update and validate the fixture manifest deliberately; do not regenerate merely to get the test suite to pass.

## Configuration actually implemented

| Setting | Behavior |
| --- | --- |
| `TIK_ENV` | Defaults to `test`; all other values rejected |
| `TIK_DATA_DIR` | Defaults to `.data` under the project; contains private objects and local session key |
| `DATABASE_URL` | Defaults to SQLite at `.data/test.sqlite`; SQLAlchemy URI for isolated alternatives |
| `WHATSAPP_APP_SECRET` | Signed-event test verification secret; falls back to local secret in this build |
| `PORT` | Default for `scripts/dev.py`; `--port` overrides |
| `TIK_DEV_DEPENDENCIES` | Optional developer-only Python path; not needed for the normal virtualenv |

`Settings` also defines 20 MiB maximum file bytes, 50 PDF pages and one-hour sessions. These are not separately exposed environment knobs. The fixture extractor is hardcoded by `create_app()`. There is no supported environment-variable switch to enable Claude or live Liram.

The Claude source adapter requires an explicit key, model and privacy approval argument if integrated later. Do not put keys in code, docs, chat, Git or browser bundles. Provider setup must follow the pre-extraction gate in `NEXT_STEPS.md`.

## Useful API boundaries

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Test environment/version liveness marker |
| `GET /api/capabilities` | Honest current enabled/disabled capabilities |
| `POST /api/test/staff-login` | Insecure-by-design test employee selector; remove from public deployments |
| `POST /api/auth/request-code`, `/api/auth/verify` | Test client challenge and session |
| `GET /api/cases` | Cases scoped to the authenticated role/grants |
| `POST /api/cases/{id}/uploads` | Multipart `file` plus `upload_id`, authorized receipt |
| `GET /api/documents/{id}/content` | Authorized original file, hash checked |
| `POST /api/documents/{id}/review` | Versioned office review |
| `POST /api/imports/preview`, `/api/imports/{id}/apply` | Deterministic preview then explicit apply |
| `POST /api/whatsapp/webhook` | Signed event persistence; media is not fetched |
| `POST /api/cases/{id}/packets`, `/api/packets/{id}` | Prepare, approve and execute simulator packets |

Use the shipped OpenAPI snapshot or local `/docs` for complete schemas. Mutating authenticated endpoints require `X-CSRF-Token` from the session. Health returning `ok` is not a full dependency/readiness probe.

## Data and local recovery

The SQL metadata and private object files must be preserved together. Do not commit `.data/`. The SQL layer currently uses `create_all`, which cannot migrate an existing schema. Use a new `TIK_DATA_DIR` for a clean synthetic run instead of deleting unknown user data.

With the application stopped, and using unused destinations outside the repository:

```bash
.venv/bin/python scripts/backup_test.py backup .data ../amos-local-backup.zip
.venv/bin/python scripts/backup_test.py restore ../amos-local-backup.zip ../amos-restored
TIK_DATA_DIR=../amos-restored python3 scripts/dev.py --port 8001
```

Backup refuses an existing output file; restore refuses an existing directory. It checks DB and object hashes and removes sessions/challenges from the snapshot. A restored run requires a fresh sign-in. This tool supports the default local SQLite layout only, not arbitrary `DATABASE_URL` databases or a remote object store. Keep backups confidential even when outside Git.

## PostgreSQL/container path: still a gate

The supplied `compose.yaml` uses PostgreSQL 17, a private internal Docker network, volumes and a loopback app port. Configure an isolated `TIK_TEST_DB_PASSWORD` through your local secret mechanism, then run `docker compose up --build`. Never commit that value.

This path has not been accepted merely because a YAML file exists. Verify startup/schema creation, real uploads, four-session conflicts, queue recovery, duplicate operations, restart and DB-plus-object restore. The current SQLite backup tool does not cover it. The internal network deliberately has no implicit provider egress; design separate explicit egress for permitted test integrations.

## Common symptoms

| Symptom | Meaning / next action |
| --- | --- |
| UI missing | Confirm `dist/index.html`; run `npm ci` and `npm run build` if needed |
| Uploaded file gets no extracted values | Expected for nonfixture bytes; inspect manually, do not assume Claude ran |
| Created client cannot log in | Contact/grant enrollment is unfinished; no grant is inferred from the Client phone field |
| Requirement remains missing after another-year upload | Correct separation; inspect year/owner/issuer |
| Packet preparation returns 409 | Resolve missing/unapproved requirements or extra documents; do not bypass the gate |
| Approval returns 409 | State/version changed or identity/completeness conflicts; reload and review |
| Simulator shows unknown outcome | Reconcile the same operation by read-back; do not create another packet merely to retry |
| WhatsApp webhook accepted but no document appears | Current receiver stores only media IDs; live media connector is not implemented |
| New schema fields do not appear | `create_all` is not a migration engine; implement migration or use a new isolated data directory |

No public deployment, real office connection or automatic supplier contact is part of this runbook.
