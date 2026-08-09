# Architecture

High-level → low-level. See [README.md](../README.md) to run it.

## 1. System context

```mermaid
graph TB
    officer["CS Officer<br/>(browser)"]
    fe["Frontend<br/>React + TS"]
    be["Backend API<br/>FastAPI"]
    pg["Postgres<br/>+ pgvector"]
    minio["MinIO<br/>object storage"]
    llm["NVIDIA NIM<br/>nemotron model"]
    lf["Langfuse<br/>tracing"]

    officer --> fe
    fe -- "REST + SSE" --> be
    be --> pg
    be --> minio
    be -- "LLM calls" --> llm
    be -- "traces" --> lf
```

## 2. Deployment (docker-compose)

```mermaid
graph LR
    subgraph "docker-compose"
        fe2[frontend]
        be2[backend]
        pg2[("postgres<br/>pgvector")]
        mi2[("minio")]
    end
    fe2 --> be2
    be2 --> pg2
    be2 --> mi2
```

## 3. Backend components

```mermaid
graph TB
    subgraph interfaces
        api["api/v1/feedback.py"]
        stream["api/v1/stream.py"]
    end
    subgraph "modules/feedback"
        svc["service.py"]
        crud["crud.py"]
        agent["agent/orchestrator.py"]
        tools["agent/tools.py"]
    end
    subgraph infrastructure
        db["database/session.py"]
        cp["checkpoint.py"]
        storage["storage.py (minio)"]
    end

    api --> svc
    stream --> svc
    svc --> crud
    svc --> agent
    agent --> tools
    tools --> crud
    crud --> db
    svc --> storage
    agent --> cp
```

## 4. Data model

```mermaid
erDiagram
    CUSTOMERS ||--o{ CUSTOMER_TICKETS : has
    CUSTOMERS ||--o{ CUSTOMER_ORDERS : has
    CUSTOMERS ||--o{ FEEDBACK_SUBMISSIONS : submits
    FEEDBACK_SUBMISSIONS ||--o{ ATTACHMENTS : has

    FEEDBACK_SUBMISSIONS {
        bigint id
        bigint customer_id
        string channel
        text text
        json classification
        json report
        json pending_interrupt
        string status
        boolean auto_mode
    }
    ATTACHMENTS {
        bigint id
        bigint submission_id
        string filename
        string mime_type
        string object_key
        text extracted_text
    }
    POLICIES {
        bigint id
        string title
        text content
        vector embedding
    }
    CS_GUIDELINES {
        bigint id
        string category
        text content
        vector embedding
    }
```

## 5. Submit → stream → HITL → resume

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API as Backend API
    participant AG as Agent (deepagents)
    participant CP as Postgres Checkpointer
    participant DB as App DB

    UI->>API: POST /feedback (text + files)
    API->>DB: create submission (status=processing)
    API-->>UI: 200 {id, status: processing}
    UI->>API: GET /feedback/{id}/stream (SSE)
    API->>AG: astream(thread_id=id)
    AG->>AG: classify_feedback
    AG->>AG: get_customer_profile / get_cs_guidelines / get_policy
    AG->>CP: checkpoint state
    API-->>UI: SSE tool-call events
    AG->>AG: generate_report (interrupt_on)
    AG->>CP: pause, persist interrupt
    API-->>UI: SSE "__interrupt__" event
    API->>DB: status = awaiting_review
    UI->>API: POST /feedback/{id}/review {decision}
    API->>AG: ainvoke(Command(resume=[decision]), thread_id=id)
    AG->>AG: generate_report executes (approve/edit) or skipped (reject)
    API->>DB: persist report, status = completed/rejected
    API-->>UI: final report
```

## 6. Agent tool flow

```mermaid
graph LR
    start(["feedback text + attachments"]) --> skills["Skills middleware:<br/>load /skills/cs-triage/SKILL.md"]
    skills --> classify["classify_feedback"]
    classify -.->|"low confidence, too vague"| hitl0{"HITL: ask_customer_question?"}
    hitl0 -.->|respond| classify
    hitl0 -.->|reject / skip| cust
    classify --> cust["get_customer_profile<br/>(bound server-side, no args)"]
    classify --> guide["get_cs_guidelines<br/>pgvector cosine search"]
    classify --> pol["get_policy<br/>pgvector cosine search<br/>(via policy-researcher subagent)"]
    cust --> report["generate_report"]
    guide --> report
    pol --> report
    report -.->|interrupt_on, gate 2| hitl1{"HITL: approve report?"}
    hitl1 -->|approve/edit| action["record_action<br/>(issue_refund / escalate_* /<br/>follow_up / log_only)"]
    hitl1 -->|reject| rejected(["logged, no action"])
    action -.->|interrupt_on, gate 3| hitl2{"HITL: approve action?"}
    hitl2 -->|approve| done(["completed, action committed"])
    hitl2 -->|reject| rejected
```

All three HITL gates are skipped when `auto_mode=true`, except the shell `execute`
tool, which stays human-gated regardless (see `orchestrator.py::ALWAYS_REVIEWED_TOOLS`).

`edit` is a real decision the API/middleware accept end-to-end (`ReviewRequest.type`,
`HumanInTheLoopMiddleware`'s `allowed_decisions`) — the demo UI currently renders
controls for `approve`/`reject`(/`respond` on the clarification gate) only, no
edited-args form yet.

### Agent tools and capabilities

| Tool / capability | Source | Gated? |
|---|---|---|
| `classify_feedback` | LLM structured-output call | No |
| `ask_customer_question` | Relays one question to the customer for a targeted answer | **Yes** (`respond`/`reject`) |
| `get_customer_profile` | Postgres, bound to the submission's `customer_id` server-side — the LLM cannot pass an arbitrary id | No |
| `get_cs_guidelines` | Postgres + pgvector, cosine similarity over embedded CS guideline text | No |
| `get_policy` | Postgres + pgvector, cosine similarity over embedded policy text; delegated to the `policy-researcher` subagent for context isolation | No |
| `generate_report` | LLM structured-output call | **Yes** (`approve`/`edit`/`reject`) |
| `record_action` | Postgres write (`agent_actions` table) | **Yes** (`approve`/`edit`/`reject`) |
| `execute` (shell) | deepagents built-in | **Yes**, always, even in `auto_mode` |
| Skills (`read_file`) | deepagents `FilesystemBackend`, `/skills/cs-triage/SKILL.md` loaded on demand | No |
| Long-term memory | deepagents `StoreBackend` + `AsyncPostgresStore`, `/memories/customer_<id>.md`, namespaced per customer | Writes confined to `/memories/**` (`FilesystemPermission`) |
| Context engineering | `SummarizationMiddleware` (offloads history on long runs) + the `policy-researcher` subagent (isolates retrieval context from the main loop) | N/A |
