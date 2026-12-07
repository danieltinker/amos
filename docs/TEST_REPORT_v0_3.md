# Test evidence: the v0.3 wet-test build

6 December 2026. Base: release 0.2.0 (`0cfd251`). Built by four agents against
[plan/V0_3_WET_TEST_SPEC.md](plan/V0_3_WET_TEST_SPEC.md), merged and integrated (`181a985`), checked by a
sixth independent verification with a re-check and a final check, fixed in four rounds
(`c9957f8`, `53f973c`, `b864069`, `9608475`), and merged as `d09c751` on `wet-test`; this
document is from the final documentation pass on top of it. Scope: synthetic clients and documents only, in the `test` environment.
No real document, office system, mailbox, WhatsApp number or Claude account was connected. Every
reply from "Claude" below came from a mock of the Messages API (`httpx.MockTransport`). How to
read the measurements: [MONITORING.md](MONITORING.md).

## 1. Environment

| Item | Value |
| --- | --- |
| Machine | Linux container |
| Python | 3.12 (`/home/claude/amos/.venv`, `requirements.txt` + `requirements-dev.txt`) |
| PostgreSQL | 16.2 from the `pgserver` wheel (no CI run for this build yet) |
| Node | 22; `npm ci`, `npm run typecheck`, `npm run build` |
| Browser | headless Google Chrome driven by Playwright |

## 2. Automated checks

| Run | Code | Result |
| --- | --- | --- |
| Merged head before integration (SQLite) | `c7b1455` | 3 failed, 1158 passed: office tests against the real `PipelineRun` model |
| Integration (SQLite / PostgreSQL) | `415e38b` | 1169 passed, 7 skipped / 1174 passed, 2 skipped |
| After verification 6 fixes, reader agent (SQLite / PostgreSQL) | `f140793` | 1185 passed, 7 skipped / 1190 passed, 2 skipped |
| After verification 6 fixes, office agent (SQLite / PostgreSQL) | `cb5787d` | 1184 passed, 7 skipped / 1189 passed, 2 skipped |
| Documentation pass with per-kind `fallback` evidence and W9 (SQLite / PostgreSQL) | `eb8660a` | 1197 passed, 7 skipped / 1202 passed, 2 skipped |
| W8 (SQLite / PostgreSQL) | `403dcbf` | 1198 passed, 7 skipped / 1203 passed, 2 skipped |
| **Final: W13, W15, the `reader_unavailable` rule (SQLite / PostgreSQL 16.2)** | **`9608475`** (merged as `d09c751`) | **1231 passed, 7 skipped / 1236 passed, 2 skipped** |

**CI.** Run 47677695372 failed at the stack job's smoke step (fixed in `6fa2932`); none of its
backup steps ran. CI on `d09c751` was running when this was written. **The latest run under the
repository's "Actions" tab for the commit you deploy is the one that counts**: all five jobs green,
including the stack job, which now proves the judge both ways (enforcement off: a demo sample files;
on: it is held `judge_check_digit`) and the off-server backup with a restore drill from the copy.

`npm run typecheck` and `npm run build` pass at every row above. Two builds give byte-identical
`dist/app.js` and `dist/styles.css`.

Test files added for v0.3: `tests/test_v03_judge_runs.py` (mode, judge, run rows, W1–W3, W12,
W13, W15 and the 20 `reader_unavailable` cases), `tests/test_wet_office_w8.py` (W8),
`tests/test_wet_office.py` and `tests/test_wet_office_round2.py` (corrections, notes, F3,
importer, analytics, report leak test, W4–W7, W10, W11), `tests/test_v03_integration.py`
(analytics, CSV and report on the real run rows, one list of codes, per-kind `fallback` evidence),
`tests/test_frontend_dist.py`. `tests/test_system.py` and `tests/test_backup.py` are unchanged.

## 3. Migrations

- 0001 to 0008 apply in order on SQLite and PostgreSQL (`tests/test_migrations.py` in both suites).
- A populated 0.2.0 database (`git archive 0cfd251`, 4 processed documents) was upgraded to 0008
  on SQLite and on PostgreSQL by the integration session. Old rows are intact, new runs and
  corrections are written, and `clients.file_number` exists. Old documents have no run row; the
  summary reports them as `not_measured`.
- The verifier repeated this with filed, approved, dismissed and queued documents: the worker
  waits for 0008, `manage migrate` reaches it, the queued document then processes, and unassigning
  an old automatic filing records `should_not_file`.

## 4. Integration session (headless Chrome, test environment, `415e38b`)

