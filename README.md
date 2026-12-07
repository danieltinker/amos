# Amos / Tik — accounting-office CRM and document intake, release 0.2.0 + v0.3 wet-test build

Repository: `danieltinker/amos`. The Hebrew product name in the UI is **תיק / Tik**. These names refer to the same project.

**New agent: start with [AGENTS.md](AGENTS.md), then [the full handoff](docs/AGENT_HANDOFF.md).** No previous conversation is needed.

Tik is a CRM and document-intake system for an Israeli accounting and tax office with four employees. Clients' tax documents (forms 106, 867, provident-fund certificates and so on) arrive on paper, by email, by WhatsApp or through a client portal. Tik stores each original unchanged, reads it on its own server to find the form type, tax year and ID numbers, and either files it to the right client's annual case as *received, awaiting office review* or puts it in the office inbox with a one-click suggestion. A person still checks and approves every document. Tik does not calculate tax, post to the books or file anything.

**Use synthetic data only in this repository.** Release 0.2.0 has two environments:

- `test` (the default): an isolated build with synthetic demo clients, test sign-in buttons and test tools. Bind it to loopback or a protected test network only.
- `staging`: a protected installation for the office to try with real staff accounts, PostgreSQL, HTTPS and backups. It is not production. `TIK_ENV=production` is refused at startup until the client has accepted the system. No real messages are sent by Tik and no Liram database or dashboard is accessed.

## Run the test environment

Requirements: Python 3.12. The repository includes the built React UI, so Node is only needed when changing the frontend. For reading scans and photos, install `tesseract` with the Hebrew (`heb`), English (`eng`) and `osd` data; without it, PDFs with a text layer are still read and scans are kept for staff with a reason.

1. Clone `https://github.com/danieltinker/amos.git` and open a terminal in `amos`.
2. Run `python3 scripts/start_test.py --port 8000`.
3. Open `http://127.0.0.1:8000`.

The first run creates `.venv` and installs the pinned packages from `requirements.txt`; later runs start at once. Windows: `py -3.12 scripts/start_test.py --port 8000` (native Windows is untested; see the [runbook](docs/RUNBOOK.md)).

Staff test access: open **כניסת בדיקה** on the sign-in page and pick one of four test employees. Client test access: use `0500000001`, `0500000002` or `0500000003`; the test environment shows the code on screen. Then try **הוספת מסמכים** with files from `fixtures/he/` (synthetic Hebrew forms) and watch them appear in **דואר נכנס**. The [runbook](docs/RUNBOOK.md) has a step-by-step walkthrough.

## What works, in plain terms

Each item is backed by automated tests; the [v0.2 test report](docs/TEST_REPORT_v0_2.md) names them.

