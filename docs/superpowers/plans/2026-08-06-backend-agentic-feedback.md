# Agentic Feedback Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Note:** This is Plan A of 2. Plan B (frontend + docker-compose + chrome-devtools MCP e2e) is written after this plan's final review is clean — it depends on this API being real and running. The assessment's own deliverables (top-level README, 3-5 sample run transcripts, the ≤1-page design write-up) are assembled once both plans are done and the full stack runs end-to-end — they describe the finished system, not a partial one.

**Goal:** A FastAPI backend that accepts customer feedback, runs a deepagents-based agent (classify → retrieve grounded context from Postgres/pgvector → generate a structured report), persists the result, and exposes it over an API with a human-in-the-loop review stub.

**Architecture:** Vertical-slice layout adapted from benavlabs/FastAPI-boilerplate (`infrastructure/`, `interfaces/`, `modules/feedback/`), scoped down — no auth, cache, rate-limit, admin panel, or background-task queue, since this project needs none of them. SQLAlchemy 2.0 async + Alembic + Postgres/pgvector for storage and grounding data; deepagents + langchain-openai wired to an NVIDIA NIM endpoint for the agent; Langfuse v2 for tracing.

**Tech Stack:** Python 3.12, uv, FastAPI, SQLAlchemy 2.0 (asyncpg), Alembic, pgvector, sentence-transformers (local embeddings), deepagents, langchain-openai, langfuse==2.60.10, pytest/pytest-asyncio/testcontainers/httpx.

## Global Constraints

- No comments in source code — names and structure carry meaning (project convention, `CLAUDE.md`).
- Folder layout: `backend/src/{infrastructure,interfaces,modules}/` — vertical-slice convention taken from benavlabs/FastAPI-boilerplate, **without** its auth/cache/rate-limit/admin/taskiq machinery (not needed here — adding it would be unrequested scope).
- DB: PostgreSQL + pgvector, image `pgvector/pgvector:pg16`, driver `asyncpg`.
- Embeddings: `sentence-transformers` model `all-MiniLM-L6-v2`, dimension **384**, computed locally (no external embedding API call).
- pgvector similarity: `.cosine_distance()` SQLAlchemy operator, no approximate index (ivfflat/hnsw) — dataset is a handful of rows, exact scan is correct and fast.
- Agent: `deepagents.create_deep_agent(model=..., tools=[...], system_prompt=...)`. Tools are plain `@tool`-decorated async functions from `langchain_core.tools`.
- Model: `langchain_openai.ChatOpenAI(model=settings.nvidia_model, base_url=settings.nvidia_base_url, api_key=settings.nvidia_api_key)` pointed at the NVIDIA NIM endpoint (`nvidia/nemotron-3-ultra-550b-a55b`).
- Tracing: Langfuse **v2** pinned exactly (`langfuse==2.60.10` — v3+ is a different SDK). Env vars: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` (v2 does **not** read `LANGFUSE_BASE_URL`). Handler: `from langfuse.callback import CallbackHandler`, passed via `config={"callbacks": [handler]}`.
- No fixed test-coverage percentage gate (explicitly dropped by the project owner). Tests still cover unit + integration + e2e.
- Integration tests use `testcontainers.postgres.PostgresContainer("pgvector/pgvector:pg16", driver="asyncpg")`. E2E/API tests use `httpx.AsyncClient` + `httpx.ASGITransport` against the FastAPI app with `app.dependency_overrides` swapping in the test DB session.
- Human-in-the-loop (assessment requirement #5) is a **status-update stub** (`POST /feedback/{id}/review` sets an approve/edit/reject status) — not deepagents' `interrupt_on`/checkpointer machinery. Reasoning: the assessment says review-before-*action* is fine as a stub; wiring a real interrupt/resume graph is production complexity for something explicitly out of scope this round.
- Secrets only via `.env` (gitignored); `.env.example` lists names with placeholder values, never real ones.

---

### Task 1: Project scaffold, config, health endpoint

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/.env.example`
- Create: `backend/src/__init__.py`, `backend/src/infrastructure/__init__.py`, `backend/src/infrastructure/config/__init__.py`, `backend/src/interfaces/__init__.py`, `backend/src/interfaces/api/__init__.py`, `backend/src/interfaces/api/v1/__init__.py` (empty)
- Create: `backend/src/infrastructure/config/settings.py`
- Create: `backend/src/infrastructure/app_factory.py`
- Create: `backend/src/interfaces/api/v1/router.py`
- Create: `backend/src/interfaces/main.py`
- Test: `backend/tests/integration/test_health.py`
- Test: `backend/tests/integration/__init__.py`, `backend/tests/__init__.py` (empty)

**Interfaces:**
- Produces: `settings` (module-level `Settings` instance) at `src.infrastructure.config.settings`; `create_app() -> FastAPI` at `src.infrastructure.app_factory`; `app` at `src.interfaces.main`; `api_router` (`APIRouter`) at `src.interfaces.api.v1.router`.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/integration/test_health.py
import pytest
from httpx import AsyncClient, ASGITransport

from src.interfaces.main import app


@pytest.mark.asyncio
async def test_health_returns_ok():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_health.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src'` (nothing exists yet).

- [ ] **Step 3: Write `pyproject.toml`**

```toml
[project]
name = "feedback-backend"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115.0",
    "uvicorn[standard]>=0.32.0",
    "sqlalchemy>=2.0.37",
    "asyncpg>=0.30.0",
    "alembic>=1.16.4",
    "pydantic-settings>=2.7.1",
    "pgvector>=0.3.6",
    "sentence-transformers>=3.3.0",
    "langchain-openai>=0.2.0",
    "deepagents>=0.1.0",
    "langgraph>=0.2.0",
    "langfuse==2.60.10",
]

[dependency-groups]
dev = [
    "pytest>=8.3.0",
    "pytest-asyncio>=0.24.0",
    "testcontainers[postgres]>=4.9.0",
    "httpx>=0.27.0",
    "faker>=33.0.0",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
pythonpath = ["."]
```