Screenshots are outside the repository (`/home/claude/reports/integ3/`).

- **Staff actions.** Eight samples from `fixtures/he/` were added through "הוספת מסמכים". A copy of a
  106 for a client with a valid ID filed itself; the duplicate was refused at intake. Then:
  - a 106 filed as a second employer; the flyer marked not relevant;
  - an 867 filed, then moved to another client with a reason;
  - the automatic filing approved.
- **F3.** The panel asks for confirmation before a completion request. A direct API call without a
  reason answered `409 identity_override_blocks_request`.
- **Reports.** Three "דיווח על בעיה" notes were sent, one by a non-admin; one was marked handled.
- **"בקרה ולמידה" against a hand count.** Documents 9, filed by itself 1, waited 8, failed 0.
  Corrections: 5 rows on 4 documents, `wrong_owner` 1 (form 867), `none` 3. Every number matched.
  The drill-down opens the document panel. The CSV has a byte-order mark and 15 lines (a header,
  9 runs, 5 corrections).
- **Importer.** A synthetic two-sheet workbook with the header below title rows and six bad rows:
  sheet choice, rejected rows with Hebrew reasons, and apply all worked.
- **Non-admin.** No "בקרה ולמידה" in the navigation, and a notice on the page. The summary,
  documents, CSV and notes endpoints answered `403 admin_only`.
- **Seam bugs found and fixed** (details in the integration report):
  - analytics counted skipped or paused readings as calls, and counted not-applicable checks as failed;
  - an exhausted retry budget left no run row;
  - failed documents appeared under "why documents waited";
  - the judge card's wording was misleading;
  - the GO_LIVE report path was wrong;
  - the `#trial` lines sent unclassified documents;
  - the screen's code table was guessed (now exactly the backend's codes, with a test both ways).
- **Per-kind `fallback` evidence (this commit).** The page was checked in `verify` with the reader
  on a mock transport: three 106 copies for a valid-ID client, one seeded 106. The card showed, for
  form 106, "2 times only confirmed · 1 time found a difference · 2,888 tokens that would be saved"
  and not yet a candidate.

## 5. Sixth independent verification: first pass, re-check and final check

The verifier worked on snapshots, changed nothing tracked, made no real API call and used
synthetic data only. Each pass ran 1,712 to 1,752 differential runs (52 samples, 13 scripted
replies, the four mode × enforcement combinations) and a session under the trial settings.

| Pass | Snapshot | Verdict |
| --- | --- | --- |
| First pass | `181a985` | The rule held (no reply caused a filing), but real documents were not yet safe in the planned settings (`fallback`, enforcement on): W1 and W2. |
| Re-check | `53f973c` | Trial settings (`verify`, enforcement on): all 16 clean valid-ID documents filed themselves, 0 violations in 1,752 runs. One new way to file a wrong document with an honest reply: W13. |
| Final check | `b864069` | With the trial settings, no way found to file a wrong document when the reply is honest and complete; all clean documents still file themselves; 0 violations, 0 rows with `pass` and a failed check, 0 status changes against `53f973c`. What remains depends on the reader working (W17). |

The coordinator's summary of the final state: safe to start real documents with `verify` and
enforcement on, as far as synthetic tests can show. The `reader_unavailable` rule (`9608475`),
added after the final check, has **not** been seen by the verifier; it rests on its 20 tests.

