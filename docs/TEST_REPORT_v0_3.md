# Test evidence: the v0.3 wet-test build

6 December 2026. Base: release 0.2.0 (`0cfd251`). Built by four agents against
[plan/V0_3_WET_TEST_SPEC.md](plan/V0_3_WET_TEST_SPEC.md), merged and integrated (`181a985`), checked by a
sixth independent verification, fixed in two rounds (`c9957f8`, `53f973c`), and documented on
`wt/integ3` (this commit). Scope: synthetic clients and documents only, in the `test` environment.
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
| This commit (SQLite / PostgreSQL) | `wt/integ3` after `53f973c` | 1197 passed, 7 skipped / 1202 passed, 2 skipped |

`npm run typecheck` and `npm run build` pass at every row above. Two builds give byte-identical
`dist/app.js` and `dist/styles.css`.

Test files added for v0.3: `tests/test_v03_judge_runs.py` (mode, judge, run rows, W1–W3 and W12),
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

## 5. Sixth independent verification (`181a985`)

Method:
- 1,712 runs (1,532 with the reader on) over 52 synthetic samples, each in 4 mode × enforcement
  combinations and with 13 scripted replies;
- a record search for leaks;
- a hand count of the analytics;
- access checks, the importer and the migrations.

Result:
- No reply caused a filing or moved one, and no record leaked a name, ID, issuer, file name or note.
- The findings, and their status at `53f973c`:

| id | severity | finding | status |
| --- | --- | --- | --- |
| W1 | major | In `fallback`, two crafted documents the local reader misread but considered "sufficient" filed with no second look. One was a pension report whose text names form 106. The other was a non-client's 106 that prints a client's ID as the spouse. | **Fixed** (`f140793`). `verify` is the default and the wet test's mode. "Sufficient" is stricter: a denied or competing kind, or a second valid personal ID, fails it. Every run records `local.sufficient`. The two files are in `tests/samples/` with tests. |
| W2 | major | With enforcement on, a line chosen at upload skipped the judge and recorded `pass`. | **Fixed** (`f140793`). `_judge_chosen_line` holds; `judge.seal` never records `pass` with a failed check. |
| W3 | minor | The issuer check used exact equality, so it held correct lines ("אור ים דוגמה" against "…בע"מ"). | **Fixed** (`f140793`): it uses `filing.issuer_compatible`. |
| W4 | minor | A completion request on a document not filed to that line was accepted. It wrote no correction and bypassed F3 when the reading had failed. | **Fixed** (`cb5787d`): `409 not_filed_here`; F3 applies with no evidence; a correction row is written. |
| W5 | minor | The importer kept 9-digit IDs that fail the check digit. | **Fixed** (`721a8ed`): rejected as `invalid_check_digit` in staging; in test they are kept with a warning. |
| W6 | minor | Formatted empty rows and title rows counted toward the 10,000-row limit. | **Fixed** (`cb5787d`). |
| W7 | minor | Two ID-headed columns: the first was taken silently (possibly the spouse's). | **Fixed** (`cb5787d`): `422 two_id_columns`, with a column picker. |
| W8 | minor | Unassigning a document filed into a line chosen at upload, then "reanalyze", re-files it there (the upload hint stays). | **Open** at `53f973c`. |
| W9 | minor | The report's per-kind counts are exact; in a small office one document of a rare kind can point to a person. | **Fixed** (this commit): per-kind counts below 3 are written as "<3" in the report and their rows' rates are left out; test `test_report_writes_small_per_kind_counts_as_less_than_three`. |
| W10 | polish | Typographic quotes in headers; float strings in CSV IDs. | **Fixed** (`cb5787d`). |
| W11 | polish | A re-import silently replaces names staff changed. | **Fixed** (`cb5787d`): flagged in the preview. |
| W12 | polish | A reanalysed document's second run row was also `attempt=1`. | **Fixed** (`f140793`): `attempt` counts per document. |

The verifier's re-check of these fixes is reported separately.

## 6. This commit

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
- Suites at this commit: SQLite 1197 passed, 7 skipped; PostgreSQL 1202 passed, 2 skipped.

## 7. Not verified

- The real Claude API, real documents and scanned photos. Every token count, outcome and timing in
  a run row so far comes from a mock.
- CI for this build: the image, the staging stack and the off-server backup job have not run on
  these commits.
- WhatsApp and IMAP end to end inside the measurements (only the gate and `.eml` upload).
- Safari, Firefox, real phones, and opening the CSV in Excel.
- How often the stricter "sufficient" rule fails on real documents. The report's per-kind table
  will show it after the first week of `verify`.
