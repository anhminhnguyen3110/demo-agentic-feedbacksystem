# Agentic Customer Feedback System

**Submitted by**: minha · **Date**: 2026-08-09

An end-to-end AI Agent system for processing customer feedback: automated classification,
tool-assisted context gathering (RAG via pgvector), a real human-in-the-loop pause on the
consequential tools, a DB write tool for committing the decision, and real-time SSE streaming.

## How it works

```mermaid
graph LR
    start(["feedback text + attachments"]) --> classify["classify_feedback"]
    classify -.->|too vague| hitl0{"HITL: clarify?"}
    hitl0 -.-> classify
    classify --> ctx["get_customer_profile /<br/>get_cs_guidelines / get_policy"]
    ctx --> report["generate_report"]
    report -.->|gate| hitl1{"HITL: approve report?"}
    hitl1 -->|approve| action["record_action"]
    action -.->|gate| hitl2{"HITL: approve action?"}
    hitl2 -->|approve| done(["completed"])
```

Full diagrams (system context, data model, sequence, tool flow) in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## AI assistance disclosure

Built with Claude Code (Anthropic) as a pair-programming agent: architecture and diffs were
reviewed and directed by me, and Claude wrote/edited code, tests, and docs under that direction,
including finding and fixing real bugs (e.g. an agent run that died on client disconnect, a
foreign-key constraint that 500'd on the assessment's own missing-customer-record scenario) via
live verification against the running stack rather than static review alone.

## Documentation

- **System Architecture & Data Model**: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **Technical Design & Assessment Write-up**: [docs/DESIGN_WRITEUP.md](docs/DESIGN_WRITEUP.md)

## Agent capabilities

| Capability | Where |
|---|---|
| Retrieval (RAG) | `get_cs_guidelines` / `get_policy` — pgvector cosine search over seeded guidelines and policies |
| Customer lookup | `get_customer_profile` — bound server-side to the submission's customer, never LLM-supplied |
| Write tool | `record_action` — commits refund / escalation / follow-up / log-only to `agent_actions` |
| Human-in-the-loop | `HumanInTheLoopMiddleware` gates `generate_report` and `record_action` (approve / edit / reject), resumed from a Postgres checkpoint |
| Multi-turn clarification | `ask_customer_question` gates on respond / reject — a human relays the question and the answer, then the run continues |
| Auto mode | `auto_mode=true` on submit drops the domain gates above for unattended batch triage |
| Memory | `agent_workspace/AGENTS.md` always-loaded; `/memories/` routed to a durable LangGraph `AsyncPostgresStore` for cross-thread learnings |
| Skills | `agent_workspace/skills/cs-triage/SKILL.md` — progressive disclosure of the full triage procedure |
| Context engineering | summarization middleware (history offloading) + a `policy-researcher` subagent for context isolation |
| Guardrails | shell `execute` stays human-gated even in auto mode; filesystem writes confined to `/memories/` |

## Demo video

```bash
cd backend && uv run python ../e2e/record_demo.py
```

Drives the real stack in a real browser, records the session, and writes a fixed-length
`e2e/output/demo.mp4` (ffmpeg comes from the `imageio-ffmpeg` wheel — nothing is installed
system-wide). Covers, in order: a detailed ticket with a screenshot as evidence, submitted
through to a committed action with both HITL approvals live over SSE (see
[docs/SAMPLE_RUNS.md #6](docs/SAMPLE_RUNS.md) for the exact scenario), then a tour of the
Inbox, the Untriaged queue's bulk-select + "run agent" batch feature, and the Dashboard
rollup.

---

## Quick Start (Docker Compose)

### 1. Prerequisites & Environment Setup

Copy `.env.example` to `.env` in the `backend/` directory:

```bash
cp backend/.env.example backend/.env
```

Ensure API keys (`NVIDIA_API_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`) are populated if invoking external LLM / tracing services.

### 2. Launch Full Stack

```bash
docker compose up --build -d
```

This brings up:
- **Frontend (React + Vite + Tailwind)**: `http://localhost:5173`
- **Backend API (FastAPI)**: `http://localhost:8000` (OpenAPI docs at `/docs`)
- **PostgreSQL + pgvector**: `localhost:5432`
- **MinIO Object Storage**: `localhost:9000` (Console at `http://localhost:9001`)

### 3. Seed Sample Data

Run the database seeder to populate mock customer profiles, CS guidelines, and company policies:

```bash
docker compose exec backend uv run python -m scripts.seed
```

---

## Testing

### Backend Unit & Integration Tests

```bash
cd backend
uv run pytest
```

### Frontend Tests

```bash
cd frontend
npm test -- --run
```