| id | sev | finding | final status |
| --- | --- | --- | --- |
| W1 | major | In `fallback`, two crafted documents the local reader misread but considered "sufficient" filed with no second look. One was a pension report whose text names form 106; the other was a non-client's 106 that prints a client's ID as the spouse. | **Fixed** (`f140793`), confirmed by the re-check. `verify` is the default and the wet test's mode; "sufficient" is stricter; every run records `local.sufficient`. |
| W2 | major | With enforcement on, a line chosen at upload skipped the judge and recorded `pass`. | **Fixed** (`f140793`), confirmed. |
| W3 | minor | The issuer check held correct lines (abbreviated issuer). | **Fixed** (`f140793`), confirmed. |
| W4 | minor | A completion request on a document not filed to that line was accepted, wrote no correction, and bypassed F3 after a failed reading. | **Fixed** (`cb5787d`), confirmed. |
| W5 | minor | The importer kept 9-digit IDs failing the check digit. | **Fixed** (`721a8ed`): rejected in staging, a warning in test. Confirmed through `importer.parse`; staging import end to end not run by the verifier. |
| W6 | minor | Formatted empty rows and title rows counted toward the row limit. | **Fixed** (`cb5787d`), confirmed. Untested: 1,000 or more empty rows in the middle of a sheet end it there. |
| W7 | minor | Two ID columns: the first was taken silently. | **Fixed** (`cb5787d`), confirmed. |
| W8 | minor | After an undo, "reanalyze" re-filed a document into the line chosen at upload. | **Fixed** (`403dcbf`), confirmed by the final check. |
| W9 | minor | Exact per-kind counts in the report could point to one person. | **Fixed** (`eb8660a`): counts below 3 are "<3"; confirmed. |
| W10 | polish | Typographic quotes in headers; float strings in CSV IDs. | **Fixed** (`cb5787d`), confirmed. |
| W11 | polish | Re-import silently replaced names staff changed. | **Fixed** (`cb5787d`), confirmed. |
| W12 | polish | A reanalysed document's run was also `attempt=1`. | **Fixed** (`f140793`), confirmed. |
| W13 | major | A 106 a client issued *as a household employer* (client's number printed as the employer's or the deductions file) filed into the client's own 106 line under honest replies. | **Fixed** (`7954b1f`): new `employer` label context; check `owner_context` (hold `judge_owner_context`) when the number appears only in a non-person context; a reply listing the owner's number under a non-person category disagrees (`owner_role`). Confirmed by the final check: all 9 combinations held with enforcement on. |
| W14 | minor | WhatsApp documents of unrestricted kinds from an authorised contact file with no second reading (WhatsApp is not an external channel in the trial). | **Documented** (`eb8660a`): WhatsApp is not connected in the wet test and gets no second reading; GO_LIVE names the setting to change. |
| W15 | polish | A 106 stating two tax years read "no tax year found". | **Fixed** (`7954b1f`): `several_years`; confirmed. |
| W16 | polish | The sealed verdict `hold` also counts documents for which no filing was proposed (the flyer). | **Open** (analytics' "judge hold" is slightly high). |
| W17 | minor in `verify` | An employer-issued form whose client number has no readable label (a table, a later page, a bare number, or OCR that lost the label) passes the judge; only the second reading stops it. | **Mitigated, open**: in `verify` a reply that lists the number in a non-person category holds it, and since `9608475` a missing reply holds it (`reader_unavailable`). It can still file if Claude omits the number. Before any move to `fallback`, an unlabelled owner must count as not sufficient. |
| W18 | polish | The report's per-kind token totals are exact (one call of a rare kind shows its tokens). | **Open.** |

## 6. The integration's own additions (`415e38b`, `eb8660a`)

- The learning report and the page answer "when can `fallback` be switched on for a kind"
  (`analytics.fallback_evidence`). It counts per kind the calls made while `local.sufficient` was
  true: only confirmed (and their tokens), caught a difference, no answer, staff corrections after
  a confirmation, a rule-of-three miss-rate bound, and a candidate flag (at least 30 clean calls).
- New test: `test_fallback_evidence_per_kind_in_verify_mode` drives `verify` with an agreeing and
  a disagreeing reply. It also undoes a confirmed filing and checks that the report stays anonymised.
- `scripts/make_env.py --reader trial` was re-checked: it writes `verify`, enforcement `yes`,
  unclassified `no`, and channels `paper,email,portal`. `Settings.prepare()` accepts the file in
  staging; the provider counts as configured once a key is filled in. Backup settings stay in
  `/etc/tik/backup.env`.
- W9: per-kind counts below 3 written as "<3" in the learning report (the page on the server keeps exact numbers).
- W14 (from the re-check): GO_LIVE and MONITORING say that WhatsApp is not connected in the wet test and that, with the wet-test channels, a WhatsApp document never gets a second reading.
- Documents updated to the `verify` decision.

## 7. Not verified

- The real Claude API, real documents and scanned photos. Every token count, outcome and timing in
  a run row so far comes from a mock.
- CI on `d09c751` was still running when this was written: check the latest run under "Actions"
  for the deployed commit (section 2). Until a green run, the off-server backup and the restore
  from the copy are proven only by the deployment agent's local rehearsal.
- WhatsApp and IMAP end to end inside the measurements (only the gate and `.eml` upload).
- Safari, Firefox, real phones, and opening the CSV in Excel.
- The `reader_unavailable` rule by the verifier (only its own tests).
- W17's layouts on real payroll printouts; how often Claude omits an employer's number.
- How often the stricter "sufficient" rule fails on real documents. The report's per-kind table
  will show it after the first week of `verify`.
