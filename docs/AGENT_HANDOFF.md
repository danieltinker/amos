# Full handoff for an agent with no previous context

Handoff prepared 29 November 2026. Application baseline: **0.1.0**, implemented and originally tested 11 November 2026. Read this document as an engineering handoff, not a production-readiness certificate.

## 1. What we are building and why

Amos is the repository name. **תיק / Tik** is the Hebrew product name. The customer is an Israeli accounting and tax advisory office with **four employees working concurrently**, mostly nontechnical clerks and tax advisers. Customers currently bring physical material, and the office compares yearly customer lists manually. The product should reduce collection, sorting, missing-material reminders, retyping and repeated work in accounting dashboards.

The eventual experience is: a customer sees exactly what is missing, uploads from a simple portal or an eligible WhatsApp conversation, receives a truthful saved confirmation, and the office reviews proposed data next to the original. An authorized employee approves a complete packet. A supported Liram interface then performs bulk entry, calculation and exports, with verified results returned to this CRM.

The product is not a new tax engine. Liram remains the intended system for ledger entries, official tax calculation and official report generation. The CRM owns workflow, material, evidence, human decisions and saved report lineage.

## 2. Decisions that override earlier ideas

1. **Build and prove outside the office first.** Access to the office database is reported to exist, but is not needed now. The early idea of trying a live write before completing the product was superseded.
2. Finish the independent application and measured test environment; obtain client acceptance; then agree Liram's exact interface and test it in a disconnected, licensed copy; only then run a specifically approved live pilot.
3. A **fixed-scope, one-time-price custom development engagement with Liram** is preferred to dashboard automation. Licensing, upgrades, support and future-year compatibility are separate commercial questions. No supplier engagement or payment has happened.
4. Two primary client intake channels: the portal and one office WhatsApp Business number. Staff uploads remain available. Gmail was discussed earlier and is now deferred.
5. The core workflow is deterministic. Claude may propose document classification and extracted fields; it does not execute actions or run an autonomous agent inside the CRM.
6. Incoming material may be processed immediately. The annual vendor operation waits for all required material to be reviewed and the books to be ready. Periodic bookkeeping is independent and need not wait for the annual case.
7. Start with simple individual/self-employed cases. Partnerships and companies follow dedicated implementation and tests. A dropdown containing those entity types does not mean they are supported end to end.
8. A capital-declaration requirement is only a manual flag in initial scope. The complete declaration workflow is deferred.

## 3. Context about the office and vendor

User-reported installed products: Ramplus/Ram Management/Ram Documents, Hatzharonit, Costapp (temporary), Hisulit, Atzmait, Conto, Bizibox, Hashavim, Michpal and Oketz. These are contextual system names, not verified available APIs or an instruction to integrate every product.

The last reported Ram Management version was `4.9.5.30-71`, with an update planned. Workstations use a cloud-hosted office server through Terminal. The user reports that the databases are under the office's control. Database engine, schemas, permissions, licensing and supported write mechanisms remain unknown. Do not infer that DB access permits correct business writes.

Ram Management reportedly exports a `.dat` transmission file to a chosen folder. That is not proof of submission. The office employee performs the actual tax-authority upload/submission. Earlier conversation called the individual annual return “1031”; the product brief corrected the intended form to **1301**. Actual tax-year fields and exports must be verified with the professional/vendor before use.

There is no vendor SDK, contract implementation, office connection string or customer database in this repository.

## 4. Readiness, precisely

| Capability | Baseline evidence | Remaining work |
| --- | --- | --- |
| CRM, annual cases and requirements | Persistent SQL records and real UI | Full editing, entity relationships, contact administration and periodic cases |
| Client portal | Separate simple RTL view, case-scoped test login, missing list and saved receipts | Managed identity, enrollment, recovery, mobile and accessibility acceptance |
| Upload and archive | Actual PDF/JPEG/PNG bytes, hash-verified objects, metadata, native multipage preview | Malware quarantine, parser isolation, HEIC, mixed-document splitting, managed storage |
| Matching and extraction | Exact fixture outputs, deterministic identity/year/issuer checks, manual exceptions | Real OCR/Claude evaluation and safe provider routing |
| WhatsApp | Signed event persistence and a separate fixture simulator | Verification handshake, actual media lifecycle, test account, policy verification, acknowledgments |
| Annual packet | Readiness checks, snapshot, approval, simulator idempotency and read-back | Book-readiness gate, target mappings, real vendor execution and reports |
| Income/expenses and VAT | Product requirements and boundaries only | Period models, accounting proposals, professional rules and vendor operations |
| Local reliability | Original report: 49 API/system tests, typecheck/build, desktop walkthrough and SQLite/file restore | PostgreSQL, shared deployment, sustained load, security and device testing |
| Production | Startup deliberately refuses any environment other than `test` | Full release gates and client approval |

