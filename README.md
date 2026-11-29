# Amos / Tik — isolated accounting-office CRM, release 0.1.0

Repository: `danieltinker/amos`. The Hebrew product name in the UI is **תיק / Tik**. These names refer to the same project.

**New agent: start with [AGENTS.md](AGENTS.md), then [the full handoff](docs/AGENT_HANDOFF.md).** No previous conversation is needed. The handoff links to the [product requirements](docs/PRODUCT_REQUIREMENTS.md), [architecture diagrams](docs/ARCHITECTURE.md), [runbook](docs/RUNBOOK.md), and [prioritized next work](docs/NEXT_STEPS.md).

This is the first working full-stack implementation of the office CRM and document-intake workflow. It is separate from the previous visual prototype and from the accounting office's systems.

**Use synthetic data only. This is an isolated test build, not an approved production service.** `TIK_ENV=production` is rejected at startup. No real messages are sent and no Liram database or dashboard is accessed.

## Run the included build

Requirements: Python 3.12. The release ZIP includes the built React UI, so Node is only needed when changing the frontend.

1. Clone `https://github.com/danieltinker/amos.git` and open a terminal in `amos`. Alternatively, extract the release ZIP and enter its `tik-crm` directory.
2. Run `python3 scripts/start_test.py --port 8000`.
3. Open `http://127.0.0.1:8000`.

First run creates `.venv` and installs pinned packages from the Python package registry. It does not change Gatekeeper or other security settings. Windows: use `py -3.12 scripts/start_test.py --port 8000` when Python is installed through the Windows launcher.

Staff test access: select **צוות המשרד**, then one of four test employees. Client test access: use `0500000001`, `0500000002`, or `0500000003`; the isolated SMS substitute displays a test code and an autofill button. These mechanisms are deliberately unsuitable for public hosting. Bind to loopback or a protected test network only.

## What works now

- FastAPI service with persisted SQL records and immutable, hash-verified local file objects.
- React/TypeScript RTL office workspace and separate simple client portal.
- Client creation, annual cases, document requirements, previous years and profit suggestions strictly above ₪70,000.
- CSV/XLSX comparison preview and explicit apply; absent clients are retained, identifiers preserve leading zeroes.
- Sessions, CSRF checks, verified-contact test login, per-case grants and document authorization.
- Actual single/batch PDF/JPEG/PNG uploads, per-file progress, persistent receipts, failure handling and idempotent retries.
- Durable processing jobs, bounded retries, expired-lease recovery, exact requirement matching, human exceptions and versions.
- Source PDF preview with native multipage navigation, field review, approval and correction history.
- A signed WhatsApp webhook receiver that persists events; the live media connector is intentionally disabled.
- A separate WhatsApp fixture simulator feeding the shared ingestion service; unknown senders and sensitive document classes do not silently complete requirements.
- A bounded Claude adapter is included but not connected or live-tested. Exact synthetic fixture hashes provide known extraction outputs; arbitrary uploads go to manual review.
- An approved annual-data packet and Liram contract simulator, including idempotent operation identity, lost-response simulation and read-back.

## What is not proven or finished

This release does **not** prove OCR accuracy, live WhatsApp delivery/media download, SMS delivery, Liram integration, production security, or statutory report correctness. It does not post income/expenses, calculate tax, optimize pension deposits, produce official 1301/DAT/VAT returns, submit reports, or make payments.

The test runtime uses SQLite; PostgreSQL support and Docker Compose configuration are included, but the PostgreSQL/container path has not been executed in this environment. The isolated launch must pass that path before four-employee client acceptance. Local SQLite plus original-file backup/restore is tested. Private object storage, malware scanning, managed authentication/MFA, contacts administration, PostgreSQL/object-store recovery, migration tooling and full mobile/accessibility testing remain release gates. HEIC, mixed-document page splitting and robust image OCR are not yet implemented. The current review UI uses browser PDF rendering; its support must be tested on the clients' actual devices.

The source is a first vertical slice. The frontend still needs division into feature modules and generated API types; it is not presented as a completed production codebase.

## Development

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
npm run typecheck
npm run build
.venv/bin/python -m pytest -q
python3 scripts/dev.py --port 8000
```

Database and original files live under `.data/` and are excluded from Git and release archives. Keep the directory to preserve test state. Test fixtures under `fixtures/` are synthetic and carry a conspicuous invalid-for-submission marker. `scripts/generate_fixtures.py` additionally needs ReportLab and is not required to run the packaged build.

This initial repository intentionally includes the small prebuilt `dist/` UI so the Python-only quickstart works. After frontend changes, rebuild it and commit the generated output together with its source. Do not hand-edit the bundle. `docs/releases/v0.1.0-original-manifest.json` records the original ZIP's hashes and original local commit; it is historical provenance, not a manifest of the current repository.

For the separate PostgreSQL test stack, set an isolated `TIK_TEST_DB_PASSWORD` and run `docker compose up --build`. Database ports are not published and the app binds to loopback. This is a test recipe, not a production deployment manifest.

## Proof and next gates

Read `docs/TEST_REPORT.md`, `docs/IMPLEMENTATION_PLAN.md`, and `docs/LIRAM_CUSTOM_INTERFACE_SOW_HE.md`. The current OpenAPI description is included in `docs/openapi.json`; it documents our implementation, not a vendor API.

The sequence is: finish our isolated application → establish measured reliability on representative permitted documents → obtain client acceptance → agree the fixed-scope Liram interface → test it against a disconnected Liram copy → obtain approval for a small real-system pilot. A simulator pass never substitutes for the vendor integration proof.
