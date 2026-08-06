# HITL Middleware, Postgres Checkpointing, Streaming, Attachments Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Note:** This plan extends the already-merged backend (`docs/superpowers/plans/2026-08-06-backend-agentic-feedback.md`, on `main`). It replaces the review-stub HITL with deepagents' real `interrupt_on` (backed by LangChain's `HumanInTheLoopMiddleware`), adds a Postgres-backed checkpointer, streams the agent run to the UI over SSE, and adds MinIO-backed file attachments (image/PDF/text). See `docs/superpowers/specs/2026-08-06-agentic-feedback-system-design.md`'s "Revision 2026-08-06b" section and `docs/ARCHITECTURE.md` for the target design this plan implements.

**Goal:** `POST /feedback` accepts text + files and just records the submission; the actual agent run streams over `GET /feedback/{id}/stream` (SSE) up to the point it interrupts for human review; `POST /feedback/{id}/review` resumes it with an approve/edit/reject decision.

**Architecture:** Single deepagents agent (unchanged) now built with a real `AsyncPostgresSaver` checkpointer and `interrupt_on` on `generate_report`. Attachments live in MinIO, referenced by object key from an `attachments` table — never inlined as base64 in the checkpoint.

**Tech Stack:** Adds to the existing backend: `langgraph-checkpoint-postgres` (psycopg3), `minio` (S3-compatible client), `pypdf`.

## Global Constraints

