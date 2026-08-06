# Agentic Customer Feedback System — Design

Date: 2026-08-06
Source: `Technical Assessment.pdf`, `Test Assessment Instructions.docx`

## Purpose

Automate the CS feedback pipeline: free-text feedback in, classified +
grounded + actionable report out, with a human-in-the-loop review step
before any action is taken.

## Scope decision (explicit, non-default)

The assessment's own stated scope is a focused CLI/API prototype
(mock JSON data sources, no deployment infra, no UI polish, 1-2 day
budget, evaluated partly on *not* over-engineering). The project owner
has explicitly chosen to build a full production-shaped stack instead
(FastAPI + React + Postgres/pgvector + Docker + Langfuse), accepting the
risk that this scores worse on the assessment's "Judgment" and "Code
quality: not over-engineered" criteria. This is a deliberate override,
not an oversight — recorded here so it isn't second-guessed mid-build.

## Architecture

```
backend/         FastAPI app (benavlabs/FastAPI-boilerplate structure)
frontend/        React + TypeScript (react-boilerplate conventions) + Tailwind
docker-compose.yml
```

### Backend

- Layout: `app/core`, `app/api/v1`, `app/models`, `app/schemas`, `app/crud`, `app/services`.
- DB: PostgreSQL + pgvector.
  - `customers`, `customer_tickets`, `customer_orders` — relational lookup by id.
  - `policies`, `cs_guidelines` — each row has an `embedding vector` column, retrieved by semantic similarity against the classified category + feedback text.
  - `feedback_submissions` — stores input, classification, retrieved context refs, generated report, review status.
- API:
  - `POST /api/v1/feedback` — accept text + metadata (customer id/email, channel, timestamp), run the agent pipeline synchronously, return the report.
  - `GET /api/v1/feedback/{id}` — fetch a stored report.
  - `POST /api/v1/feedback/{id}/review` — human-in-the-loop stub: officer marks approve / edit / reject.
  - `GET /api/v1/health`.
- Agent (`app/services/agent/`): deepagents-based single agent (not multi-agent — the pipeline is linear: classify → retrieve → report, no need for isolated sub-agent contexts).
  - Tools: `classify_feedback` (dedicated structured-output call — chosen over folding classification into the main reasoning turn because it gives a deterministic, independently-testable step and clean tracing, at the cost of one extra LLM round-trip), `get_customer_profile`, `get_cs_guidelines`, `get_policy` (pgvector similarity search), `generate_report` (schema-validated final tool).
  - Model: NVIDIA NIM endpoint (`nvidia/nemotron-3-ultra-550b-a55b`) via an OpenAI-compatible `ChatOpenAI` client, wired into deepagents like any LangChain chat model.
  - Tracing: Langfuse v2 SDK wraps every agent/tool call as a span.
- DI: FastAPI `Depends` for DB session, agent service, Langfuse client — no component reaches for a global.
- Migrations: Alembic. A seed script populates sample customers/policies/guidelines.

### Frontend

- react-boilerplate's structural conventions (feature folders, container/component split) implemented on a current Vite + TypeScript + Tailwind base — not the archived repo's actual CRA/immutable.js/styled-components toolchain, which would ship known-stale, low-quality dependencies into a project graded partly on code quality.
- Two views: submit-feedback form, report list/detail with the review action.

## Data flow

Feedback text + metadata → `classify_feedback` → category-driven retrieval (`get_customer_profile`, `get_cs_guidelines`, `get_policy`) → agent synthesizes → `generate_report` → persisted to `feedback_submissions` → returned to caller / rendered in frontend.

## Error handling

- Ambiguous classification: low-confidence score sets `needs_human_review: true` on the report; pipeline does not block.
- Missing record (customer/policy/guideline lookup miss): tool returns a `{"found": false}` sentinel, never raises; the report notes the gap explicitly instead of inventing data.
- Tool/LLM call failure: retried up to 2 times, then a structured error object is fed back to the agent so it degrades the report's confidence rather than crashing the request.

## Observability

Langfuse v2 traces the full run (classify span, each retrieval span, report-generation span). No separate raw-reasoning log pipeline for the NVIDIA model's `reasoning_content` — Langfuse's tool-call trace is the single observability surface.

## Testing

- Backend: pytest — unit (pure logic: schema validation, classification parsing), integration (real Postgres via test containers, no mocked DB), e2e (HTTP calls against a running instance with a migrated test DB). No fixed coverage percentage gate.
- Frontend: Vitest + React Testing Library, no fixed coverage percentage gate.
- Whole-stack e2e: chrome-devtools MCP driving a real browser against the docker-compose stack (real backend, real Postgres, no mocks).

## Infra

`docker-compose.yml`: `postgres` (pgvector-enabled image), `backend`, `frontend`. Secrets (NVIDIA key, Langfuse keys, DB credentials) come from `.env` (gitignored); `.env.example` documents the variable names only.

## Explicitly out (per project owner's direction)

- 100% test coverage gate — dropped; tests still cover unit/integration/e2e.
- Multi-agent orchestration — single agent is sufficient for a linear pipeline.
- Real reasoning-trace passthrough from the NVIDIA model — Langfuse tool-call tracing covers the observability requirement.

## Revision 2026-08-06b — real HITL middleware, Postgres checkpoint, streaming, attachments

Project owner decisions, superseding the review-stub approach below where they conflict:

