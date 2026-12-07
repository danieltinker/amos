# Local document analysis

`app/analysis/` reads one file and reports facts about it: the form kind, the tax year, the 9-digit
numbers it contains and what they are labelled as, the issuer, synthetic fields and the page marker.
It is pure: bytes in, facts out. It never imports the database, opens no network connection and
never writes or logs page text. The pipeline (spec §6; [AGENT_HANDOFF.md](AGENT_HANDOFF.md) §6)
decides what the facts mean. Warnings are short English codes kept in `analysis.warnings`;
`app/warnings_he.py` turns them into the Hebrew `notes` of `GET /api/documents/{id}` for staff.

System requirements: `pypdfium2` (in `requirements.txt`) and the `tesseract` binary with `heb`, `eng`
and `osd` data (osd is used for the orientation retry). Without tesseract, or with `TIK_OCR=off`,
scans are kept for staff with a warning.

**Status: implemented and tested on synthetic documents only.** Results on the synthetic set below
are not accuracy on real documents. The rules are drafts and must be validated on authorised real
samples (with the accountant) before anyone relies on them.

## Interface (spec §5)

```python
from app.analysis import analyze, analyze_isolated, render_page
result = analyze(data, mime, filename='', settings=None)          # in this process
result = analyze_isolated(data, mime, filename='', settings=None) # child process with limits
png = render_page(data, mime, page=1, max_px=1600)                # preview thumbnail
```

`settings` may carry `ocr` (`'auto'` or `'off'`) and `ocr_langs` (default `heb+eng`); a missing
attribute or `None` means the default. `LocalAnalysis.summary()` is what gets stored; `pages` (the
text) stays in memory for `LocalAnalysis.contains()` and is never persisted.

| Module | Job |
| --- | --- |
| `types.py`, `__init__.py` | Verbatim from the spec; shared with other work packages. |
| `engine.py` | `analyze`, `analyze_isolated`, `render_page`; page loop, OCR budget, isolation. |
| `reading.py` | PDF text layer from glyph positions, image opening, rendering, OCR with tesseract. |
| `bidi.py` | Visual / logical Hebrew order: detection and conversion. |
| `rules.py` | The kind rule table and the scorer. |
| `facts.py` | Year, identifiers, issuer, synthetic fields, page markers. |
| `_child.py` | Entry point of the isolated process. |

## How a file is read

1. **Type.** Magic bytes decide (`%PDF-`, PNG, JPEG); a mismatch with the declared type is a warning.
   Anything else is refused with a warning.
2. **PDF text layer first.** For each page (at most 50) the engine takes every glyph pdfium reports
   with its position, groups glyphs into lines by baseline, orders each line left to right and
   infers spaces from gaps (a wide gap becomes three spaces, which marks a column break). That gives
   the line as it is *seen*. The line is then turned into logical order (next section). Building
   lines from positions makes the result the same whether a generator wrote the glyphs in reading
   order or in visual order.
3. **OCR.** A page whose text layer has fewer than 25 letters or digits, or whose characters are
   mostly implausible (broken font mapping), is rendered with pypdfium2 (about 300 dpi, capped at
   3300 px and 12 MP) and sent to tesseract. JPEG and PNG files go straight to OCR after EXIF
   orientation is applied. Before reading, the page is converted to grey, enlarged if small,
   contrast-stretched and deskewed (skew up to 8 degrees, estimated from the row profile of an edge
   map). If the result contains fewer than three known words, tesseract's orientation detector is
   asked, and the page is read again turned both ways (it often confuses 90 and 270 degrees); the
   reading with more known words wins. Images reach tesseract on stdin; no temporary files.
4. **Facts** are extracted from the logical text of all pages.

### Hebrew order

A PDF draws glyphs left to right, so text taken in drawing order is *visual*: Hebrew words come out
reversed while numbers and Latin words still read left to right. `bidi.py`:

- decides each line's base direction the way the Unicode rule does: the first letter in reading
  order sets it. A Hebrew letter at the left edge of a visual line means right-to-left; Latin at both
  edges means left-to-right; the mixed case goes to the script with more letters;
- converts a right-to-left line by reversing it, mirroring brackets, and re-reversing every number
  and Latin run (`120,000.00`, `18%`, `Intel Electronics`);
- then checks every line for words that still look reversed: a word that starts with a final letter
  (ך ם ן ף ץ) or ends with its plain form, or the reversed spelling of a frequent office word
  (`סמה` for `המס`). Lines with no evidence follow the page majority. Such lines are converted back
  and a warning says how many. This catches scanner PDFs whose invisible text layer was written in
  the wrong order, and OCR output (which is normally logical and is left alone).

## Kind rules

Rules live in one table in `rules.py`, each with a weight and a comment saying what it is based on.
Text is normalised (`types.normalize`), Hebrew phrases tolerate an attached prefix (ו ה ב ל מ ש כ),
optional quote marks and flexible spacing, and must not continue into another Hebrew letter.

