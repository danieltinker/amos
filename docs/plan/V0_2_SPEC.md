# Tik v0.2 — deploy-readiness specification

Written 29 November 2026 from Daniel's request. This is the contract every v0.2 work package builds
against. Read `AGENTS.md` and `docs/AGENT_HANDOFF.md` first; their invariants still hold unless a line
below says a decision changed.

## 0. What was asked, and how it is read

> "Get this system ready for deployments. We want to see it accept and collect forms from email and
> business WhatsApp (place manual upload of forms too, until it is fully automated and live connected to
> email and WhatsApp). Analyze the doc to find the client and the type of form it relates to, and fill in
> the system. Simplify the UI and make it friendlier to non-technical people."

Reading taken:

1. **Deployable** means a protected shared *staging* deployment: real staff sign-in, PostgreSQL,
   migrations, a container image, TLS, backups, health checks, no test back doors. `production` stays
   refused at startup; that label is unlocked only after client acceptance (handoff §8).
2. **Channels**: email and WhatsApp Business connectors are complete in code and switched on only by
   deployment configuration. Until they are connected, staff add what arrived by email / WhatsApp / on
   paper through one manual "add documents" flow. Manual and connected intake share one pipeline.
3. **Analysis**: every incoming file is read on our own server (PDF text, Hebrew OCR) to find the form
   type, the tax year and the ID numbers in it; the client is resolved against the client list; the
   document is filed to the right case and requirement, or a one-click suggestion is shown to staff.
4. **UI**: an inbox-first Hebrew office workspace for clerks, with plain language and one obvious action
   per item; technical tools move under "settings and tools".

Decisions changed from the handoff (owner instruction, 29 Nov 2026):

- **Email intake is back in scope** (handoff §2.4 deferred Gmail). WhatsApp and the portal are unchanged.
- A third environment value, `staging`, exists. The `test` guard and the `production` refusal remain.
- A **local analyzer** now reads arbitrary documents. The exact-hash fixture extractor remains, in the
  test environment only. The Claude adapter stays opt-in behind the pre-extraction gate (§6.2).

Still not authorised by this work: office DB access, office WhatsApp number cutover, customer-data
transfer, Liram contact, financial posting, filing, payment. Connectors ship disabled; which mailbox or
number is connected, and with which data, is the owner's decision at deploy time.

## 1. Invariants (unchanged, restated because they shape the code)

- Model or analyzer output is untrusted data. It never chooses permissions, target tax codes or actions.
- No document bytes leave the server unless the gate in §6.2 allowed it *before* the call.
- Originals are immutable and preserved; receipt, filing (received), approval, posting and submission
  are separate events. Automatic matching may set `received`, never `approved`.
- A sender (phone, email address) is a hint about who is writing, not proof of whose document it is.
- Never invent accounting codes. `target_code` stays refused.
- `dist/` is rebuilt from source, never hand-edited. Existing fixture PDFs are hash-pinned; do not
  regenerate them. New synthetic fixtures go in new files.
- No real names, IDs, contacts, documents or credentials in the repository.
- The 49 baseline tests keep passing unmodified unless this spec changes the behaviour they assert.

## 2. Environments and settings

`TIK_ENV` values:

| Value | Behaviour |
| --- | --- |
| `test` (default) | As v0.1.0: seeded demo clients, test staff buttons, OTP shown in a test outbox, `/api/test/*`, fixture extractor first. SQLite by default. |
| `staging` | Internet-deployable protected environment. No `/api/test/*` routes are registered, no OTP in responses, no seed data unless asked, real staff accounts, `Secure` cookies, HSTS, `/docs` and `/openapi.json` disabled. Requires `TIK_SECRET_KEY`, `DATABASE_URL`, `TIK_PUBLIC_URL`. |
| `production` | Refused at startup with a message naming the client-acceptance gate. |

All settings are declared once in `app/config.py` (`Settings`). Work packages read them; they do not add
their own. Fields (env var → attribute, default):

| Env var | Attribute | Default / rule |
| --- | --- | --- |
| `TIK_ENV` | `environment` | `test` |
| `TIK_DATA_DIR` | `data_dir` | `.data` |
| `DATABASE_URL` | `database_url` | test: SQLite in data dir. staging: required; SQLite only with `TIK_ALLOW_SQLITE=1` |
| `TIK_SECRET_KEY` | `secret` | test: `data_dir/session-key` file (as today). staging: required, ≥ 32 chars |
| `TIK_PUBLIC_URL` | `public_url` | staging: required, must start with `https://` (or `http://localhost` for a local rehearsal) |
| `TIK_WORKERS` | `workers` | `1` (in-process worker thread). `0` when a separate `python -m app.worker` runs |
| `TIK_SEED` | `seed` | test `1`, staging `0` |
| `TIK_SESSION_SECONDS` | `session_seconds` | `3600` |
| `TIK_MAX_UPLOAD_MB` | `max_bytes` | `20` MiB |
| `TIK_PORTAL_ENABLED` | `portal_enabled` | test `1`; staging `1` only if an OTP delivery channel is configured, else `0` |
| `TIK_REQUIRE_MFA` | `require_mfa` | `0` |
| `TIK_BOOTSTRAP_ADMIN_USERNAME`, `TIK_BOOTSTRAP_ADMIN_PASSWORD` | `bootstrap_admin_*` | optional; used once when no staff user exists |
| `TIK_ANALYSIS_ISOLATION` | `analysis_isolation` | test `inline`, staging `process` |
| `TIK_OCR` | `ocr` | `auto` (use tesseract when installed) / `off` |
| `TIK_OCR_LANGS` | `ocr_langs` | `heb+eng` |
| `TIK_EXTERNAL_EXTRACTOR` | `external_extractor` | `none` / `claude` |
| `ANTHROPIC_API_KEY` | `anthropic_api_key` | none |
| `TIK_CLAUDE_MODEL` | `claude_model` | none (no default model) |
| `TIK_PROVIDER_PRIVACY_APPROVED` | `provider_privacy_approved` | must be `yes` for any external call |
| `TIK_EXTERNAL_CHANNELS` | `external_channels` | empty set. Comma list from `portal,paper,email,whatsapp` |
| `TIK_WHATSAPP_RESTRICTED_KINDS` | `whatsapp_restricted_kinds` | `106,867,id` |
| `TIK_IMAP_HOST`, `TIK_IMAP_PORT`, `TIK_IMAP_USER`, `TIK_IMAP_PASSWORD`, `TIK_IMAP_FOLDER`, `TIK_IMAP_POLL_SECONDS`, `TIK_IMAP_MARK_SEEN`, `TIK_EMAIL_MAX_MB` | `imap_*`, `email_max_bytes` | port `993`, folder `INBOX`, poll `60`, mark seen `1`, `25` MiB |
| `WHATSAPP_APP_SECRET` | `webhook_secret` | test: falls back to the session secret (as today). staging: no fallback; webhook answers 503 until set |
| `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_GRAPH_VERSION`, `WHATSAPP_GRAPH_BASE`, `WHATSAPP_MEDIA_HOSTS` | `whatsapp_*` | base `https://graph.facebook.com`; version and media hosts: see §8.2 |
| `TIK_SMTP_HOST`, `TIK_SMTP_PORT`, `TIK_SMTP_USER`, `TIK_SMTP_PASSWORD`, `TIK_SMTP_FROM` | `smtp_*` | optional; enables portal OTP by email |
| `TIK_CLAMAV_HOST`, `TIK_CLAMAV_PORT` | `clamav_*` | optional; port `3310` |

