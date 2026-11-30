# Architecture and diagrams

Read [AGENT_HANDOFF.md](AGENT_HANDOFF.md) first. Diagrams marked **current** describe release 0.2.0 as built. Diagrams marked **target** are proposed boundaries, not implemented integrations. Mermaid blocks render in GitHub.

## Current components

One FastAPI application serves the built React UI and the API. Background work (document jobs, mailbox polling, WhatsApp media downloads) runs in a worker loop: in the web process as a thread when `TIK_WORKERS=1` (the test default), or as a separate `python -m app.worker` process when `TIK_WORKERS=0` (the staging stack). SQLAlchemy uses SQLite by default in `test` and PostgreSQL in staging; Alembic migrations define the schema. Originals are files named by their SHA-256 hash in the data directory. There is no queue broker and no object-store service.

```mermaid
flowchart TD
    Office["Office UI"] --> API["FastAPI API and authorization"]
    Portal["Client portal"] --> API
    Meta["WhatsApp Cloud API webhook"] --> Hook["Signature check, one intake row per message"]
    Hook --> DB[("SQL database")]
    API --> Ingest["ingest: scan, inspect, store"]
    Ingest --> Objects[("Originals by hash")]
    Ingest --> DB
    API --> Sim["Liram contract simulator"]
    Sim --> DB
    DB --> Worker["Worker loop"]
    Worker --> Jobs["Document jobs"]
    Worker --> Mail["IMAP poll"]
    Worker --> Media["WhatsApp media download"]
    Mail --> Ingest
    Media --> Ingest
    Jobs --> Local["Local analyzer: PDF text and Hebrew OCR"]
    Local --> Gate{"Gate allows external reader?"}
    Gate -->|"no (default)"| Filing["Filing or suggestion"]
    Gate -->|"yes, opt-in"| Claude["Claude adapter"]
    Claude -->|"pre-fill or stop only"| Filing
    Filing --> DB
```

Notes:

