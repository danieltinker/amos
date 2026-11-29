# Prioritized implementation backlog

This is the execution queue for a fresh agent. Continue the existing implementation; do not restart from screenshots or rebuild an unrelated demo. Scope and owner inputs are in [AGENT_HANDOFF.md](AGENT_HANDOFF.md).

## Milestone A — trustworthy shared test foundation

### A1. Reproduce and establish migrations

- Run the pinned baseline and retain exact results; reconcile any failure before changing architecture.
- Introduce versioned database migrations with an initial schema and a tested upgrade from a populated synthetic v0.1.0 database. `create_all` must not silently stand in for migrations.
- Execute the PostgreSQL/container path; repeat transactional, stale-version, duplicate-input and four-employee scenarios there.
- Add a separate worker process with explicit lifecycle, healthy/failed queue visibility and bounded resource usage. Current daemon-thread polling and exception swallowing need operational replacement.
- Prove coordinated database/object backup and restore. Define permitted recovery targets with the owner; restore must not replay unverified external operations.

Acceptance: fresh install and upgrade both work; restart and recovery preserve receipts and evidence; concurrent workers/staff cannot lose approved changes; PostgreSQL results are recorded independently from SQLite.

### A2. Identity, grants and customer administration

- Add a real contact enrollment/verification flow, grant administration, revocation, controlled number changes and recovery.
- Separate upload from view/download capability; make spouse, representative and company access explicit.
- Replace test staff access with managed authentication and MFA; remove test OTP/staff bypass routes from any deployable internet-facing configuration rather than hiding their buttons.
- Complete client editing, typed entity relationships, separate VAT category, capital-declaration flag and year/period management. Confirm the optional license meaning.
- Expand row-level import preview beyond names, with provenance and conflict decisions; never automatically remove absent clients.

Acceptance: new authorized clients can actually enter the portal; ungranted clients cannot; revoked sessions/grants stop access; unknown accounts do not leak existence; two staff changes produce controlled conflicts.

### A3. File safety before any external provider

- Add private managed storage, malware quarantine, safe preview derivatives and bounded parser isolation.
- **Move channel/privacy/provider routing before `extractor.extract()`.** Current code checks sensitive WhatsApp classes only after a local fixture lookup. Do not wire Claude into that position unchanged.
- Unknown/unapproved WhatsApp content stays local/restricted. Document text and model output cannot relax this rule.
- Define original/object/SQL recovery and orphan reconciliation; originals must survive retries and partial failures.
- Implement verified HEIC conversion and mixed-document/page lineage. Add unsupported/encrypted/corrupt/oversized/active-file cases and clear user recovery.
- Add correct extractor/model/prompt/mapping provenance; current worker audit uses a fixture label.

Acceptance: blocked files never reach preview or a provider; unauthorized/unknown routes never transmit document bytes; failures retain originals and show a specific staff action. These are new tests, not claims made by the 49-test baseline.

## Milestone B — real intake in independent test accounts

### B1. WhatsApp connector

- Implement provider verification handshake, credential configuration and authorized test-number setup.
- Fetch media through the official path; validate identity/type/size, handle expiring identifiers/URLs, and avoid arbitrary URL fetching.
- Make event receipt, durable media storage and customer confirmation distinct states. Test duplicate/out-of-order events, batches, partial failures and rate limits.
- Support unknown/shared senders without disclosing or choosing an arbitrary case. Ordinary text remains a communication item, not an instruction to execute accounting actions.
- Recheck current provider content/messaging policies before enabling acknowledgments. Office-number coexistence and migration happen later after acceptance.

Acceptance: real permitted attachments from a separate test number traverse the same stored-receipt/review workflow as portal files; no success is sent after media failure.

### B2. Claude extraction and evaluation

