# Start here

This repository is Amos, branded **תיק / Tik** in the Hebrew UI. It is a CRM and document-intake system for an Israeli accounting and tax advisory office, at release **0.2.0** plus the v0.3 wet-test build (`docs/plan/V0_3_WET_TEST_SPEC.md`, `docs/MONITORING.md`): an isolated `test` environment and a protected `staging` environment. It is not an approved production service. Read these files before changing code:

1. `docs/AGENT_HANDOFF.md` — context, decisions, current evidence, code map and behaviour to understand before editing.
2. `docs/PRODUCT_REQUIREMENTS.md` — desired behavior, including features not implemented yet.
3. `docs/ARCHITECTURE.md` — current implementation versus intended deployment.
4. `docs/RUNBOOK.md`, `docs/TEST_REPORT_v0_3.md` (all three passes of verification 6 and the final counts; and `docs/TEST_REPORT_v0_2.md` for 0.2.0) and `docs/NEXT_STEPS.md` — reproduce the evidence and pick the next milestone.
5. When your change touches them: `docs/DEPLOYMENT.md`, `docs/EMAIL_INTAKE.md`, `docs/WHATSAPP_INTAKE.md`, `docs/STAFF_ACCESS.md`, `docs/DOCUMENT_ANALYSIS.md`.

## Scope and invariants

- Build and validate independently of the office's systems. Use synthetic data in this public repository.
- No office DB access/copy, office WhatsApp cutover, customer-data transfer, Liram contact/purchase, financial posting, filing or payment is authorized by this repository. Those are later explicit project gates. Routine local implementation and tests may proceed without repeated permission requests.
- The sequence is independent product proof, client acceptance, agreed Liram interface, disconnected vendor-copy verification, then a separately approved limited live pilot.
- `TIK_ENV` accepts only `test` and `staging`; `production` is refused at startup. Do not weaken that refusal, and do not remove the `TIK_ENV=test` guard or expose test-login/OTP-outbox endpoints (`/api/test/*`) outside `test` to make a demo easier. `test` also refuses a public `https://` `TIK_PUBLIC_URL`.
- Documents are read on our own server by the local analyzer (`app/analysis/`). The exact-hash fixture extractor runs only in `test`. The Claude adapter is an opt-in external reader, off by default. The Liram module is a simulator, not an existing vendor API.
- No document bytes leave the server unless `decide_route` in `app/routing.py` allowed it **before** the call. The gate reads only settings, the channel and the local classification, never model output or document text; an unclassified document stays local unless the office opted in (`TIK_EXTERNAL_ALLOW_UNCLASSIFIED`). Every new external call goes through it, and a test must prove it.
- Model and analyzer output is untrusted data. It cannot choose permissions, destination accounts, target tax codes, tools or financial actions.
- Preserve originals, case/year/owner/issuer identity, source evidence, corrections, approvals and operation IDs. Receipt, approval, posting, report generation and filing are separate events. Automatic filing may set `received`, never `approved`.
- A sender (phone, email address) is a hint about who is writing, not proof of whose document it is. Connectors never choose a case.
- A document that names another person is never filed or approved under someone else without a recorded override reason (`identity_mismatch`, `identity_override`). Automatic filing is decided from the local reading alone: an external reader's reply can pre-fill what staff see or stop a filing (`model_disagrees` when it contradicts the local kind, year or owner; `model_kind` and `model_owner` when only it found the kind or the owner), never cause one.
- **The wet test runs in `verify`.** `TIK_EXTERNAL_MODE` defaults to `verify`; `fallback` must never become a default again, because a confidently misread document that looks "sufficient" files with no second look (verification 6, W1). Every run row records `local.sufficient`; `fallback` is switched on only on the report's per-kind evidence (`analytics.fallback_evidence`) and only after an owner number with no readable label counts as not sufficient (W17). In `verify` with enforcement on, a document the gate allowed files automatically only when a second reading arrived and agreed (`judge.reader_check`, hold `reader_unavailable`); do not weaken that.
- **The judge can only hold.** `app/judge.py` decides whether a filing the local-only rule would make, or a filing into a line chosen at upload, may go ahead; it can return `hold`, never cause a filing. A client number that appears only as an employer, deductions-file or company number is not the owner (`owner_context`, `judge_owner_context`), and a reply listing the owner's number under such a category disagrees (`owner_role`). The recorded verdict is never `pass` when a check failed (`judge.seal`). Nothing may file a document that the local reading alone would not file, whatever `TIK_EXTERNAL_MODE`, `TIK_JUDGE_ENFORCE` or a reply says.
- **Run rows, corrections, analytics, the CSV and the learning report carry no text**: codes, numbers and booleans only; no document text, names, issuers, file names or ID numbers (for the owner only whether it was equal). The learning report has no document ids either, and writes per-kind counts below 3 as "<3" (a rare kind in a small office points at one person). Staff notes are free text, stay on the server, are listed only to admins and never enter the CSV or the report. Tests seed names and numbers and assert none leak; keep them.
- **Codes live in lists.** A new decision, route, reader, stage, judge-check, correction or importer code goes into its backend list (`app/explanations.py`, `routing.ROUTE_REASONS`, `pipeline.RUN_STAGES`/`READER_OUTCOMES_OWN`, `claude_reader.ERROR_CODES`, `judge.CHECK_CODES`, `corrections.CATEGORIES`, `importer.REJECT_CODES`) and gets plain Hebrew in `frontend/src/lib/codes.ts`; `tests/test_v03_integration.py` fails otherwise.
- Every processing attempt, failed or not (including an exhausted retry budget), leaves one `pipeline_runs` row; every staff action that files, moves, removes, dismisses or approves leaves one `corrections` row. The server never rewrites its own rules: learning happens in the repository from the anonymised report.
- Never invent accounting codes or imply fixture tests establish tax correctness. Professional rules and target mappings need accountant/vendor validation.
- Use supported Liram bulk interfaces later; no direct writes to undocumented vendor tables. RPA is not the default.

