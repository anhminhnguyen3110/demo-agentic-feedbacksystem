# Agentic Customer Feedback System

An end-to-end AI Agent system for processing customer feedback, featuring automated classification, tool-assisted context gathering (RAG via pgvector), Human-In-The-Loop (HITL) review flow, and real-time SSE streaming.

## Documentation

- **System Architecture & Data Model**: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **Technical Design & Assessment Write-up**: [docs/DESIGN_WRITEUP.md](docs/DESIGN_WRITEUP.md)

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