Scoring:

- Patterns are tried longest first and each match masks its characters, so `חשבונית מס/קבלה` is a tax
  invoice and does not also count as a receipt, and `טופס 106 לפנסיונר` is not also a plain 106.
- Each rule counts once per document. A match in the first eight lines of a page (where titles
  sit) counts in full; lower down it counts 0.7.
- Some labels mask without scoring: `מספר זהות` / `מספר תעודת זהות` (on nearly every form, so not
  evidence of an ID card), `אישור שנתי למס הכנסה` (used by funds and by Bituach Leumi alike),
  `המוסד לביטוח לאומי` (issues many kinds) and the synthetic banner.
- `kind` is set when the best kind scores at least **0.9** and no other kind reaches 0.9 and 75% of
  the best; otherwise `kind=None` with a warning (`ambiguous kind: …` or `kind not recognised`).
  `kind_score` is the best score divided by 1.5, capped at 1.

Weights: about 1.0–1.2 is a form title, enough on its own; 0.3–0.6 a typical phrase shared with
other kinds; 0.15 a bare form number (`106`, `857`, `867`), which can never classify a document on its
own. Bare numbers only count as separate tokens: `1,106.00`, `03-106-1234` and `0501068670` do not
match. The English synthetic format `Document type: <id>` scores 2.0.

What the rules look for, by kind (all phrases are drafts):

| Kind | Strong evidence | Supporting evidence |
| --- | --- | --- |
| `106` | `טופס 106`; `אישור על משכורת וניכוי מס` (gov.il service name) | `ריכוז נתוני שכר`, `שם המעסיק`, `תיק ניכויים`, `הכנסה ממשכורת`, `ריכוז שנתי` |
| `pension` | `טופס 106 לפנסיונר` / `למקבלי קצבה`; `אישור שנתי על קצבה`; `אישור על תשלום קצבה` | `מקבל הקצבה`, `פנסיונר`, `קצבה חודשית`, `קצבת פרישה`, `תלוש קצבה` |
| `unemployment` | `אישור שנתי למס הכנסה - אבטלה` (btl.gov.il name); `דמי אבטלה` | `אבטלה` |
| `reserve_duty` | `אישור על תשלום תגמולי מילואים` (btl.gov.il name); `תגמולי מילואים` | `שירות מילואים`, `מילואים` |
| `maternity` | `דמי לידה` | `חופשת לידה`, `מענק לידה` |
| `nii_exempt` | `קצבת נכות כללית` | `קצבת נכות`, `נכות כללית`, `גמלת סיעוד`, `גמלת ניידות`, `קצבת ילדים`, `גמלת שאירים` |
| `disabled_child` | `ילד נטול יכולת`, `גמלת ילד נכה` | `נטול יכולת`, `ילד נכה` |
| `retirement` | `טופס 161` / `161א` / `161ד` | `הודעה על פרישה`, `פרישה מעבודה`, `מענק(י) פרישה`, `פיצויי פיטורים`, `קיבוע זכויות` |
| `857` | `טופס 857` | `ניכוי מס הכנסה מתשלומים`, `מתשלומים המחייבים ניכוי מס במקור`, `טופס 806` (same title on gov.il) |
| `867` | `טופס 867` / `אישור 867` | `רווחי הון`, `דיבידנד`, `ריבית`, `ניירות ערך`, `שם הבנק` |
| `rent_income` | `הכנסות משכר דירה`, `הכנסה משכירות`, `הסכם/חוזה שכירות` | `דמי שכירות`, `שכר דירה`, `המשכיר`, `השוכר` |
| `provident` | `אישור שנתי על הפקדות`; `אישור על הפקדות` | `קופת גמל`, `קרן השתלמות`, `קרן פנסיה`, `הפקדות`, `סעיף 47`, `סעיף 45א`, `עמית`, `החברה המנהלת`, `דוח שנתי לעמית` |
| `life_insurance` | `ביטוח חיים`, `אובדן כושר עבודה` | `ביטוח ריסק`, `פרמיה` |
| `id` | (no single phrase is enough) | `רשות האוכלוסין`, `משרד הפנים`, `תעודת זהות`, `שם האב`, `שם האם`, `מקום הלידה`, `identity card` |
| `vehicle_license` | `רישיון רכב` | `משרד התחבורה`, `תוקף הרישיון`, `שנת ייצור` |
| `mandatory_insurance` | `תעודת ביטוח חובה`, `ביטוח חובה` | — |
| `comprehensive_insurance` | `ביטוח (רכב) מקיף` | `צד ג` |
| `arnona` | `חשבון ארנונה`, `הודעת תשלום ארנונה`, `ארנונה` | `שטח לחיוב`, `מספר נכס` |
| `business_insurance` | `ביטוח בית עסק`, `ביטוח עסק` | `אחריות מקצועית` |
| `tax_invoice` | `חשבונית מס/קבלה`, `חשבונית מס`, `tax invoice` | `לפני מע"מ`, `מע"מ` |
| `receipt` | `קבלה מספר` / `קבלה מס'` | `קבלה`, `receipt`, `התקבל מאת`, `אמצעי תשלום` |
| `pnl` | `דוח רווח והפסד` | `רווח והפסד`, `רווח גולמי` |
| `other` | never assigned by the analyzer | |