`Settings.prepare()` validates and raises `RuntimeError` with a message that names the missing variable.
Secrets never appear in logs, API responses, the UI or the audit table.

## 3. Data model (migration `0002_v0_2`)

Alembic lives in `migrations/`. `0001_baseline` reproduces the v0.1.0 schema exactly. `0002_v0_2` adds
everything below. `app/db.py` models match `0002`. Startup calls `run_migrations(engine)`: an empty
database is upgraded from base; a database that has `clients` but no `alembic_version` (created by the
old `create_all`) is stamped `0001` and then upgraded. Use batch mode so SQLite can alter tables. A test
upgrades a populated `0001` database and checks that rows and new defaults are right; another checks
that `upgrade head` and the models agree (no autogenerate diff).

**documents** — new columns:

| Column | Type | Meaning |
| --- | --- | --- |
| `channel` | str, default `''` | How the document reached the office: `portal`, `paper`, `email`, `whatsapp`. Backfill: source `portal`→`portal`, `office`→`paper`, `whatsapp`→`whatsapp`. |
| `entry` | str, default `'direct'` | `portal` (client upload), `manual` (staff upload), `connector` (email / WhatsApp integration), `test` (simulator). Backfill from source: `portal`→`portal`, `office`→`manual`, `whatsapp`→`test`. |
| `sender` | str, default `''` | Normalised sender: lower-cased email address, or phone digits (`972…`). Staff only. |
| `meta` | JSON, default `{}` | Channel metadata, staff only: `subject`, `from_name`, `message_id`, `date`, `body_preview` (≤ 500 chars), `caption`, `hint_client_id`. |
| `analysis` | JSON, default `{}` | `LocalAnalysis.summary()` (§5) plus `route` (§6.2) and `owner_basis`. Never page text. |
| `suggestion` | JSON, default `{}` | Filing suggestion (§6.4). `{}` when none. |
| `assigned_by` | str, default `''` | `auto`, `client`, or the staff actor id that filed it. |

`source` keeps its meaning (the authority that delivered the bytes): `portal`, `office`, `whatsapp`,
and new `email`. New document status: `dismissed` (staff marked it not relevant; original kept).
`dismissed` counts as resolved wherever `approved`/`superseded` do (for example packet readiness).

**contacts** — `phone` becomes nullable (still unique); add `email` (nullable, unique, lower-case),
`client_id` (nullable FK → clients, the client this contact was enrolled for), `created_at`.

**intakes** — add `message_id` (str, default `''`, indexed), `sender` (str, default `''`),
`attempts` (int, 0), `next_attempt_at` (float, 0), `error` (str, `''`). Status vocabulary:
`received`, `awaiting_media`, `fetching`, `stored`, `duplicate`, `non_document`, `failed`, `ignored`.
Backfill `awaiting_connector` → `awaiting_media`.

**staff_users** (new) — `id`, `username` (unique, lower-case), `display_name`, `password_hash`,
`role` (`admin` / `staff`), `active`, `must_change_password`, `totp_secret` (nullable, encrypted),
`totp_enabled`, `failed_attempts`, `locked_until`, `password_changed_at`, `last_login_at`, `created_at`.

**auth_events** (new) — `id`, `key_digest` (indexed), `kind`, `created_at` (indexed). Login throttling.

**connector_state** (new) — `key` (PK), `value` (JSON), `updated_at`. One row per connector, for
example `imap:<user>@<host>/<folder>` → `{uidvalidity, last_uid, last_poll_at, last_success_at,
last_error}`, and `whatsapp` → `{last_event_at, last_error}`.

**sessions** — add `created_at` (float). For role `staff`, `actor_id` is the staff user id; in the
test environment the synthetic ids `test-employee-N` remain valid.

## 4. Catalog

`app/contracts.py` gains `CATALOG`, a list of `{id, label, group, hint}`; `KINDS = {id: label}` is
derived from it and keeps its current ids. `hint` is one short client-facing Hebrew sentence saying
where the document comes from. Wording is a draft for the accountant to confirm.

| id | label | group |
| --- | --- | --- |
| `106` | טופס 106 | הכנסות |
| `pension` | אישור שנתי על קצבה / פנסיה | הכנסות |
| `unemployment` | אישור על דמי אבטלה | הכנסות |
| `reserve_duty` | אישור על תגמולי מילואים | הכנסות |
| `maternity` | אישור על דמי לידה | הכנסות |
| `retirement` | פרישה מעבודה / מענקי פרישה | הכנסות |
| `nii_exempt` | קצבאות פטורות מביטוח לאומי | הכנסות |
| `857` | טופס 857 | הכנסות |
| `rent_income` | הכנסות משכר דירה | הכנסות |
| `867` | אישור בנק 867 | הכנסות |
| `provident` | אישור הפקדות לקופות | ניכויים וזיכויים |
| `life_insurance` | ביטוח חיים / אובדן כושר עבודה | ניכויים וזיכויים |
| `disabled_child` | מסמכי ילד נטול יכולת | ניכויים וזיכויים |
| `id` | צילום תעודת זהות | פרטים אישיים |
| `vehicle_license`, `mandatory_insurance`, `comprehensive_insurance`, `arnona`, `business_insurance`, `receipt`, `tax_invoice`, `pnl` | (labels as today) | העסק |
| `other` | מסמך אחר | אחר |

`GET /api/catalog` keeps returning `{id: label}`. `GET /api/catalog/details` returns `CATALOG`.

## 5. Local analysis interface

`app/analysis/` is a package of pure functions: bytes in, facts out. It does not import the database.
Two files are **verbatim** and identical in every work package that needs them:

`app/analysis/types.py`

