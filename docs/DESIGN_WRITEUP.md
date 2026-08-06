# Agentic Customer Feedback System - System Design & Architecture Write-up

## 1. System Architecture & Component Interaction

The system follows a microservice-ready, decoupled architecture designed for high availability, auditability, and streaming user interaction.

```
+----------------+      HTTP / SSE     +-------------------+
|  React Frontend | <----------------> |  FastAPI Backend  |
+----------------+                     +-------------------+
                                         |         |       |
                 +-----------------------+         |       +----------------------+
                 |                                 v                              |
                 v                          +--------------+                      v
        +-----------------+                 |  PostgreSQL  |              +---------------+
        |  MinIO Object   |                 |  + pgvector  |              | NVIDIA NIM /  |
        |     Storage     |                 +--------------+              |  Langfuse v2  |
        +-----------------+                        ^                      +---------------+
                                                   |
                                       +-----------------------+
                                       |  LangGraph Checkpoint |
                                       +-----------------------+
```

### Core Flow
1. **Intake**: Customer feedback (text + multipart file attachments such as PDFs or images) is posted via `POST /api/v1/feedback`. Files are securely saved to MinIO object storage, and extracted text/multimodal content blocks are prepared for downstream LLM reasoning.
2. **Classification**: The orchestrator agent executes `classify_feedback` tool to determine category (e.g., `Billing`, `Technical`, `Feature Request`, `Product Defect`) and urgency level (`low`, `medium`, `high`, `critical`).
3. **Context Gathering (RAG & Tools)**: Based on classification:
   - `get_customer_profile`: Fetches customer metadata, order history, and account tier.
   - `get_cs_guidelines`: Performs vector similarity search (pgvector cosine distance) on customer service SOPs.
   - `get_policy`: Queries vector embeddings for relevant company policies and refund/replacement rules.
4. **Draft Generation & HITL Interrupt**: The agent generates a structured summary report containing problem diagnosis, recommended action, and policy references. The agent hits the `interrupt_on` middleware boundary, saving its state into PostgreSQL checkpointer and notifying the client via Server-Sent Events (SSE).
5. **Human-In-The-Loop (HITL) Action**: Customer service personnel review the draft via the UI and choose `Approve`, `Edit`, or `Reject`. Resuming via `POST /api/v1/feedback/{id}/review` passes the human decision back into the checkpointed graph thread to conclude or edit the report.

---

## 2. Agent Tool Design & Prompt Orchestration

- **Autonomous Tool-Calling**: The agent uses function calling schemas rather than monolithic single-prompt instructions. Each tool is self-contained with explicit type hints and pydantic schema validation.
- **Dynamic Context Injection**: Guidelines and policies are retrieved dynamically via vector search (`pgvector`), ensuring prompt context remains concise and within optimal context window limits.

---

## 3. Error Handling & Edge Cases

- **Ambiguous Classification**: When feedback spans multiple categories or context is vague, `classify_feedback` flags uncertainty and elevates urgency to `high` for human inspection.
- **Missing Customer/Order Data**: Tools return structured fallback schemas (e.g., `CustomerNotFoundResult`) rather than throwing unhandled exceptions, enabling the agent to degrade gracefully and request human intervention.
- **Tool / Network Failures**: Retries with exponential backoff are applied to external LLM & MinIO operations.
- **Idempotency**: API endpoints utilize strict status transitions (`processing` -> `awaiting_review` -> `completed`/`rejected`) preventing double-execution or race conditions on review submissions.

---

## 4. Observability & State Persistence

- **Langfuse v2 Tracing**: Wrapped around every agent step, tool call, and LLM inference. Provides full trace transparency, token counting, and latency metrics across the pipeline.
- **Postgres State Checkpoint**: Uses PostgreSQL as a thread checkpointer (`PostgresSaver`), storing conversation state and execution graphs natively. Interrupted states survive container restarts and stream disconnects.