- Staff "add documents" uploads, `.eml` uploads, portal uploads, IMAP mail and WhatsApp media all end in the same `pipeline.ingest()`. Connectors never choose a case.
- The malware scan (`app/malware.py`, ClamAV, optional) runs inside `ingest()` before any of our parsers read the bytes.
- In staging the local analyzer and the page preview (`/api/documents/{id}/preview`) run in an isolated child process with time, CPU, memory and file-size limits and no secrets in its environment; in `test` both run inline.
- The external reader (`app/claude_reader.py`) is off unless every gate setting is present; after the gate, a pause (after a rejected key) or a size or page guard can still keep a file local, and an unclassified document stays local unless `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes` ([AGENT_HANDOFF.md](AGENT_HANDOFF.md) §6). Automatic filing is decided from the local reading alone: the reader's reply can only pre-fill what staff see (marked as coming from the additional reading) or stop a filing (`model_disagrees`, `model_kind`, `model_owner`). No test or rehearsal has called the real Anthropic API.
- Staff and connector uploads are deduplicated by content hash against the same case, filed copies (a client's portal copy only once approved) and unfiled office copies; dismissed copies never block. Portal uploads deduplicate only within the client's case.
- Filing and approval check identity against the document's evidence (`app/identity.py`): when it names known people and the line owner is not among them, a person must record a reason (`identity_override`). A new line in another person's name and moving a portal upload also need a recorded reason. A document with no evidence is not blocked.
- A client opens only its own uploads and approved filed documents of cases it may view (`serializers.client_may_open`); a staff hint keeps an upload out of the case until it is filed.
- Uploads are refused with `507 storage_full` when free space is below `TIK_MIN_FREE_MB`.
- In `test` only: the exact-hash fixture extractor runs before the local analyzer, and `/api/test/*` provides test sign-in, the WhatsApp simulator, job processing and sample files.
- The portal sends sign-in codes by SMTP outside `test`; without SMTP the portal is off in staging.

## Current intake sequence

```mermaid
sequenceDiagram
    participant Src as Staff, portal or connector
    participant API as ingest
    participant Files as Original store
    participant DB as Database
    participant W as Worker
    participant A as Local analyzer
    Src->>API: File, channel, sender, optional case
    API->>API: Malware scan when configured
    API->>API: Inspect type, size and pages, safe file name
    API->>Files: Save original by hash
    API->>DB: Commit document, intake, job and audit
    API-->>Src: Saved receipt
    W->>DB: Claim job with lease
    W->>Files: Read and verify hash
    W->>A: Analyze bytes
    A-->>W: Kind, year, identifiers, issuer, pages
    W->>DB: Resolve scope and owner
    W->>W: Gate decision before any external call
    W->>DB: Commit filed with reasons, or suggestion or restricted with explanation code
    Src->>API: Fetch persisted status
```

A failure before the SQL commit gives no saved receipt. The file write precedes the SQL transaction, so a SQL failure may leave an orphaned object; there is no reconciliation service. For WhatsApp, Meta's webhook delivery is acknowledged with 200 as soon as the event row is committed; that is not a saved-media receipt. The media download happens later in the worker and then calls `ingest()`.

## Current worker and connectors

```mermaid
flowchart TD
    Loop["Worker pass"] --> J["Up to 20 document jobs"]
    J --> E["Email poll when due"]
    E --> WA["One WhatsApp media download when due"]
    WA --> HB["Heartbeat every 15 s"]
    HB --> Loop
    E --> IMAP["IMAP over TLS, up to 20 messages"]
    IMAP --> Seen["Mark read only after commit"]
    IMAP --> Fail3["Third failure: visible problem, mail stays unread"]
    WA --> Graph["Graph lookup, then download from allowed host"]
    Graph --> Retry["Retry after 30 s, 2 min, 10 min, 1 h"]
    Retry --> Failed["Fifth failure: visible problem"]
```

`/api/ready` answers 200 only when the database answers, the schema is at the migration head, the data directory is writable and has at least `TIK_MIN_FREE_MB` free, and the worker's heartbeat is younger than the limit it shares with the worker container's health check (`app.worker.health_max_age`: OCR budget plus `TIK_CLAUDE_TIMEOUT_SECONDS` plus a margin, about 280 s by default). `python -m app.worker` never migrates; it waits for the schema head. Migrations run from `python -m app.manage migrate` (the web container's entrypoint runs it first) and again, as a no-op when at head, when the web app starts. Connector state (IMAP progress, the WhatsApp token pause, the heartbeat) lives in the `connector_state` table. Details: [EMAIL_INTAKE.md](EMAIL_INTAKE.md), [WHATSAPP_INTAKE.md](WHATSAPP_INTAKE.md).

## Current domain model

### Customer, access and requirements

```mermaid
erDiagram
    CLIENT ||--o{ CASE : owns
    CASE ||--o{ REQUIREMENT : requests
    CLIENT ||--o{ CONTACT : enrolls
    CONTACT ||--o{ GRANT : receives
    CASE ||--o{ GRANT : authorizes
    CLIENT {
        string id PK
        string identifier UK
        string entity_type
        string sector
        int version
    }
    CASE {
        string id PK
        string client_id FK
        int year
        int version
        boolean closed
    }
    CONTACT {
        string id PK
        string phone UK
        string email UK
        string client_id FK
        boolean active
    }
    GRANT {
        string contact_id FK
        string case_id FK
        boolean can_view_documents
    }
    REQUIREMENT {
        string case_id FK
        string kind
        string owner_identifier
        string issuer
        int occurrence
        string status
        string client_request
        int version
    }
```

`(client_id, year)` is unique for Case and `(contact_id, case_id)` for Grant. A requirement's unique tuple is `(case_id, kind, owner_identifier, issuer, occurrence)` (migration `0006`), so one case can hold two lines of one kind from one issuer. Contact phone and email are each optional and unique; `client_id` is the client the contact was enrolled for. Company/couple values in `entity_type` do not create relationship records.

### Material and execution records

```mermaid
erDiagram
    CASE ||--o{ DOCUMENT : contains
    DOCUMENT ||--o{ INTAKE : arrived_through
    DOCUMENT ||--o| JOB : processes
    CASE ||--o{ PACKET : snapshots
    DOCUMENT {
        string id PK
        string case_id FK
        string requirement_id FK
        string sha256
        string source
        string channel
        string entry
        string sender
        json analysis
        json suggestion
        string explanation_code
        json proposal
        string status
        int version
    }
    INTAKE {
        string key UK
        string document_id FK
        string source
        string status
        int attempts
        float acknowledged_at
        json payload
    }
    JOB {
        string document_id UK
        string status
        int attempts
        float lease_until
    }
    PACKET {
        string case_id FK
        int case_version
        string digest
        json payload
        string status
    }
```

Document.case_id and Intake.document_id are null while intake is unresolved, and for an intake that carried no document. Intake status is one of `received`, `awaiting_media`, `fetching`, `stored`, `duplicate`, `non_document`, `failed`, `ignored`; failed and non-document intakes of the last 14 days that staff have not acknowledged are the inbox's "problems". Requirement.document_id is a logical link stored without a foreign-key constraint. Other tables: `sessions`, `challenges`, `audit`, `import_batches`, `staff_users`, `auth_events` (throttling counters), `connector_state`, and the simulator's operations. The audit log is ordinary database data, not an immutable external security ledger.

## Current document states

```mermaid
stateDiagram-v2
    [*] --> queued: original and job committed
    queued --> review: filed automatically
    queued --> needs_matching: not filed, with a suggestion
    queued --> restricted: WhatsApp, unknown or sensitive kind
    needs_matching --> review: staff assign
    restricted --> review: staff assign
    review --> needs_matching: staff unassign
    review --> approved: staff review
    review --> needs_completion: staff request completion
    needs_completion --> review: staff assign
    needs_matching --> dismissed: staff mark not relevant
    restricted --> dismissed: staff mark not relevant
    review --> dismissed: staff mark not relevant
    dismissed --> needs_matching: staff restore
    dismissed --> restricted: staff restore WhatsApp material
    needs_matching --> queued: staff reanalyze
    approved --> review: staff reopen with reason
    review --> superseded: replaced before approval
    approved --> superseded: replacement approved
```

Inbox tabs: **מחכים לך** = `queued`, `needs_matching`, `restricted`; **לבדיקה ואישור** = `review`, `needs_completion`; **טופלו** = `approved`, `dismissed`, `superseded`. `assign` is also allowed from `review`, `needs_completion` and `dismissed`; with `replace: true` on a taken line it supersedes an unapproved earlier document at once, or, when the earlier one is approved, supersedes it when the new one is approved; `reanalyze` from any state except `queued`, `approved` and `superseded`. A processing exception puts the document in `needs_matching` with the original kept.

Requirement statuses are separate: `missing`, `received`, `approved`, `needs_completion`, `not_required`. Automatic filing sets `received`, never `approved`. An upload can exist without satisfying a requirement. New or corrected material is a separate Document; the old original is preserved. Human approval of a file the analyzer did not understand is manual evidence review, not proof that it was read correctly.

## Current packet state and unknown outcome

```mermaid
stateDiagram-v2
    [*] --> prepared: readiness and snapshot
    prepared --> approved: employee approval
    prepared --> stale: relevant case changed
    approved --> stale: relevant case changed
    approved --> verified: simulator stored and returned
    approved --> unknown_outcome: response lost after storage
    unknown_outcome --> verified: read back same operation
```

Unchanged from 0.1.0. Operation identity and digest prevent duplicate simulated writes. `verified` means a simulator acknowledgment/data echo only. No official tax calculation, booking, DAT or report exists. Historical verified operations do not automatically validate a subsequently changed case. The real connector must bind approvals to vendor destination state, mapping/version and source data, then handle partial failures and correction semantics.

## Current staging deployment (run in CI, not yet on a real server)

```mermaid
flowchart TD
    Users["Office and client browsers"] --> Caddy["Caddy: TLS and headers"]
    Caddy --> App["app container: migrate, then serve"]
    App --> DB[("PostgreSQL 17")]
    Worker["worker container"] --> DB
    App --> Vol[("objects volume")]
    Worker --> Vol
    Worker --> Out["Mailbox, Meta Graph, Claude if enabled"]
    App --> Scan["ClamAV, optional"]
    Worker --> Scan
```

`compose.staging.yaml` puts Caddy and the app on an `edge` network, the database, app, worker and ClamAV on an internal `backend` network, and gives the worker and ClamAV an `egress` network. Only Caddy publishes ports. The containers are configured with a read-only root filesystem and dropped capabilities. CI run 46328935088 built the image and ran this stack on a GitHub runner, with Caddy's internal certificate for `tik.localhost` ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §9); it has not yet run on a real server with a public certificate.

## Target protected staging and extraction boundary

The remaining target is a measured, reviewed version of the above, not a new architecture. Keep a modular application with separate bounded workers. Four employees do not justify a microservice per business concept.

```mermaid
flowchart TD
    Users["Office and client browsers"] --> Edge["TLS and staff identity"]
    Edge --> App["Modular application"]
    WhatsApp["Separate official test number"] --> Events["Webhook and media jobs"]
    Events --> App
    App --> SQL[("PostgreSQL and durable jobs")]
    App --> Store[("Private versioned object store")]
    SQL --> Workers["Isolated file workers"]
    Store --> Workers
    Workers --> Gate{"Safe and allowed for provider?"}
    Gate -->|no or unknown| Manual["Local result and office review"]
    Gate -->|yes| Model["Bounded external extraction"]
    Model --> Validate["Schema and identity validation"]
    Validate --> App
    Manual --> App
```

The gate executes **before external transmission**, independently of text contained in a document; this is implemented in `app/routing.py`. Still target work: a private versioned object store, orphan reconciliation, provider credentials and retention terms reviewed by the office, and measured provider quality.

## Target Liram operation boundary

This is a requested contract. It is not an existing Liram API. Its detailed scope is [LIRAM_CUSTOM_INTERFACE_SOW_HE.md](LIRAM_CUSTOM_INTERFACE_SOW_HE.md).

```mermaid
flowchart TD
    Snapshot["Read vendor case and P&L snapshot"] --> Validate["Validate proposed mapped packet"]
    Validate --> Review["Employee approves exact change"]
    Review --> Apply["Supported bulk operation with stable ID"]
    Apply --> Outcome{"Outcome known?"}
    Outcome -->|yes| Readback["Read actual destination state"]
    Outcome -->|no| Status["Query same operation ID"]
    Status --> Readback
    Readback --> Compare{"Matches approved values?"}
    Compare -->|yes| Reports["Vendor calculates and exports"]
    Compare -->|no| Exception["Stop and resolve exception"]
    Reports --> Archive["Store verified artifacts in CRM"]
```

Annual and periodic bookkeeping packets need separate contracts. Generated reports carry source/target versions, year/period, operation ID and content hash. Official filing and payments are outside automatic execution. No direct SQL mutation or blind retry is implied by any arrow. The connector's transport and Windows/Terminal dependencies must be agreed with the vendor.

## Sources of truth

| Data | Authority |
| --- | --- |
| Client contact permissions and exceptions | Office-approved grants and decisions in CRM |
| Uploaded document | Immutable original bytes with hash and source event |
| Who sent it | A hint (sender address); never proof of ownership |
| Extracted field or classification | Local analysis or proposal plus page evidence; not authoritative until reviewed |
| Approved workflow snapshot | CRM versions and human approval |
| Target code mapping | Versioned accountant/vendor-approved mapping |
| Actual ledger, tax calculation and official reports | Verified vendor state and artifacts |
| Filing status | Explicit submission evidence, not document collection or DAT generation |

## Cross-cutting engineering decisions

- Currency in persisted profit is integer agorot; do not silently convert money to floating-point arithmetic in new financial models.
- Identity strings preserve leading zeroes and need typed normalization. Sender identity and document ownership are different facts.
- Mutations use version checks (compare-and-set); requirement slots and job and media claims use conditional updates. These are tested on SQLite and PostgreSQL 16.
- Queue ownership, retries and visible exceptions are application state. A model cannot create arbitrary jobs or grant permissions.
- Schema changes are Alembic migrations, applied by `manage migrate` and at web-app startup, never by the separate worker. Backup and restore: `scripts/backup.py` (PostgreSQL plus originals) and `scripts/backup_test.py` (local SQLite).
- Settings are declared once in `app/config.py`; secrets are never logged or returned.
- API contracts and OpenAPI belong to this CRM. Never hand them to a customer as evidence of vendor support.