- **Multi-agent:** confirmed not needed — pipeline stays linear (classify → retrieve → report), single deepagents loop.
- **Human-in-the-loop:** replaced the status-update stub with deepagents' real `interrupt_on` (backed by LangChain's `HumanInTheLoopMiddleware`), interrupting on `generate_report` with `allowed_decisions: [approve, edit, reject]`. Requires a checkpointer (below) — LangGraph pauses the graph via `interrupt()`, `agent.ainvoke(..., version="v2")` returns `.interrupts` when paused, and `agent.ainvoke(Command(resume={"decisions": [...]}), config={"configurable": {"thread_id": ...}}, version="v2")` resumes it, possibly from a later, different HTTP request.
- **Checkpointing:** `AsyncPostgresSaver` (`langgraph-checkpoint-postgres`, psycopg3 — a separate driver/connection from the app's own `asyncpg` SQLAlchemy engine, same Postgres server). `thread_id` = the feedback submission's id. Enables resuming interrupts across requests and lets a UI fetch full message history via `agent.aget_state(config)`.
- **Streaming:** `agent.astream(..., stream_mode=["messages", "updates"], version="v2")` exposed over the backend's own SSE endpoint (LangChain's docs don't cover the HTTP transport — this part is ours to build). An interrupt appears mid-stream as an `updates` chunk keyed `"__interrupt__"`, giving the UI a discrete "paused, needs review" signal without polling.
- **Attachments:** images/PDF/text only (no generic binary). Stored in MinIO, referenced from the message/DB by object key — not inlined as base64 in the checkpoint (avoids bloating checkpoint rows). Images are read back and sent to the model as a multimodal image content block at call time; PDFs/text are text-extracted (`pypdf` for PDF) and folded into the feedback text given to the agent. An `attachments` table (submission_id, filename, mime_type, object_key, extracted_text) backs both the agent's grounding and the UI's attachment display.

See [docs/ARCHITECTURE.md](../../ARCHITECTURE.md) for diagrams of the resulting flow.

## Known Limitations

- **Langfuse tracing depth**: Langfuse v2's LangChain `CallbackHandler` integration is
  incompatible with `deepagents`'s `langchain>=1.3.14` requirement in this environment
  (the legacy `langchain.callbacks` module that langfuse 2.x imports was removed in
  langchain v1). Tracing uses `langfuse.decorators.observe` / `langfuse_context` instead,
  which does NOT auto-instrument the agent's internal classify/retrieve/generate steps as
  sub-spans, unlike the originally-planned `CallbackHandler` approach — each trace is a
  single span covering the whole decorated method rather than a nested tree of
  per-tool-call spans. Since HITL splits one submission's agent run across two HTTP
  requests, `@observe()` now decorates both `FeedbackService.stream_run` (the initial
  classify/retrieve/interrupt run) and `FeedbackService.review` (the resumed
  `generate_report` run) instead of a single `submit()`. This produces **two spans per
  submission** — `feedback-{id}-stream` and `feedback-{id}-review` — rather than one, but
  both are tagged with the same `session_id=str(submission_id)`, so Langfuse's UI groups
  them together as one session even though they're technically separate traces.
  `stream_run` is an async generator; empirically verified against the installed
  `langfuse==2.60.10` that `@observe()` detects this via `inspect.isasyncgen` and wraps
  iteration lazily (the span stays open across the whole `async for` consumption, closing
  only once the generator is exhausted), not just the instant, code-free act of
  constructing the generator object — so no restructuring into an inner helper was
  needed. Also confirmed empirically: with `langfuse_public_key`/`langfuse_secret_key`
  unset (this project's default), the Langfuse client logs a "client is disabled" warning
  and no-ops rather than raising, so `@observe()` doesn't break `create`/`stream_run`/
  `review` in the test suite or any other credential-less environment.
- **No automated coverage of the real agent path**: the real (non-faked) agent path — a
  live NVIDIA model call driving deepagents' tool-calling loop, ending in
  `generate_report` being called and `captured_reports` being non-empty — has zero
  automated test coverage; every test in the suite fakes either the LLM or the whole
  agent. This needs one manual smoke test with live `NVIDIA_API_KEY`/`LANGFUSE_*`
  credentials before final submission, confirming (a) a report comes back, (b) a trace
  appears in the Langfuse UI.
- **Mid-stream disconnect leaves execution decoupled from client lifecycle**:
  `FeedbackService.stream_run` has no `try`/`finally` around the `agent.astream(...)`
  loop. If an SSE client disconnects mid-run, the async generator may be abandoned
  before the agent finishes — the in-flight LLM/tool-call work keeps running (real cost)
  and, if it completes after the generator is orphaned, the final
  `crud.update_feedback_submission(..., status="completed")` write may never happen,
  stranding the submission at `"processing"`. Fixing this properly needs decoupling
  agent execution from the HTTP/SSE connection (e.g. a background task the stream
  endpoint taps into, rather than driving `astream` directly from the request handler)
  — a real architecture change, deliberately deferred rather than patched half-way.
- **Idempotency guards are check-then-act, not atomic**: `stream_run`/`review` check
  `submission.status` before proceeding, guarding against sequential duplicate calls
  (retries, double-clicks, a second browser tab opened after the first responded). Two
  truly concurrent requests for the same `submission_id` arriving before either commits
  its status transition could both pass the guard and both drive the agent. Would need
  a `SELECT ... FOR UPDATE` or a conditional `UPDATE ... WHERE status = 'processing'`
  to close fully; not done, since the realistic threat here is duplicate clicks/retries,
  not adversarial concurrent racing, and the fix adds real locking complexity.