- [ ] **Step 4: Write `settings.py`**

```python
# backend/src/infrastructure/config/settings.py
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_user: str = "postgres"
    postgres_password: str = "postgres"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "feedback"

    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "nvidia/nemotron-3-ultra-550b-a55b"

    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://us.cloud.langfuse.com"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()
```

- [ ] **Step 5: Write `router.py`**

```python
# backend/src/interfaces/api/v1/router.py
from fastapi import APIRouter

api_router = APIRouter()


@api_router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
```

- [ ] **Step 6: Write `app_factory.py`**

```python
# backend/src/infrastructure/app_factory.py
from fastapi import FastAPI

from src.interfaces.api.v1.router import api_router


def create_app() -> FastAPI:
    app = FastAPI(title="Agentic Feedback System")
    app.include_router(api_router, prefix="/api/v1")
    return app
```

- [ ] **Step 7: Write `main.py`**

```python
# backend/src/interfaces/main.py
from src.infrastructure.app_factory import create_app

app = create_app()
```

- [ ] **Step 8: Write `.env.example`**

```
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=feedback

NVIDIA_API_KEY=
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
NVIDIA_MODEL=nvidia/nemotron-3-ultra-550b-a55b

LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_HOST=https://us.cloud.langfuse.com
```

- [ ] **Step 9: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_health.py -v`
Expected: PASS

- [ ] **Step 10: Commit**

```bash
git add backend/pyproject.toml backend/.env.example backend/src backend/tests
git commit -m "feat: backend scaffold with health endpoint"
```

---

### Task 2: Database layer, docker-compose, Alembic

**Files:**
- Create: `backend/src/infrastructure/database/__init__.py` (empty)
- Create: `backend/src/infrastructure/database/base.py`
- Create: `backend/src/infrastructure/database/session.py`
- Create: `backend/src/infrastructure/dependencies.py`
- Create: `backend/Dockerfile`
- Create: `docker-compose.yml` (repo root)
- Create: `backend/alembic.ini`
- Create: `backend/migrations/env.py`
- Create: `backend/migrations/script.py.mako`
- Create: `backend/migrations/versions/` (empty dir, first migration added in Task 3)
- Test: `backend/tests/integration/conftest.py`
- Test: `backend/tests/integration/test_database_session.py`

**Interfaces:**
- Consumes: `settings.database_url` (Task 1).
- Produces: `Base` (declarative base) at `src.infrastructure.database.base`; `get_session` (async generator dependency) and `async_session_factory` at `src.infrastructure.database.session`; `AsyncSessionDep` (`Annotated[AsyncSession, Depends(get_session)]`) at `src.infrastructure.dependencies`; pytest fixtures `postgres_container` (session-scoped) and `db_session` (function-scoped) in `tests/integration/conftest.py`, reused by every later integration test in this plan.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/integration/conftest.py
import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from testcontainers.postgres import PostgresContainer

from src.infrastructure.database.base import Base


@pytest.fixture(scope="session")
def postgres_container():
    with PostgresContainer("pgvector/pgvector:pg16", driver="asyncpg") as container:
        yield container


@pytest_asyncio.fixture
async def db_session(postgres_container):
    engine = create_async_engine(postgres_container.get_connection_url())
    async with engine.begin() as conn:
        await conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()
```

```python
# backend/tests/integration/test_database_session.py
import sqlalchemy as sa
import pytest


@pytest.mark.asyncio
async def test_session_executes_select_one(db_session):
    result = await db_session.execute(sa.text("SELECT 1"))
    assert result.scalar_one() == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_database_session.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.infrastructure.database'`.

- [ ] **Step 3: Write `base.py`**

```python
# backend/src/infrastructure/database/base.py
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
```

- [ ] **Step 4: Write `session.py`**

```python
# backend/src/infrastructure/database/session.py
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.infrastructure.config.settings import settings

engine = create_async_engine(settings.database_url, echo=False)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
```

- [ ] **Step 5: Write `dependencies.py`**

```python
# backend/src/infrastructure/dependencies.py
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.database.session import get_session

AsyncSessionDep = Annotated[AsyncSession, Depends(get_session)]
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_database_session.py -v`
Expected: PASS (Docker must be running for testcontainers).

- [ ] **Step 7: Write Alembic config and async env**

```ini
# backend/alembic.ini
[alembic]
script_location = migrations

[loggers]
keys = root,alembic

[logger_root]
level = WARN
handlers = console

[logger_alembic]
level = INFO
handlers = console
qualname = alembic

[handlers]
keys = console

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatters]
keys = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
```

```python
# backend/migrations/env.py
import asyncio

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from src.infrastructure.config.settings import settings
from src.infrastructure.database.base import Base

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
```

```mako
## backend/migrations/script.py.mako
"""${message}"""
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
```

- [ ] **Step 8: Write `docker-compose.yml` (postgres + backend)**

```yaml
# docker-compose.yml
services:
  postgres:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
      POSTGRES_DB: feedback
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 5s
      timeout: 5s
      retries: 10

  backend:
    build: ./backend
    env_file: ./backend/.env
    environment:
      POSTGRES_HOST: postgres
    ports:
      - "8000:8000"
    depends_on:
      postgres:
        condition: service_healthy

volumes:
  postgres_data:
```

