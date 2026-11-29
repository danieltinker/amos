# Product requirements and scope

This document records the desired product. It is **not an implemented-feature checklist**. Use [AGENT_HANDOFF.md](AGENT_HANDOFF.md) and the test reports for current evidence. Accounting statements below are constraints to validate with the office's accountant and the applicable tax-year/vendor rules, not a standalone tax-advice engine.

## Users and outcomes

- Four office employees: receive material, resolve uncertain assignments, check evidence, approve data and follow progress without retyping the same information in several dashboards.
- Nontechnical clients: identify through a verified contact method, see only authorized cases/years, understand what is missing, upload photos or files, and know what actually arrived.
- Accounting professional: own fiscal rules, mappings, exceptions, readiness and corrections.
- Administrator: manage contacts/grants, provider configuration, recovery and later vendor integration.

Start with simple individuals and self-employed businesses. The eventual entity model must cover people, businesses, spouses, partnerships and companies without merging distinct legal people. Taxpayer type, occupation, VAT registration category and contact permissions are separate concepts.

## Customer registry and annual reconciliation

Keep a stable internal ID and correctly typed external identifiers as strings. Retain leading zeroes. A name, phone, mutable office case number or shared VAT number is not sufficient for an automatic merge. Record provenance of imported values and preserve history.

Fields include name, identifier, legal/entity type, occupation/sector, VAT category, phone/WhatsApp, email, relevant license details, responsible employee and relationship/contact grants. Resolve what “license” means before enforcing a particular license schema. The customer-list exports do not provide all contact information; verified enrollment is a real setup task.

Import structured CSV/XLSX deterministically where available. Preserve source date, filters and tax year. Preview additions, changes, possible matches and absences before explicit application. Being absent from a new export does not mean the client departed or should be deleted. Earlier investigation found mutable office case numbers, reinforcing the need for stable identity. Do not publish the actual source lists in Git.

PDF extraction/conversion is a fallback, not a required LLM pipeline: distinguish text PDFs from scans, retain raw evidence, validate extracted rows and reconcile ambiguous IDs manually. The existing importer is a small baseline, not a proven adapter for every office export.

## Cases, document requirements and catalog

An annual case belongs to a tax year. A periodic bookkeeping/VAT case belongs to a reporting period and must eventually have independent locks/status. Previous years remain accessible under grants; a prior-year upload never completes this year's requirement.

Each requirement identifies the case, document type, owner, expected issuer and occurrence where needed. Examples: separate 106 forms for each spouse and employer; separate bank certificates. A type-only checklist is insufficient. Office staff can add/remove or waive requirements with a reason. A client can request an exception but cannot approve it.

The office requested this base catalog. Since 0.2.0 every row has a catalog id in `app/contracts.py` (`CATALOG`), except the children's details beside the ID card and the occupation-specific templates, which only have the generic business kinds and `other`. The labels, client hints and the analyzer's rules for them are drafts: they still need professional wording, the accountant's review and year/version rules:

| Material requested by the office | Instance or clarification |
| --- | --- |
| טופס 106 | Each relevant spouse/person and employer |
| פנסיה | Each relevant spouse/person and payer |
| דמי אבטלה | Relevant person and reporting year |
| דמי מילואים | Relevant person and reporting year |
| דמי לידה | Relevant person and reporting year |
| פרישה מעבודה / מענקי פרישה | Case-specific certificates and events |
| קצבאות פטורות מביטוח לאומי | Relevant recipient/year |
| טופס 857 | Annual withholding certificate; issuer and year |
| הכנסות משכר דירה | Relevant property/owner and supporting information |
| טופס 867 | Bank/investment institution, owner and year |
| ביטוח חיים / אובדן כושר עבודה | Owner, insurer and year |
| קופת גמל / קרן השתלמות | Owner, fund and annual contribution certificate |
| מסמכי ילד נטול יכולת | Applicable medical/committee/school evidence selected by the professional |
| צילום תעודת זהות ופרטי ילדים | Restricted material; collect only needed details through the permitted secure route |
| חומרים נוספים לפי עיסוק | Accountant-owned templates and exceptions |

A declaration-of-capital need is initially a manual yes/no flag only. No declaration-specific automation is in first scope.

## Client portal