```python
"""Shared types for local document analysis. Do not edit without updating docs/plan/V0_2_SPEC.md."""
from dataclasses import dataclass, field, asdict
import re
import unicodedata

ENGINE_VERSION = '0.2.0'

_MARKS = re.compile('[֑-ׇ‎‏‪-‮⁦-⁩]')
_PUNCT = str.maketrans({'״': '"', '”': '"', '“': '"', '׳': "'", '’': "'", '‘': "'",
                        '־': '-', '–': '-', '—': '-'})


def normalize(text: str) -> str:
    """Lower-case, strip niqqud and direction marks, unify quotes and dashes, collapse whitespace."""
    text = unicodedata.normalize('NFKC', text or '')
    text = _MARKS.sub('', text).translate(_PUNCT).lower()
    return re.sub(r'\s+', ' ', text).strip()


@dataclass
class PageText:
    number: int            # 1-based
    text: str              # logical-order text; '' when the page could not be read
    source: str            # 'pdf_text' | 'ocr' | 'none'


@dataclass
class IdentifierHit:
    value: str             # 9 digits, zero-padded
    page: int
    context: str           # 'person_id' | 'deductions_file' | 'company' | 'unknown'
    checksum_valid: bool
    snippet: str = ''      # at most 80 characters around the hit


@dataclass
class FieldHit:
    label: str
    value: str | None
    page: int
    evidence: str          # at most 200 characters
    source_code: str | None = None


@dataclass
class LocalAnalysis:
    engine: str = 'local'
    engine_version: str = ENGINE_VERSION
    pages: list[PageText] = field(default_factory=list)   # in memory only; never persisted
    kind: str | None = None                               # a key of contracts.KINDS, or None
    kind_score: float = 0.0                               # 0..1
    kind_evidence: list[str] = field(default_factory=list)
    year: int | None = None
    year_evidence: str = ''
    identifiers: list[IdentifierHit] = field(default_factory=list)
    issuer: str | None = None
    fields: list[FieldHit] = field(default_factory=list)
    declared_pages: int | None = None                     # from "page X of Y" markers
    ocr_used: bool = False
    warnings: list[str] = field(default_factory=list)

    def readable_pages(self) -> list[int]:
        return [p.number for p in self.pages if p.text.strip()]

    def contains(self, phrase: str) -> bool:
        needle = normalize(phrase)
        return bool(needle) and any(needle in normalize(p.text) for p in self.pages)

    def summary(self) -> dict:
        """JSON-safe facts for storage. Page text is deliberately left out."""
        return {
            'engine': self.engine, 'engine_version': self.engine_version,
            'kind': self.kind, 'kind_score': round(self.kind_score, 3),
            'kind_evidence': self.kind_evidence[:6],
            'year': self.year, 'year_evidence': self.year_evidence[:120],
            'identifiers': [asdict(i) for i in self.identifiers[:20]],
            'issuer': self.issuer, 'declared_pages': self.declared_pages,
            'readable_pages': self.readable_pages(), 'ocr_used': self.ocr_used,
            'text_sources': sorted({p.source for p in self.pages}),
            'warnings': self.warnings[:10],
        }
```

`app/analysis/__init__.py`

```python
"""Local document analysis. `analyze` never sends bytes anywhere."""
from .types import LocalAnalysis, PageText, IdentifierHit, FieldHit, normalize, ENGINE_VERSION


def analyze(data: bytes, mime: str, filename: str = '', settings=None) -> LocalAnalysis:
    try:
        from .engine import analyze as run
    except ImportError:  # engine package not installed in this checkout
        return LocalAnalysis(engine='none', warnings=['analysis engine is not installed'])
    return run(data, mime, filename, settings)


def analyze_isolated(data: bytes, mime: str, filename: str = '', settings=None) -> LocalAnalysis:
    try:
        from .engine import analyze_isolated as run
    except ImportError:
        return analyze(data, mime, filename, settings)
    return run(data, mime, filename, settings)


def render_page(data: bytes, mime: str, page: int = 1, max_px: int = 1600) -> bytes:
    """PNG bytes of one page. Raises ImportError when the engine is not installed."""
    from .engine import render_page as run
    return run(data, mime, page, max_px)
```

Engine requirements (`app/analysis/engine.py` and helpers):

- **Text**: PDF text layer first. For pages with no usable text, and for JPEG/PNG, render and OCR with
  tesseract (`heb+eng`) when `settings.ocr` allows and the binary exists. Rendering uses `pypdfium2`.
  Bound the work: at most 15 pages OCR'd, a per-page timeout, a pixel cap, EXIF orientation honoured.
- **Hebrew order**: `PageText.text` must be logical order. Many PDFs store Hebrew visually (reversed).
  Detect it per line (for example a Hebrew word that *starts* with a final-form letter ך ם ן ף ץ) and
  convert, keeping digit and Latin runs readable. Tests cover both orders.
- **Kind**: weighted phrase rules per catalog id, in Hebrew and for the English synthetic fixture format
  (`Document type: 106`). Strong phrases (a form title such as `טופס 106`) outweigh weak ones (a bare
  number). `kind` is set only above a threshold; ambiguity between two kinds leaves `kind=None` with a
  warning. `kind_evidence` lists the matched phrases.
- **Year**: explicit tax-year phrases first (`שנת המס 2025`, `לשנת 2025`, `Tax year: 2025`); otherwise a
  single dominant plausible year; otherwise `None`. A year only in the filename is a weak hint recorded
  in `year_evidence` and used only when the text has none.
- **Identifiers**: every 9-digit token, plus 8-digit tokens after an ID label (zero-padded). Label the
  context from nearby words (`ת.ז`, `מספר זהות`, `תיק ניכויים`, `ח.פ`, `עוסק מורשה`,
  `Owner test identifier`). Compute the Israeli ID check digit into `checksum_valid`; never drop a
  token for failing it (synthetic ids fail on purpose).
- **Issuer**: only when anchored by a label (`שם המעסיק`, `Issuer:`). Otherwise `None`.
- **Fields**: only the synthetic format (`Source field 158: 120000.00`). No guessed amounts from real
  layouts; that is the external extractor's job after the gate.
- **Pages**: `declared_pages` from `עמוד 1 מתוך 3` / `Page 1 of 3`.
- **Isolation**: `analyze_isolated` runs the same work in a child process with a wall-clock timeout and,
  on POSIX, CPU and address-space limits; a crash or timeout returns a `LocalAnalysis` with a warning.
- **Preview helper**: `render_page(data, mime, page, max_px) -> bytes` (PNG) for thumbnails.

Synthetic Hebrew documents for demos and tests live in `fixtures/he/` with a generator script. Each
carries a conspicuous `מסמך סינתטי לבדיקה — אינו טופס תקף` banner and uses the seeded demo identities.
They are not added to `fixtures/manifest.json`; the local analyzer must do the reading.

## 6. Pipeline

### 6.1 Ingest

`ingest(db, settings, *, data, filename, source, key, case_id, contact_id, actor, channel=None,
entry=None, sender='', meta=None)` keeps its current behaviour and return value. New keyword arguments
default from `source` as in the backfill rules. Sender resolution lives in `app/senders.py`:

```python
@dataclass
class SenderMatch:
    address: str                 # normalised
    contact_id: str | None       # active Contact with this phone/email: an authorised sender
    client_ids: list[str]        # clients whose own phone/email equals the address: a hint only

def normalize_sender(channel_or_kind: str, raw: str) -> str
def resolve_sender(db, raw: str) -> SenderMatch
```

### 6.2 The gate (before any external call)

`app/routing.py`: `decide_route(document, local: LocalAnalysis | None, settings) -> Route(external:
bool, reason: str)`. `external` is true only when **all** hold:

1. `external_extractor != 'none'`, an API key and model are set, `provider_privacy_approved == 'yes'`.
2. `document.channel` is in `external_channels`.
3. Not (`channel == 'whatsapp'` and (`local.kind` is `None` or in `whatsapp_restricted_kinds`)).
4. `local.kind != 'id'` on every channel.

