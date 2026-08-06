# Agentic Customer Feedback System

Architecture, data model, and flow diagrams: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Setup

Copy `backend/.env.example` to `backend/.env` and fill in `NVIDIA_API_KEY`,
`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`. Requires Docker.

## Run

```bash
docker compose up --build
```

Backend: `http://localhost:8000` (docs at `/docs`). Seed sample data once
the stack is up:

```bash
docker compose exec backend uv run python -m scripts.seed
```

Frontend (once available): `http://localhost:5173`.