Four steps: **login → my documents → upload → confirmation**. Keep a single obvious primary action, Hebrew RTL, readable copy and touch targets. The client sees missing items first, received items separately, and a short explanation of where to find a document. Technical model and accounting details stay in the office view.

Use a preverified contact method and a short-lived login challenge or managed equivalent. Name, ID number or date of birth alone is not authentication. Keep errors generic, attempts bounded and recovery controlled. Grants are explicit per case, with upload and document-viewing permissions separated. A spouse, employee or partner is not automatically entitled to another person's documents.

Support batch PDF and photos, per-file progress, failures and retry. PDF/JPEG/PNG work in the baseline; HEIC, reliable camera conversion and mixed-document PDFs still need implementation. Show a multipage preview, allow removal of an incorrect selection before upload, preserve original order and account for every page after processing.

Customer-selected document type is a hint. Customers may upload without knowing the type. A correct server-side match depends on owner/year/issuer as well as kind. Do not redirect a misfiled document to another client's case silently.

Example copy:

- “קיבלנו 3 קבצים. הם ממתינים לבדיקת המשרד.”
- “2 קבצים התקבלו. קובץ אחד לא הועלה — נסו שוב רק אותו.”
- “הקובץ התקבל. המשרד בודק לאיזו דרישה הוא מתאים.”
- “קיבלנו את המסמך, אך עמוד 2 חסר.”

These messages require persisted state. Browser selection, a webhook acknowledgment or OCR startup is not a saved-file receipt. “All files received” does not mean professional approval or filing is complete.

## WhatsApp Business intake

Use the official Business Platform path for permitted new individual-conversation messages/attachments. The office has one Business number; app usage alone does not establish API readiness. First use an independent test number. Office-number migration/coexistence is later, after acceptance and a verified rollback plan.

Persist authenticated incoming events quickly, then fetch and validate media in a durable job. Deduplicate by account/message/media identity and content where authorized. Retry bounded transient errors, handle media expiry, and surface a visible failure when bytes never arrive. Acknowledgment to the platform and a saved-file confirmation to the client are different events.

Resolve the sender only to authorized candidate cases. A shared phone is ambiguous. Then check the actual document owner, role, year and issuer. Unknown senders go to office triage without disclosing a client's existence. Plain text, voice messages and links do not become financial commands; there is no arbitrary URL fetch or chat-to-tool loop.

Define and verify a channel/content policy matrix with the selected provider before launch. The current conservative design routes ID, 106, 867 and unknown potentially sensitive material to restricted handling/portal. Treat earlier provider-policy research as a review input, not a timeless legal guarantee. Never upload material to an external classifier first and decide afterward whether the upload was permitted.

Receipt acknowledgments, if enabled, use fixed wording after durable media storage, are grouped sensibly for batches, and follow verified messaging rules. Proactive missing-material reminders remain staff-approved WhatsApp/email drafts. No autonomous marketing/reminder agent is in scope.

## Classification, evidence and review

Claude may return structured proposals: document kind, owner and role, year/period, issuer, completeness, page coverage, field values and source evidence. Missing values remain null. Output schema rejects extra instructions. The model receives only the necessary permitted document, has no tools and cannot query the client database, choose target tax codes, send messages or execute vendor operations.

Separate extracted observations, human corrections, approved values and vendor mappings. Preserve the original file, source page, source code and evidence. Source codes on a 106 are not automatically destination fields in another form or vendor window. No guessed or illustrative code may be displayed as verified.

Automatic assignment can mark **received / awaiting office review** only with an unambiguous, authorized owner/year/type/issuer/occurrence match and complete evidence. Confidence scores alone cannot override a mismatch. Multiple candidates, incomplete pages, unreadability and corrected versions need visible office action.

Support one document across several image pages and several documents within a PDF. Preserve original bytes and derivation/page lineage. Never drop unclassified pages. A revised document creates a new version and invalidates affected approvals; already posted data requires a supported correction workflow.

## Annual report workflow

Desired sequence after the annual case is genuinely ready:

1. Confirm all required material is professionally approved or explicitly waived, all extra material is resolved, and the relevant bookkeeping is ready.
2. Obtain the correct year/client P&L snapshot from Ramplus through a supported interface.
3. Assemble approved values and verified year/owner-specific destination mappings for Ram Management's tax-calculation fields and required detail windows.
4. Present one reviewable change packet, with evidence and target context, for the authorized employee's approval.
5. Apply through the supported vendor interface, then read back and compare actual state and calculations.
6. Run supported tax calculation and provident-fund optimization; generate the agreed annual form, expected assessment and `.dat` output where supported.
7. Save all artifacts in the CRM with document/case/mapping/vendor versions and operation identity.
8. Track actual submission separately; the office employee uploads/submits to the tax authority. An exported DAT file is not a submission acknowledgment.

Routine workflow should not require retyping, reopening each dashboard or manually copying files. A corrected input creates a new version and approval path; “run once when complete” does not prohibit a controlled correction, and retry must not create a second financial operation.

The historical office label “הוגש” was used broadly for finished annual treatment. The product must explicitly separate **material complete, reviewed, prepared, vendor operation verified, report generated, and actually submitted** so that completion cannot falsely imply legal filing.

## Receipts, bookkeeping and VAT

Clients should be able to photograph receipts/invoices, with readable previews and retained originals. Propose the document kind, direction, counterparty, date/period, reference, amounts, currency and account mapping; staff approve before writing to an existing bookkeeping case.

Model tax invoice, receipt/payment, combined invoice-receipt, credit note and other evidence separately. A receipt alone is not sufficient evidence to create an input-VAT deduction. A tax-invoice label is not sufficient for eligibility either. Distinguish amount shown from amount allowed; apply professional rules for business use, exceptions and reporting dates. Do not infer output-VAT timing solely from the document's name.

Avoid double recording an invoice and its payment, duplicates across Bizibox/other existing feeders, credit versus original, or a daily summary versus its individual source documents. These are business-identity checks beyond identical-byte hashes.

Periodic approval may proceed during the year. Closed/previously submitted periods and late/correcting documents require an explicit correction path. Generate the official VAT report through the accepted ledger/vendor path, reconcile it, and save it in the CRM. Filing and payment remain separate human-controlled actions. There is no implemented VAT engine (0.2.0).

## Profit-triggered missing expenses

An office rule asks for an alert when **known annual profit is strictly greater than ₪70,000**. At exactly ₪70,000 or unknown profit it must not fire. Keep tax year, profit provenance and data freshness visible. This is not a tax threshold or a turnover rule.

| Sector | Suggested material |
| --- | --- |
| Service provider | ביטוח חובה, ביטוח מקיף, רישיון רכב |
| Shop | ארנונה, ביטוח עסק |

Staff assess relevance, including whether a vehicle is relevant. Do not automatically assert deductibility or VAT treatment. Do not repeatedly add requests already received, waived or awaiting review. The current baseline displays suggestions from synthetic profit; actual P&L integration remains pending.

## Reliability, security and usability acceptance

- Every case/document request is authorized server-side; contacts can be revoked without leaking another case.
- Four concurrent employees cannot overwrite approvals silently. Stale state yields an explicit conflict and reload path.
- Durable original plus SQL receipt survives restart. Failure in one batch item does not erase others.
- Files are private and processed under bounded resources; unsafe material is quarantined before preview or external extraction. Never use a public scanning service for customer files.
- Model failure leaves originals and manual work available. Logs and analytics exclude document contents, secrets, OTPs and unnecessary identifiers.
- Provider routing and retention terms are verified for the exact endpoint/model/features; no-training is not a zero-retention claim.
- Lost vendor response is reconciled by operation status and read-back before any retry. Corrections preserve accounting history.
- Backup restoration proves database/object/evidence consistency; restoring the CRM does not blindly replay vendor writes.
- Test phones, keyboard and assistive technology with nontechnical users. Accessibility is a measured target, not an achieved certification.

## Deferred scope

A complete capital-declaration workflow, company automation, autonomous filing/payment, autonomous reminder campaigns, a general chat agent, unsupported direct vendor-table writes and unreviewed dashboard RPA are outside the initial release. Expand only with explicit requirements and dedicated acceptance evidence. (Email ingestion was deferred here until 29 November 2026; it is now in scope as a saved-message upload and one IMAP mailbox, see [EMAIL_INTAKE.md](EMAIL_INTAKE.md).)