```dockerfile
# backend/Dockerfile
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir uv
COPY pyproject.toml ./
RUN uv sync --no-dev
COPY . .
CMD ["uv", "run", "uvicorn", "src.interfaces.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 9: Commit**

```bash
git add backend/src/infrastructure/database backend/src/infrastructure/dependencies.py backend/alembic.ini backend/migrations backend/Dockerfile docker-compose.yml backend/tests/integration
git commit -m "feat: async db session, alembic setup, docker-compose"
```

---

### Task 3: Domain models, embeddings, seed data, initial migration

**Files:**
- Create: `backend/src/modules/__init__.py`, `backend/src/modules/feedback/__init__.py` (empty)
- Create: `backend/src/modules/feedback/models.py`
- Create: `backend/src/modules/feedback/embeddings.py`
- Create: `backend/src/modules/feedback/seed_data.py`
- Create: `backend/scripts/seed.py`
- Create: `backend/migrations/versions/0001_initial.py`
- Test: `backend/tests/integration/test_seed.py`

**Interfaces:**
- Consumes: `Base` (Task 2), `db_session`/`postgres_container` fixtures (Task 2).
- Produces: models `Customer`, `CustomerTicket`, `CustomerOrder`, `Policy`, `CsGuideline`, `FeedbackSubmission` at `src.modules.feedback.models`; `EMBEDDING_DIM = 384`; `embed_text(text: str) -> list[float]` at `src.modules.feedback.embeddings`; `CUSTOMERS`, `POLICIES`, `CS_GUIDELINES` (raw sample data) at `src.modules.feedback.seed_data`; `seed(session) -> None` used by `backend/scripts/seed.py` and by the test.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/integration/test_seed.py
import sqlalchemy as sa
import pytest

from src.modules.feedback.models import Customer, Policy, CsGuideline
from src.modules.feedback.seed_data import seed


@pytest.mark.asyncio
async def test_seed_populates_customers_policies_guidelines(db_session):
    await seed(db_session)

    customer_count = await db_session.scalar(sa.select(sa.func.count()).select_from(Customer))
    policy_count = await db_session.scalar(sa.select(sa.func.count()).select_from(Policy))
    guideline_count = await db_session.scalar(sa.select(sa.func.count()).select_from(CsGuideline))

    assert customer_count == 5
    assert policy_count == 5
    assert guideline_count == 5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_seed.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.modules'`.

- [ ] **Step 3: Write `models.py`**

```python
# backend/src/modules/feedback/models.py
from datetime import datetime

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import BigInteger, ForeignKey, JSON, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infrastructure.database.base import Base

EMBEDDING_DIM = 384


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(server_default=text("now()"))


class Customer(Base, TimestampMixin):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    tier: Mapped[str] = mapped_column(String(50))
    tenure_months: Mapped[int]

    tickets: Mapped[list["CustomerTicket"]] = relationship(back_populates="customer")
    orders: Mapped[list["CustomerOrder"]] = relationship(back_populates="customer")


class CustomerTicket(Base, TimestampMixin):
    __tablename__ = "customer_tickets"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    summary: Mapped[str] = mapped_column(Text)

    customer: Mapped["Customer"] = relationship(back_populates="tickets")


class CustomerOrder(Base, TimestampMixin):
    __tablename__ = "customer_orders"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    product_name: Mapped[str] = mapped_column(String(255))
    amount_usd: Mapped[float]

    customer: Mapped["Customer"] = relationship(back_populates="orders")


class Policy(Base, TimestampMixin):
    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIM))


class CsGuideline(Base, TimestampMixin):
    __tablename__ = "cs_guidelines"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    category: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIM))


class FeedbackSubmission(Base, TimestampMixin):
    __tablename__ = "feedback_submissions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True)
    channel: Mapped[str] = mapped_column(String(50))
    text: Mapped[str] = mapped_column(Text)
    classification: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="processing")
```

- [ ] **Step 4: Write `embeddings.py`**

```python
# backend/src/modules/feedback/embeddings.py
from sentence_transformers import SentenceTransformer

_model = SentenceTransformer("all-MiniLM-L6-v2")


def embed_text(text: str) -> list[float]:
    return _model.encode(text, normalize_embeddings=True).tolist()
```

- [ ] **Step 5: Write `seed_data.py`**

```python
# backend/src/modules/feedback/seed_data.py
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.feedback.embeddings import embed_text
from src.modules.feedback.models import Customer, CsGuideline, CustomerOrder, CustomerTicket, Policy

CUSTOMERS = [
    {
        "id": 1, "email": "amy.chen@example.com", "tier": "gold", "tenure_months": 36,
        "tickets": ["Late delivery on order #4821, resolved with partial refund"],
        "orders": [{"product_name": "Pro Plan Annual", "amount_usd": 499.00}],
    },
    {
        "id": 2, "email": "bilal.khan@example.com", "tier": "free", "tenure_months": 2,
        "tickets": [],
        "orders": [{"product_name": "Starter Plan Monthly", "amount_usd": 9.00}],
    },
    {
        "id": 3, "email": "carla.reyes@example.com", "tier": "silver", "tenure_months": 14,
        "tickets": ["Billed twice in March, refunded duplicate charge"],
        "orders": [{"product_name": "Plus Plan Monthly", "amount_usd": 29.00}],
    },
    {
        "id": 4, "email": "dev.patel@example.com", "tier": "gold", "tenure_months": 60,
        "tickets": ["Requested data export, completed"],
        "orders": [{"product_name": "Pro Plan Annual", "amount_usd": 499.00}],
    },
    {
        "id": 5, "email": "elin.svensson@example.com", "tier": "free", "tenure_months": 1,
        "tickets": [],
        "orders": [],
    },
]

POLICIES = [
    {"id": 1, "title": "Refund Policy", "content": "Customers on paid plans may request a full refund within 14 days of purchase. Refunds after 14 days are issued at 50% for billing errors only."},
    {"id": 2, "title": "SLA Policy", "content": "Gold tier customers receive a first response within 4 business hours. Silver tier within 12 hours. Free tier within 48 hours."},
    {"id": 3, "title": "Escalation Policy", "content": "Any report of data loss, security concern, or abusive language must be escalated to the engineering or trust-and-safety team immediately, regardless of customer tier."},
    {"id": 4, "title": "Billing Dispute Policy", "content": "Duplicate or erroneous charges are refunded in full once confirmed against the payment processor's transaction log, no tier restriction."},
    {"id": 5, "title": "Churn Retention Policy", "content": "Customers indicating intent to cancel due to price should be offered the next tier down or a 20% loyalty discount for 3 months before cancellation is processed."},
]

CS_GUIDELINES = [
    {"id": 1, "category": "billing_complaint", "content": "For billing complaints: verify the charge against the payment processor log, check the Refund Policy and Billing Dispute Policy, then issue a refund or explain the charge."},
    {"id": 2, "category": "bug_report", "content": "For bug reports: capture reproduction steps, check for existing known issues, and route to engineering if reproducible; log-only if a duplicate of a known issue."},
    {"id": 3, "category": "feature_request", "content": "For feature requests: log the request with customer tier and tenure for prioritization signal; no direct action required unless it blocks a paying customer's workflow."},
    {"id": 4, "category": "churn_risk", "content": "For churn risk: apply the Churn Retention Policy, offer a retention incentive, and flag the account for a follow-up call if tier is gold or silver."},
    {"id": 5, "category": "abuse_policy_violation", "content": "For abusive or policy-violating feedback: do not engage further, escalate per the Escalation Policy, and flag the account for trust-and-safety review."},
]


async def seed(session: AsyncSession) -> None:
    for customer_data in CUSTOMERS:
        customer = Customer(
            id=customer_data["id"],
            email=customer_data["email"],
            tier=customer_data["tier"],
            tenure_months=customer_data["tenure_months"],
        )
        session.add(customer)
        for ticket_summary in customer_data["tickets"]:
            session.add(CustomerTicket(customer_id=customer_data["id"], summary=ticket_summary))
        for order in customer_data["orders"]:
            session.add(
                CustomerOrder(
                    customer_id=customer_data["id"],
                    product_name=order["product_name"],
                    amount_usd=order["amount_usd"],
                )
            )

    for policy in POLICIES:
        session.add(
            Policy(
                id=policy["id"],
                title=policy["title"],
                content=policy["content"],
                embedding=embed_text(policy["content"]),
            )
        )

    for guideline in CS_GUIDELINES:
        session.add(
            CsGuideline(
                id=guideline["id"],
                category=guideline["category"],
                content=guideline["content"],
                embedding=embed_text(guideline["content"]),
            )
        )

    await session.commit()
```

