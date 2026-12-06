# Monitoring the wet test: the page, the records, the report, and the loop to a new rule

Release 0.3 measures what happens to every document so that the first test with real documents
teaches us where the reading, the routing or the filing goes wrong, and how to move work from the
external reader to deterministic code. Nothing on the server changes its own rules: the server
measures, a developer reads an anonymised report, writes a rule in the repository, tests it on
synthetic samples and deploys it.

## What is implemented, simulated, never run

| Part | Status |
| --- | --- |
| Run rows, corrections, notes, judge, analytics API, CSV, learning report, "בקרה ולמידה" page | Implemented; covered by tests on SQLite and PostgreSQL; walked through in headless Chrome on the test environment (`/home/claude/reports/integ3/`, not in the repository). |
| The external reader inside these measurements | Simulated only: a mock of the Messages API (`tests/test_v03_integration.py`, `tests/test_v03_judge_runs.py`). The browser walk-through ran with the reader off. Token counts, outcomes and timings from a real Claude call have never been seen. |
| Numbers on real documents | Never run. Every figure so far comes from the synthetic set in `fixtures/he/`, whose seeded ID numbers fail the check digit on purpose. |

## 1. The records (codes, numbers and booleans only)

- **`pipeline_runs`** (migration 0007): one row per processing attempt, written also when the
  attempt fails and when the retry budget runs out (`decision_code = retries_exhausted`,
  `error_stage = retries`). It holds the local reading's kind, year, whether an owner was found,
  how many candidates, page and text-quality numbers; the gate's decision and reason; the reader's
  outcome, model id and tokens; the judge's verdict and checks; the decision code; and, on failure,
  the stage and the Python exception type. Never text, names, issuers or ID numbers.
- **`corrections`** (migration 0008): one row per staff action that files, moves, removes, marks
  not relevant or approves a document. For kind, year, owner and line: whether the person's
  choice equals what the system proposed (true / false / no proposal). A category (`none`,
  `wrong_kind`, `wrong_year`, `wrong_owner`, `wrong_line`, `missed`, `should_not_file`, `other`),
  the catalog kind codes of the local reading, the reader and the person, and which stage was
  wrong. The owner is stored only as equal or not, never the number.
- **`staff_notes`**: the free text staff write with "דיווח על בעיה". It stays on the server, is
  listed only to admins, and is never in the CSV or the report.

## 2. The page "בקרה ולמידה" (admins only)

- **Four numbers**: documents that came in, filed by themselves, waited for a person, failed. A
  line under them counts documents with no run row (received before the upgrade, or still queued).
- **Why documents waited**: the decision codes of documents that did not file themselves, in
  plain Hebrew. The most frequent reason is the first place to improve.
- **What failed**: the stage and, where known, the kind of error. The original is always kept.
- **What staff corrected**: the categories, and per form kind how many of the corrected documents
  were wrong.
- **The check before filing (the judge)**: how many documents the judge held, and how often each
  check did not pass. A failed check holds a document only when it was about to file itself
  (`TIK_JUDGE_ENFORCE=yes`); a document that waited for another reason is counted under the
  check but was not held by it. A check that does not apply (no owner, no printed page count) is
  not a failure.
- **Claude**: how often it was asked, how often the server managed alone (`local_sufficient`),
  how the calls ended, and the tokens. Skipped and paused readings sent nothing and are not calls.
- **Documents to look at**: failed, held, corrected, Claude asked; "פתיחה" opens the normal
  document panel, where staff can also correct it.
- **CSV**: every run and correction row, codes only, UTF-8 with a byte-order mark for Excel.
- **Staff reports**: open and handled notes.

Every code on the page comes from one file, `frontend/src/lib/codes.ts`. A test
(`tests/test_v03_integration.py`) fails when the backend can return a code the file does not know,
or the file lists a code the backend cannot return.

## 3. The learning report

```
docker compose exec app python -m app.manage learning-report --out /backups/learning-report/
```

With a trailing `/` (or an existing directory) it writes `learning-report.json` and
`learning-report.md` inside it; without one, `PATH.json` and `PATH.md` beside it. It is anonymised: catalog kind codes, check codes, decision codes and counts only; no
document ids, names, ID numbers, issuers, file names, text or notes. A test seeds names, numbers,
an issuer, a file name and a note and asserts none of them appears. Read it in this order:

1. **Where to write the next rule**: kinds ranked by documents the local reading missed or got
   wrong (from staff corrections) plus reader calls that only confirmed the local reading, with
   which stage was wrong and why the kind's documents waited.
2. **The external reader**: calls, what was not sent, what the fallback saved, the outcomes, which
   local check failed when the reader was asked, and which of those calls then only confirmed the
   local reading (those tokens are what a rule could save), per kind.
3. **What the local reading missed**: the kind staff chose against the kind the server read.
4. Per kind, per check, per category, the kind confusion (local, reader, staff), and the kinds
   with the highest miss rate.

## 4. From the report to a new rule

1. Pull the report from the server (docs/GO_LIVE.md, wet test W5). Prefer the report: it has no
   document ids. The CSV has codes only but carries each document's random id and arrival time,
   so it can be matched back to a document on the server; send it only when the report is not enough.
2. Pick the top row of "Where to write the next rule". The wrong stage tells you where to work:
   `local` / `not_found` in `app/analysis/` (a reading rule), `owner` in the ID match or the client
   list, `filing` in line choice (`app/filing.py`), `reader` in the reader's merge.
3. Make a synthetic sample that reproduces the pattern in `fixtures/he/` (never a real document)
   and a failing test; write the rule; both suites green; deploy with a pinned commit.
4. Compare the next report: the row should drop, the reader's "only confirmed" calls for that
   kind should fall, and nothing else should rise. A rule never lets the judge or the reader file
   a document; the judge can only hold.