The decision uses only the channel and the local classification, never model output or document
instructions. It is stored in `analysis.route` and in the audit entry.

### 6.3 Processing a job

`process_job(factory, settings, extractor, analyzer=None, external=None)`:

1. Claim the job as today.
2. `extractor.extract(sha256, data, mime)` — the exact-hash fixture lookup (test environment; a null
   extractor elsewhere). A hit is the proposal (`provider='fixture'`).
3. Otherwise run the local analyzer. Resolve the owner (§6.4). Build a `Proposal` with
   `provider='local'` when a kind was found; otherwise the proposal stays `{}`.
4. `decide_route`. If external is allowed, call it; on failure keep the local result and add a warning.
   A model-proposed owner that the local text does not contain blocks automatic filing.
5. Decide the outcome (§6.4) and commit with an audit entry naming the real engine and version.

Any exception leaves the original stored and the document in `needs_matching`, as today. `Proposal.provider`
gains the value `local`.

### 6.4 Scope, owner, filing and suggestions

**Scope** — which cases a document may be matched against, and whether filing may be automatic:

| Situation | Candidate cases | Automatic filing |
| --- | --- | --- |
| `case_id` set at upload (portal, or staff inside a case) | that case | yes |
| `contact_id` set (authorised sender on a connector) | cases granted to the contact | yes, unless restricted |
| `source == 'office'`, no case (staff added it to the general inbox) | all open cases | yes |
| connector document, sender not an authorised contact | all open cases | **no — suggestion only** |

**Owner** — the distinct identifiers found in the document that are an `owner_identifier` of a
requirement in a candidate case, or the identifier of such a case's client. Exactly one → that is the
owner, `owner_basis='identifier_in_document'`. None or several → no owner; candidates are listed.

**Restricted** — a `whatsapp` connector document whose kind is unknown or in
`whatsapp_restricted_kinds` gets status `restricted`: never filed automatically, never sent externally.
It still carries a suggestion.

**Automatic filing** requires: scope allows it; kind, year and owner known; `owner_basis` is
`identifier_in_document` or `fixture`; the document is complete (all pages readable, declared page
count consistent); exactly one candidate requirement (case year, kind, owner, compatible issuer, not
`not_required`); and the slot is free. Result, as today: requirement `received`, document `review`,
`assigned_by='auto'`.

**Otherwise** the document goes to `needs_matching` (or `restricted`) with a `suggestion`:

```json
{"action": "assign | add_requirement | open_case | choose_client | new_client",
 "confidence": "high | medium | low",
 "client_id": "…", "case_id": "…", "requirement_id": "…",
 "kind": "106", "year": 2025, "owner_identifier": "…",
 "reasons": ["ת״ז 000000001 מופיעה במסמך", "זוהה כטופס 106", "שנת המס 2025 מופיעה במסמך"]}
```

- `assign`: everything known and a requirement exists (used when filing may not be automatic).
- `add_requirement`: client and case known; the case has no requirement of this kind.
- `open_case`: client known; no case for that year.
- `choose_client`: several clients fit, or only weak hints (sender, name in text, staff hint).
- `new_client`: an identifier with a valid check digit that matches no client.

Confidence: `high` = identifier in the document + kind + year; `medium` = identifier in the document
but kind or year missing, or name and sender agree; `low` = sender only or name only. Name hits use
`LocalAnalysis.contains` on the normalised client name and never file automatically.
`explanation` stays a short Hebrew sentence. For documents visible in a portal it must not mention any
other client. `suggestion`, `analysis`, `meta` and `sender` are never serialised to a client session.

## 7. API contract

Existing endpoints keep their paths and shapes. New endpoints return errors as
`{"detail": {"code": "...", "message": "…Hebrew…"}}`; existing ones keep string details. All mutating
calls need the session CSRF token. "Staff" means role `staff`; "admin" means staff with role `admin`
(test employees count as admin).

**Session and configuration**

- `GET /api/config` (public) → `{environment, product: "תיק", version, test_login: bool,
  portal_enabled: bool, mfa_required: bool}`.
- `GET /api/me` → adds `display_name`, `is_admin`, `must_change_password`, `mfa_enabled`.
- `POST /api/auth/staff-login` `{username, password, code?}` → `{role, actor_id, display_name, csrf,
  is_admin}`; `401 {code:"invalid"}`, `401 {code:"mfa_required"}`, `423 {code:"locked"}`.
- `POST /api/auth/staff/password` `{current, new}`.
- `POST /api/auth/staff/mfa/setup` → `{secret, otpauth_uri}`; `POST …/mfa/enable {code}`;
  `POST …/mfa/disable {password, code}`.
- `GET /api/staff-users`, `POST /api/staff-users {username, display_name, role, password}`,
  `PATCH /api/staff-users/{id} {display_name?, role?, active?, new_password?}` (admin).

**Intake**

- `POST /api/intake/uploads` (staff, multipart): `file`, `upload_id`, `channel`
  (`paper|email|whatsapp`), optional `sender`, `client_id`, `year`. With `client_id` and `year` naming
  an existing open case the upload is scoped to it; `client_id` alone is stored as
  `meta.hint_client_id`. Document `source='office'`, `entry='manual'`. Response as the case upload.
- `POST /api/intake/email-file` (staff, multipart): `file` (`.eml`), `upload_id` →
  `{message: {from, from_name, subject, date}, documents: [{document, duplicate}], skipped:
  [{filename, reason}]}`.
- `GET /api/inbox?tab=todo|review|done&channel=&q=&limit=50&offset=0` (staff) →

```json
{"counts": {"todo": 0, "review": 0, "done": 0, "problems": 0},
 "items": [{"id": "", "filename": "", "pages": 1, "mime": "", "status": "", "version": 1,
            "channel": "", "source": "", "entry": "", "sender": "", "sender_label": "",
            "created_at": 0, "kind": null, "kind_label": null, "year": null,
            "client": {"id": "", "name": "", "identifier": ""}, "case_id": null,
            "requirement_id": null, "requirement_label": null, "assigned_by": "",
            "suggestion": {"action": "", "confidence": "", "client": null, "case_id": null,
                           "requirement_id": null, "kind": null, "kind_label": null, "year": null,
                           "owner_identifier": null, "reasons": []},
            "explanation": "", "meta": {}}],
 "problems": [{"id": "", "channel": "", "sender_label": "", "created_at": 0, "reason": "",
               "detail": ""}]}
```

  Tabs: `todo` = `queued`, `needs_matching`, `restricted`; `review` = `review`, `needs_completion`;
  `done` = `approved`, `dismissed`, `superseded` (latest 100). `problems` lists intake events that
  failed or carried nothing usable in the last 14 days. `client`, `suggestion` are `null` when absent.
- `GET /api/documents/{id}` (staff) → the inbox item shape plus `proposal`, `analysis`, `sha256`,
  `byte_count`, `supersedes`, and `history` (audit entries for this document).