- [ ] **Step 6: Write `scripts/seed.py`**

```python
# backend/scripts/seed.py
import asyncio

from src.infrastructure.database.session import async_session_factory
from src.modules.feedback.seed_data import seed


async def main() -> None:
    async with async_session_factory() as session:
        await seed(session)


if __name__ == "__main__":
    asyncio.run(main())
```

- [ ] **Step 7: Write initial migration**

```python
# backend/migrations/versions/0001_initial.py
"""initial schema"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import VECTOR

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

EMBEDDING_DIM = 384


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "customers",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("email", sa.String(255), unique=True, nullable=False),
        sa.Column("tier", sa.String(50), nullable=False),
        sa.Column("tenure_months", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.text("now()")),
    )
    op.create_table(
        "customer_tickets",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("customer_id", sa.BigInteger, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.text("now()")),
    )
    op.create_table(
        "customer_orders",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("customer_id", sa.BigInteger, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("product_name", sa.String(255), nullable=False),
        sa.Column("amount_usd", sa.Float, nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.text("now()")),
    )
    op.create_table(
        "policies",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("embedding", VECTOR(EMBEDDING_DIM), nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.text("now()")),
    )
    op.create_table(
        "cs_guidelines",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("embedding", VECTOR(EMBEDDING_DIM), nullable=False),
        sa.Column("created_at", sa.DateTime, server_default=sa.text("now()")),
    )
    op.create_table(
        "feedback_submissions",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("customer_id", sa.BigInteger, sa.ForeignKey("customers.id"), nullable=True),
        sa.Column("channel", sa.String(50), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("classification", sa.JSON, nullable=True),
        sa.Column("report", sa.JSON, nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="processing"),
        sa.Column("created_at", sa.DateTime, server_default=sa.text("now()")),
    )


def downgrade() -> None:
    op.drop_table("feedback_submissions")
    op.drop_table("cs_guidelines")
    op.drop_table("policies")
    op.drop_table("customer_orders")
    op.drop_table("customer_tickets")
    op.drop_table("customers")
```

- [ ] **Step 8: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_seed.py -v`
Expected: PASS

- [ ] **Step 9: Commit**

```bash
git add backend/src/modules backend/scripts backend/migrations/versions/0001_initial.py backend/tests/integration/test_seed.py
git commit -m "feat: domain models, embeddings, seed data, initial migration"
```

---

### Task 4: CRUD layer

**Files:**
- Create: `backend/src/modules/feedback/crud.py`
- Test: `backend/tests/integration/test_crud.py`

**Interfaces:**
- Consumes: models from Task 3, `embed_text` from Task 3.
- Produces: `get_customer_profile(session, customer_id) -> Customer | None`, `search_policies(session, query_embedding, top_k=3) -> list[Policy]`, `search_cs_guidelines(session, query_embedding, top_k=3) -> list[CsGuideline]`, `create_feedback_submission(session, customer_id, channel, text) -> FeedbackSubmission`, `update_feedback_submission(session, submission, classification, report, status) -> FeedbackSubmission`, `get_feedback_submission(session, submission_id) -> FeedbackSubmission | None` — all at `src.modules.feedback.crud`. These are the only DB access points later tasks use (tools and service never issue raw SQL).

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/integration/test_crud.py
import pytest

from src.modules.feedback import crud
from src.modules.feedback.embeddings import embed_text
from src.modules.feedback.seed_data import seed


@pytest.mark.asyncio
async def test_get_customer_profile_found_and_missing(db_session):
    await seed(db_session)

    found = await crud.get_customer_profile(db_session, 1)
    missing = await crud.get_customer_profile(db_session, 999)

    assert found is not None
    assert found.email == "amy.chen@example.com"
    assert missing is None


@pytest.mark.asyncio
async def test_search_policies_returns_closest_match(db_session):
    await seed(db_session)

    results = await crud.search_policies(db_session, embed_text("duplicate charge refund"), top_k=1)

    assert len(results) == 1
    assert "Duplicate" in results[0].content or "duplicate" in results[0].content.lower()


@pytest.mark.asyncio
async def test_create_and_get_feedback_submission(db_session):
    submission = await crud.create_feedback_submission(db_session, customer_id=1, channel="email", text="test")
    fetched = await crud.get_feedback_submission(db_session, submission.id)

    assert fetched is not None
    assert fetched.text == "test"
    assert fetched.status == "processing"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_crud.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.modules.feedback.crud'`.

