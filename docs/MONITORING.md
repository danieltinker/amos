# Monitoring the wet test: the page, the records, the report, and the loop to a new rule

Release 0.3 measures what happens to every document so that the first test with real documents
teaches us where the reading, the routing or the filing goes wrong, and how to move work from the
external reader to deterministic code. The wet test runs in `TIK_EXTERNAL_MODE=verify` (Claude
reads every document the gate allows, as a second opinion that can only hold a filing) because the
sixth verification showed that in `fallback` a confidently misread document files with no second
look. With enforcement on, `verify` also means: a document the gate allowed is filed automatically
only when the second reading arrived and agreed; otherwise it waits as `reader_unavailable`. Every
run row records `local.sufficient`, whether `fallback` would have asked; the report turns that into
per-kind evidence for switching to `fallback` later (section 3a). Nothing on the server changes its own rules: the server
measures, a developer reads an anonymised report, writes a rule in the repository, tests it on
synthetic samples and deploys it.

## What is implemented, simulated, never run

| Part | Status |
| --- | --- |
| Run rows, corrections, notes, judge, analytics API, CSV, learning report, "בקרה ולמידה" page | Implemented; covered by tests on SQLite and PostgreSQL; walked through in headless Chrome on the test environment (`/home/claude/reports/integ3/`, not in the repository). |
| The external reader inside these measurements | Simulated only: a mock of the Messages API (`tests/test_v03_integration.py`, `tests/test_v03_judge_runs.py`, and a browser session against a mock transport in `verify`). Token counts, outcomes and timings from a real Claude call have never been seen. |
| Numbers on real documents | Never run. Every figure so far comes from the synthetic set in `fixtures/he/`, whose seeded ID numbers fail the check digit on purpose. |

**WhatsApp in the wet test.** WhatsApp is not connected in this test, and under the wet-test
settings (`TIK_EXTERNAL_CHANNELS=paper,email,portal`) a WhatsApp document is never sent for a
second reading: the route is `channel_not_allowed`. A WhatsApp document of an unrestricted kind
from an authorised contact would therefore file on the local reading and the judge alone, exactly
as in `fallback` (verification 6, W14). Such runs show `route_reason: channel_not_allowed` and
`local.sufficient`, and are not counted in the per-kind `fallback` evidence, which only counts
calls that were made.

## 1. The records (codes, numbers and booleans only)

- **`pipeline_runs`** (migration 0007): one row per processing attempt, written also when the
  attempt fails and when the retry budget runs out (`decision_code = retries_exhausted`,
  `error_stage = retries`). It holds the local reading's kind, year, whether an owner was found,
  how many candidates, page and text-quality numbers, and `sufficient` (true when the judge's
  deterministic checks all passed and kind, year and one owner were found: in `fallback` the
  reader would not have been asked; null for a fixture hit); the gate's decision and reason; the reader's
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
  plain Hebrew. `reader_unavailable` ("Claude was not available") here in numbers means a reader
  problem (key, balance, outage), not a reading problem: run `check-reader`. The most frequent reason is the first place to improve.
- **What failed**: the stage and, where known, the kind of error. The original is always kept.
- **What staff corrected**: the categories, and per form kind how many of the corrected documents
  were wrong.
- **The check before filing (the judge)**: how many documents the judge held, and how often each
  check did not pass. A failed check holds a document only when it was about to file itself, by
  the local rule or into a line chosen at upload (`TIK_JUDGE_ENFORCE=yes`); a document that waited
  for another reason is counted under the check but was not held by it. The checks include
  `owner_context` (the client's number appears only as an employer or deductions-file number) and,
  in `verify` with enforcement on, `reader_available` (the second reading arrived; its failure
  holds the document as `reader_unavailable`, with the reader's outcome as the detail). The recorded verdict is
  `hold` whenever a check failed, even when enforcement was off and the document filed. A check
  that does not apply (no owner, no printed page count) is not a failure.
- **Claude**: how often it was asked, how often the server managed alone (`local_sufficient`, only
  in `fallback`), how the calls ended, and the tokens. Skipped and paused readings sent nothing and
  are not calls. Below it, **per form kind, for calls made while the server's reading was already
  sufficient**: how many only confirmed it, how many found a difference, how many confirmed
  documents staff corrected anyway, the tokens `fallback` would save, and whether the kind is a
  candidate (section 3a).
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
document ids, names, ID numbers, issuers, file names, text or notes. Per-kind counts below 3 are written as "<3" and the rates of those rows are left out, because in a small office one document of a rare kind (a maternity or reserve-duty certificate) can point to one person (verification 6, W9); totals, per-check and per-category counts stay exact, and so do token totals per kind (one call of a rare kind shows its exact tokens; verification 6, W18, open polish). The page on the server shows exact numbers. A test seeds names, numbers,
an issuer, a file name and a note and asserts none of them appears. Read it in this order:

1. **Where to write the next rule**: kinds ranked by documents the local reading missed or got
   wrong (from staff corrections) plus reader calls that only confirmed the local reading, with
   which stage was wrong and why the kind's documents waited.
2. **When can `fallback` be switched on for a kind** (section 3a).
3. **The external reader**: calls, what was not sent, what the fallback saved, the outcomes, which
   local check failed when the reader was asked, and which of those calls then only confirmed the
   local reading (those tokens are what a rule could save), per kind.
4. **What the local reading missed**: the kind staff chose against the kind the server read.
5. Per kind, per check, per category, the kind confusion (local, reader, staff), and the kinds
   with the highest miss rate.

## 3a. When can `fallback` be switched on for a kind

The question after a week of `verify`: for which form kinds is Claude's second look only spending
tokens? The report's section of that name (and the per-kind lines on the page) take every call made
while `local.sufficient` was true, the calls `fallback` would not make, and split them per local kind:

| Column | Meaning |
| --- | --- |
| calls while sufficient | Claude calls on documents the server alone found sufficient |
| only confirmed | Claude agreed with the server's kind, year and owner: **tokens `fallback` would save** |
| caught a difference | Claude disagreed and the filing was held: **a filing `fallback` would have let through** |
| no answer | the call failed (timeout, refusal...): no evidence either way; in `verify` with enforcement on these documents waited as `reader_unavailable` |
| staff corrected after confirm | documents Claude confirmed that staff later moved, removed or changed: both readings were wrong |
| miss rate below | with no caught difference and no such correction in n calls, 3/n (rule of three, about 95% confidence) |
| candidate | no caught difference, no correction after confirm, at least 30 checked calls (bound ≤ 10%) |
| calls fallback also makes | calls on documents that were not sufficient; `fallback` would still make them |

A candidate is evidence, not permission. Before any switch, `sufficient` must also treat an
owner number with no readable label as not sufficient (verification 6, W17): an employer-issued
form whose client number sits in a table or on a later page passes the server's checks, and in
`fallback` it would never be read twice.

A caught difference is not always the server's mistake (Claude can be wrong too): open the held
documents in the drill-down ("נשאל Claude") and see who was right. Either way, the kind is not a
candidate until that pattern is understood and, where the server was wrong, made insufficient by a
new check. The mode is still one setting for the whole reader; switch only when every kind that
matters is a candidate, and keep reading the corrections afterwards.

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