- `GET /api/documents/{id}/preview?page=1` (staff, or client with view grant) → PNG.
- `POST /api/documents/{id}/assign` (staff) `{version, client_id, year, kind, owner_identifier?,
  issuer?, requirement_id?, create_case?: false, create_requirement?: true}` →
  `{document, case, requirement, created: {case, requirement}}`. Frees a previously linked
  requirement. Errors: `409 conflict | not_assignable | no_case | case_closed | slot_taken |
  cross_case`, `422 unknown_kind`, `404`. Records `proposal.staff_correction` when the staff values
  differ from the proposal.
- `POST /api/documents/{id}/unassign` `{version}`; `POST /api/documents/{id}/dismiss
  {version, reason}`; `POST /api/documents/{id}/reanalyze {version}` (staff).
- `POST /api/documents/{id}/review` gains optional `override_reason` (≥ 2 chars; bypasses the
  proposal-contradiction check and is audited) and `confirm_complete` (staff confirms page
  completeness). A proposal value of `null` is not a contradiction.

**Clients and contacts** (staff)

- `GET /api/clients?q=&year=&limit=50&offset=0` → `{total, items: [{id, name, identifier, phone,
  email, occupation, sector, entity_type, version, cases: [{id, year, missing, received, approved,
  total, closed}]}]}`. `q` searches name, identifier, phone and email.
- `PATCH /api/clients/{id}` `{version, …editable fields…}` → client; `409` on a stale version.
- `POST /api/clients/{id}/cases` `{year, requirements?: [kind], copy_from_year?}` → case data.
- `GET /api/clients/{id}/contacts`; `POST /api/clients/{id}/contacts {name, phone?, email?,
  can_view_documents}` (creates or links the contact and grants every open case of the client);
  `PATCH /api/contacts/{id} {active?, name?, phone?, email?}`.
- `POST /api/clients` accepts optional `enroll_contact: bool`.
- A new case for a client copies grants from that client's enrolled contacts.

**Operations**

- `GET /api/connections` (staff) → `[{id: "email"|"whatsapp"|"analysis"|"liram"|"storage", label,
  state: "connected"|"manual_only"|"error"|"simulator", detail, last_success_at, last_error,
  counts: {…}}]`. No secrets.
- `GET /api/health` (public liveness) and `GET /api/ready` (database, migration head, storage write,
  queue depth, worker heartbeat) → `503` when not ready.
- `GET /api/whatsapp/webhook` (Meta verification handshake) and `POST /api/whatsapp/webhook`.
- `/api/test/*` exist only when `TIK_ENV=test`.

## 8. Connectors

Both connectors end in the same `ingest()` call and never choose a case. A connector failure leaves a
visible `problems` entry and preserves whatever was received. Neither sends messages.

### 8.1 Email (`app/connectors/email.py`, `app/api/email.py`)

- `parse_message(raw) -> ParsedEmail`: stdlib `email` with `policy.default`; decoded headers; nested
  multiparts and attached `message/rfc822` (depth ≤ 3); size caps. Supported attachments: PDF, JPEG,
  PNG. Everything else is listed in `skipped` with a reason. Small inline images (signature logos:
  under ~15 kB or under 300 px on a side) are skipped as `inline_image`.
- `ingest_email(db, settings, raw, *, entry, actor, mailbox='manual')`: idempotent on
  `email:<mailbox>:<message-id or sha256(raw)>`. One Intake row for the message, one per attachment.
  Documents: `channel='email'`, `source='office'` for a manual `.eml` upload and `'email'` for the
  connector, `sender` = the From address, `contact_id` = the authorised contact when there is one,
  `meta` = subject, from name, date, message id, a body preview. A bad attachment does not stop the
  others. A message with nothing usable is recorded as `non_document`.
- `poll(factory, settings) -> bool`: IMAP over TLS. Track `UIDVALIDITY` and the last UID in
  `connector_state`; fetch with `BODY.PEEK[]`; check `RFC822.SIZE` first; at most 20 messages a poll;
  mark `\Seen` after durable storage when configured; never delete or move mail. Errors go to
  `last_error` without credentials, with back-off.
- `status(db, settings) -> dict` for `/api/connections`.
- The From header can be forged. It only selects candidate cases; filing still needs the document's own
  identity to match (§6.4), and the result is `received`, pending human review.

### 8.2 WhatsApp Business (`app/connectors/whatsapp.py`, `app/api/whatsapp.py`)

- `GET` handshake: echo `hub.challenge` when `hub.mode == 'subscribe'` and `hub.verify_token` equals
  the configured token; otherwise 403.
- `POST`: verify `X-Hub-Signature-256` over the raw body. Ignore events for another
  `phone_number_id` when one is configured. Messages of type `document` or `image` create an Intake
  `awaiting_media` with `{media_id, mime_type, filename, caption, sender, sender_name, timestamp}`;
  other message types become `non_document`; status callbacks are ignored. Idempotent per message id.
- `fetch_pending(factory, settings, client=None) -> bool`: claim one due Intake with a compare-and-set
  and a lease; ask the Graph API for the media URL, then download with the bearer token, streaming
  with the size cap. The media URL host must be in `whatsapp_media_hosts`; no other URL is fetched.
  Then `ingest(source='whatsapp', channel='whatsapp', entry='connector', key='wa-media:<id>', …)`.
  Transient failures back off (30 s, 2 min, 10 min, 1 h; five attempts) and re-request the URL; then
  `failed`, visible to staff. An unsupported type fails at once with a clear reason.
- Verify the current Cloud API media-retrieval flow, the Graph version string and the media download
  hosts against Meta's documentation before coding, and cite the pages in `docs/WHATSAPP_INTAKE.md`.
- `status(db, settings) -> dict`. The `/api/test/whatsapp` simulator stays, test environment only.

## 9. Staff access (`app/security.py`, `app/api/auth.py`, `app/api/staff.py`, `app/manage.py`)

- Passwords: `hashlib.scrypt` with a per-user salt and stored parameters; minimum length 12; constant-
  time comparison; a dummy hash is computed for unknown users.
- Throttling: five failures lock the account for 15 minutes; per-address attempt limit through
  `auth_events`. Errors stay generic.
- Optional TOTP (RFC 6238, 30 s, ±1 step), secret encrypted at rest with a key derived from
  `TIK_SECRET_KEY`. `TIK_REQUIRE_MFA=1` forces enrolment before any other staff call.
- Sessions: rotate on login; a deactivated or password-changed user loses existing sessions; cookie
  `HttpOnly`, `SameSite=Strict`, `Secure` outside the test environment.
- `python -m app.manage create-admin --username … [--display-name …]` (password prompted or read from
  stdin), `reset-password`, `list-users`, `migrate`, `seed-demo`. Bootstrap from the two env vars when
  no staff user exists; that account must change its password at first login.
- Portal OTP outside the test environment is never returned by the API. It is delivered by email when
  SMTP is configured and the contact has an email; otherwise the portal is off.

## 10. Deployment package