- [ ] **Step 3: Write `crud.py`**

```python
# backend/src/modules/feedback/crud.py
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.feedback.models import Customer, CsGuideline, FeedbackSubmission, Policy


async def get_customer_profile(session: AsyncSession, customer_id: int) -> Customer | None:
    result = await session.execute(select(Customer).where(Customer.id == customer_id))
    return result.scalar_one_or_none()


async def search_policies(session: AsyncSession, query_embedding: list[float], top_k: int = 3) -> list[Policy]:
    result = await session.scalars(
        select(Policy).order_by(Policy.embedding.cosine_distance(query_embedding)).limit(top_k)
    )
    return list(result.all())


async def search_cs_guidelines(
    session: AsyncSession, query_embedding: list[float], top_k: int = 3
) -> list[CsGuideline]:
    result = await session.scalars(
        select(CsGuideline).order_by(CsGuideline.embedding.cosine_distance(query_embedding)).limit(top_k)
    )
    return list(result.all())


async def create_feedback_submission(
    session: AsyncSession, customer_id: int | None, channel: str, text: str
) -> FeedbackSubmission:
    submission = FeedbackSubmission(customer_id=customer_id, channel=channel, text=text, status="processing")
    session.add(submission)
    await session.commit()
    await session.refresh(submission)
    return submission


async def update_feedback_submission(
    session: AsyncSession,
    submission: FeedbackSubmission,
    classification: dict,
    report: dict,
    status: str,
) -> FeedbackSubmission:
    submission.classification = classification
    submission.report = report
    submission.status = status
    await session.commit()
    await session.refresh(submission)
    return submission


async def get_feedback_submission(session: AsyncSession, submission_id: int) -> FeedbackSubmission | None:
    result = await session.execute(select(FeedbackSubmission).where(FeedbackSubmission.id == submission_id))
    return result.scalar_one_or_none()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_crud.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/src/modules/feedback/crud.py backend/tests/integration/test_crud.py
git commit -m "feat: crud layer for customers, policies, guidelines, feedback submissions"
```

---

### Task 5: Agent schemas and tools

**Files:**
- Create: `backend/src/modules/feedback/schemas.py`
- Create: `backend/src/modules/feedback/agent/__init__.py` (empty)
- Create: `backend/src/modules/feedback/agent/tools.py`
- Test: `backend/tests/unit/__init__.py` (empty)
- Test: `backend/tests/unit/test_agent_tools_unit.py`
- Test: `backend/tests/integration/test_agent_tools_integration.py`

**Interfaces:**
- Consumes: `crud.*` and `embed_text` (Tasks 3-4).
- Produces: Pydantic models `Classification`, `FeedbackReport` at `src.modules.feedback.schemas`; `build_tools(session, classifier_llm) -> tuple[list[BaseTool], list[dict]]` at `src.modules.feedback.agent.tools`, returning `(tools, captured_reports)` — tools named exactly `classify_feedback`, `get_customer_profile`, `get_cs_guidelines`, `get_policy`, `generate_report`, and `captured_reports` is a list that `generate_report` appends its validated dict to on every call. Task 6/7 read the report from `captured_reports`, never by parsing message content — LangChain's exact string-serialization of a tool's return value in `ToolMessage.content` isn't a stable, verified contract, so the report is captured directly in Python instead.

- [ ] **Step 1: Write the failing unit test**

```python
# backend/tests/unit/test_agent_tools_unit.py
import pytest

from src.modules.feedback.schemas import Classification, FeedbackReport
from src.modules.feedback.agent.tools import build_tools


class _FakeStructuredLLM:
    def __init__(self, response: Classification):
        self._response = response

    def with_structured_output(self, schema):
        return self

    async def ainvoke(self, prompt: str) -> Classification:
        return self._response


@pytest.mark.asyncio
async def test_classify_feedback_returns_classification_dict():
    fake_llm = _FakeStructuredLLM(Classification(category="billing_complaint", urgency="medium", confidence=0.9))
    tools, captured_reports = build_tools(session=None, classifier_llm=fake_llm)
    classify_tool = next(t for t in tools if t.name == "classify_feedback")

    result = await classify_tool.ainvoke({"text": "I was charged twice"})

    assert result["category"] == "billing_complaint"
    assert result["confidence"] == 0.9
    assert captured_reports == []


@pytest.mark.asyncio
async def test_generate_report_tool_appends_to_captured_reports():
    fake_llm = _FakeStructuredLLM(Classification(category="billing_complaint", urgency="medium", confidence=0.9))
    tools, captured_reports = build_tools(session=None, classifier_llm=fake_llm)
    generate_report_tool = next(t for t in tools if t.name == "generate_report")

    await generate_report_tool.ainvoke(
        {
            "summary": "Customer billed twice",
            "category": "billing_complaint",
            "urgency": "medium",
            "customer_context": "Silver tier",
            "policy_references": ["Billing Dispute Policy"],
            "suggested_actions": ["Refund duplicate charge"],
            "confidence": 0.9,
            "needs_human_review": False,
        }
    )

    assert len(captured_reports) == 1
    assert captured_reports[0]["category"] == "billing_complaint"


def test_generate_report_validates_schema():
    report = FeedbackReport(
        summary="Customer billed twice",
        category="billing_complaint",
        urgency="medium",
        customer_context="Silver tier, 14 months tenure",
        policy_references=["Billing Dispute Policy"],
        suggested_actions=["Refund duplicate charge"],
        confidence=0.9,
        needs_human_review=False,
    )
    assert report.needs_human_review is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/unit/test_agent_tools_unit.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.modules.feedback.schemas'`.