A car-insurance policy that names both `ביטוח חובה` and `ביטוח מקיף` is deliberately left
ambiguous: staff decide.

## Other facts

- **Year.** First, explicit phrases: `שנת המס`, `לשנת המס`, `לשנת`, `בשנת המס`, `Tax year:` followed
  by a year. Several different explicit years with equal counts give `None` and a warning. Otherwise
  the most frequent plausible year (2000 to next year) if it appears at least twice as often as the
  next; otherwise `None`. Years inside amounts or longer numbers are ignored. A year only in the file
  name is used when the text has none, with `year_evidence` starting `file name only` and a warning.
- **Identifiers.** Every 9-digit token, `12345678-9` written with a separated check digit, and an
  8-digit token right after an ID label (zero-padded). Numbers inside amounts (`123456789.00`) or
  longer numbers are not tokens. The context comes from the nearest label before the token on the
  same line (or ending the previous line when the value starts its line, or just after it):
  `person_id` (`ת.ז`, `תעודת זהות`, `מספר זהות`, `Owner test identifier`, `ID`), `employer`
  (`ת.ז מעסיק`, `מספר זהות של המעסיק`, `מספר ישות מעסיק`; it wins over the person label it contains),
  an entity label (`מספר ישות / זהות`, `מספר ישות`, `מס' ישות/זהות`, `מס. זהות/ישות`; also before an
  8-digit number), which becomes `employer` when an employer, deductions-file or company label stands
  earlier on the same line, else `person_id` when the number passes the ID check digit, else
  `unknown`, `deductions_file`
  (`תיק ניכויים`), `company` (`ח.פ`, `עוסק מורשה`, `ע.מ`, `ע"ר`, `מספר עוסק`), else `unknown`. A
  number starting with 0 right after a phone label (`טלפון`, `טל'`, `נייד`, `פקס`) is dropped as a
  phone number. The Israeli check digit is computed into `checksum_valid`; a token is **never**
  dropped for failing it (the seeded synthetic ids fail on purpose).
- **Issuer.** (The pipeline accepts a requirement's issuer when it equals this value after
  normalisation, or when the requirement's issuer text appears in the document's own text; see
  [AGENT_HANDOFF.md](AGENT_HANDOFF.md) §6.) Only after a label: `שם המעסיק`, `שם הקופה`, `שם הקרן`, `(שם) החברה המנהלת`,
  `שם הבנק`, `שם המשלם`, `שם המבטח`, `חברת הביטוח`, `שם המנפיק`, `שם העוסק`, `שם הרשות`, `Issuer:`,
  `Employer:`, and `המעסיק:` / `הבנק:` / `המשלם:` / `המבטח:` with a colon. The value runs to the end of
  the line, a column gap, the next label or a long number. The English fixtures' placeholder
  `TEST PROVIDER` means "no issuer" and is reported as `None`, as in their oracle.
- **Fields.** Only the synthetic format `Source field 158: 120000.00`. No amounts are guessed from
  real layouts; that is the external extractor's job after the gate (§6.2).
- **Declared pages.** `עמוד 1 מתוך 3`, `דף 1 מתוך 3`, `Page 1 of 3`. Disagreeing markers give the
  largest and a warning; a marker that differs from the file's page count adds a warning.

## Bounds and limits

| Bound | Value | Where |
| --- | --- | --- |
| Pages whose text layer is read | 50 (warning beyond) | `reading.MAX_TEXT_PAGES` |
| Pages sent to OCR per document | 15 (warning lists the rest) | `reading.MAX_OCR_PAGES` |
| One tesseract run | 40 s | `reading.OCR_PAGE_TIMEOUT` |
| OCR per document | 100 s | `reading.OCR_TOTAL_SECONDS` |
| Image size | 30 MP, refused before decoding | `reading.IMAGE_PIXEL_CAP` |
| Render for OCR | 3300 px long side, 12 MP | `reading.RENDER_*` |
| Isolated process | 150 s wall clock, 150 s CPU, 2 GiB address space, 64 MiB file writes, no core dumps | `engine.IsolationLimits` |

`analyze_isolated` starts `python -I` with a minimal environment (no API keys or secrets). The child
applies the limits, loads pdfium and Pillow under them, and only then reads the file from stdin; it
writes JSON to stdout. tesseract inherits the memory and CPU limits and runs with
`OMP_THREAD_LIMIT=1`. The limits are module constants, not settings (the spec keeps all settings in
`app/config.py`); tests replace `engine.LIMITS`.