- Select and configure the exact model/endpoint only after verifying permitted data handling, retention and access controls. No credentials in source or UI.
- Keep tools disabled; inputs are untrusted documents, outputs are strict proposals. Add schema limits, timeout/retry/budget behavior and safe failure reporting.
- Build an authorized synthetic/de-identified labeled corpus: owner/role, year, issuer, type, pages, amount, source code and evidence. Split evaluation examples from tuning examples.
- Measure critical identity/year/amount errors and per-type precision separately from auto-match coverage. Do not use model confidence alone as a filing decision.
- Test prompt-injection text, wrong owner/year, multiple issuers, conflicting revisions, null-versus-zero, mixed pages, locale/decimal formats and unavailable providers.

Acceptance: documented per-type evaluation and conservative routing criteria approved for the intended trial; no claim of universal accuracy; human review remains required before financial transfer.

### B3. Nontechnical UX completion

- Break the large frontend file into feature modules; generate API types rather than expanding `Any`.
- Complete contact/edit screens and exception work queues. A client's not-applicable request currently produces an audit entry, not a complete actionable staff task workflow.
- Add pre-upload preview/removal, camera flow, readable multipage navigation on target devices and explicit partial-success/retry states.
- Replace `prompt()` dialogs, test keyboard/focus/screen-reader flows and confirm layout on actual phones. Keep technical details out of the client view.
- Review hardcoded 2025 defaults and limited year options; choose the open tax year from case configuration rather than the current date.

Acceptance: four employees and nontechnical test clients can complete the agreed flows; no missing material is closed by an ambiguous assignment; users understand received versus approved.

## Milestone C — accounting preparation without Liram writes

- Add periodic cases and ledger-document proposals: invoice, receipt/payment, combined document, credit and other evidence, with source/lineage.
- Implement accountant-owned, dated account/VAT rules and correction/closed-period behavior. Do not create input VAT from receipt labels or assume every tax invoice is deductible.
- Handle business duplicates beyond file hashes and existing feed overlaps; invoice/payment links must not duplicate expense/income.
- Expand the requirement catalog to the office's complete requested list. Add issuer/occurrence and spouse ownership where needed.
- Add books-readiness and P&L snapshot prerequisites to annual readiness. Distinguish internal finished work from actual submission evidence.
- Define versioned BookkeepingBatch and real target-mapping contracts. Keep target codes unverified until professional/vendor validation.
- Build final artifact storage/lineage surfaces using explicitly nonofficial test artifacts; never fabricate an official-looking tax return to demonstrate success.

Acceptance: accountant-reviewed expected packets, period/correction tests and evidence traceability. The simulator proves orchestration only, not legal or accounting correctness.

## Milestone D — client acceptance before vendor integration

Record a named release and dataset, complete/partial workflows, measured performance, recovery evidence, four-user behavior, security review and open limitations. UI approval alone is insufficient. Obtain client acceptance for the independent product before moving into office systems.

## Milestone E — Liram custom development and disconnected copy

Use [LIRAM_CUSTOM_INTERFACE_SOW_HE.md](LIRAM_CUSTOM_INTERFACE_SOW_HE.md). Ask for a fixed-scope price covering stable case resolution, P&L, validation, bulk tax/bookkeeping writes, calculation, operation status/read-back, artifact export and supported corrections. Separate licenses/support/version compatibility from the development fee.

After the appropriate authorization, establish a licensed disconnected copy with IT/vendor help, masked/permitted data and a reproducible baseline. Verify each operation's actual saved values, calculation and artifacts against professional reference results. Test stale destination state, concurrent vendor edits, partial failures, lost responses and retries. A supplied import format alone is insufficient if staff must still finish every operation in dashboards.

No direct DB writes, office access, supplier message, procurement or hidden RPA substitution is authorized by this backlog.

## Milestone F — specifically approved live pilot

One real permitted case, one reviewed packet, the same proven vendor route, an explicit target/period, backup and a supported correction procedure. Observe, read back and retain evidence. No autonomous submission/payment. Expand case/document types only after their own acceptance.

## Completion report expected from each future agent

State the concrete behavior changed, code revision, tests run and environment, UI evidence when applicable, remaining gaps and the next actionable milestone. Distinguish implemented source, simulated behavior, measured provider behavior and verified vendor behavior. Update the handoff when decisions change; do not silently promote an untested recipe to a ready deployment.