The existing test report is at [TEST_REPORT.md](TEST_REPORT.md). Any later rerun evidence is in [REPOSITORY_IMPORT_VERIFICATION.md](REPOSITORY_IMPORT_VERIFICATION.md). Do not silently replace the historical report or treat API tests as a fresh browser review.

## 5. Where to look in the code

| Path | Responsibility |
| --- | --- |
| `app/main.py` | FastAPI app factory, test auth, API endpoints, startup thread and static UI; module-level `app=create_app()` initializes storage |
| `app/config.py` | Test-only guard, data paths, limits and local session secret |
| `app/db.py` | SQLAlchemy models, SQLite WAL/FK settings, session factory and audit helper; `create_all`, no migrations |
| `app/security.py` | Session lookup, CSRF, contact activity and per-case/document grants |
| `app/contracts.py` | Requirement catalog, strict extraction schema, review requests and simulator-only annual packet |
| `app/storage.py` | Content validation, original-object persistence and hash verification; not antivirus |
| `app/pipeline.py` | Ingestion, duplicate detection, durable jobs, requirement matching, version changes |
| `app/extraction.py` | Active `FixtureExtractor`; disconnected `ClaudeExtractor` source |
| `app/importer.py` | CSV/XLSX preview, baseline check and explicit application |
| `app/integration.py` | Packet snapshots and simulated operations; no Liram network calls |
| `app/seed.py` | Three fake clients, 2024/2025 cases and explicit portal grants |
| `frontend/main.tsx` | Office workspace, portal, upload, review, client creation, imports and simulator UI |
| `frontend/styles.css` | RTL styles and responsive rules |
| `fixtures/` | Nine synthetic PDFs, expected proposals and sample CSV; never valid for submission |
| `tests/` | API, system, concurrency and backup tests |
| `scripts/` | Start/build, fixture generation and local backup tools |
| `docs/openapi.json` | API snapshot for our application, not a vendor interface |
| `compose.yaml`, `Dockerfile` | Unverified PostgreSQL/container recipe; no production deployment manifest |

## 6. Current behavior worth understanding before editing

### Intake and review

`ingest()` checks an intake key, inspects the content, saves immutable original bytes, records document/intake/job rows, and commits before returning a receipt. File objects and SQL are separate storage systems: an object can remain orphaned if the SQL transaction fails. There is no cross-store transaction or orphan-cleanup service yet.

Deduplication is scoped to an authorized case, with limited authorized cross-channel lookup. Same bytes under a different case are not proof of the same logical financial document. Perceptual/image duplicates and invoice-versus-payment duplicates are future work.

The startup thread polls a database job queue. It claims a job with a conditional update, grants a 180-second lease and caps attempts at three. Expired leases can recover. Ordinary extractor exceptions go directly to a visible manual-review state; there is no provider retry/backoff scheduler yet.

The **active extractor only recognizes exact hashes from `fixtures/manifest.json`**. An arbitrary PDF is saved but not automatically read by Claude. `create_app()` hardcodes `FixtureExtractor`; setting an API key does not turn on live extraction.

Matching needs a unique permitted case/year, owner, kind and issuer, complete page coverage and a free requirement slot. Automatic matching changes a requirement to `received`, never `approved`. A human review checks the document version and records approved fields separately from observed fields. Corrections supersede earlier versions and invalidate prepared/approved packets.

### Security integration trap

In `process_job()`, the current WhatsApp restriction check occurs **after `extractor.extract()`**. That is local fixture work today. Replacing it with Claude without restructuring the flow could send sensitive material out before the restriction is applied. Move permission, channel, file-safety and provider-routing decisions ahead of any external call. Unknown WhatsApp material must stay on a restricted local/manual route until it is known to be allowed. The current worker audit also labels recognized proposals as `fixture`; real provider/version provenance must be added.

### Client and import limitations

The contact/grant tables exist, but creating/importing a client does not enroll a portal contact. Staff login is a test-only employee selector; the OTP response exposes a test code. Cookies and identity flows are not hardened for internet hosting. Do not treat a phone on a client row as a grant.

The importer uses the active XLSX sheet, accepts English headers and a small Hebrew alias set, and retains leading zeroes. It previews name changes and absent rows; absent rows are never deleted. Existing phone/email changes are not reconciled. Imports can create empty annual cases without requirements. This is not yet the full office-specific reconciliation workflow or PDF conversion pipeline.

