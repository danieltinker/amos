# Implementation plan — isolated first, client approval before live systems

Decision recorded 11 November 2026 from Daniel's instruction. Stage descriptions and the readiness ledger updated 29 November 2026 for release 0.2.0; the decision record below is unchanged, except that email intake came back into scope and a `staging` environment was added on 29 November 2026 at the owner's instruction ([AGENT_HANDOFF.md](AGENT_HANDOFF.md) §2).

We build and prove the product independently of the office's infrastructure. Only after the complete test environment meets the acceptance criteria and the client accepts it do we proceed to the Liram engagement and real-system integration. A paid custom interface is the preferred route to minimize dashboard work. No current authorization covers accessing the office, copying its database, sending client information to external services, contacting Liram, or making a purchase.

## Architecture now

React/TypeScript UI → FastAPI application → SQLAlchemy records (Alembic migrations) and immutable private file objects. A durable database job queue and a worker run a local analyzer on our own server (PDF text, Hebrew OCR, rules), resolve the owner, apply the pre-extraction gate, and file deterministically or leave a suggestion for staff. An external reader (Claude) is possible only behind that gate and is off by default. The approved packet is delivered through an adapter that ends at a deterministic simulator.

Customer channels share one intake service: authenticated portal uploads, the WhatsApp Business connector and email (a saved `.eml` upload and an IMAP connector). Staff uploads cover paper and anything a connector has not delivered. Connectors ship switched off.

The `test` environment uses SQLite by default; `staging` uses PostgreSQL (the full suite passes on PostgreSQL 16.2). A staging Compose stack exists but no container has been built or run. Private object storage remains a target. There are no office connection strings, customer exports, vendor credentials or live customer files in the source package.

## Stage 1 — implemented foundation (0.1.0)

The code includes persistent client/case/requirement records; real uploads and receipts; client-scoped sessions; staff review; versioned requirements and documents; deterministic fixture-driven matching; import preview/apply; audit records; a signed webhook boundary; and a versioned integration simulator. Exact status and exclusions are in [TEST_REPORT.md](TEST_REPORT.md); 0.2.0 evidence is in [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md).

This is a working vertical slice, not a complete production release. Do not interpret passing fixture tests as machine-learning accuracy or vendor compatibility.

## Stage 2 — finish intake and security in our test environment

Status after 0.2.0, on synthetic data: item 1 is done on PostgreSQL 16 with migrations, but not in containers; item 2 is done for staff (local accounts, authenticator) and contact grants, with portal codes by SMTP untested against a real server; item 3 has the scanner hook and isolated analysis, but no private object storage, HEIC or mixed-document handling; item 4's connector code is done, with no Meta test number yet; item 5 is the opt-in gate with no live call; item 6 is open; item 7 is done except device and assistive-technology tests. What remains in each item is listed in [NEXT_STEPS.md](NEXT_STEPS.md) §2–3.

1. Run the PostgreSQL/container path and repeat concurrency, transaction, recovery and backup tests there. Adopt migration tooling before any shared staging deployment.
2. Replace development auth with a managed identity provider: staff MFA, client contact enrollment, controlled grants, revocation, OTP delivery, throttling, recovery and session protections. Remove all test-login/code endpoints from a production build.
3. Add private object storage, restricted file-processing workers and a malware scanner. Validate HEIC conversion, camera uploads, large batches and mixed-document page coverage on real device types.
4. Configure an office-independent WhatsApp test number. Verify media retrieval, signatures, rate limits, retries, unsupported message types, acknowledgments, expiry and allowed document classes. No office-number cutover at this stage.
5. Configure an approved Claude API workspace/model using secrets supplied through the deployment environment. Keep files inline, tools disabled and outputs schema-limited. Sensitive classes stay on the permitted route. Measure against authorized de-identified examples before enabling matching.
6. Complete the data model for spouses, entities, business relationships, multiple employers/banks and grants. Add full contact administration and correction workflows.
7. Split frontend feature modules and generate types from OpenAPI. Replace browser prompts with accessible inline dialogs. Verify mobile, keyboard and screen-reader flows with nontechnical users.