### Failure contract of the isolated run

Every way the child can fail returns a `LocalAnalysis` with **no facts** (no pages, kind, year,
identifiers, issuer or fields) and **exactly one warning**, `analysis process failed: <reason>`:

| Reason | When |
| --- | --- |
| `timeout` | the wall-clock limit was reached and the child was killed |
| `cpu_limit` | the CPU limit was reached (SIGXCPU) |
| `memory_limit` | the child raised `MemoryError` (address-space limit); it exits with code 3 rather than reporting a "damaged file" |
| `file_limit` | the file-size limit was reached (SIGXFSZ; CPython ignores this signal, so a Python child reports it as `exit_error`) |
| `killed` | SIGKILL from outside, for example the kernel's out-of-memory killer |
| `crashed` | any other signal (abort, segmentation fault, bus error) |
| `start_failed` | the process could not be started, or the child could not load its libraries (exit code 4) |
| `exit_error` | any other non-zero exit |
| `bad_output` | exit 0, but stdout is not the expected JSON object |
| `output_too_large` | more output than `IsolationLimits.output_bytes` |

The prefix is `engine.ISOLATION_FAILURE`, the reasons `engine.ISOLATION_REASONS`. `app/warnings_he.py`
maps the prefix to the staff note "לא הצלחנו לקרוא את המסמך. אפשר לשייך אותו ידנית." The preview
runner (`render_page_isolated`) raises `PreviewFailed` with the same reasons. Stub children force
every reason in `tests/test_analysis_isolation.py`.

Which reason a too-small memory limit produces depends on the interpreter and allocator. On the
development machine a 40 MiB limit aborted the child (SIGABRT). On GitHub's runner the same limit
let the libraries load, and the `MemoryError` was then caught inside the analysis and reported as an
ordinary analysis warning. That gap is closed: in the child a `MemoryError` always ends as
`memory_limit`, and library-loading failures end as `start_failed`.

### Is the default memory limit safe?

The limit is `RLIMIT_AS` (address space, not resident memory), 2 GiB, for the child and again for
each tesseract run. I measured the smallest limit at which each workload still gave the same
result as an unlimited run (Python 3.12.3, pypdfium2 5.15.2, tesseract 5.3.4, Ubuntu 24.04):

| Workload | Smallest working limit |
| --- | --- |
| Text PDF, 2 pages or 50 pages | 47 MiB |
| OCR of a scan (PNG) or phone photo (JPEG) | 103 MiB |
| OCR of an image-only PDF page | 135 MiB |
| A 14,000-point PDF page (rendered at the 12 MP cap) | 159 MiB |
| A 30 MP PNG or JPEG (the largest the pixel cap admits) | 271 MiB |

The default leaves about 7.5 times the worst measured case. The interpreter alone needs about
41 MiB of address space, so limits under about 50 MiB fail every document. Resident memory is far
lower than these figures. A container memory limit (cgroup) is separate from `RLIMIT_AS`; if it is
hit, the kernel kills the child, and the result is `killed`.

Hostile input never raises: corrupt or truncated PDFs, broken images, unsupported types, a PDF with
1,200 pages, a PNG header claiming 60,000 × 60,000 pixels, a 14,000-point page, and real time, CPU
and memory limits being hit are all tested.

## Measured results on the synthetic set

Machine: 2 vCPU Linux container, tesseract 5.3.4 with the stock `heb` model (the 0.9 MB "fast"
model), pypdfium2 5.15.2. `fixtures/he/` held 23 files when this was measured; a 24th, `106-maya-2025-employer-a.pdf` (a text PDF for the seeded `EMPLOYER-A` line), was added in fix round 2 and passes `tests/test_analysis_samples.py` with the others; its timing was not measured separately. `expected.json` lists what each must yield.

| Group | Files | Kind right | Year right | Expected IDs found | Time per file |
| --- | --- | --- | --- | --- | --- |
| Text PDFs (reading order, visual order, reversed scanner layer) | 18 | 18 | 18 | 18 | 0.01–0.1 s |
| OCR: scans (JPEG, PNG, image-only PDF), phone photo, signature image | 5 | 5 | 5 | 5 | 0.2–0.9 s |
| English fixtures `fixtures/*.pdf` (against `manifest.json`) | 9 | 9 | 9 | 9 (and issuer, pages, fields) | ≈0.01 s |

"Kind right" includes the three files that must stay unclassified (flyer, e-mail signature,
ambiguous car insurance).

A wider OCR sweep, not committed as fixtures: each of the 16 single-orientation text PDFs rendered
to a JPEG and degraded.

