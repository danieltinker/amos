# Test evidence — release 0.1.0

> Historical record, kept unchanged. Evidence for release 0.2.0 is in [TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md).

11 November 2026. Scope: the independent application with synthetic clients and documents, SQLite, local private objects and test substitutes. No office database, customer WhatsApp number, live SMS, Claude account or Liram installation was connected.

## Automated checks

`npm run typecheck` and `npm run build` completed successfully. The final backend run, `.venv/bin/python -m pytest -q --junitxml=test-results/api.xml`, passed **49 tests** with zero failures in 5.71 seconds. Three dependency deprecation warnings were reported; they did not affect the outcome. The source tests are included in the package and can be rerun.

| Area | What the tests exercise |
| --- | --- |
| Environment boundary | Production startup refused; fixture and test-login paths confined to the test application |
| Authorization | Anonymous access denied, client case/document isolation, revoked grants, one-use and expired OTPs, attempt limit, CSRF |
| Real uploads | Original bytes and page counts preserved, restart persistence, file validation, active/encrypted PDF rejection, partial batch success |
| Idempotency | Repeated upload returns the same receipt; reused upload ID with different content rejected; authorized cross-channel duplicate detection |
| Matching | Exact owner, year and issuer; wrong person/year, second employer and incomplete forms remain unresolved; sensitive WhatsApp classes do not silently complete requirements |
| Exceptions | Unknown safe documents retained for manual review; extractor failure retains the original; expired leases recover and exhausted jobs become visible exceptions |
| Human review | Received differs from approved; stale approval rejected; corrected versions invalidate prepared packets; invalid source page and unapproved target code rejected |
| Concurrent staff | Four concurrent approvals produce one accepted version and three conflicts, rather than overwriting each other |
| Integration simulator | Prerequisites and approval required; stable packet identity; four concurrent executions create one simulated operation; lost response reconciled by read-back |
| Import and rules | CSV preview/apply, identifier leading zeroes, duplicate identifiers rejected, repeat apply safe, absent clients retained; profit alert uses strictly greater than 70,000 |
| Webhook boundary | Signature validation and durable duplicate-event capture; receipt of a media ID does not falsely claim the document bytes have been saved |
| Local disaster recovery | SQLite and original-file backup restores readable bytes in a fresh directory; authentication sessions are not restored; overwrite of an existing destination rejected |

These checks prove only the listed scenarios. They do not establish all-device compatibility, extraction accuracy, production security or correctness of a vendor's accounting operations.

## Browser walkthrough

The actual React UI and FastAPI service were exercised together in a desktop browser, rather than against static screenshots:

1. Entered the office workspace using a test employee and opened the synthetic 2025 case.
2. Selected a two-file batch through the file chooser. Both PDFs were stored and separate durable receipts were shown.
3. Opened the two-page synthetic 106 beside extracted values. Source codes 158 and 042 were visible; no claim was made that these are confirmed Liram destination codes.
4. Approved both required documents; the case became ready for an annual packet.
5. Prepared and approved the packet, simulated a lost response after storage, and recovered its verified result by read-back without a second operation.
6. Entered the separate client portal through the test OTP flow. Only granted cases were available; the 2025 documents remained approved after refresh and the 2024 case retained its separate missing items.

The desktop portal screenshot was captured as review evidence. No mobile-device or assistive-technology acceptance test has yet been conducted. Responsive CSS and keyboard handling are implemented but are not substitutes for those tests.

## Explicitly unproven

- Extraction uses known outputs for exact hashes of conspicuously synthetic fixtures. Arbitrary documents are retained for manual review. There is no measured OCR or Claude accuracy result.
- The Claude adapter source is not enabled or live-tested. It has no tool access. Real model/provider routing and privacy terms must be verified before using permitted evaluation documents.
- The WhatsApp receiver validates signed events and saves media identifiers. Actual media retrieval, provider acknowledgments, onboarding and account eligibility remain to be implemented and verified on a separate test number.
- The Liram simulator returns operation acknowledgments and data echoes. It does not connect to Liram, calculate tax, enter bookkeeping transactions or produce official reports. Its proposed contract is not evidence that Liram already supports that interface.
- No income/expense posting, VAT computation, pension optimization, official 1301/DAT production, submission or payment has been performed.
- Docker/PostgreSQL were not available for execution here. The supplied recipe requires a separate run and concurrency/recovery checks before shared client acceptance.
- Production authentication, enrollment/recovery, file antivirus, private object storage, migrations, full relationship/contact administration, HEIC, mixed-document splitting, penetration testing and sustained load testing remain open.

## Acceptance sequence

Finish and measure the independent application; obtain client acceptance for the named release and workflows; commission the exact vendor interface; validate it in an approved isolated Liram copy; then obtain approval for the limited real-system pilot. A passing local simulator never advances the vendor or live-system gate by itself.