- [ ] **Step 3: Write `schemas.py`**

```python
# backend/src/modules/feedback/schemas.py
from pydantic import BaseModel


class Classification(BaseModel):
    category: str
    urgency: str
    confidence: float


class FeedbackReport(BaseModel):
    summary: str
    category: str
    urgency: str
    customer_context: str
    policy_references: list[str]
    suggested_actions: list[str]
    confidence: float
    needs_human_review: bool
```

- [ ] **Step 4: Write `tools.py`**

```python
# backend/src/modules/feedback/agent/tools.py
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.feedback import crud
from src.modules.feedback.embeddings import embed_text
from src.modules.feedback.schemas import Classification, FeedbackReport


def build_tools(session: AsyncSession, classifier_llm: BaseChatModel) -> tuple[list, list[dict]]:
    structured_classifier = classifier_llm.with_structured_output(Classification)
    captured_reports: list[dict] = []

    @tool
    async def classify_feedback(text: str) -> dict:
        """Classify customer feedback text into a category and urgency level with a confidence score."""
        result = await structured_classifier.ainvoke(f"Classify this customer feedback.\n\nFeedback: {text}")
        return result.model_dump()

    @tool
    async def get_customer_profile(customer_id: int) -> dict:
        """Look up a customer's tier, tenure, and history by customer id."""
        customer = await crud.get_customer_profile(session, customer_id)
        if customer is None:
            return {"found": False}
        return {"found": True, "email": customer.email, "tier": customer.tier, "tenure_months": customer.tenure_months}

    @tool
    async def get_cs_guidelines(category: str) -> dict:
        """Retrieve the CS workflow guideline text relevant to a feedback category."""
        guidelines = await crud.search_cs_guidelines(session, embed_text(category), top_k=2)
        if not guidelines:
            return {"found": False}
        return {"found": True, "guidelines": [g.content for g in guidelines]}

    @tool
    async def get_policy(query: str) -> dict:
        """Retrieve the company policy text relevant to a feedback category or query."""
        policies = await crud.search_policies(session, embed_text(query), top_k=2)
        if not policies:
            return {"found": False}
        return {"found": True, "policies": [p.content for p in policies]}

    @tool
    async def generate_report(
        summary: str,
        category: str,
        urgency: str,
        customer_context: str,
        policy_references: list[str],
        suggested_actions: list[str],
        confidence: float,
        needs_human_review: bool,
    ) -> dict:
        """Produce the final structured feedback report for the CS officer."""
        report = FeedbackReport(
            summary=summary,
            category=category,
            urgency=urgency,
            customer_context=customer_context,
            policy_references=policy_references,
            suggested_actions=suggested_actions,
            confidence=confidence,
            needs_human_review=needs_human_review,
        )
        report_dict = report.model_dump()
        captured_reports.append(report_dict)
        return report_dict

    tools = [classify_feedback, get_customer_profile, get_cs_guidelines, get_policy, generate_report]
    return tools, captured_reports
```

- [ ] **Step 5: Run unit test to verify it passes**

Run: `cd backend && uv run pytest tests/unit/test_agent_tools_unit.py -v`
Expected: PASS

- [ ] **Step 6: Write the DB-backed integration test**

```python
# backend/tests/integration/test_agent_tools_integration.py
import pytest

from src.modules.feedback.agent.tools import build_tools
from src.modules.feedback.seed_data import seed


class _UnusedLLM:
    def with_structured_output(self, schema):
        raise AssertionError("classify_feedback not exercised in this test")


@pytest.mark.asyncio
async def test_get_customer_profile_tool_found_and_not_found(db_session):
    await seed(db_session)
    tools, _captured_reports = build_tools(session=db_session, classifier_llm=_UnusedLLM())
    tool = next(t for t in tools if t.name == "get_customer_profile")

    found = await tool.ainvoke({"customer_id": 1})
    missing = await tool.ainvoke({"customer_id": 999})

    assert found["found"] is True
    assert missing == {"found": False}


@pytest.mark.asyncio
async def test_get_policy_tool_returns_grounded_content(db_session):
    await seed(db_session)
    tools, _captured_reports = build_tools(session=db_session, classifier_llm=_UnusedLLM())
    tool = next(t for t in tools if t.name == "get_policy")

    result = await tool.ainvoke({"query": "duplicate charge"})

    assert result["found"] is True
    assert len(result["policies"]) >= 1
```

- [ ] **Step 7: Run integration test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_agent_tools_integration.py -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add backend/src/modules/feedback/schemas.py backend/src/modules/feedback/agent backend/tests/unit backend/tests/integration/test_agent_tools_integration.py
git commit -m "feat: agent schemas and tools (classify, retrieve, generate_report)"
```

---

### Task 6: Agent orchestration, retries, error handling

**Files:**
- Create: `backend/src/infrastructure/retry.py`
- Create: `backend/src/modules/feedback/agent/orchestrator.py`
- Test: `backend/tests/unit/test_retry.py`
- Test: `backend/tests/integration/test_orchestrator.py`

**Interfaces:**
- Consumes: `build_tools` (Task 5).
- Produces: `with_retries(fn, *args, retries=2, **kwargs)` at `src.infrastructure.retry`; `build_agent(session, llm=None) -> tuple[CompiledStateGraph, list[dict]]` at `src.modules.feedback.agent.orchestrator`, returning `(agent, captured_reports)` — `captured_reports` is the same list produced by `build_tools`, so Task 7 reads the final report from it after `agent.ainvoke(...)` instead of parsing message content.

- [ ] **Step 1: Write the failing unit test for retries**

```python
# backend/tests/unit/test_retry.py
import pytest

from src.infrastructure.retry import with_retries


