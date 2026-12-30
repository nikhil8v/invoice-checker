# Architecture

## The whole system

```mermaid
flowchart LR
    person([Shop owner or helper]) --> web[Web page<br/>Streamlit, port 8501]
    web -->|HTTP| api[API<br/>FastAPI, port 8000]
    api --> db[(Postgres<br/>orders, invoices, jobs,<br/>checks, audit log)]
    api --> files[(File storage<br/>named by SHA-256)]
    worker[Worker<br/>one invoice at a time] -->|takes jobs, saves results| db
    worker --> files
    worker -->|live| gemini[Gemini API]
    worker -->|demo and tests| recordings[(Saved responses)]
```

Everything runs on one computer, and every port is bound to `127.0.0.1`. Only the worker gets the Gemini key.

The worker is a separate program because reading takes seconds. The upload can answer at once, and a slow or failed
reading never blocks the page.

## One doubtful invoice, from upload to approval

```mermaid
sequenceDiagram
    actor Person
    participant Web as Web page
    participant API
    participant DB as Postgres
    participant Worker
    participant Gemini
    Person->>Web: Upload invoice
    Web->>API: Send file and name
    API->>API: Check real type, size and pages
    API->>DB: Save invoice and job together
    API-->>Web: Invoice number
    Worker->>DB: Take the job for a limited time
    Worker->>Gemini: File, prompt and answer structure
    Gemini-->>Worker: Printed values as text
    Worker->>DB: Save the original answer
    Worker->>Worker: Turn text into dates and decimals
    Worker->>DB: Match, run 11 checks, set needs_review
    Person->>Web: Open from the review queue
    Web->>API: Get values, order, problems and picture
    Person->>Web: Correct a value
    Web->>API: Correction and the version seen
    API->>DB: Lock invoice, compare version, save, check again
    Person->>Web: Approve
    Web->>API: Decision and the version seen
    API->>DB: Take the accepting lock and check again
    API->>DB: Set approved and add to the audit log
    API-->>Web: Approved
```

## Invoice states

```mermaid
stateDiagram-v2
    [*] --> uploaded
    uploaded --> reading: worker takes the job
    reading --> cleared: everything matches
    reading --> needs_review: anything doubtful, or reading failed
    needs_review --> approved: a person approves
    needs_review --> rejected: a person rejects
    cleared --> [*]
    approved --> [*]
    rejected --> [*]
```

These five changes are the only ones allowed. The other 31 combinations are refused, and a test tries each one. A
correction keeps the invoice in `needs_review` and raises its version.

## Tables

```mermaid
erDiagram
    suppliers ||--o{ orders : receives
    suppliers ||--o{ item_aliases : "uses names"
    suppliers |o--o{ invoices : sends
    orders ||--|{ order_lines : contains
    orders |o--o{ invoices : "is billed by"
    invoices ||--o{ invoice_lines : contains
    order_lines |o--o{ invoice_lines : "is matched to"
    invoices ||--o{ readings : "is read by"
    invoices ||--o{ check_results : "is checked by"
    invoices ||--|| jobs : "is queued as"
    invoices |o--o{ audit_log : "is recorded in"

    suppliers {
        bigint supplier_id PK
        text name
        text gstin UK
    }
    orders {
        bigint order_id PK
        text order_number UK
        bigint supplier_id FK
        date order_date
        text status
    }
    order_lines {
        bigint line_id PK
        bigint order_id FK
        text item_code
        text supplier_item_code
        numeric quantity
        text unit
        numeric unit_price
        numeric tax_rate
        numeric pack_size
    }
    item_aliases {
        bigint supplier_id PK
        text supplier_text PK
        text item_code
        text confirmed_by
    }
    invoices {
        bigint invoice_id PK
        text file_sha256 UK
        text source_type
        text state
        integer version
        text invoice_number
        numeric grand_total
        bigint order_id FK
    }
    invoice_lines {
        bigint invoice_id PK
        integer line_number PK
        numeric quantity
        numeric unit_price
        bigint order_line_id FK
        text match_method
    }
    readings {
        bigint reading_id PK
        bigint invoice_id FK
        text raw_output
        text model
        text error
    }
    check_results {
        bigint result_id PK
        bigint invoice_id FK
        integer invoice_version
        text check_name
        boolean passed
        text reason
        numeric amount_difference
    }
    jobs {
        bigint job_id PK
        bigint invoice_id FK
        text status
        integer attempts
        timestamptz locked_until
    }
    audit_log {
        bigint event_id PK
        bigint invoice_id FK
        text actor
        text action
        jsonb before
        jsonb after
    }
```

The full definitions, with comments, are in [sql/schema.sql](../sql/schema.sql).

## How the awkward cases are handled

| Case | What happens |
|---|---|
| The same file is uploaded twice | Its SHA-256 is unique, so the earlier invoice opens |
| Two invoices for one order are approved at once | Only one can hold the accepting lock. The second is checked again and sees the first |
| The same bill is accepted twice | A unique index in the database refuses it, whatever the code does |
| Two people open one invoice | Each save carries the version it saw. The second save is refused |
| The worker stops halfway | Its job can be taken again after 3 minutes. Finishing a job twice changes nothing |
| Gemini limits the calls or doesn't answer | The job waits and is tried up to 5 times, then a person types the values |
| The answer has the wrong structure | It is tried once more, then a person types the values |
| The invoice contains an instruction | It is only text in a field. No part of the app acts on invoice text |
| An order arrives after its invoice | Waiting invoices are checked again when orders are imported |
| Another website tries to send a request | Changes need a custom header, which a browser won't let another site send |