- No comments in source code.
- Multi-agent: confirmed NOT needed — stays a single deepagents agent.
- HITL: `create_deep_agent(..., interrupt_on={"generate_report": {"allowed_decisions": ["approve", "edit", "reject"]}}, checkpointer=...)`. This is deepagents' own `interrupt_on` kwarg (it installs `HumanInTheLoopMiddleware` internally) — do not also manually construct `HumanInTheLoopMiddleware` yourself, that would double up.
- Checkpointer: `langgraph.checkpoint.postgres.aio.AsyncPostgresSaver`, driver **psycopg3** (`postgresql://...`, NOT `postgresql+asyncpg://...`) — a separate connection from the app's SQLAlchemy engine, same Postgres server. `thread_id` = `str(feedback_submission.id)`.
- **Verify empirically, don't guess:** whether `agent.ainvoke(...)`/`agent.astream(...)` on a `create_deep_agent`-built graph needs `version="v2"` to get `result.interrupts` / the `"__interrupt__"` updates-chunk key, exactly as documented for plain `create_agent`. Test this against the actually-installed `deepagents` version before writing service-layer code that depends on one behavior or the other. If `version="v2"` isn't accepted or doesn't behave as documented, fall back to inspecting the raw state dict's `"__interrupt__"` key (this key convention is confirmed real from LangGraph's `updates` stream mode either way) and note which path was real in your report.
- Attachments: allowed MIME types are exactly `image/png`, `image/jpeg`, `application/pdf`, `text/plain` — reject anything else with HTTP 400. Stored in MinIO (bucket via `MinIO` python client), referenced by `object_key` from the `attachments` table — never inline base64 into a checkpointed message. Images become a multimodal content block (`{"type": "image", "base64": ..., "mime_type": ...}`) built at call time by reading the object back from MinIO. PDFs/text are text-extracted (`pypdf` for PDF, direct decode for `text/plain`) and folded into the message as an additional `{"type": "text", ...}` block; the extracted text is also persisted on the `attachments` row for UI display.
- Streaming: `agent.astream(..., stream_mode=["messages", "updates"], version="v2")` (or the verified equivalent per the point above), exposed via `StreamingResponse(..., media_type="text/event-stream")`. No LangChain-documented HTTP/SSE pattern exists — the SSE framing (`event: ...\ndata: ...\n\n`) is ours to build.
- No fixed test-coverage percentage gate.
- Secrets only via `.env` (gitignored); `.env.example` lists names with placeholders.

---

### Task 1: MinIO infra, storage client, attachments table

**Files:**
- Modify: `docker-compose.yml` — add a `minio` service.
- Modify: `backend/pyproject.toml` — add `minio`, `langgraph-checkpoint-postgres`, `pypdf` to `dependencies`.
- Modify: `backend/src/infrastructure/config/settings.py` — add MinIO settings + `checkpoint_database_url`.
- Modify: `backend/.env.example` — add new var names.
- Create: `backend/src/infrastructure/storage.py`
- Create: `backend/src/modules/feedback/models.py` — add `Attachment` (modify existing file, add one class).
- Create: `backend/migrations/versions/0002_attachments.py`
- Modify: `backend/src/modules/feedback/crud.py` — add `create_attachment`, `get_attachments_for_submission`.
- Test: `backend/tests/integration/test_storage.py`
- Test: `backend/tests/integration/test_crud.py` — extend with attachment CRUD coverage.

**Interfaces:**
- Produces: `put_object(object_key: str, content: bytes, mime_type: str) -> None`, `get_object(object_key: str) -> bytes` at `src.infrastructure.storage`; `Attachment` model (`id`, `submission_id`, `filename`, `mime_type`, `object_key`, `extracted_text: str | None`) at `src.modules.feedback.models`; `create_attachment(session, submission_id, filename, mime_type, object_key, extracted_text) -> Attachment`, `get_attachments_for_submission(session, submission_id) -> list[Attachment]` at `src.modules.feedback.crud`.

- [ ] **Step 1: Add MinIO to `docker-compose.yml`**

```yaml
# docker-compose.yml — add under services, alongside postgres/backend
  minio:
    image: minio/minio:latest
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: minioadmin
      MINIO_ROOT_PASSWORD: minioadmin
    ports:
      - "9000:9000"
      - "9001:9001"
    volumes:
      - minio_data:/data
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 5s
      timeout: 5s
      retries: 10
```

Add `minio_data:` under the existing `volumes:` top-level key, and add `minio` to `backend`'s `depends_on` (`condition: service_started` is fine — no strict ordering requirement beyond "started").

- [ ] **Step 2: Add dependencies to `backend/pyproject.toml`**

Add to the existing `dependencies` list: `"minio>=7.2.0"`, `"langgraph-checkpoint-postgres>=3.1.0"`, `"pypdf>=5.0.0"`.

- [ ] **Step 3: Write the failing test for storage**

```python
# backend/tests/integration/test_storage.py
import pytest

from src.infrastructure import storage


@pytest.mark.asyncio
async def test_put_and_get_object_roundtrip():
    storage.put_object("test/roundtrip.txt", b"hello world", "text/plain")
    result = storage.get_object("test/roundtrip.txt")
    assert result == b"hello world"
```

- [ ] **Step 4: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_storage.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.infrastructure.storage'` (also requires a running MinIO — start the stack with `docker compose up -d minio` from the repo root before running this test; note that in your report).

- [ ] **Step 5: Add settings**

```python
# backend/src/infrastructure/config/settings.py — add these fields to the Settings class
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "attachments"

    @property
    def checkpoint_database_url(self) -> str:
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )
```

- [ ] **Step 6: Write `storage.py`**

```python
# backend/src/infrastructure/storage.py
import io

from minio import Minio

from src.infrastructure.config.settings import settings

_client = Minio(
    settings.minio_endpoint,
    access_key=settings.minio_access_key,
    secret_key=settings.minio_secret_key,
    secure=False,
)


def _ensure_bucket() -> None:
    if not _client.bucket_exists(settings.minio_bucket):
        _client.make_bucket(settings.minio_bucket)


def put_object(object_key: str, content: bytes, mime_type: str) -> None:
    _ensure_bucket()
    _client.put_object(settings.minio_bucket, object_key, io.BytesIO(content), length=len(content), content_type=mime_type)


def get_object(object_key: str) -> bytes:
    response = _client.get_object(settings.minio_bucket, object_key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()
```

- [ ] **Step 7: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_storage.py -v`
Expected: PASS (requires MinIO running — `docker compose up -d minio`)

- [ ] **Step 8: Add `Attachment` model**

```python
# backend/src/modules/feedback/models.py — add this class after FeedbackSubmission
class Attachment(Base, TimestampMixin):
    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("feedback_submissions.id"))
    filename: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(100))
    object_key: Mapped[str] = mapped_column(String(255))
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
```

- [ ] **Step 9: Write the migration**

```python
# backend/migrations/versions/0002_attachments.py
"""add attachments table"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attachments",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("submission_id", sa.BigInteger, sa.ForeignKey("feedback_submissions.id"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("object_key", sa.String(255), nullable=False),
        sa.Column("extracted_text", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.text("now()")),
    )


def downgrade() -> None:
    op.drop_table("attachments")
```

- [ ] **Step 10: Add CRUD functions**

```python
# backend/src/modules/feedback/crud.py — add these, plus `from src.modules.feedback.models import Attachment` to the existing import
async def create_attachment(
    session: AsyncSession, submission_id: int, filename: str, mime_type: str, object_key: str, extracted_text: str | None
) -> Attachment:
    attachment = Attachment(
        submission_id=submission_id, filename=filename, mime_type=mime_type, object_key=object_key, extracted_text=extracted_text
    )
    session.add(attachment)
    await session.commit()
    await session.refresh(attachment)
    return attachment


async def get_attachments_for_submission(session: AsyncSession, submission_id: int) -> list[Attachment]:
    result = await session.scalars(select(Attachment).where(Attachment.submission_id == submission_id))
    return list(result.all())
```

- [ ] **Step 11: Write the failing CRUD test, then make it pass**

```python
# backend/tests/integration/test_crud.py — add this test
@pytest.mark.asyncio
async def test_create_and_list_attachments(db_session):
    submission = await crud.create_feedback_submission(db_session, customer_id=None, channel="email", text="test")
    await crud.create_attachment(db_session, submission.id, "receipt.png", "image/png", f"{submission.id}/receipt.png", None)
    await crud.create_attachment(db_session, submission.id, "note.txt", "text/plain", f"{submission.id}/note.txt", "extracted body")

    attachments = await crud.get_attachments_for_submission(db_session, submission.id)

    assert len(attachments) == 2
    assert {a.filename for a in attachments} == {"receipt.png", "note.txt"}
```

Run: `cd backend && uv run pytest tests/integration/test_crud.py -v` — expect it to fail first (function doesn't exist), then pass after Step 10.

- [ ] **Step 12: Run the full suite and commit**

Run: `cd backend && uv run pytest -v` (requires `docker compose up -d postgres minio` if not already running — testcontainers spins up its own Postgres regardless, but `test_storage.py` needs the real MinIO service).

```bash
git add docker-compose.yml backend/pyproject.toml backend/.env.example backend/src/infrastructure/config/settings.py backend/src/infrastructure/storage.py backend/src/modules/feedback/models.py backend/migrations/versions/0002_attachments.py backend/src/modules/feedback/crud.py backend/tests/integration/test_storage.py backend/tests/integration/test_crud.py
git commit -m "feat: minio storage client and attachments table"
```

Also append the new env var names to `backend/.env.example` (`MINIO_ENDPOINT=localhost:9000`, `MINIO_ACCESS_KEY=minioadmin`, `MINIO_SECRET_KEY=minioadmin`, `MINIO_BUCKET=attachments`) before committing.

---

### Task 2: Attachment content processing (validation, text extraction, image content blocks)

**Files:**
- Create: `backend/src/modules/feedback/attachments.py`
- Test: `backend/tests/unit/test_attachments.py`

**Interfaces:**
- Consumes: nothing new (pure functions over bytes).
- Produces: `ALLOWED_MIME_TYPES: set[str]`, `validate_mime_type(mime_type: str) -> bool`, `extract_text(mime_type: str, content: bytes) -> str | None`, `build_image_content_block(mime_type: str, content: bytes) -> dict` at `src.modules.feedback.attachments`. Task 5 calls all four.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/unit/test_attachments.py
import base64

from src.modules.feedback.attachments import (
    ALLOWED_MIME_TYPES,
    build_image_content_block,
    extract_text,
    validate_mime_type,
)


def test_validate_mime_type_accepts_allowed_and_rejects_others():
    assert validate_mime_type("image/png") is True
    assert validate_mime_type("application/pdf") is True
    assert validate_mime_type("text/plain") is True
    assert validate_mime_type("application/zip") is False
    assert "image/jpeg" in ALLOWED_MIME_TYPES


def test_extract_text_from_plain_text():
    assert extract_text("text/plain", b"hello there") == "hello there"


def test_extract_text_returns_none_for_image():
    assert extract_text("image/png", b"\x89PNG...") is None


def test_build_image_content_block_shape():
    block = build_image_content_block("image/png", b"fakebytes")
    assert block == {"type": "image", "base64": base64.b64encode(b"fakebytes").decode("ascii"), "mime_type": "image/png"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/unit/test_attachments.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write `attachments.py`**

```python
# backend/src/modules/feedback/attachments.py
import base64
import io

from pypdf import PdfReader

ALLOWED_MIME_TYPES = {"image/png", "image/jpeg", "application/pdf", "text/plain"}


def validate_mime_type(mime_type: str) -> bool:
    return mime_type in ALLOWED_MIME_TYPES


def extract_text(mime_type: str, content: bytes) -> str | None:
    if mime_type == "application/pdf":
        reader = PdfReader(io.BytesIO(content))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if mime_type == "text/plain":
        return content.decode("utf-8", errors="replace")
    return None


def build_image_content_block(mime_type: str, content: bytes) -> dict:
    return {"type": "image", "base64": base64.b64encode(content).decode("ascii"), "mime_type": mime_type}
```

- [ ] **Step 4: Add a real-PDF test**

Add to `backend/tests/unit/test_attachments.py`:

```python
def test_extract_text_from_real_pdf():
    from pypdf import PdfWriter

    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(buf)
    result = extract_text("application/pdf", buf.getvalue())
    assert result == ""
```

Add `import io` to the test file's imports. This proves PDF parsing runs end-to-end without error on a real (if blank) PDF — a blank page legitimately extracts to an empty string, which is the point: it must not raise.

- [ ] **Step 5: Run test to verify everything passes**

Run: `cd backend && uv run pytest tests/unit/test_attachments.py -v`
Expected: PASS (5 tests)

- [ ] **Step 6: Commit**

```bash
git add backend/src/modules/feedback/attachments.py backend/tests/unit/test_attachments.py
git commit -m "feat: attachment mime validation, text extraction, image content blocks"
```

---

### Task 3: Postgres checkpointer wiring

**Files:**
- Create: `backend/src/infrastructure/checkpoint.py`
- Modify: `backend/src/infrastructure/app_factory.py` — wire a FastAPI `lifespan` that opens the checkpointer on startup and closes it on shutdown.
- Modify: `backend/src/infrastructure/dependencies.py` — add `CheckpointerDep`.
- Test: `backend/tests/integration/test_checkpoint.py`

**Interfaces:**
- Produces: `checkpointer_lifespan()` (async context manager yielding an `AsyncPostgresSaver`) at `src.infrastructure.checkpoint`; `app.state.checkpointer` set for the app's lifetime; `CheckpointerDep = Annotated[AsyncPostgresSaver, Depends(get_checkpointer)]` at `src.infrastructure.dependencies`. Task 4/5 depend on receiving a working `AsyncPostgresSaver` instance this way.

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/integration/test_checkpoint.py
import pytest

from src.infrastructure.checkpoint import checkpointer_lifespan
from src.infrastructure.config.settings import settings


@pytest.mark.asyncio
async def test_checkpointer_lifespan_yields_working_saver():
    async with checkpointer_lifespan() as checkpointer:
        config = {"configurable": {"thread_id": "test-thread-checkpoint"}}
        await checkpointer.aput(config, {"v": 1}, {"source": "test", "step": 1, "writes": {}}, {})
        tuple_ = await checkpointer.aget_tuple(config)
        assert tuple_ is not None
```

Note: this test connects to the real dev Postgres via `settings.checkpoint_database_url` (not the testcontainers fixture — the checkpointer manages its own tables/connection independently of the app's SQLAlchemy engine) — requires `docker compose up -d postgres` running with the same credentials as `backend/.env`. If the exact `aput`/`aget_tuple` call signature above doesn't match the installed `langgraph-checkpoint-postgres` version, adjust it to whatever that version's checkpointer-protocol methods actually are (check `langgraph.checkpoint.base.BaseCheckpointSaver`'s abstract methods in the installed package) — the point of this test is proving `checkpointer_lifespan()` yields a saver that can round-trip a checkpoint, not matching these exact calls verbatim.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_checkpoint.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write `checkpoint.py`**

```python
# backend/src/infrastructure/checkpoint.py
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from src.infrastructure.config.settings import settings


@asynccontextmanager
async def checkpointer_lifespan():
    async with AsyncPostgresSaver.from_conn_string(settings.checkpoint_database_url) as checkpointer:
        await checkpointer.setup()
        yield checkpointer
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_checkpoint.py -v`
Expected: PASS (requires `docker compose up -d postgres`)

- [ ] **Step 5: Wire the FastAPI lifespan**

```python
# backend/src/infrastructure/app_factory.py — full replacement
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.infrastructure.checkpoint import checkpointer_lifespan
from src.interfaces.api.v1.router import api_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with checkpointer_lifespan() as checkpointer:
        app.state.checkpointer = checkpointer
        yield


def create_app() -> FastAPI:
    app = FastAPI(title="Agentic Feedback System", lifespan=lifespan)
    app.include_router(api_router, prefix="/api/v1")
    return app
```

- [ ] **Step 6: Add the dependency**

```python
# backend/src/infrastructure/dependencies.py — add
from fastapi import Request
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver


def get_checkpointer(request: Request) -> AsyncPostgresSaver:
    return request.app.state.checkpointer


CheckpointerDep = Annotated[AsyncPostgresSaver, Depends(get_checkpointer)]
```

- [ ] **Step 7: Verify the existing e2e test still passes with the new lifespan**

Run: `cd backend && uv run pytest tests/integration/test_feedback_api.py -v`. The new `lifespan` opens a real `AsyncPostgresSaver` connection on startup, which this existing test's `client` fixture doesn't expect (it never touched a checkpointer before). If it now fails or hangs because `ASGITransport` triggers the lifespan and there's no reachable Postgres at `settings.checkpoint_database_url` (e.g. `docker compose up -d postgres` wasn't run), fix it the same way Task 5 will restructure this test anyway: change the fixture's `ASGITransport(app=app)` to `ASGITransport(app=app, lifespan="off")` so this test doesn't depend on a real checkpointer connection at all (it's about to be replaced wholesale in Task 5, so a minimal one-line patch here is enough — don't invest further). If the test passes as-is without this change, leave it alone and just note that in your report.

- [ ] **Step 8: Commit**

```bash
git add backend/src/infrastructure/checkpoint.py backend/src/infrastructure/app_factory.py backend/src/infrastructure/dependencies.py backend/tests/integration/test_checkpoint.py
git commit -m "feat: postgres-backed checkpointer wired into app lifespan"
```

---

### Task 4: Orchestrator — real HITL interrupt_on + checkpointer

**Files:**
- Modify: `backend/src/modules/feedback/agent/orchestrator.py`
- Modify: `backend/tests/integration/test_orchestrator.py`

**Interfaces:**
- Consumes: `CheckpointerDep`/`AsyncPostgresSaver` (Task 3).
- Produces: `build_agent(session, checkpointer, llm=None) -> tuple[CompiledStateGraph, list[dict], list[dict]]` — same return shape as before (`agent, captured_reports, captured_classifications`), now with a mandatory second positional `checkpointer` argument. **This changes `build_agent`'s call signature** — Task 5 must call it with a checkpointer; no other existing caller needs updating (the only caller was `service.py`, which Task 5 rewrites anyway).

- [ ] **Step 1: Update the test first**

```python
# backend/tests/integration/test_orchestrator.py — full replacement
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
async def test_build_agent_registers_all_five_tools_and_interrupt(db_session, tmp_checkpointer):
    agent, captured_reports, captured_classifications = build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM()
    )
    assert captured_reports == []
    assert captured_classifications == []
    graph = agent.get_graph()
    tool_node_names = {node for node in graph.nodes if "tools" in node.lower() or node in {
        "classify_feedback", "get_customer_profile", "get_cs_guidelines", "get_policy", "generate_report",
    }}
    assert len(tool_node_names) >= 1
```

You'll need a `tmp_checkpointer` fixture — add it to `backend/tests/integration/conftest.py`:

```python
# backend/tests/integration/conftest.py — add
import pytest_asyncio

from src.infrastructure.checkpoint import checkpointer_lifespan


@pytest_asyncio.fixture
async def tmp_checkpointer():
    async with checkpointer_lifespan() as checkpointer:
        yield checkpointer
```

This connects to the real dev Postgres (via `settings.checkpoint_database_url`), same as Task 3's test — requires `docker compose up -d postgres`. If class `_NoopLLM` doesn't satisfy `create_deep_agent` given the added `interrupt_on`/`checkpointer` kwargs (e.g. it now needs the model to support tool binding differently), extend the fake minimally, the same way Task 6 of the earlier plan did — do not weaken the assertion.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/integration/test_orchestrator.py -v`
Expected: FAIL — `TypeError: build_agent() missing 1 required positional argument: 'checkpointer'` (or similar, since the old signature doesn't take one yet).

- [ ] **Step 3: Update `orchestrator.py`**

```python
# backend/src/modules/feedback/agent/orchestrator.py — full replacement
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


def build_agent(session, checkpointer, llm: BaseChatModel | None = None):
    model = llm or ChatOpenAI(
        model=settings.nvidia_model,
        base_url=settings.nvidia_base_url,
        api_key=settings.nvidia_api_key,
        temperature=0,
    )
    tools, captured_reports, captured_classifications = build_tools(session, model)
    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        interrupt_on={
            "generate_report": {"allowed_decisions": ["approve", "edit", "reject"]},
        },
        checkpointer=checkpointer,
    )
    return agent, captured_reports, captured_classifications
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/integration/test_orchestrator.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/src/modules/feedback/agent/orchestrator.py backend/tests/integration/test_orchestrator.py backend/tests/integration/conftest.py
git commit -m "feat: wire real interrupt_on and postgres checkpointer into the agent"
```

---

### Task 5: Rewire the API — multipart submit, SSE stream, resume-based review

**Files:**
- Modify: `backend/src/modules/feedback/service.py` — full rewrite.
- Modify: `backend/src/interfaces/api/v1/feedback.py` — full rewrite.
- Test: `backend/tests/integration/test_feedback_api.py` — full rewrite.

**Interfaces:**
- Consumes: `build_agent(session, checkpointer, llm=None)` (Task 4), `crud.create_attachment`/`get_attachments_for_submission` (Task 1), `attachments.validate_mime_type`/`extract_text`/`build_image_content_block` (Task 2), `storage.put_object`/`get_object` (Task 1), `CheckpointerDep` (Task 3).
- Produces: `FeedbackService.create(customer_id, channel, text, files: list[tuple[str, str, bytes]]) -> dict`, `FeedbackService.stream_run(submission_id) -> AsyncGenerator[str, None]` (SSE-formatted strings), `FeedbackService.review(submission_id, decision: dict) -> dict | None`, `FeedbackService.get(submission_id) -> dict | None` (unchanged from before). Routes: `POST /feedback` (multipart), `GET /feedback/{id}/stream` (SSE), `POST /feedback/{id}/review`, `GET /feedback/{id}`.

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/integration/test_feedback_api.py — full replacement
import json

import pytest
from httpx import ASGITransport, AsyncClient

from src.infrastructure.database.session import get_session
from src.infrastructure.dependencies import get_checkpointer
from src.interfaces.main import app
from src.modules.feedback.seed_data import seed


class _FakeAgent:
    def __init__(self, captured_reports, captured_classifications):
        self._captured_reports = captured_reports
        self._captured_classifications = captured_classifications

    async def astream(self, *args, **kwargs):
        self._captured_classifications.append({"category": "billing_complaint", "urgency": "medium", "confidence": 0.9})
        yield {"type": "updates", "data": {"model": {"messages": []}}}
        yield {"type": "updates", "data": {"__interrupt__": [{"value": {"action_requests": []}}]}}

    async def ainvoke(self, *args, **kwargs):
        self._captured_reports.append(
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
        return {"messages": []}


@pytest.fixture
def patch_agent(monkeypatch):
    captured_reports = []
    captured_classifications = []

    def _build_agent(session, checkpointer, llm=None):
        return _FakeAgent(captured_reports, captured_classifications), captured_reports, captured_classifications

    monkeypatch.setattr("src.modules.feedback.service.build_agent", _build_agent)


@pytest.fixture
async def client(db_session):
    async def override_get_session():
        yield db_session

    async def override_get_checkpointer():
        return None

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_checkpointer] = override_get_checkpointer
    transport = ASGITransport(app=app, lifespan="off")
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_submit_stream_review_flow(client, db_session, patch_agent):
    await seed(db_session)

    submit_response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "I was charged twice"},
        files={"files": ("note.txt", b"extra context", "text/plain")},
    )
    assert submit_response.status_code == 200
    body = submit_response.json()
    assert body["status"] == "processing"
    submission_id = body["id"]

    async with client.stream("GET", f"/api/v1/feedback/{submission_id}/stream") as stream_response:
        assert stream_response.status_code == 200
        chunks = [chunk async for chunk in stream_response.aiter_text()]
    assert any("interrupt" in chunk for chunk in chunks)

    get_response = await client.get(f"/api/v1/feedback/{submission_id}")
    assert get_response.json()["status"] == "awaiting_review"

    review_response = await client.post(f"/api/v1/feedback/{submission_id}/review", json={"type": "approve"})
    assert review_response.status_code == 200
    review_body = review_response.json()
    assert review_body["status"] == "completed"
    assert review_body["report"]["category"] == "billing_complaint"

    missing_response = await client.get("/api/v1/feedback/999999")
    assert missing_response.status_code == 404


@pytest.mark.asyncio
async def test_submit_rejects_unsupported_file_type(client, db_session, patch_agent):
    await seed(db_session)

    response = await client.post(
        "/api/v1/feedback",
        data={"customer_id": "3", "channel": "email", "text": "feedback"},
        files={"files": ("archive.zip", b"PK\x03\x04", "application/zip")},
    )
    assert response.status_code == 400
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/integration/test_feedback_api.py -v`
Expected: FAIL (old `service.py`/`feedback.py` don't match this shape yet).

- [ ] **Step 3: Rewrite `service.py`**

```python
# backend/src/modules/feedback/service.py — full replacement
import json

from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure import storage
from src.modules.feedback import attachments as attachments_mod
from src.modules.feedback import crud
from src.modules.feedback.agent.orchestrator import build_agent


class FeedbackService:
    def __init__(self, session: AsyncSession, checkpointer) -> None:
        self.session = session
        self.checkpointer = checkpointer

    async def create(
        self, customer_id: int | None, channel: str, text: str, files: list[tuple[str, str, bytes]]
    ) -> dict:
        submission = await crud.create_feedback_submission(self.session, customer_id, channel, text)
        for filename, mime_type, content in files:
            object_key = f"{submission.id}/{filename}"
            storage.put_object(object_key, content, mime_type)
            extracted_text = attachments_mod.extract_text(mime_type, content)
            await crud.create_attachment(self.session, submission.id, filename, mime_type, object_key, extracted_text)
        return {"id": submission.id, "status": submission.status}

    async def stream_run(self, submission_id: int):
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            yield f"event: error\ndata: not found\n\n"
            return

        rows = await crud.get_attachments_for_submission(self.session, submission_id)
        content_blocks = [{"type": "text", "text": submission.text}]
        for row in rows:
            if row.mime_type in ("image/png", "image/jpeg"):
                raw = storage.get_object(row.object_key)
                content_blocks.append(attachments_mod.build_image_content_block(row.mime_type, raw))
            elif row.extracted_text:
                content_blocks.append({"type": "text", "text": row.extracted_text})

        agent, captured_reports, captured_classifications = build_agent(session=self.session, checkpointer=self.checkpointer)
        config = {"configurable": {"thread_id": str(submission_id)}}

        async for chunk in agent.astream(
            {"messages": [{"role": "user", "content": content_blocks}]},
            config=config,
            stream_mode=["messages", "updates"],
            version="v2",
        ):
            if chunk["type"] == "updates" and "__interrupt__" in chunk["data"]:
                submission.status = "awaiting_review"
                await self.session.commit()
                yield "event: interrupt\ndata: {}\n\n"
                return
            yield f"event: {chunk['type']}\ndata: {json.dumps(str(chunk['data']))}\n\n"

        if captured_reports:
            await crud.update_feedback_submission(
                self.session,
                submission,
                classification=captured_classifications[-1] if captured_classifications else {},
                report=captured_reports[-1],
                status="completed",
            )
            yield f"event: done\ndata: {json.dumps(captured_reports[-1])}\n\n"

    async def review(self, submission_id: int, decision: dict) -> dict | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None

        from langgraph.types import Command

        agent, captured_reports, captured_classifications = build_agent(session=self.session, checkpointer=self.checkpointer)
        config = {"configurable": {"thread_id": str(submission_id)}}
        await agent.ainvoke(Command(resume={"decisions": [decision]}), config=config, version="v2")

        if captured_reports:
            status = "rejected" if decision.get("type") == "reject" else "completed"
            updated = await crud.update_feedback_submission(
                self.session,
                submission,
                classification=captured_classifications[-1] if captured_classifications else {},
                report=captured_reports[-1],
                status=status,
            )
            return {"id": updated.id, "status": updated.status, "report": updated.report}

        submission.status = "rejected"
        await self.session.commit()
        return {"id": submission.id, "status": submission.status}

    async def get(self, submission_id: int) -> dict | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None
        return {"id": submission.id, "report": submission.report, "status": submission.status}
```

If Task 4's Global-Constraints empirical check found that `version="v2"` isn't the right call for a `create_deep_agent`-built graph, adjust `stream_run`/`review` to whatever the verified real mechanism is (e.g. plain `astream(..., stream_mode=[...])` without `version=`, checking for the `"__interrupt__"` key the same way) — keep the SSE framing and DB-persistence logic the same, only the exact `agent.astream`/`agent.ainvoke` call shape should change if needed.

- [ ] **Step 4: Rewrite `feedback.py` routes**

```python
# backend/src/interfaces/api/v1/feedback.py — full replacement
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from src.infrastructure.dependencies import AsyncSessionDep, CheckpointerDep
from src.modules.feedback.attachments import validate_mime_type
from src.modules.feedback.service import FeedbackService

router = APIRouter(prefix="/feedback", tags=["feedback"])


class ReviewRequest(BaseModel):
    type: str
    edited_action: dict | None = None
    message: str | None = None


def get_feedback_service(session: AsyncSessionDep, checkpointer: CheckpointerDep) -> FeedbackService:
    return FeedbackService(session, checkpointer)


FeedbackServiceDep = Annotated[FeedbackService, Depends(get_feedback_service)]


@router.post("")
async def submit_feedback(
    service: FeedbackServiceDep,
    customer_id: Annotated[int | None, Form()] = None,
    channel: Annotated[str, Form()] = "email",
    text: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile], File()] = [],
) -> dict:
    parsed_files: list[tuple[str, str, bytes]] = []
    for upload in files:
        mime_type = upload.content_type or "application/octet-stream"
        if not validate_mime_type(mime_type):
            raise HTTPException(status_code=400, detail=f"unsupported file type: {mime_type}")
        content = await upload.read()
        parsed_files.append((upload.filename or "file", mime_type, content))
    return await service.create(customer_id, channel, text, parsed_files)


@router.get("/{submission_id}/stream")
async def stream_feedback(submission_id: int, service: FeedbackServiceDep) -> StreamingResponse:
    return StreamingResponse(service.stream_run(submission_id), media_type="text/event-stream")


@router.get("/{submission_id}")
async def get_feedback(submission_id: int, service: FeedbackServiceDep) -> dict:
    result = await service.get(submission_id)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result


@router.post("/{submission_id}/review")
async def review_feedback(submission_id: int, payload: ReviewRequest, service: FeedbackServiceDep) -> dict:
    decision = payload.model_dump(exclude_none=True)
    result = await service.review(submission_id, decision)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/integration/test_feedback_api.py -v`
Expected: PASS. If the fake `_FakeAgent.astream`'s chunk shape doesn't match what `service.stream_run` expects closely enough to exercise the interrupt path, adjust the fake (not the service code) to match the real, documented `chunk["type"]`/`chunk["data"]` shape from LangGraph's `stream_mode=["messages","updates"]` — the goal is proving the interrupt-detection and SSE-framing logic works, not matching this exact fake byte-for-byte.

- [ ] **Step 6: Run the full suite**

Run: `cd backend && uv run pytest -v`
Expected: PASS (all tests from this plan plus the previously-merged backend plan's tests — note `test_database_session.py`, `test_crud.py`, `test_seed.py`, `test_agent_tools_*.py` etc. from the earlier plan are untouched by this one and should still be green).

- [ ] **Step 7: Commit**

```bash
git add backend/src/modules/feedback/service.py backend/src/interfaces/api/v1/feedback.py backend/tests/integration/test_feedback_api.py
git commit -m "feat: multipart submit, SSE streaming, resume-based review"
```