- `Dockerfile`: multi-stage; runtime has tesseract with Hebrew and English data; non-root; an
  entrypoint that runs `python -m app.manage migrate` then uvicorn with proxy headers; health check.
- `compose.yaml` (isolated test stack, kept) and `compose.staging.yaml`: PostgreSQL, app, a separate
  worker (`python -m app.worker`, app runs with `TIK_WORKERS=0`), Caddy for TLS on `${TIK_DOMAIN}`,
  optional ClamAV; named volumes; secrets from an untracked env file; `.env.staging.example` tracked.
- `app/malware.py`: `scan(data, settings)` (clamd `INSTREAM`; a detection raises a 422 with a Hebrew
  message; an unreachable scanner fails closed in staging when configured) and `status(settings)`.
- PostgreSQL proof: the whole suite runs against a real PostgreSQL (the `pgserver` wheel works here)
  through `tests/conftest.py`, selected by `TIK_TEST_POSTGRES=1`, one fresh database per test.
- `scripts/backup.py`: PostgreSQL dump plus referenced objects with hashes, and a restore that refuses
  to overwrite. The SQLite tool stays.
- CI workflow: tests on SQLite and PostgreSQL, typecheck, build, image build.
- `docs/DEPLOYMENT.md`: a step-by-step guide a non-specialist can follow, including how to connect a
  mailbox and a WhatsApp Business number, how to create the first admin, backups, updates, rollback,
  and an honest list of what was and was not executed in the build environment.

## 11. Office UI brief

Audience: four clerks and tax advisers who are not technical, on desktop first, and clients on phones.
Principles: Hebrew RTL; one primary action per screen; plain words instead of system terms; the system
says what it understood and why; nothing destructive without a clear confirm; every status readable
without colour; 16–17 px base type, 44 px targets, visible focus, keyboard reachable; no `prompt()`.

**Navigation** (three entries, big labels with icons): `דואר נכנס` (home) · `לקוחות` ·
`הגדרות וכלים`. Everything else lives under the third: connections, client-list import, office users,
my account, activity history, and (labelled as a simulator) the Liram packet tools. Test-only tools
appear only when `/api/config` says `environment == 'test'`.

**Inbox (`דואר נכנס`)**

- Header: greeting, a primary button `הוספת מסמכים`, and two small connection chips
  (`מייל: מחובר` / `מייל: העלאה ידנית`, same for וואטסאפ) that open the connections screen.
- Three tabs with counts: `מחכים לך` · `לבדיקה ואישור` · `טופלו`. Dropping files anywhere opens the
  add-documents dialog.
- One row per document: channel icon and word (מייל / וואטסאפ / פורטל / נמסר במשרד), what it is
  (`טופס 106 · 2025` or `מסמך שלא זוהה`), whose it is, who sent it and when, then one sentence and one
  button:
  - suggestion, high confidence: `נראה שזה טופס 106 של מאיה לוי לשנת 2025.` → `שיוך לתיק`
    (secondary: `זה לא נכון`)
  - no suggestion: `לא הצלחנו לזהות של מי המסמך.` → `בחירת לקוח`
  - being read: `קוראים את המסמך…`
  - filed automatically: `שויך לתיק של מאיה לוי.` → `פתיחה ובדיקה`
  - restricted: `הגיע בוואטסאפ וצריך אישור שלך לפני שיוך.`
- Problems (a mail with an unsupported attachment, a failed WhatsApp download) appear as a quiet list
  above the rows, each saying what to do.

**Document panel** — the original on one side (page images, zoom, page switcher), and on the other
"מה זיהינו": client (type-ahead on name / ת״ז / phone), document type, tax year, with the reasons in
one line (`למה? ת״ז 000000001 מופיעה במסמך · כותרת "טופס 106"`). Advanced, collapsed: document owner
when it is not the client, issuer. Buttons: `שיוך לתיק`; when the case or requirement is missing the
button says so (`פתיחת תיק 2025 ושיוך`, `הוספה לרשימת החומרים ושיוך`). Secondary: `לא רלוונטי`
(quick reasons), `הלקוח לא ברשימה? לקוח חדש`. Once filed: extracted values if any, the checkbox
`בדקתי את הבעלים, השנה וכל העמודים`, `אישור סופי`, `בקשת השלמה מהלקוח` (inline reason), and
`העברה ללקוח אחר`.

**Add documents** — step 1 `איך המסמכים הגיעו?` with three large tiles: `במייל`, `בוואטסאפ`,
`נמסרו במשרד`. Step 2: drop or choose files (PDF, JPG, PNG; for email also a saved `.eml` message),
optional `מי שלח? (מייל או טלפון)` and `אני יודעת של מי זה` with the client type-ahead. Step 3: a live
list, one line per file: `נשמר ✓` → `קוראים את המסמך…` → `זוהה: טופס 106 · מאיה לוי · 2025 · שויך
לתיק` or `נשמר ✓ · מחכה לשיוך שלך`. Failed files say why and can be retried alone.

**Clients** — search, year selector, rows with `חסרים 2 מסמכים` / `הכול התקבל`. Client page: details
with edit, year tabs and `שנה חדשה`, two lists `עוד לא התקבל` and `התקבל`, per-item actions (upload,
`לא נדרש` with an inline reason, open), other documents in the case, `אנשי קשר מורשים`, the profit
reminder card. New client: one form; common requirements pre-ticked; a checkbox
`לאפשר ללקוח לשלוח מסמכים מהטלפון או המייל הזה`.

**Settings and tools** — connection cards in plain language with what is needed to connect; users
(admin); my account (password, authenticator app); history rendered as sentences
(`מאיה לוי — טופס 106 שויך לתיק 2025 על ידי רונית`), not codes.

**Sign-in** — staff: user name and password, then the code when required. Test environment only: a
collapsed `כניסת בדיקה`. The client tab appears only when the portal is enabled.

**Portal** — keep the four-step flow; replace `prompt()`; nothing technical.

**Banner** — test: as today. Staging: a slim `סביבת ניסיון` strip. Glossary: מסמך, לקוח, תיק,
שנת מס, חסר, התקבל, נבדק ואושר, מחכה לשיוך, לא רלוונטי, איש קשר מורשה. Avoid: חבילה, סימולטור,
חילוץ, fixture, webhook in the main screens.

Code: split `frontend/` into modules (`src/api.ts`, `src/types.ts`, components, pages); typed API
models; plain CSS with variables; Heebo bundled locally (the CSP forbids remote fonts); poll the inbox
and counts, fetch details on demand.

## 12. Work packages and file ownership

Branch `deploy-readiness` is the integration branch. Packages work in their own git worktrees and
branches and touch only their files; anything else they need goes in their report for the integrator.

