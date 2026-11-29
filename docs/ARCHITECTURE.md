# Architecture and diagrams

Read [AGENT_HANDOFF.md](AGENT_HANDOFF.md) first. Diagrams marked **current** describe v0.1.0. Diagrams marked **target** are proposed boundaries, not implemented integrations. Mermaid blocks render in GitHub.

## Current components

One FastAPI process serves the built React app, API and a polling worker thread. SQLAlchemy uses SQLite by default. No queue broker, object-store service or vendor service is deployed.

```mermaid
flowchart TD
    Office["Office workspace"] --> API["FastAPI API and authorization"]
    Portal["Client portal"] --> API
    Event["Signed WhatsApp event"] --> Capture["Store media ID only"]
    Capture --> DB[("SQL records / SQLite")]
    API --> DB
    API --> Objects[("Private local originals")]
    API --> Sim["Liram contract simulator"]
    Sim --> DB
    DB --> Worker["Polling job thread"]
    Objects --> Worker
    Worker --> Fixture["Exact fixture lookup"]
    Fixture --> Match["Deterministic match or exception"]
    Match --> DB
```

`POST /api/test/whatsapp` injects synthetic bytes into the shared ingestion function. The actual webhook only persists media IDs; it does not reach the file-storage or extraction path yet. The Claude adapter exists in source but is not connected. All staff identities and client OTP delivery are test substitutes.

## Current upload transaction and acknowledgment

```mermaid
sequenceDiagram
    participant UI as Portal or office
    participant API as API
    participant Files as Original store
    participant DB as Database
    participant Job as Worker
    UI->>API: File, case, upload ID, session, CSRF
    API->>DB: Check authorization and intake key
    API->>API: Inspect type, size and pages
    API->>Files: Save original and fsync
    Files-->>API: Content hash
    API->>DB: Commit document, intake, job and audit
    DB-->>API: Commit succeeded
    API-->>UI: Saved receipt and document ID
    Job->>DB: Claim pending or expired job
    Job->>Files: Read and verify original hash
    Job->>Job: Fixture extraction and deterministic match
    Job->>DB: Commit review or exception state
    UI->>API: Fetch persisted status
    API-->>UI: Received differs from approved
```

A failure before SQL commit must not produce a saved receipt. The file write precedes the SQL transaction, so SQL failure may leave an orphaned object; cleanup/reconciliation is future work. This is not a distributed transaction. A platform webhook acknowledgment is separate from this saved-media receipt.

## Current domain model

### Customer, access and requirements

```mermaid
erDiagram
    CLIENT ||--o{ CASE : owns
    CASE ||--o{ REQUIREMENT : requests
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
        string status
        int version
    }
```

`(client_id, year)` is unique for Case. `(contact_id, case_id)` is unique for Grant. A requirement's unique tuple is `(case_id, kind, owner_identifier, issuer)`; a generalized occurrence/entity-relationship model is not implemented. Company/couple values in `entity_type` do not create relationship records.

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
        int version
        json proposal
        string status
    }
    INTAKE {
        string key UK
        string document_id FK
        string source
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

Document.case_id and Intake.document_id can be null during unresolved intake. Requirement.document_id is a logical link to the current material; the SQL model currently stores that string without a foreign-key constraint. Packet.document_versions is inside its JSON payload. SimulatedOperation is keyed by Packet ID but is a separate simulator record. Other tables: sessions, challenges, audit and import_batches. The audit log is ordinary database data, not an immutable external security ledger.

## Current document and requirement states

```mermaid
stateDiagram-v2
    [*] --> queued: original and job committed
    queued --> review: unique match
    queued --> needs_matching: unknown or ambiguous
    queued --> restricted: sensitive WhatsApp fixture
    review --> approved: human review
    needs_matching --> approved: human resolution
    restricted --> approved: permitted office review
    review --> needs_completion: missing or incorrect material
    needs_matching --> needs_completion: office requests correction
    approved --> superseded: replacement approved
```

This diagram describes document states, not the independent requirement status. Requirement statuses currently include `missing`, `received`, `approved`, `needs_completion`, and `not_required`. An upload can exist without satisfying a requirement. New/corrected material is a separate Document; the old original is preserved. Human approval of an arbitrary file is manual evidence review, not proof that an extractor understood it. Full exception-assignment/review tooling still needs work.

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

Operation identity and digest prevent duplicate simulated writes. `verified` means a simulator acknowledgment/data echo only. No official tax calculation, booking, DAT or report exists. Historical verified operations do not automatically validate a subsequently changed case. The real connector must bind approvals to vendor destination state, mapping/version and source data, then handle partial failures and correction semantics.

## Target protected staging architecture

The following is planned. Keep a modular application with separate bounded workers. Four employees do not justify a microservice per business concept.

```mermaid
flowchart TD
    Users["Office and client browsers"] --> Edge["TLS and managed identity"]
    Edge --> App["Modular application"]
    WhatsApp["Separate official test number"] --> Events["Webhook and media jobs"]
    Events --> App
    App --> SQL[("PostgreSQL and durable jobs")]
    App --> Store[("Private versioned object store")]
    SQL --> Workers["Isolated file workers"]
    Store --> Workers
    Workers --> Gate{"Safe and allowed for provider?"}
    Gate -->|no or unknown| Manual["Restricted office review"]
    Gate -->|yes| Model["Bounded Claude extraction"]
    Model --> Validate["Schema and identity validation"]
    Validate --> App
    Manual --> App
```

The gate must execute **before external transmission**, independently of text contained in a document. For an unknown WhatsApp document, routing cannot depend on uploading it to the very provider whose permission is still undecided. Use approved local checks/manual review or direct clients to the portal. Parser time/memory limits, malware scanning, provider credentials, audit provenance, retention and retries remain implementation work.

The current Docker Compose network is internal and the app port binds to loopback; it is an isolated recipe, not an internet-facing staging design. Explicitly design egress and credentials for provider tests rather than assuming this recipe already supports them.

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
| Extracted field | Proposal plus page evidence; not authoritative until reviewed |
| Approved workflow snapshot | CRM versions and human approval |
| Target code mapping | Versioned accountant/vendor-approved mapping |
| Actual ledger, tax calculation and official reports | Verified vendor state and artifacts |
| Filing status | Explicit submission evidence, not document collection or DAT generation |

## Cross-cutting engineering decisions

- Currency in persisted profit is integer agorot; do not silently convert money to floating-point arithmetic in new financial models.
- Identity strings preserve leading zeroes and need typed normalization. Sender identity and document ownership are different facts.
- Mutations use version checks where implemented; broader transaction/race guarantees still need PostgreSQL tests.
- Queue ownership, retries and visible exceptions are application state. A model cannot create arbitrary jobs or grant permissions.
- SQLite/file backup is implemented; PostgreSQL/object-version disaster recovery and migration strategy are future gates.
- API contracts and OpenAPI belong to this CRM. Never hand them to a customer as evidence of vendor support.