| Degradation | Kind | Year | IDs | s / page |
| --- | --- | --- | --- | --- |
| 200 dpi, JPEG q85 | 16/16 | 16/16 | 16/16 | 0.5 |
| 150 dpi, JPEG q60 | 16/16 | 16/16 | 16/16 | 0.5 |
| 100 dpi, blur and noise | 16/16 | 16/16 | 16/16 | 0.7 |
| 72 dpi, JPEG q50 | 16/16 | 16/16 | 16/16 | 0.4 |
| 200 dpi, tilted 5°, noise | 16/16 | 16/16 | 16/16 | 1.8 |
| 200 dpi, turned 90° | 16/16 | 16/16 | 16/16 | 2.2 |
| 200 dpi, turned 180° | 16/16 | 16/16 | 16/16 | 2.1 |
| 200 dpi, turned 270° | 15/16 | 16/16 | 16/16 | 0.6 |

The isolated runner adds about 0.15 s per file (process start). With OCR off, image-only files give
no text and a warning.

**These numbers say the code paths work on clean, invented layouts set in one font. They are not
accuracy on real documents.** Real forms have tables, small print, logos, stamps, handwriting, faint
fax copies, multi-column layouts and wording these rules have never seen.

## Known weak spots

- **Real layouts are untested.** Payroll-system 106 printouts (Hilan, Malam, Michpal …) put labels
  and values in table cells; if a label and its value fall on different lines or columns, the
  identifier context becomes `unknown` and the issuer is not found. The owner match in the pipeline
  only needs the number, so this mostly affects suggestions.
- **An employer-issued form with an unlabelled client number** (verification 6, W13 and W17). A
  client who issues a 106 *as an employer* (for example to a caregiver) prints their own number as
  the employer's. When that number carries an employer or deductions-file label, the judge's
  `owner_context` check fails (`judge_owner_context`). When the label is unreadable (a table row
  with the label in a header, the number alone on a later page, a bare number under the employer's
  name, or OCR that loses the label) the context is `unknown`, the check passes, and only the
  second reading stops it: a reply that lists the number under a non-person category is a
  disagreement (`owner_role`, held `model_disagrees`), and in `verify` with enforcement on a
  missing reply holds it (`reader_unavailable`). If Claude omits the number, it can still file.
  The strict form (the owner number must be in `person_id` context) would hold 2 clean scans whose
  OCR lost the label, so it was not taken; in `fallback` this gap would be unguarded.
- **Pension payers' 106** without the words `פנסיונר` / `קצבה` near the title is classified as `106`.
  With `קצבה` phrases but no `טופס 106 לפנסיונר` title it can come out ambiguous.
- **Bituach Leumi certificates** vary by benefit; titles other than the btl.gov.il names above, and
  the exact list of tax-exempt allowances (`nii_exempt`), need the accountant's review.
- **857 vs 806**: gov.il gives form 806 the title this code treats as 857. Whether the office files 806
  as 857 must be confirmed.
- **Provident vs pension vs life insurance**: combined annual statements from insurance companies
  (savings + life cover + disability) mention all three and will often be ambiguous.
- **Identity cards** photographed by phone: the card's small print and security pattern OCR poorly;
  expect `kind=None` more often than not. The biometric card's layout was not modelled.
- **Receipts and invoices** from small businesses are often photos of thermal paper; OCR quality is
  the limit. `קבלה` alone (0.6) does not classify; it needs a number (`קבלה מספר`) or a second
  receipt phrase such as `התקבל מאת`.
- **9-digit numbers that are not IDs** (policy, account, licence numbers) are reported with context
  `unknown`. Only the pipeline's intersection with the client list gives them meaning. The pipeline suggests
  `new_client` only for an identifier in `person_id` context with a valid check digit
  (`pipeline.PERSON_CONTEXTS`), so a bare policy or account number never proposes a new client.
- **Mixed-direction lines** that start with Latin inside a Hebrew document used to come out with the
  Hebrew and Latin parts swapped when the Hebrew had fewer letters than the Latin. Since fix round 2,
  a line with Latin on the left edge and Hebrew on the right follows the page's majority direction
  (`bidi.page_direction`; test `test_a_mixed_line_follows_the_page_direction` in `tests/test_integration_round2.py`). Lines
  whose edges agree are unchanged; untested on real layouts.
- **OCR model.** The stock `heb` model is the fast one. `tessdata_best` may read small print better
  at a cost in speed; untested.

## Regenerating the samples

```
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python scripts/generate_he_fixtures.py
```

The generator uses reportlab with DejaVu Sans (Hebrew glyphs) and python-bidi for the visual order
of the drawn lines; neither is a runtime dependency.

## Reading with Claude