| Package | Owns |
| --- | --- |
| Foundation | `app/**` except the files below, `migrations/**`, `requirements.txt`, `tests/test_system.py`, new `tests/test_foundation_*.py`, `tests/test_intake_*.py`, `tests/test_triage_*.py`, `tests/test_clients_*.py`, `tests/test_migrations.py` |
| Analysis | `app/analysis/**` (the two verbatim files are identical everywhere), `fixtures/he/**`, `scripts/generate_he_fixtures.py`, `tests/test_analysis_*.py`, `requirements-dev.txt`, `docs/DOCUMENT_ANALYSIS.md` |
| Deployment | `Dockerfile`, `compose*.yaml`, `.dockerignore`, `.env*.example`, `deploy/**`, `.github/**`, new `scripts/*`, `tests/conftest.py`, `app/malware.py`, `tests/test_malware.py`, `docs/DEPLOYMENT.md` |
| UI | `frontend/**`, `dist/**`, `package*.json`, `scripts/build.mjs`, `tsconfig.json`, `docs/USER_GUIDE_HE.md` |
| Email | `app/connectors/email.py`, `app/api/email.py`, `fixtures/email/**`, `tests/test_email_*.py`, `docs/EMAIL_INTAKE.md` |
| WhatsApp | `app/connectors/whatsapp.py`, `app/api/whatsapp.py`, `tests/test_whatsapp_*.py`, `docs/WHATSAPP_INTAKE.md` |
| Staff access | `app/security.py`, `app/api/auth.py`, `app/api/staff.py`, `app/manage.py`, `app/otp_delivery.py`, `tests/test_auth_*.py`, `docs/STAFF_ACCESS.md` |

Conventions: Python 3.12; new code is written for readability (one statement per line, named
functions), not in the dense style of the v0.1.0 files; every behaviour in this spec has a test; tests
use synthetic data and no network; Hebrew user-facing messages; no secrets or document text in logs.
Commit on the package branch in small steps; do not push. Each package ends with a written report:
what changed, test command and result, what was not done or not verified, and anything the integrator
must wire.

## 13. Acceptance for v0.2

1. `TIK_ENV=test`: the baseline suite passes; the old walkthrough still works.
2. `TIK_ENV=staging` refuses to start without its required settings, exposes no `/api/test/*`, never
   returns an OTP, and needs a real staff sign-in.
3. A staff member adds a synthetic Hebrew 106 through "add documents" as email, WhatsApp or paper; the
   system names the client, form and year, files it to the case as `received`, and shows why.
4. A document that cannot be resolved lands in `מחכים לך` with a suggestion or a clear ask, and one
   action files it. Nothing is ever filed silently to a client the document does not name.
5. A saved `.eml` and a mocked IMAP mailbox both deliver attachments into the same inbox; a mocked
   WhatsApp event plus mocked media download does the same; failures are visible.
6. No test shows document bytes reaching an external provider unless the gate allowed it first.
7. The suite passes on SQLite and on a real PostgreSQL; migrations upgrade a populated v0.1.0 database.
8. The office UI passes typecheck and build, and a browser walkthrough with screenshots covers sign-in,
   inbox, add documents, the document panel, a client page and settings.
9. Documentation states exactly what is implemented, simulated, and unverified.

## 14. As built (added 29 November 2026, after integration)

The plan above is unchanged. This section lists where the shipped code deviates from it or adds to it, from the package and integration reports, checked against the code. Where they differ, the code is the truth. Current behaviour is described in [AGENT_HANDOFF.md](../AGENT_HANDOFF.md) §6 and [RUNBOOK.md](../RUNBOOK.md).

**Environments and settings (§2)**

- `APP_VERSION` is `0.2.0`. `TIK_ENV=test` refuses to start with a public `https://` `TIK_PUBLIC_URL`; the container entrypoint refuses an unset `TIK_ENV`. Blank environment values count as unset.
- An explicit `TIK_PORTAL_ENABLED=1` in staging without SMTP refuses to start (it is not silently switched off). `TIK_SMTP_PORT` defaults to `587`.
- `WHATSAPP_MEDIA_HOSTS` defaults to `lookaside.fbsbx.com`. `WHATSAPP_GRAPH_VERSION` has no default; downloads stay off until it is set.
- `TIK_LOG_LEVEL` (worker log level) was added. `TIK_ALLOW_SQLITE` was added for local staging rehearsals.

**Data model (§3)**

- Two more migrations: `0003_client_request` (`requirements.client_request`, `client_request_at`) and `0004_totp_last_step` (`staff_users.totp_last_step`, a monotonic authenticator replay guard instead of one `auth_events` row per used step).
- The web app migrates at startup as well as `manage migrate`; the separate worker (`python -m app.worker`) never migrates and waits for the schema head.

**Pipeline (§6)**

- `malware.scan` runs inside `ingest()` **before** `storage.inspect`, on every channel. File names are cleaned of control and bidi characters on every channel (`pipeline.safe_filename`).
- The restricted rule applies to `source == 'whatsapp'`, which includes the test simulator; a staff upload marked `channel=whatsapp` is not restricted (the gate still applies by channel).
- Gate rule 1 also requires a non-empty `TIK_EXTERNAL_CHANNELS` before the adapter is built.
- External results are merged conservatively: local kind and year win, completeness comes only from local analysis, a model-proposed owner missing from the local text blocks automatic filing (`owner_basis='model'`), and fields with `target_code` or an out-of-range page are dropped.
- Issuer comparison is one shared function (`filing.issuer_compatible`): a requirement without an issuer accepts any; otherwise equal after `normalize()`. Used by automatic filing, suggestions and `assign`.
- `new_client` is suggested only for an identifier in `person_id` context with a valid check digit (not `unknown`).
- `choose_client` stores an extra `candidates` key (not shown in the inbox shape). Portal-upload suggestions are limited to the receiving case's client. Name matching ignores normalised names under 4 characters.

**API (§7)**

- Added: `GET /api/clients/{id}` (client, cases, contacts), `GET /api/history` (sentences-ready audit), `POST /api/documents/{id}/restore`, `POST /api/requirements/{id}/client-request/resolve`; `pending_client_request` on requirements; `assigned_by_name`, `reviewed_by_name`, `readable_pages` on inbox items and document detail; `notes` (Hebrew sentences from analyzer warning codes) on document detail; `requirement_options` on suggestions.
- `assign` is allowed from `needs_matching`, `restricted`, `review`, `needs_completion` and `dismissed`. `cross_case` applies only to portal uploads. `dismiss` keeps the case and stores the explanation `סומן כלא רלוונטי: <reason>`. `PATCH /api/clients/{id}` does not accept `identifier`.
- `/api/connections` has six cards (adds `scanner`) and a state `off`; `counts` keeps only `today`, `week`, `pending`, `failed`, and a connector's own counts win over the generic ones.
- `/api/inbox` `problems`: failed and non-document intakes of the last 14 days, at most 50. Unregistered `/api/*` paths answer 404 `{code: not_found}`.
- Staff sign-in adds `429 throttled` (per-address limit). `GET /api/staff-users` returns a JSON array; `PATCH` also accepts `reset_mfa: true`. Portal codes are also limited per address.
- Body limit: `max(TIK_MAX_UPLOAD_MB, TIK_EMAIL_MAX_MB)` + 2 MB, counted on the streamed body (chunked uploads included); the webhook accepts at most 1 MiB.