- **One inbox for every channel.** Staff add documents that came by email, by WhatsApp or on paper through one "add documents" dialog, with or without saying whose they are. Clients upload in the portal. All of it lands in one inbox with three tabs: waiting for you, to check and approve, done.
- **Local reading.** PDFs with a text layer are read directly (including Hebrew stored in reversed order); scans and photos go through Hebrew OCR. Rules recognise 22 catalog document kinds, the tax year, ID numbers with their labels, and the issuer. Nothing is sent anywhere to do this.
- **Optional reading with Claude.** Off by default. When the office switches it on, documents from the allowed channels that pass the pre-extraction gate are also sent to Anthropic's API; automatic filing is still decided from the server's own reading alone. The reply can only pre-fill what staff see (marked as coming from the additional reading) or stop an automatic filing, for example when it reads a different form, year or ID number than the server did; it never causes one, and nothing in a reply leaves a document worse off than the server's reading alone. `python -m app.manage check-reader` tests the setup and prints PASS or FAIL. It has never been run against the real API.
- **Filing and suggestions.** A document is filed automatically only when the ID number in the document, the kind and the year point to exactly one requirement of a case. Otherwise staff see a suggestion ("add it to the list and file", "open the 2025 case", "choose a client", "new client") with the reasons, and one click files it. Staff can dismiss a document as not relevant and undo that. Before filing or approving, the system checks the ID numbers it found in the document against the person the line is for; when they disagree, or when a new line is in another person's name, or a client's upload is moved to another case, a person can still go ahead but must write a reason, which is recorded. A document with no readable ID is not blocked, so staff still check by eye. Clients see only what they uploaded themselves and documents the office has filed and approved. A line that already holds a document can be replaced or doubled, and an approval can be reopened with a reason.
- **Email intake.** A saved `.eml` message can be uploaded now. An IMAP mailbox connector (TLS, read-only or mark-as-read, never deletes mail) is built and switched on by configuration. Attachments that cannot be used (Word files, HEIC photos, archives…) are listed as problems with a Hebrew reason.
- **WhatsApp Business intake.** A webhook for Meta's WhatsApp Cloud API (handshake and signed deliveries) and a worker that downloads media with retries are built and switched on by configuration. Sensitive or unrecognised WhatsApp documents (by default 106, 867 and ID cards) are never filed automatically and never leave the server.
- **Staff sign-in.** Personal accounts with password rules, lockout, an optional authenticator app, forced password change, an admin users screen and command-line tools (`python -m app.manage …`).
- **Clients and contacts.** Client list and page, annual cases, requirements, "not required" with a reason, authorised contacts for the portal, client-list import with preview, and a client's "I don't have this document" request that staff answer.
- **Deployment package, proven in CI.** A container image, a staging Compose stack (PostgreSQL 17, app, worker, Caddy for HTTPS, optional ClamAV), database migrations, readiness and worker health checks, a PostgreSQL backup and restore tool, and a go-live kit (`scripts/make_env.py`, `deploy/bootstrap.sh`, `scripts/smoke_staging.py`, [GO_LIVE.md](docs/GO_LIVE.md)). On GitHub Actions the stack job runs on every push; run 46328935088 was the first green one, and run 46334697593 is green on `e8695bd`. In it the image was built and the whole stack started on a fresh runner, a document was filed, a scan was read by OCR inside the container, and a backup was restored ([test report](docs/TEST_REPORT_v0_2.md) §9).
- **v0.3 wet-test measurements (built and tested; never run on real documents or against the real Claude API).** A reader mode: `TIK_EXTERNAL_MODE=verify` (the default and the wet test's setting) has Claude check every document the gate allows; with enforcement on, a document the gate allowed files itself only when that second reading arrived and agreed, otherwise it waits (`reader_unavailable`); `fallback` asks only when the server's own reading is not sufficient, and is to be switched on only on the per-kind evidence the report collects (the sixth independent verification showed a confidently misread document would file unseen in `fallback`); a judge between reading and filing that can only hold (`TIK_JUDGE_ENFORCE=yes`: a failed check on the server's own reading stops an automatic filing, never causes one); one record per processing attempt and one per staff correction, codes and numbers only; a "דיווח על בעיה" button for staff; an admin page "בקרה ולמידה" with the numbers, per-kind evidence for `fallback`, a drill-down and a CSV; a client-list importer that finds the header row, picks the sheet and skips bad rows; and an anonymised learning report (`python -m app.manage learning-report`). How to read them and turn them into new rules: [MONITORING.md](docs/MONITORING.md).
- **Everything from 0.1.0:** versioned review and approval beside the original, received versus approved, duplicate detection, four concurrent staff without silent overwrites, and the annual packet with the Liram contract **simulator**.

## What is not proven

These were not run, or were run only against simulations:

- **No real server yet.** The stack ran only on a CI runner with an internal certificate for `tik.localhost`: no real domain, no public certificate, no Docker install or firewall step of the bootstrap, no restore drill on the real host.
- **No real mailbox, WhatsApp account, SMTP server, ClamAV or Anthropic API** was used. Each was tested against a simulated server or a mock transport; the owner's first `check-reader` run will be the first real Claude call.
- **No real client document** was read. The analyzer's results on the synthetic set say the code paths work; they are not accuracy on real forms. The rules and the catalog wording are drafts for the accountant to review.
- **Independent verification.** Five passes, a re-check and a last check (`c8931b3`, `a0670c5`, `2c01d0c`, `660588a`, `e8695bd`, `323a4f6`, `820e6f4`) found issues that were fixed with tests. The third pass judged the system fit for a protected staging trial with test documents and not yet for real client documents; the fourth and fifth checked the Claude reader and the go-live checklist against a mock of the API (in 1,808 plus 1,748 differential runs the reader never made a document file). Not confirmed by a verifier: fix round 5 and the last UI touches, and the bootstrap and readiness changes, which rest on tests and CI ([test report](docs/TEST_REPORT_v0_2.md) §8, §10, §11).
- **v0.3 evidence** is in [TEST_REPORT_v0_3.md](docs/TEST_REPORT_v0_3.md): both suites (final: SQLite 1231 passed, PostgreSQL 16.2 1236 passed, on `9608475`), the integration session, and the sixth independent verification's three passes with each finding's status. The verifier's final check found no way to file a wrong document under the trial settings (`verify`, enforcement on) with an honest, complete reply; the `reader_unavailable` rule came after it and rests on its own tests. One known gap remains: an employer-issued form whose client number has no readable label is stopped only by the second reading (W17), so the office checks every automatically filed form's person and stays in `verify`. CI for the deployed commit: the latest run under "Actions".
- **The v0.3 measurements have only seen synthetic data.** The page, the records and the report were checked on the test environment with the synthetic samples and with the reader simulated (a mock of the API); the first real numbers will come from the wet test. The judge's checks were tuned on synthetic IDs that fail the check digit on purpose.
- **No device testing** with the four employees or with clients on their phones; the UI was walked through in headless Chrome only.
- Microsoft 365 mailboxes cannot be connected (no OAuth). HEIC photos, multi-document PDFs and joining several photos into one document are not supported.
- No income/expense posting, tax calculation, official 1301/DAT/VAT output, submission or payment. The Liram part is a simulator.

The full list, with what must happen before real client documents go in, is in [NEXT_STEPS.md](docs/NEXT_STEPS.md).

## Development

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest -q                       # SQLite
TIK_TEST_POSTGRES=1 .venv/bin/python -m pytest -q   # a real PostgreSQL via pgserver
npm ci
npm run typecheck
npm run build
python3 scripts/dev.py --port 8000
```

The database and original files live under `.data/`, which is excluded from Git. Test fixtures under `fixtures/` are synthetic and carry a conspicuous invalid-for-submission marker. The prebuilt `dist/` UI is tracked so the Python-only quickstart works; after frontend changes, rebuild it and commit it together with its source. `docs/releases/v0.1.0-original-manifest.json` is historical provenance for 0.1.0, not a manifest of the current repository.

## Documents

| Document | For |
| --- | --- |
| [AGENT_HANDOFF.md](docs/AGENT_HANDOFF.md) | Decisions, code map, readiness, behaviour to understand before editing, open questions |
| [PRODUCT_REQUIREMENTS.md](docs/PRODUCT_REQUIREMENTS.md) | The desired product (not a feature list) |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Diagrams of the current code and the target boundaries |
| [RUNBOOK.md](docs/RUNBOOK.md) | Running the test environment, the staging rehearsal, settings, commands, symptoms |
| [DEPLOYMENT.md](docs/DEPLOYMENT.md) | Step-by-step staging installation for the person who runs the server |
| [EMAIL_INTAKE.md](docs/EMAIL_INTAKE.md), [WHATSAPP_INTAKE.md](docs/WHATSAPP_INTAKE.md) | The two connectors: setup, behaviour, limits, sources |
| [STAFF_ACCESS.md](docs/STAFF_ACCESS.md) | Sign-in, accounts, authenticator, what is logged |
| [DOCUMENT_ANALYSIS.md](docs/DOCUMENT_ANALYSIS.md) | The local analyzer: rules, bounds, measured results, weak spots |
| [USER_GUIDE_HE.md](docs/USER_GUIDE_HE.md) | Hebrew guide for office staff |
| [MONITORING.md](docs/MONITORING.md) | The wet test's page, records and learning report, and the loop from report to a new rule |
| [plan/V0_3_WET_TEST_SPEC.md](docs/plan/V0_3_WET_TEST_SPEC.md) | The v0.3 wet-test specification |
| [TEST_REPORT_v0_3.md](docs/TEST_REPORT_v0_3.md) | Evidence for the v0.3 wet-test build |
| [TEST_REPORT_v0_2.md](docs/TEST_REPORT_v0_2.md) | Evidence for 0.2.0; [TEST_REPORT.md](docs/TEST_REPORT.md) is the 0.1.0 record |
| [NEXT_STEPS.md](docs/NEXT_STEPS.md), [IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) | Backlog, gates and the staged plan |
| [plan/V0_2_SPEC.md](docs/plan/V0_2_SPEC.md) | The specification 0.2.0 was built against, with an "as built" section |
| [LIRAM_CUSTOM_INTERFACE_SOW_HE.md](docs/LIRAM_CUSTOM_INTERFACE_SOW_HE.md) | Hebrew scope for the later Liram interface |

`docs/openapi.json` describes our own API (generated from the test environment, so it includes `/api/test/*`); it is not a vendor API.

The sequence remains: finish and measure the independent application → measured reliability on representative permitted documents → client acceptance → agree the fixed-scope Liram interface → test it against a disconnected Liram copy → a separately approved small real-system pilot. A simulator pass never substitutes for the vendor integration proof.
