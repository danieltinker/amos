# v0.3 — wet test: measure, judge, learn

Status: plan, 6 Dec 2026. Base: `main` at `0cfd251` (release 0.2.0). Working branch: `wet-test`.

The owner will run a first test with **real documents and the Claude reader on**, on a server he
controls, and wants to learn from it: which documents failed and why, where the reading or the
routing was wrong, and how to move work from the model to deterministic code. This spec is the
contract for that build. Everything in `AGENTS.md` still binds; in particular the gate runs before
any external call, model output is untrusted, automatic filing is decided from the local reading
alone, and **this repository stays synthetic** (no real document, name, ID or text in code, tests,
fixtures, logs or reports that leave the server).

## 1. Principles

1. **Deterministic first, tokens as a fallback.** The local reader runs on every document. The
   external reader is called only when the local result is not enough (mode `fallback`), unless the
   office chooses to have every automatic filing checked (mode `verify`).
2. **A judge between reading and filing.** One module decides whether a proposed filing may go
   ahead. It can only allow what the local reading alone supports, or hold. It never files.
3. **Every document leaves a record** of what each stage did and why, without document text.
4. **Staff corrections are the ground truth.** What a person changed is recorded as a labelled
   mistake of the stage that got it wrong.
5. **Learning happens in the repository, not on the server.** The server produces an anonymised
   report; rules are written by developers, tested on synthetic samples, and deployed. Nothing on
   the server rewrites its own rules.

## 2. Reader mode

New setting `TIK_EXTERNAL_MODE`: `fallback` (default) or `verify`. (`TIK_EXTERNAL_EXTRACTOR=none`
still turns the reader off.) `decide_route` keeps every existing refusal and adds, after them:

- `fallback`: allowed only when the local reading is **insufficient**: no kind, no tax year, no
  owner or several candidates, the judge's deterministic checks did not pass, or the text layer /
  OCR quality is below the analyzer's own threshold. Otherwise `Route(False, 'local_sufficient')`.
- `verify`: as today (every document that passes the gate is sent); the reply is the judge's
  second opinion.

The gate still reads only settings, the channel and the local result. Tests prove no call is made
when the local reading is sufficient in `fallback`.

## 3. The judge (`app/judge.py`)

Input: the document, the local reading, the resolved owner and scope, the proposed line, and the
external reading when one exists. Output: `Judgement(verdict, checks)` with `verdict` in
`pass | hold` and `checks` a list of `{code, ok, detail_code}`. No free text from a model, no
document text.