`entity_type` is metadata on one Client row. Spouse/partner/company representation relationships do not exist yet. `needs_capital` exists on the model but is not a finished editable UI/API workflow. VAT registration category is not yet a proper separate field. The license field's business meaning is unresolved.

### Packet semantics

Preparation requires every current requirement to be `approved` or `not_required`, and no unresolved attached documents. The package includes case/document versions and approved fields. Equal snapshots reuse a packet. Approval is explicit; execution checks freshness. A simulated lost response creates `unknown_outcome`; read-back resolves the same operation instead of creating another one.

`mapping_version` is deliberately `UNVERIFIED-LIRAM-MAPPING`, packet environment is literally `simulator`, and target codes are refused during review. The simulator echoes data; it returns `financial_posting: false` and no reports. It does not simulate official accounting outputs.

Verified historical operations remain historical even if the case later changes. Never present an old verified result as proof that the latest case is ready. A real connector also needs destination version checks, vendor operation retention and correction semantics.

## 7. UX rules to preserve

- Hebrew RTL, large clear actions, text plus icons and color; soft red for missing, green for received/approved/new where appropriate.
- Keep the customer flow to login, missing documents, upload and confirmation. Do not expose tax codes, confidence values or integration internals to customers.
- Office review shows the original beside values, including source page/code. Multiple pages and previous years stay visible.
- Received, reviewed, posted, generated and filed are distinct. Never use a green “all good” for an upload that has not been saved.
- “Not applicable” from the customer requests a staff decision; it does not waive a requirement.
- The profit rule is **strictly greater than ₪70,000 annual profit**, not turnover or a statutory threshold. Staff choose relevant missing expense requests.
- All four employees see server-backed state; stale approvals fail visibly. A successful single-user demo is not the concurrency acceptance test.

## 8. Next work and acceptance

Start with [NEXT_STEPS.md](NEXT_STEPS.md), following its dependency order. The immediate milestone is a protected shared staging environment plus complete contact/grant administration, not live vendor integration. Run the existing baseline, then add migrations and prove PostgreSQL, restore, concurrent updates and safe file storage. Build pre-extraction routing before any model hookup. Connect separate provider test accounts only through explicit deployment configuration and permitted data.

Client acceptance must name the release, permitted dataset, tested workflows, measurements and known limitations. Measure critical identity/year/amount accuracy separately from automatic coverage. Include four employees and nontechnical clients on their actual devices. The prior suggested usability target was at least four of five test clients completing login/upload without coaching; agree the final target with the client.

After acceptance, use [the Hebrew Liram scope](LIRAM_CUSTOM_INTERFACE_SOW_HE.md) to agree bulk operations, target-code mappings, validation, read-back and report exports. A supported service may run near the vendor installation; the transport is not decided. Minimize repeated dashboard actions without bypassing professional approval.

## 9. Questions that need real owners later

| Owner | Decision/input |
| --- | --- |
| Office | Verified contacts, upload versus viewing grants, spouse/representative relationships, requirement exceptions and who approves |
| Accountant | Catalog, document instances, tax-year mappings, account/VAT rules, books-readiness criteria and reference outputs |
| Product/client | Definition and provenance of annual profit, license meaning, acceptance measurements and correction workflows |
| IT | Protected staging location, identity, storage, restore targets, then vendor-copy isolation after acceptance |
| WhatsApp provider | Test-number eligibility, actual office migration/coexistence later, allowed document classes, media lifecycle and messaging rules |
| Model provider | Exact model/endpoint, permitted content, retention/region terms and measured extraction quality |
| Liram | Supported operations, stable IDs, semantics, versions, licensing, fixed-price scope and acceptance evidence |

These decisions do not block independent code, synthetic tests or documentation. Do not invent their answers, send messages to the parties, or purchase services under the guise of completing a local build.

## 10. Provenance and delivery

The implementation was recovered from `Tik_CRM_Test_Implementation_v0_1_0.zip`, SHA-256 `47fa888f4f2164aa07e497b03af6f8312c1ea0736882b94b550fee5094da430a`, 179,562 bytes. All original file hashes were checked before repository preparation. Its original local commit was `eafd9b14402866ae11c0ef15cc9616c5fb9893de`; that hash is provenance, not a promise that its Git object is present in this repository.

The original manifest is retained under `docs/releases/`. Repository preparation adds this handoff, diagrams, runbook, backlog and agent entry instructions, and adapts the README. The public source contains synthetic fixtures only. It does not include original customer spreadsheets, office data, private account links, API keys or a runtime database.
