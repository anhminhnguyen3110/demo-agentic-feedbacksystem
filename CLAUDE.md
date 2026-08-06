# CLAUDE.md

Project: Agentic Customer Feedback System — FastAPI backend + React frontend, containerized, LLM tracing via Langfuse.

## Repo layout

```
backend/    FastAPI app (benavlabs/FastAPI-boilerplate structure)
frontend/   React + TypeScript app (react-boilerplate structure) + Tailwind
docker-compose.yml
```

## Code principles (backend and frontend)

- SOLID, KISS, DRY, YAGNI, separation of concerns.
- Dependency injection everywhere a component needs a collaborator (FastAPI `Depends` on backend; constructor/hook injection on frontend). No service reaching for a global/singleton it wasn't handed.
- No comments in source code. Names, types, and structure must carry the meaning.
- File/function size limits are hard rules, not guidelines:
  - Function/method > 500 lines → extract the extracted logic into a `helpers/` package next to the file, one function per concern per file.
  - File > 1500 lines → split into a package (`foo/` instead of `foo.py`/`foo.ts`) with the pieces in separate modules and a thin `__init__.py`/`index.ts` re-export.
- No speculative abstractions: no interface with a single implementation, no config for a value that never changes, no unused extension points.

## Backend

- Structure follows benavlabs/FastAPI-boilerplate: `app/core`, `app/api`, `app/models`, `app/schemas`, `app/crud`, `app/services`.
- DB: PostgreSQL + pgvector extension.
- LLM tracing: Langfuse v2 SDK wraps every agent/tool call.
- Tests: pytest, covering unit + integration + e2e (no fixed coverage % gate).
  - Unit: pure logic, no I/O, no network.
  - Integration: real Postgres (test container), no mocked DB layer.
  - E2E: HTTP calls against a running app instance with a provisioned test DB.

## Frontend

- Structure follows react-boilerplate conventions, TypeScript, TailwindCSS for styling (no CSS-in-JS, no component libraries layered on top unless asked).
- Tests: Vitest + React Testing Library for unit/component (no fixed coverage % gate).
- E2E: driven via chrome-devtools MCP against the dockerized stack (real backend, real DB, no mocks).

## Infra

- `docker-compose.yml` at repo root brings up: `postgres` (with pgvector), `backend`, `frontend`.
- Local dev and CI both run through docker-compose — no "works on my machine" env drift.

## Secrets

- Never hardcode API keys (LLM provider, Langfuse, DB credentials) in source.
- All secrets read from environment variables, sourced from `.env` (gitignored).
- `.env.example` lists every required variable name with a placeholder value, never a real one.

## Reference

Original assessment spec: `Technical Assessment.pdf` / `Test Assessment Instructions.docx` in this folder.