Deterministic checks (always, free): ID check digit of the owner; owner is a client in scope; tax
year present and within the catalog's plausible range; kind supported by at least the catalog's
minimum evidence for that kind; issuer consistent with the chosen line; page count and text
quality above threshold; no second known person's ID on a single-owner form; duplicate by hash.
Model check (only when an external reading exists): kind, year and owner equal to the local ones
(this is today's `model_disagrees`, moved here).

A filing happens only when the existing local-only rule would file **and** the verdict is `pass`.
A `hold` uses the existing explanation codes where one fits and new ones where none does; every
new code gets Hebrew staff text in `app/explanations.py`. Moving the logic must not change any
existing outcome: the whole current suite stays green unmodified except where a test asserts the
location of the logic.

## 4. Records (migration 0007, owner: pipeline agent)

`pipeline_runs`: `id, document_id, attempt, started_at, finished_at, stage_ms (json), channel,
local (json: kind, year, owner_found, owner_candidates, basis, ocr_used, pages, text_chars,
quality), route_allowed, route_reason, reader_outcome, reader_model, tokens_in, tokens_out,
judge_verdict, judge_checks (json), decision_code, filed, requirement_id, error_stage,
error_type`. One row per processing attempt, written also when processing fails. Values are
codes, numbers and booleans. Never text, names, issuers or ID numbers.

## 5. Corrections, notes, importer, F3 (migration 0008, owner: office-backend agent)

- `corrections`: written by every staff action that files, moves, reassigns, marks not relevant,
  or approves a document: `document_id, run_id, actor_id, action, at`, and per field (`kind`,
  `year`, `owner`, `line`) `proposed_equal` true/false/null, plus `category` in
  `none | wrong_kind | wrong_year | wrong_owner | wrong_line | missed (system had no proposal) |
  should_not_file (auto-filed, then moved or removed) | other`. For `owner` store only equality.
- `staff_notes`: a staff member's own free-text note about a document or about the system
  (`document_id` nullable, `text` ≤ 2000, `actor_id`, `at`, `status` open/closed). This is the
  office's feedback channel; notes stay on the server and are excluded from the learning report.
- **F3**: the server refuses a completion request on a document filed under an identity override
  (`409 identity_override_blocks_request`) unless the request carries its own `override_reason`.
- **Importer**: find the header row within the first 15 rows; recognise `תעודת זהות`, `ת.ז`,
  `מספר תיק` (when its values are 9-digit valid IDs) as the ID and `שם תיק`, `שם הלקוח`, `שם` as the
  name; when both an ID column and a file-number column (`מס' תיק`) exist, the ID column is the
  identifier and the file number goes to a new nullable `clients.file_number`; never pad a value
  that is not a valid ID after padding (check digit); choose the sheet by a `sheet` parameter,
  defaulting to the sheet whose title contains the import year, else the active one; do not reject
  the whole file for bad rows: the preview returns `rejected: [{row, reason_code}]` and imports
  the good rows only after staff confirm. Synthetic test workbooks only.

## 6. Analytics API (owner: office-backend agent; admin role only)

- `GET /api/analytics/summary?from=&to=` → `{documents, auto_filed, held, failed, by_decision:
  [{code, count}], by_error: [{stage, type, count}], reader: {calls, by_outcome, tokens_in,
  tokens_out, avoided (local_sufficient)}, judge: {pass, hold, by_check: [{code, failed}]},
  corrections: {total, by_category, by_kind: [{kind, total, wrong}]}, timings: {p50_ms, p95_ms}}`
- `GET /api/analytics/documents?filter=failed|held|corrected|reader_used&limit=&cursor=` → rows
  `{document_id, received_at, channel, decision_code, judge_verdict, reader_outcome, category}`
  for drilling down; the document itself opens in the existing document panel.
- `GET /api/analytics/export.csv` → the run and correction rows (codes only).
- `POST /api/notes`, `GET /api/notes`, `PATCH /api/notes/{id}`.
- `python -m app.manage learning-report --out PATH` → an **anonymised** JSON + Markdown report:
  counts and rates per kind and per check, the confusion between local kind, reader kind and the
  kind staff chose, which stage was wrong per correction category, reader calls that only
  confirmed the local reading (tokens that a rule could save), and the catalog kinds with the
  highest miss rate. No document ids, names, ID numbers, issuers, file names or text. A test
  asserts that a report built from seeded data contains none of the seeded names or numbers.

## 7. Screens (owner: UI agent)

An admin page "בקרה ולמידה" (plain Hebrew, same design language): the summary as a few numbers
and short ranked lists ("why documents waited", "what failed", "what staff corrected"), the
drill-down list opening the document panel, reader usage and what the fallback saved, and a
download of the CSV. On every document panel and in the header: "דיווח על בעיה" opening a short
note form. A notes list for admins. No charts library; simple bars in CSS are enough.

## 8. Deployment for the wet test (owner: deployment agent)

`bootstrap.sh --ref main`; `.env.staging.example` trial block for a wet test (`fallback` mode,
unclassified documents **not** sent by default, WhatsApp restrictions unchanged); an off-server
copy of each backup (`deploy/backup-staging.sh` to a second host or bucket over SSH/rclone, with
the restore drill run against the copy) and the checklist steps for it; `docs/GO_LIVE.md` gains a
"wet test" section: the written approval the owner must hold, the reader mode, how to read the
new page, how to pull the learning report, how to end the test and delete the data.

## 9. Acceptance

Both suites and CI green; the differential property still holds (no reply causes a filing); in
`fallback` no call when the local reading is sufficient; every processed or failed document has a
run row; every staff action has a correction row; the learning report leaks nothing; an
independent verifier attacks the judge, the records and the report before the owner deploys.