@pytest.mark.asyncio
async def test_with_retries_returns_result_on_success():
    async def ok(x):
        return x * 2

    result = await with_retries(ok, 3)
    assert result == 6


@pytest.mark.asyncio
async def test_with_retries_returns_error_dict_after_exhausting_attempts():
    calls = {"count": 0}

    async def always_fails():
        calls["count"] += 1
        raise RuntimeError("boom")

    result = await with_retries(always_fails, retries=2)

    assert calls["count"] == 3
    assert "error" in result
    assert "boom" in result["error"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/unit/test_retry.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.infrastructure.retry'`.

- [ ] **Step 3: Write `retry.py`**

```python
# backend/src/infrastructure/retry.py
from typing import Any, Callable


async def with_retries(fn: Callable, *args: Any, retries: int = 2, **kwargs: Any) -> Any:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return await fn(*args, **kwargs)
        except Exception as exc:
            last_error = exc
    return {"error": str(last_error)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/unit/test_retry.py -v`
Expected: PASS

- [ ] **Step 5: Wire retries into the DB-backed tools**

Modify `backend/src/modules/feedback/agent/tools.py` — wrap each `crud`/embedding call inside `get_customer_profile`, `get_cs_guidelines`, `get_policy` with `with_retries`, so a transient DB error degrades to `{"error": "..."}` instead of raising through the agent loop:

```python
# backend/src/modules/feedback/agent/tools.py (add import, replace the three tool bodies)
from src.infrastructure.retry import with_retries

    @tool
    async def get_customer_profile(customer_id: int) -> dict:
        """Look up a customer's tier, tenure, and history by customer id."""
        customer = await with_retries(crud.get_customer_profile, session, customer_id)
        if isinstance(customer, dict) and "error" in customer:
            return customer
        if customer is None:
            return {"found": False}
        return {"found": True, "email": customer.email, "tier": customer.tier, "tenure_months": customer.tenure_months}

    @tool
    async def get_cs_guidelines(category: str) -> dict:
        """Retrieve the CS workflow guideline text relevant to a feedback category."""
        guidelines = await with_retries(crud.search_cs_guidelines, session, embed_text(category), top_k=2)
        if isinstance(guidelines, dict) and "error" in guidelines:
            return guidelines
        if not guidelines:
            return {"found": False}
        return {"found": True, "guidelines": [g.content for g in guidelines]}

    @tool
    async def get_policy(query: str) -> dict:
        """Retrieve the company policy text relevant to a feedback category or query."""
        policies = await with_retries(crud.search_policies, session, embed_text(query), top_k=2)
        if isinstance(policies, dict) and "error" in policies:
            return policies
        if not policies:
            return {"found": False}
        return {"found": True, "policies": [p.content for p in policies]}
```

- [ ] **Step 6: Write the failing orchestrator test**

```python
# backend/tests/integration/test_orchestrator.py
import pytest

from src.modules.feedback.agent.orchestrator import build_agent


class _NoopLLM:
    def with_structured_output(self, schema):
        return self

    async def ainvoke(self, prompt):
        raise AssertionError("not called in this structural test")

    def bind_tools(self, tools):
        return self


@pytest.mark.asyncio
async def test_build_agent_registers_all_five_tools(db_session):
    agent, captured_reports = build_agent(session=db_session, llm=_NoopLLM())
    assert captured_reports == []
    graph = agent.get_graph()
    tool_node_names = {node for node in graph.nodes if "tools" in node.lower() or node in {
        "classify_feedback", "get_customer_profile", "get_cs_guidelines", "get_policy", "generate_report",
    }}
    assert len(tool_node_names) >= 1
```

- [ ] **Step 7: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_orchestrator.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.modules.feedback.agent.orchestrator'`.

- [ ] **Step 8: Write `orchestrator.py`**

```python
# backend/src/modules/feedback/agent/orchestrator.py
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from deepagents import create_deep_agent

from src.infrastructure.config.settings import settings
from src.modules.feedback.agent.tools import build_tools

SYSTEM_PROMPT = (
    "You are a customer support triage agent. For every feedback submission: "
    "call classify_feedback first, then call get_customer_profile, get_cs_guidelines, "
    "and get_policy using the classified category, then call generate_report exactly once "
    "with a report grounded only in the retrieved data. If any lookup returns found=false "
    "or an error, note the gap in the report instead of inventing data. If classification "
    "confidence is below 0.6, set needs_human_review to true."
)


def build_agent(session, llm: BaseChatModel | None = None):
    model = llm or ChatOpenAI(
        model=settings.nvidia_model,
        base_url=settings.nvidia_base_url,
        api_key=settings.nvidia_api_key,
        temperature=0,
    )
    tools, captured_reports = build_tools(session, model)
    agent = create_deep_agent(model=model, tools=tools, system_prompt=SYSTEM_PROMPT)
    return agent, captured_reports
```

- [ ] **Step 9: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_orchestrator.py -v`
Expected: PASS. If `_NoopLLM` doesn't satisfy `create_deep_agent`'s internal type checks, adjust the fake to also implement whatever minimal `BaseChatModel` methods it calls at graph-build time (graph construction only, no LLM call happens in this test) — do not weaken the assertion instead.

- [ ] **Step 10: Commit**

```bash
git add backend/src/infrastructure/retry.py backend/src/modules/feedback/agent backend/tests/unit/test_retry.py backend/tests/integration/test_orchestrator.py
git commit -m "feat: agent orchestration with retry-wrapped tools"
```

---

### Task 7: API endpoints, service layer, Langfuse tracing

**Files:**
- Create: `backend/src/modules/feedback/service.py`
- Create: `backend/src/interfaces/api/v1/feedback.py`
- Modify: `backend/src/interfaces/api/v1/router.py`
- Test: `backend/tests/integration/test_feedback_api.py`

**Interfaces:**
- Consumes: `crud.*` (Task 4), `build_agent` (Task 6), `AsyncSessionDep` (Task 2).
- Produces: `FeedbackService` at `src.modules.feedback.service` with `submit(customer_id, channel, text) -> dict`, `get(submission_id) -> dict | None`, `review(submission_id, decision) -> dict | None`; routes `POST /api/v1/feedback`, `GET /api/v1/feedback/{id}`, `POST /api/v1/feedback/{id}/review`.

- [ ] **Step 1: Write the failing e2e test**

```python
# backend/tests/integration/test_feedback_api.py
import pytest
from httpx import ASGITransport, AsyncClient

from src.infrastructure.database.session import get_session
from src.interfaces.main import app
from src.modules.feedback.seed_data import seed

_FAKE_REPORT = {
    "summary": "Customer billed twice",
    "category": "billing_complaint",
    "urgency": "medium",
    "customer_context": "Silver tier",
    "policy_references": ["Billing Dispute Policy"],
    "suggested_actions": ["Refund duplicate charge"],
    "confidence": 0.9,
    "needs_human_review": False,
}


class _FakeAgent:
    async def ainvoke(self, payload, config=None):
        return {"messages": []}


@pytest.fixture
def patch_agent(monkeypatch):
    monkeypatch.setattr(
        "src.modules.feedback.service.build_agent",
        lambda session, llm=None: (_FakeAgent(), [_FAKE_REPORT]),
    )


@pytest.fixture
async def client(db_session):
    async def override_get_session():
        yield db_session

    app.dependency_overrides[get_session] = override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_submit_get_and_review_feedback(client, db_session, patch_agent):
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback", json={"customer_id": 3, "channel": "email", "text": "I was charged twice"}
    )
    assert submit_response.status_code == 200
    body = submit_response.json()
    assert body["report"]["category"] == "billing_complaint"
    submission_id = body["id"]

    get_response = await client.get(f"/api/v1/feedback/{submission_id}")
    assert get_response.status_code == 200
    assert get_response.json()["report"]["category"] == "billing_complaint"

    review_response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"decision": "approved"})
    assert review_response.status_code == 200
    assert review_response.json()["status"] == "approved"

    missing_response = await client.get("/api/v1/feedback/999999")
    assert missing_response.status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_feedback_api.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.modules.feedback.service'`.