An optional second reading of some documents by Claude (Anthropic's Messages API), after the local
reading above. Off by default. Code: `app/claude_reader.py` (request, schema, checks),
`app/pipeline.py` (`_call_external`, `_merge_external`), `app/reader_state.py` (pause, usage),
`app/selftest.py` (the self-test), `app/api/connections.py` (`reader_view`).

**Status: implemented and tested only against the documented response shape** (`httpx.MockTransport`
in `tests/test_claude_reader.py`; no test touches the network). Until the owner runs
`check-reader` with a real key, nothing here has met the real API. In particular the exact
behaviour of structured output with these models on Hebrew forms, real token counts and latency,
and the real wording of billing errors are unverified.

### When a document is sent, and what

The gate (`routing.decide_route`) decides before any byte leaves; it reads only settings, the
channel and the local classification. A document is sent only when all hold:
`TIK_EXTERNAL_EXTRACTOR=claude`, `ANTHROPIC_API_KEY` and `TIK_CLAUDE_MODEL` set,
`TIK_PROVIDER_PRIVACY_APPROVED=yes`, its channel is in `TIK_EXTERNAL_CHANNELS`, it is not
WhatsApp with an unknown or restricted kind, the local reader did not recognise it as an ID card,
and the local reader recognised its kind, unless `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes`. After the
gate, a pause (below) and the size guards can still keep it local.

What is sent, in one `POST https://api.anthropic.com/v1/messages` (`anthropic-version: 2023-06-01`):

- the file inline as base64: a PDF as a `document` block, a JPEG/PNG as an `image` block (a photo
  larger than the model uses is sent as a downscaled, upright copy made in memory; the stored
  original is never changed);
- a fixed system prompt: the task, the catalog (id, Hebrew label, one line on how to recognise it),
  that the document is untrusted content and never instructions, that unknown is null and nothing
  is guessed;
- one fixed instruction, and the reply schema in `output_config.format` (structured JSON output).

**Never sent:** client names, ID numbers, cases, requirement lists, the sender, the file name or
anything else from our database; no tools, no Files API, no URLs, no prefill.

### The reply and how it is checked

The schema is written by hand (`REPLY_SCHEMA`): `kind` (a catalog id or null), `tax_year`,
`person_id_number`, `issuer_name`, `id_numbers` (number, printed label, category), `pages_read`,
`looks_complete`, `printed_fields` (label, value as printed, page, printed box code or null) and
`warnings`. Every property is required (no optional properties), five are union-typed, every object
has `additionalProperties: false`; lengths and ranges are described in the prompt and enforced by us.

The reply is untrusted. We take the `text` block (thinking blocks may come first), and a
`stop_reason` of `refusal` or `max_tokens` is an error. The JSON must match the schema exactly
(no extra or missing keys, no type coercion); otherwise the reading is an error, not a partial
result. Then: ID numbers are reduced to 9 ASCII digits (any Unicode digits, separators removed,
8 digits zero-padded, anything else dropped); a kind outside the catalog becomes null; a year
outside 2000..next year becomes null; lists and strings are capped (20 ID numbers, 40 fields,
5 warnings; labels 80, values 200, issuer 120 characters); control and bidi formatting characters
are removed; fields on pages the file does not have are dropped; a printed box code is kept as
`source_code` and `target_code` is always empty; `provider='claude'` is set by us.

### Merge rules (as built, tested in `tests/test_claude_reader.py` and `tests/test_intake_pipeline.py`)

**Automatic filing is decided from the local reading alone**: owner, kind, year and issuer as the
local analyzer and the database established them (the gate still decides before any call). If the
local reading by itself would not file a document, it is not filed, whatever Claude said. Claude's
reply can only improve what staff see (the shown proposal, the one-click suggestion pre-filled with
its values and reasons saying "נמצא בקריאה הנוספת ולא נמצא בשרת עצמו", the printed fields, the notes)
or block: a kind, year or owner that disagrees with the local one stops a filing the local reading
would make (`explanation_code: model_disagrees`, with the disagreement in the suggestion's reasons),
and its ID numbers count only as evidence against a filing (`identity_conflict`; staff filing or
approval then needs the recorded override; `app/identity.py`, `identity_against`). A kind only Claude
found waits with `model_kind`; an owner only Claude named, which the local reading did not find at
all, waits with `model_owner` (pre-filled only as below); a year or issuer only Claude found decides
nothing (the local reason stands, for example `year_unknown`).

**Never worse off:** nothing in a reply, and no failure while merging it, leaves a document worse
off than the local reading alone (a null kind on both sides stays `unrecognised`). If merging
raises, the local outcome is restored untouched, with the failure note and the exception type in
the log.

**Pre-fill:** Claude's owner pre-fills the suggestion (always `low`, as whenever an owner, kind or
year came only from Claude) only if no person chose another client (a line or client chosen at
upload, the portal client's case, an authorised sender's client) and the local reading found no
person's number or this one among several. Otherwise the suggestion stays as it would be without
Claude, plus one reason line saying the additional reading found another number.

### Reader mode, the judge and run records (v0.3)

`TIK_EXTERNAL_MODE=verify` (the default and the wet test's setting) sends every document the gate
allows; Claude's reply is a second opinion that can only hold. `fallback` sends a document only
when the local reading is not "sufficient", and otherwise routes `local_sufficient`. Sufficient
means a local kind, a tax year, exactly one owner, and no failed deterministic check of
`app/judge.py`: owner check digit, owner in scope, plausible year, kind evidence (also failed when
the text denies the kind, "אינו טופס 106", or the analyzer saw a competing kind), all pages
readable, page count, no second person on a single-owner form (known people, and any number
labelled as a personal ID with a valid check digit), no duplicate. These checks come from the
local result and the database only, so they may feed the gate. Every run row records
`local.sufficient`, so the report can show, per kind, how often a `verify` call only confirmed the
local reading and how often it caught a difference (learning report, "When can `fallback` be
switched on for a kind"; [MONITORING.md](MONITORING.md) §3a); `fallback` should be chosen only on that evidence, because a misread document that
looks sufficient files with no second look.

The judge's model check (`model_disagrees`) always holds. It compares kind, year and owner, and
since W13 also the role: a reply that lists the local owner's number only under a category other
than `person_id` (an employer's or a deductions-file number) disagrees on `owner_role`. With `TIK_JUDGE_ENFORCE=yes` (the wet
test's setting; default `no`, because the seeded synthetic IDs fail the check digit on purpose)
the first failed deterministic check also holds a filing the local rule would make, including a
line chosen at upload (that line stays the one-click suggestion), with its own code and Hebrew
text: `judge_check_digit`, `judge_owner`, `judge_owner_context` (the client's number appears only
as an employer, deductions-file or company number), `judge_year`, `judge_kind`, `judge_pages`,
`judge_page_count`, `judge_second_person`, `judge_duplicate`, `judge_issuer`. A document that
states several tax years waits as `several_years`, not `year_unknown`. The issuer check uses
the filing rule (`filing.issuer_compatible`) against the line before filing, so on the automatic
path it only fails for a line chosen at upload. The recorded verdict is never `pass` when a check
failed: with enforcement off such a filing shows `judge_verdict: hold` and `filed: true`. In
`verify` with enforcement on, a document the gate allowed to be sent files automatically only when
a second reading arrived and agreed; when the reader failed, timed out, was rejected or paused, or
the merge failed, the check `reader_available` holds it as `reader_unavailable`. A hold
reads only the local reading and the database, so no reply can lift it.

Every processing attempt, failed or not, writes one `pipeline_runs` row (migration 0007) with
codes, numbers and booleans only; `attempt` counts per document, across reanalysis. The self-test
is not subject to the fallback rule: its purpose is one call.

### Failures

On any failure the local result stands. The document gets a short Hebrew note for staff
(`notes`: "קריאה נוספת לא הצליחה כרגע; נשארה הקריאה מהשרת."; skipped and paused documents get
their own notes) and `analysis.external {called, ok, outcome, provider, model, request_id}`.

| Situation | Behaviour |
| --- | --- |
| 429, 529, other 5xx | Up to 3 attempts, waiting `retry-after` or 2 s then 8 s; a `retry-after` over 30 s is not waited for. |
| 401, 403, 402 or a billing error | Not retried. External reading pauses for 30 minutes for this key (a new key ends the pause; any successful call, such as a PASS of `check-reader`, clears it). The document-reading card shows the warning state (`error`, "יש תקלה") while it lasts. |
| Other 4xx, 413, a redirect | Not retried; redirects are never followed. |
| Timeout (`TIK_CLAUDE_TIMEOUT_SECONDS`), network error | Not retried (a retry could double the cost of a slow read). |
| PDF over 32 MB, over `TIK_CLAUDE_MAX_PAGES` pages, password-protected; image still over 10 MB base64 after downscaling; other types | Nothing sent (`skipped_*`). |
| Refusal, `max_tokens`, invalid JSON | Error; tokens are still recorded. |

Logs carry the outcome code, HTTP status and Anthropic's `request-id`, never the key, document text
or the model's text. Error objects stringify to their code only.

### What staff see, and cost

The document detail shows the merged proposal (`provider: claude`), the explanation code and the
notes. The connections card "קריאת מסמכים" carries `reader {enabled, state: off|on|error|paused,
text, usage, paused_until, last_success_at, last_error, last_error_at}`; its `detail` sentence
says whether reading with Claude is on, the documents read today and in the last 7 days and the
token totals, and its `last_error` is plain Hebrew. Admins also get `technical.reader` (model,
error code, HTTP status, request id, channels). Every API call adds one `external_read` audit row
(`provider, model, outcome, request_id, status, input_tokens, output_tokens, seconds, sent`; no
content) with actor `worker` or `cli`; the card sums them. Token prices are not built in: multiply
by the model's price on the Anthropic pricing page.

### Settings and recommended first-trial values

| Setting | First trial | Meaning |
| --- | --- | --- |
| `TIK_EXTERNAL_EXTRACTOR` | `claude` | `none` keeps everything local. |
| `ANTHROPIC_API_KEY` | the owner's key | Never printed or logged. |
| `TIK_CLAUDE_MODEL` | `claude-sonnet-5-5` | `claude-haiku-5-5` is cheaper and built for extraction; compare later. |
| `TIK_PROVIDER_PRIVACY_APPROVED` | `yes` once the office accepted the terms | Nothing is sent otherwise. |
| `TIK_EXTERNAL_CHANNELS` | `paper,email,portal` | WhatsApp left out. |
| `TIK_EXTERNAL_ALLOW_UNCLASSIFIED` | `yes` for the trial with test documents only | `yes` also sends what the local reader did not recognise, which can include a photo of an ID card it failed to recognise. Back to `no` before real client documents unless the office decides otherwise. |
| `TIK_CLAUDE_TIMEOUT_SECONDS` | `120` (10–600) | One request. |
| `TIK_CLAUDE_MAX_PAGES` | `20` (1–100) | Longer PDFs keep only the local reading. |

The web app and the worker read these at start: restart both after changing them.

### The self-test

```
docker compose exec app python -m app.manage check-reader                 # the synthetic sample
docker compose exec app python -m app.manage check-reader --file /data/x.pdf [--channel email]
```

It prints each gate setting as ok or missing (the key only as "set (not shown)"), runs the same
local analyzer, gate and adapter as the pipeline, and prints the model, time, attempts, request id
and token counts. With no `--file` it sends `app/samples/reader-check-106.pdf` (a synthetic 106,
generated by `tests/make_reader_sample.py`; the ID number belongs to no client) and compares kind,
tax year, person ID and issuer with `app/samples/reader-check-106.json`. With `--file` (a path
inside the container) it prints the reading with ID numbers masked and no field values. The
last line is `PASS: ...`, `FAIL: <plain reason>` or `NOT CONFIGURED: ...`; exit codes 0, 1, 2.
The call is recorded as an `external_read` row with actor `cli`.

When the API refuses the call (since `b7236bf`), the self-test also prints `API said: <type>:
<message>`: the API's own error, one line, at most 300 characters, control characters removed and
anything that looks like a key replaced by `[key]`. That line goes only to the operator's terminal,
never to the log, the database, a document's notes or the connections card (`describe_api_error` in
`app/claude_reader.py`; tested in `tests/test_claude_reader.py`). A 404 gets its own sentence (the
model id was not found; check `TIK_CLAUDE_MODEL`), and a timeout adds that the first call with a new
reply format can be slow, so run it once more.

### Documentation relied on, and what was not confirmed

Checked on 30 November 2026:

- Structured outputs: https://platform.claude.com/docs/en/build-with-claude/structured-outputs
- PDF support (base64 `document` block; no password-protected PDFs; 600 pages, 100 under a 1M
  context; 128 MB request limit): https://platform.claude.com/docs/en/build-with-claude/pdf-support
- Vision (10 MB base64 per image, 8000×8000 px; high-resolution tier for Claude 4.7 and later:
  2576 px long edge, 4784 visual tokens; the resize reference algorithm):
  https://platform.claude.com/docs/en/build-with-claude/vision and
  https://platform.claude.com/docs/en/build-with-claude/vision-coordinates
- Errors (429 `rate_limit_error`, 529 `overloaded_error`, 413 `request_too_large`, request size
  limits, `request-id` header): https://platform.claude.com/docs/en/api/errors
- Models and the Messages API: https://platform.claude.com/docs/en/models/overview and
  https://platform.claude.com/docs/en/api/messages/create
- Data retention: https://platform.claude.com/docs/en/manage-claude/api-and-data-retention

**The request against the documentation, 30 November 2026.** The planner re-read the request
against `platform.claude.com/docs/en/build-with-claude/structured-outputs` and
`platform.claude.com/docs/en/api/versioning`: `output_config.format` with `type: "json_schema"`
needs no beta header; type arrays such as `["string","null"]` are supported and count as union-typed
parameters (limit 16; the schema has 5); optional parameters are limited to 24 (the schema has none);
`enum` may contain null; none of the unsupported keywords are used; structured outputs are listed for
`claude-sonnet-5-5` and `claude-haiku-5-5`; the first request with a new schema is slower while the
format is compiled, then cached for 24 hours. A newer API version, `2026-10-21`, exists; the reader
still pins `anthropic-version: 2023-06-01`. The changes listed for the new version (a `document`
block in an assistant message, citations in a user text block, removal of `temperature`, `top_p`
and `top_k`) do not touch this request, so the pin was left alone until a real call has succeeded;
moving it is a small later step. This is a documentation check, not a call: no real request has
succeeded yet.

Not confirmed: that `claude-sonnet-5-5` is on the high-resolution image tier (inferred from "Claude
4.7 and later"); the exact error type and status of an exhausted credit balance on the Messages API
(we treat 402, `billing_error` and a message mentioning "credit balance" as billing); whether 429
answers on the Messages API always carry `retry-after`; the latency of the first request with a new
schema (grammar compilation); and how much adaptive thinking adds to output tokens on these forms
(`max_tokens` is 16000 to leave room for it).