## Implementation and verification

- Keep a modular monolith; avoid premature distributed services.
- Settings are declared once, in `app/config.py`. `.env.staging.example` must list exactly the settings the app reads (`tests/test_deploy_settings.py` fails when they drift).
- Schema changes are Alembic migrations in `migrations/versions/`, never `Base.metadata.create_all()`. Migrations run from `python -m app.manage migrate` and at web-app startup (`create_app`); `python -m app.worker` never migrates and waits for the schema head.
- Run both test suites before you finish, and record the exact environment, results and untested paths:
  - `.venv/bin/python -m pytest -q` (SQLite);
  - `TIK_TEST_POSTGRES=1 .venv/bin/python -m pytest -q` (a real PostgreSQL through `pgserver`, from `requirements-dev.txt`).
- CI (`.github/workflows/ci.yml`: SQLite, PostgreSQL 17, frontend, image build, and the staging stack end to end) is the required evidence for a change to the image, compose files, `deploy/` or the worker; a local run does not replace it. Record the run number.
- The worker's container health check is `python -m app.worker check`; keep it passing. `python -m app.manage check-reader` is the live self-test of the external reader (PASS 0, FAIL 1, NOT CONFIGURED 2); tests never call the real API.
- For frontend changes also run `npm run typecheck` and `npm run build`. The checked-in `dist/` directory supports the quickstart. Rebuild it from source; do not edit it directly.
- Do not modify `tests/test_system.py` or `tests/test_backup.py` (the 49 v0.1.0 baseline tests) unless a decision changes the behaviour they assert.
- Synthetic fixture hashes are in `fixtures/manifest.json`. Do not change a fixture PDF without deliberately updating its expected hash and evidence. New synthetic samples go in new files (`fixtures/he/`, `fixtures/email/`).
- Tests use synthetic data and no network. Logs carry exception types (and a request id), never document text, codes, secrets or SQL values. No bare 500: unexpected errors become `500 {code: server_error, message, request_id}`. Keep `hide_parameters=True` on the engine, and tracebacks only in `test` (PostgreSQL's own error text quotes row values).
- Do not commit `.data/`, `.venv/`, `.env.staging`, credentials, actual customer exports, uploads or database backups.
- Keep the documentation's implemented/simulated/unverified distinction accurate. A failed connector must leave a visible exception and preserve the original.