## Stage 3 — accounting preparation, still outside Liram

- Independent annual and periodic workflows. Model invoices, receipts, payment events, credits and superseding documents separately.
- Accountant-owned VAT/account mappings with dated rules and source evidence. A receipt alone cannot supply a deductible-input-VAT amount; a tax invoice still requires eligibility checks. Do not infer output-VAT liability from document label alone.
- Draft bookkeeping packets, tax-field mappings, P&L snapshots and prerequisites. Codes have source and target namespaces with year-specific approved mapping versions.
- Review unclassified and late material, period locks, corrections after approval, report lineage and updated packet invalidation.
- No official tax calculation or return generation is simulated as if real. The simulator returns contract acknowledgments and data echoes only.

## Stage 4 — reliability and client acceptance

Establish a signed acceptance matrix: client portal completion by nontechnical users; four staff sessions; every authorization-negative case blocked; exact evidence for matched owner/year/issuer/instance; originals accounted for across every page; no false success after failed uploads; no duplicate financial posting in test retries; crash/recovery, backup restoration and bounded provider failures.

Record extraction precision and auto-match coverage separately per document type; count critical identity/year/amount errors independently. A low automation rate with correct exceptions is preferable to concealing misfiling in an aggregate score. Agree an acceptable error budget and representative sample with the accountant before setting release thresholds.

Client approval must identify the tested release, test dataset scope, known limitations and accepted workflows. Approval of the UI alone is not acceptance of financial integration.

## Stage 5 — fixed-scope Liram interface

Use LIRAM_CUSTOM_INTERFACE_SOW_HE.md as the request for an itemized fixed-price proposal. The simulator contract makes the request concrete, but the final interface names, transport, validation, IDs and mapping are agreed with Liram.

The preferred interface performs server-side or vendor-supported bulk operations. Routine staff activity should be limited to approving in the CRM and resolving exceptions. RPA is not the default implementation and is not to be substituted for the paid interface without an explicit tradeoff decision.

Acceptance requires executing against a disconnected, licensed Liram test instance, comparing its actual computations/reports to reference results and proving failure recovery. The office DB copy is introduced only at this approved stage, with masking and isolation; access is not needed to build our core application now.

## Stage 6 — limited live pilot

After client and integration acceptance: one permitted case, one approved packet, supported vendor path, backup and correction procedure, operator oversight, read-back and saved evidence. No autonomous tax submission/payment. Expand by document and case type only after the pilot passes.

## Readiness ledger

| Capability | Current evidence (0.2.0) | Gate remaining |
| --- | --- | --- |
| CRM, uploads, inbox and review | API and end-to-end tests on both databases; headless-Chrome walkthrough on synthetic data | Device tests with the four employees; relationship model |
| Staff identity and portal | Password, lockout, authenticator, forced steps, admin tools; staging rehearsal | Real SMTP for portal codes; real phone authenticator; SSO not built |
| Local analysis and filing | 23/23 synthetic Hebrew samples; e2e tests with the real engine | Accountant review on authorised real samples; calibrated rules |
| Email | Saved `.eml` and simulated IMAP | A real mailbox test; OAuth for Microsoft 365 |
| WhatsApp | Webhook and media download over a mock transport | A Meta test number, real media lifecycle and provider policy validation |
| Claude | Gate proven on every channel; adapter over a mock transport | Privacy decision, credentials, exact model/retention review and live accuracy test |
| Recovery | SQLite tool tests; PostgreSQL backup/restore tests and rehearsal on the build machine | Restore drill on the real staging host |
| Deployment | Compose syntax, entrypoint commands run directly, settings drift test | Image built and run; Caddy and TLS; PostgreSQL 17 |
| Bookkeeping / VAT / annual preparation | Core packet boundary and safety gates | Complete accounting rules and licensed accountant validation |
| Liram | Simulator with idempotency/read-back | Vendor implementation and actual test-copy verification |
| Production | Startup explicitly refused | All gates above plus named client sign-off |