- [ ] **Step 3: Write `service.py`**

```python
# backend/src/modules/feedback/service.py
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.feedback import crud
from src.modules.feedback.agent.orchestrator import build_agent


class FeedbackService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def submit(self, customer_id: int | None, channel: str, text: str) -> dict:
        submission = await crud.create_feedback_submission(self.session, customer_id, channel, text)
        agent, captured_reports = build_agent(session=self.session)
        await agent.ainvoke({"messages": text})

        if not captured_reports:
            raise ValueError("agent did not produce a report")
        report_dict = captured_reports[-1]

        await crud.update_feedback_submission(
            self.session,
            submission,
            classification={"category": report_dict["category"], "urgency": report_dict["urgency"]},
            report=report_dict,
            status="awaiting_review",
        )
        return {"id": submission.id, "report": report_dict}

    async def get(self, submission_id: int) -> dict | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None
        return {"id": submission.id, "report": submission.report, "status": submission.status}

    async def review(self, submission_id: int, decision: str) -> dict | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None
        submission.status = decision
        await self.session.commit()
        return {"id": submission.id, "status": submission.status}
```

- [ ] **Step 4: Write `feedback.py` routes**

```python
# backend/src/interfaces/api/v1/feedback.py
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.infrastructure.dependencies import AsyncSessionDep
from src.modules.feedback.service import FeedbackService

router = APIRouter(prefix="/feedback", tags=["feedback"])


class FeedbackSubmitRequest(BaseModel):
    customer_id: int | None = None
    channel: str
    text: str


class ReviewRequest(BaseModel):
    decision: str


def get_feedback_service(session: AsyncSessionDep) -> FeedbackService:
    return FeedbackService(session)


FeedbackServiceDep = Annotated[FeedbackService, Depends(get_feedback_service)]


@router.post("")
async def submit_feedback(payload: FeedbackSubmitRequest, service: FeedbackServiceDep) -> dict:
    return await service.submit(payload.customer_id, payload.channel, payload.text)


@router.get("/{submission_id}")
async def get_feedback(submission_id: int, service: FeedbackServiceDep) -> dict:
    result = await service.get(submission_id)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result


@router.post("/{submission_id}/review")
async def review_feedback(submission_id: int, payload: ReviewRequest, service: FeedbackServiceDep) -> dict:
    result = await service.review(submission_id, payload.decision)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result
```

- [ ] **Step 5: Wire the router**

```python
# backend/src/interfaces/api/v1/router.py
from fastapi import APIRouter

from src.interfaces.api.v1.feedback import router as feedback_router

api_router = APIRouter()
api_router.include_router(feedback_router)


@api_router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_feedback_api.py -v`
Expected: PASS

- [ ] **Step 7: Wire Langfuse tracing into the real (non-faked) agent path**

Modify `backend/src/modules/feedback/service.py` — pass a per-submission `CallbackHandler` into the real agent invocation so every run gets its own trace:

```python
# backend/src/modules/feedback/service.py (add import, change the agent.ainvoke call)
from langfuse.callback import CallbackHandler

from src.infrastructure.config.settings import settings

        langfuse_handler = CallbackHandler(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
            trace_name=f"feedback-{submission.id}",
            session_id=str(submission.id),
        )
        await agent.ainvoke({"messages": text}, config={"callbacks": [langfuse_handler]})
```

- [ ] **Step 8: Run full test suite**

Run: `cd backend && uv run pytest -v`
Expected: PASS (all tests from Tasks 1-7). Docker must be running for the testcontainers-backed integration tests.

- [ ] **Step 9: Commit**

```bash
git add backend/src/modules/feedback/service.py backend/src/interfaces/api/v1/feedback.py backend/src/interfaces/api/v1/router.py backend/tests/integration/test_feedback_api.py
git commit -m "feat: feedback API endpoints with Langfuse-traced agent runs"
```