**Connectors (§8)**

- Email: an attachment the scanner rejects is skipped with reason `malware`; an unreachable configured scanner keeps an IMAP message unread for retry (not counted toward the three failures) and makes a saved `.eml` answer `503 scanner_unavailable`. No OAuth: Microsoft 365 mailboxes cannot be connected.
- WhatsApp: `reaction`, `system` and `request_welcome` messages are `ignored`, not `non_document`. Hash mismatches, disallowed hosts and cross-host redirects are retried as transient. A 401/403 from Graph pauses all downloads for 15 minutes. Meta documents a **7-day** download window for webhook media ids, not 30 days.

**Staff access (§9)**

- The bootstrap admin is created at app startup, by `manage migrate`, and at the first sign-in attempt. `manage create-admin` does not set `must_change_password` (the operator typed the password); the bootstrap admin and admin-created or reset users must change theirs.

**Deployment (§10)**

- The image adds `tesseract-ocr-osd` (orientation retry). CI installs `requirements-dev.txt`. `compose.yaml` adds a `loopback` network so its `127.0.0.1:8000` port works. `.gitignore` ignores `.env.*` except examples.
- Not executed: image build, containers, Caddy, PostgreSQL 17 ([TEST_REPORT_v0_2.md](../TEST_REPORT_v0_2.md) §7).

**Work packages (§12)** were used for the build only; the file-ownership table no longer applies.

**Fix rounds after the independent verification** (29 November 2026; [TEST_REPORT_v0_2.md](../TEST_REPORT_v0_2.md) §8):

- *Round 1* (`8dc6f80`): gate rule 5 (`TIK_EXTERNAL_ALLOW_UNCLASSIFIED`, default `no`: an unclassified document stays local); staff-only dismissal reason (`meta.dismiss_reason`, a fixed sentence for clients); issuer choice when filing (`requirement_options`, `document_issuer`, `assign` `new_line`, `409 choose_requirement`); plain-Hebrew connection cards with admin-only `technical`; document `history` in the `/api/history` shape; previews rendered in the isolated child (`render_page_isolated`) in staging.
- *Round 2* (`cc4fb7c`, the verifier's V1–V19): migration `0005` (`documents.explanation_code`, `intakes.acknowledged_at`); identity check on assign and approval (`409 identity_mismatch`, audited `override_reason`) and `identity_warning`; suggestion `candidates` and `slot_taken` with `existing`; `assign` `replace`; `POST /api/documents/{id}/reopen`; office-wide duplicate detection for non-portal sources (`duplicate_of`); `filed_reasons`; a model-only kind never files; `explanation_code` with true sentences (`app/explanations.py`); problem `reason`/`reason_text` and `POST /api/intake/{id}/acknowledge`; per-cause upload errors with `retriable`; `requirement_id` hint on `/api/intake/uploads`; one meaning for card counts; `/api/ready` free-space check (`TIK_MIN_FREE_MB`); streamed backups (`backup.py backup -`); lockout per account and address (account-wide at 50); one HSTS value; commented Caddy trial allow-list and basic-auth blocks; the issuer-in-text rule and the `106-maya-2025-employer-a.pdf` sample; a portal contact without `can_view_documents` sees only its own uploads.
- *Round 3* (after the second verification on `a0670c5`): one issuer rule for filing and approval (`analysis.issuer_match {requirement_id, basis}`; approval honours it only for the same line); suggestions read against the line's current state (`live_suggestion`, `explanation_code` `line_free`); singular and plural `choose_requirement` wording.
- *Round 4* and its follow-up (`2c01d0c`): identity evidence in `app/identity.py` (known numbers labelled or not, plus labelled valid IDs) for assign, approval, line hints and `identity_warning`, with the override kept visible and `identity_note: no_id_found`; `other_owner_reason` / `409 other_owner` for a new line in another person's name, line owners only as same-kind-and-year hints; `candidates` (own ID in the document) versus `hints`, code `only_hints`; clients open only their own uploads and approved filed documents (`client_may_open`), a line's `document_id` hidden otherwise, staff hints stored as `meta.hint_case_id` until filed; already-received copies by `_office_copy` (dismissed and unapproved portal copies never block); `move_reason` / `409 move_needs_reason` replaces `cross_case`, with a neutral `moved` receipt for the uploader; `created_line` and `unassign` `remove_created_line`; recorded reasons at least 5 characters; `507 storage_full` (not retriable) below `TIK_MIN_FREE_MB`; problems carry `retriable`; top-level `case_id` in upload answers; `sector_label`. No migration.
- *Round 5* (`4dd2e0f`, after the third verification on `2c01d0c`): migration `0006` (`requirements.occurrence`; the line key adds it, so `new_line` can add a second line from one issuer, labelled `(2)`); `main.ServerErrors` turns any unexpected exception into `500 {code: server_error, message, request_id}` and logs only the type and id; the engine uses `hide_parameters=True` and tracebacks are logged only in `test`; fixture readings use the proposal's owner as identity evidence; feminine agreement in image refusals. Not independently verified.
- *Go-live preparation* (`660588a`, 30 November 2026): the Claude adapter rebuilt on structured JSON output (`app/claude_reader.py`) with page and size guards, `TIK_CLAUDE_TIMEOUT_SECONDS` and `TIK_CLAUDE_MAX_PAGES`, retries on 429/529/5xx, a 30-minute pause after a rejected key, usage audit rows (`app/reader_state.py`), merge rules in which model-read ID numbers can only block a filing, and `python -m app.manage check-reader`; `scripts/make_env.py`, `deploy/bootstrap.sh`, `scripts/smoke_staging.py`, `docs/GO_LIVE.md`; the trial restriction as a server-local Caddy file; streamed restore; the worker health check `python -m app.worker check`; a CI job that runs the staging stack end to end (first green: run 46328935088). Not independently verified; the reader never met the real API.
- *After the fourth verification* (reader and go-live kit, on `660588a`): `eb4a1b1` decides automatic filing from the local reading alone (the reader's reply only pre-fills what staff see, marked "נמצא בקריאה הנוספת ולא נמצא בשרת עצמו", or stops a filing with `model_disagrees`, `model_kind` or `model_owner`; this supersedes the earlier rule that a model owner found in the local text could file and that a model year was used); the document-reading card shows `error` while the reader is paused; `3fb501f` makes `deploy/bootstrap.sh` check the app, the proxy and the certificate separately on the loopback address (exit 3, "NOT DONE YET", when only the public certificate is missing); `54fcfa4` gives `/api/ready` the worker check's heartbeat limit.
- *After the fifth verification* (`cad654f`, merged as `323a4f6`): a reply never leaves a document worse off than the local reading (a null kind on both sides stays `unrecognised`; a merge failure restores the local outcome, `analysis.external.outcome: merge_failed`); the reader's owner pre-fills a suggestion only when no person chose another client and the local reading names no one else; any line-deciding value from the reader caps the suggestion at low confidence. Re-checked independently on `323a4f6` (S7 and S8 open).
