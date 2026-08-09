import asyncio
import json
import logging
import uuid

from langfuse.decorators import langfuse_context, observe
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.infrastructure import storage
from src.infrastructure.retry import with_retries
from src.modules.feedback import attachments as attachments_mod
from src.modules.feedback import crud
from src.modules.feedback.agent.orchestrator import build_agent
from src.modules.feedback.models import FeedbackSubmission

logger = logging.getLogger(__name__)

# The agent run must outlive the SSE connection that started it: closing a browser tab,
# navigating away, or a proxy idle-timeout all cancel the HTTP request's async generator,
# and a run cancelled mid-tool-call leaves a dangling tool_call in the checkpoint that
# deepagents' PatchToolCallsMiddleware then "cancels" and retries forever on every
# reconnect - confirmed live, not theoretical (a browser navigating away mid-run got a
# submission stuck retrying the same tool call indefinitely). So the run is a detached
# asyncio.Task keyed by submission_id, and stream_run() is just one of possibly several
# live SSE readers subscribed to its output via a fan-out queue; closing a connection
# only drops that one subscriber. No replay-on-reconnect - a client that reconnects
# mid-run sees events from that point on, same as it always could.
_RUNNING_TASKS: dict[int, asyncio.Task] = {}
_SUBSCRIBERS: dict[int, list[asyncio.Queue]] = {}


def _subscribe(submission_id: int) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue()
    _SUBSCRIBERS.setdefault(submission_id, []).append(queue)
    return queue


def _unsubscribe(submission_id: int, queue: asyncio.Queue) -> None:
    subscribers = _SUBSCRIBERS.get(submission_id)
    if subscribers and queue in subscribers:
        subscribers.remove(queue)
        if not subscribers:
            del _SUBSCRIBERS[submission_id]


def _broadcast(submission_id: int, event: str | None) -> None:
    for queue in _SUBSCRIBERS.get(submission_id, []):
        queue.put_nowait(event)


class SubmissionConflictError(Exception):
    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(f"submission is not awaiting review (status={status})")


def _is_ai_message_chunk(message_chunk) -> bool:
    """stream_mode="messages" streams every message added to state (AIMessageChunk
    token deltas, but also completed HumanMessage/ToolMessage additions as one full
    chunk each) - only the model's own turn belongs in the "reasoning" trace line."""
    return getattr(message_chunk, "type", None) == "ai"


def _extract_token_text(message_chunk) -> str:
    """Pull the readable text out of a LangChain message(-like) object. `content` is
    either a plain string or a list of content blocks (text/tool_use/...) - only the
    text parts are readable to a human watching the trace."""
    content = getattr(message_chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block.get("text", "") for block in content if isinstance(block, dict))
    return ""


def _message_to_json_safe(message) -> dict:
    """Turn a LangChain message object (AIMessage, ToolMessage, ...) into a small,
    JSON-safe, human-readable dict instead of dumping its Python repr (id,
    response_metadata, raw tool_call ids, ...) into the client-visible trace."""
    result: dict = {"role": type(message).__name__, "content": _extract_token_text(message)}
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        result["tool_calls"] = [{"name": tc.get("name"), "args": tc.get("args")} for tc in tool_calls if isinstance(tc, dict)]
    return result


def _json_default(obj):
    if hasattr(obj, "content") or hasattr(obj, "tool_calls"):
        return _message_to_json_safe(obj)
    return str(obj)


def _to_json(data) -> str:
    """Broadcasting an update straight from LangGraph can carry LangChain message
    objects (AIMessage, ToolMessage) nested inside plain dicts/lists - not natively
    JSON-serializable. `default=_json_default` reformats just those objects instead of
    falling back to Python's repr for the whole payload."""
    try:
        return json.dumps(data, default=_json_default)
    except TypeError:
        return json.dumps(str(data))


def _is_middleware_bookkeeping(data) -> bool:
    """True for updates-mode events whose only key is a `*Middleware.*` hook (skills/
    memory loading, patch-tool-calls housekeeping, the HITL after_model check on a
    turn with no gated tool call, ...). These are internal plumbing the CS officer
    doesn't need to see - the real graph nodes are named "model" and "tools"."""
    if not isinstance(data, dict) or len(data) != 1:
        return False
    key = next(iter(data))
    return "middleware" in key.lower()


def _submission_to_dict(submission: FeedbackSubmission) -> dict:
    classification = submission.classification or {}
    return {
        "id": submission.id,
        "created_at": submission.created_at,
        "channel": submission.channel,
        "text": submission.text,
        "customer_id": submission.customer_id,
        "customer_email": submission.customer.email if submission.customer else None,
        "status": submission.status,
        "category": classification.get("category"),
        "urgency": classification.get("urgency"),
        "confidence": classification.get("confidence"),
        "report": submission.report,
        "auto_mode": submission.auto_mode,
    }


async def _execute_agent_run(
    submission_id: int,
    checkpointer,
    store,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Runs to a terminal state (awaiting_review / completed / failed) regardless of
    whether any SSE client is still listening. Owns its own DB session, independent of
    whatever request happened to start it - see the module docstring above."""
    async with session_factory() as session:
        submission = await crud.get_feedback_submission(session, submission_id)
        if submission is None:  # deleted out from under us; nothing to do
            _broadcast(submission_id, None)
            return
        try:
            if submission.status == "queued":
                submission.status = "processing"
                await session.commit()

            # Every attachment (image or PDF/text) is reduced to text at upload time
            # (see FeedbackService.create) - the main agent model has no vision
            # support, so it never sees a raw image content block.
            rows = await crud.get_attachments_for_submission(session, submission_id)
            content_blocks = [{"type": "text", "text": submission.text}]
            for row in rows:
                if row.extracted_text:
                    content_blocks.append({"type": "text", "text": row.extracted_text})

            agent, captured_reports, captured_classifications = build_agent(
                session=session,
                checkpointer=checkpointer,
                customer_id=submission.customer_id,
                submission_id=submission_id,
                auto_mode=submission.auto_mode,
                store=store,
            )
            config = {"configurable": {"thread_id": str(submission_id)}}

            try:
                async for chunk in agent.astream(
                    {"messages": [{"role": "user", "content": content_blocks}]},
                    config=config,
                    stream_mode=["messages", "updates"],
                    version="v2",
                ):
                    # version="v2" with a list stream_mode yields dicts
                    # ({"type", "ns", "data"[, "interrupts"]}), not (mode, data) tuples -
                    # confirmed against a live run; the installed langgraph source's
                    # tuple-yielding branch is only taken pre-v2.
                    mode, data = chunk["type"], chunk["data"]
                    if mode == "updates" and "__interrupt__" in data:
                        submission.status = "awaiting_review"
                        submission.classification = (
                            captured_classifications[-1] if captured_classifications else None
                        )
                        await session.commit()
                        _broadcast(submission_id, "event: interrupt\ndata: {}\n\n")
                        return
                    if mode == "messages":
                        message_chunk = data[0] if isinstance(data, (list, tuple)) and data else None
                        # stream_mode="messages" streams every message added to state, not
                        # just the model's own token deltas - a completed ToolMessage comes
                        # through here too, as one full chunk. That's the "response" the
                        # "tools" node update already reports below; forwarding it here as
                        # well double-shows it, unlabeled, mixed into the model's reasoning.
                        if not _is_ai_message_chunk(message_chunk):
                            continue
                        text = _extract_token_text(message_chunk)
                        if not text:
                            continue
                        _broadcast(submission_id, f"event: messages\ndata: {_to_json({'text': text})}\n\n")
                        continue
                    if mode == "updates" and _is_middleware_bookkeeping(data):
                        # Middleware setup/teardown hooks (skills/memory loading, the
                        # HITL after-model check on turns with no gated tool call, ...)
                        # are internal plumbing, not agent work - the trace should only
                        # show reasoning (the "messages" tokens above), tool calls, and
                        # tool responses (the "model"/"tools" node updates below).
                        continue
                    _broadcast(submission_id, f"event: {mode}\ndata: {_to_json(data)}\n\n")
            except Exception:
                logger.exception("agent run failed for submission %s", submission_id)
                submission.status = "failed"
                await session.commit()
                _broadcast(
                    submission_id, f"event: error\ndata: {_to_json({'error': 'agent run failed, see server logs'})}\n\n"
                )
                return

            # A retry-exhausted tool call inside the agent run (record_action, the
            # retrieval tools) rolls back this session on failure, which expires every
            # attribute on `submission`. Every branch below only WRITES to it (safe on an
            # expired instance) or reads through update_feedback_submission's explicit
            # refresh - never re-reads `submission.*` directly. Keep it that way, or a
            # stray read here raises MissingGreenlet on a real async engine.
            if captured_reports:
                await crud.update_feedback_submission(
                    session,
                    submission,
                    classification=captured_classifications[-1] if captured_classifications else None,
                    report=captured_reports[-1],
                    status="completed",
                )
                _broadcast(submission_id, f"event: done\ndata: {json.dumps(captured_reports[-1])}\n\n")
            else:
                logger.warning("agent finished without producing a report for submission %s", submission_id)
                submission.status = "failed"
                await session.commit()
                _broadcast(
                    submission_id,
                    f"event: error\ndata: {_to_json({'error': 'agent finished without producing a report'})}\n\n",
                )
        finally:
            _RUNNING_TASKS.pop(submission_id, None)
            _broadcast(submission_id, None)  # sentinel: tells every subscriber to stop waiting


async def _execute_review(
    submission_id: int,
    decision: dict,
    checkpointer,
    store,
    session_factory: async_sessionmaker[AsyncSession],
) -> dict:
    """Same reasoning as _execute_agent_run: resuming through record_action's own
    interrupt can take minutes, so this must not be cancelled by whatever HTTP request
    happened to trigger it. Owns its own session and clears its own _RUNNING_TASKS
    entry - see FeedbackService.review()'s comment for why the caller must not."""
    async with session_factory() as session:
        submission = await crud.get_feedback_submission(session, submission_id)
        if submission is None:
            _RUNNING_TASKS.pop(submission_id, None)
            return {"id": submission_id, "status": "failed", "report": None}

        # Captured before the agent runs: a retry-exhausted tool call inside the agent
        # run may call session.rollback(), which expires every attribute on `submission`
        # (independent of expire_on_commit) - reading it back afterward without an
        # explicit refresh would raise MissingGreenlet on a real async engine. Reading
        # via the submission_id parameter and these snapshots instead of `submission.*`
        # after the agent call sidesteps that entirely.
        existing_report = submission.report
        existing_classification = submission.classification

        try:
            from langgraph.types import Command

            agent, captured_reports, captured_classifications = build_agent(
                session=session,
                checkpointer=checkpointer,
                customer_id=submission.customer_id,
                known_classification=submission.classification,
                submission_id=submission_id,
                auto_mode=submission.auto_mode,
                store=store,
            )
            config = {"configurable": {"thread_id": str(submission_id)}}
            try:
                result = await agent.ainvoke(Command(resume={"decisions": [decision]}), config=config, version="v2")
            except Exception:
                logger.exception("review resume failed for submission %s", submission_id)
                submission.status = "failed"
                await session.commit()
                return {"id": submission_id, "status": "failed", "report": existing_report}

            # generate_report and record_action are BOTH gated: approving the report
            # resumes the graph, which then calls record_action - which pauses again for
            # its own approval. Each review() call builds a fresh agent, i.e. a fresh,
            # empty captured_reports/captured_classifications closure (same reason
            # known_classification exists above) - so the report captured on THIS resume
            # must be persisted the instant it exists, not only once the chain reaches an
            # end node, or the next resume's fresh closure has no way to see it.
            # Confirmed live: the second approval executed record_action correctly (a
            # real row landed in agent_actions) but the endpoint still reported "failed",
            # because captured_reports was empty on that resume and the report from the
            # first resume had never been saved.
            report = captured_reports[-1] if captured_reports else existing_report
            classification = captured_classifications[-1] if captured_classifications else existing_classification
            submission.report = report
            submission.classification = classification

            # `ainvoke(..., version="v2")` returns a GraphOutput; `.interrupts` is
            # non-empty exactly when the graph paused again rather than reaching an end
            # node. Without this check, a second interrupt was silently treated as "completed".
            if result.interrupts:
                submission.status = "awaiting_review"
                await session.commit()
                return {"id": submission_id, "status": "awaiting_review", "report": report}

            if report is not None:
                status = "rejected" if decision.get("type") == "reject" else "completed"
                submission.status = status
                await session.commit()
                return {"id": submission_id, "status": status, "report": report}

            if decision.get("type") == "reject":
                status = "rejected"
            else:
                logger.warning(
                    "review resumed with no report and no pending interrupt for submission %s", submission_id
                )
                status = "failed"
            submission.status = status
            await session.commit()
            return {"id": submission_id, "status": status, "report": existing_report}
        finally:
            _RUNNING_TASKS.pop(submission_id, None)


class FeedbackService:
    def __init__(
        self,
        session: AsyncSession,
        checkpointer,
        store=None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.session = session
        self.checkpointer = checkpointer
        self.store = store
        self.session_factory = session_factory

    async def create(
        self,
        customer_id: int | None,
        channel: str,
        text: str,
        files: list[tuple[str, str, bytes]],
        auto_mode: bool = False,
    ) -> dict:
        submission = await crud.create_feedback_submission(
            self.session, customer_id, channel, text, auto_mode=auto_mode
        )
        for filename, mime_type, content in files:
            object_key = f"{submission.id}/{uuid.uuid4()}"
            await asyncio.to_thread(storage.put_object, object_key, content, mime_type)
            if mime_type in ("image/png", "image/jpeg"):
                # A vision-capable call, not the pure-function PDF/text extraction
                # below - runs through with_retries so a transient failure degrades
                # to "no description" instead of failing the whole upload.
                described = await with_retries(attachments_mod.describe_image, mime_type, content)
                extracted_text = None if isinstance(described, dict) else described
            else:
                extracted_text = await asyncio.to_thread(attachments_mod.extract_text, mime_type, content)
            await crud.create_attachment(self.session, submission.id, filename, mime_type, object_key, extracted_text)
        return {"id": submission.id, "status": submission.status}

    @observe()
    async def stream_run(self, submission_id: int):
        langfuse_context.update_current_trace(
            name=f"feedback-{submission_id}-stream", session_id=str(submission_id)
        )
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            yield "event: error\ndata: not found\n\n"
            return

        if submission.status not in ("queued", "processing"):
            yield f"event: status\ndata: {json.dumps({'status': submission.status})}\n\n"
            return

        # Spawn the run as a detached task on first subscriber; a reconnect (browser
        # retry, duplicate tab, manual reload) while one is already in flight just
        # attaches another subscriber instead of starting a second agent.astream()
        # against the same checkpoint thread. See _execute_agent_run's docstring for why
        # this can't just be inline work in this generator. A real multi-worker
        # deployment would need this tracked in the DB/a shared queue, not an in-process
        # dict - only one worker process would ever see a given submission's task.
        existing = _RUNNING_TASKS.get(submission_id)
        if existing is None or existing.done():
            assert self.session_factory is not None, "FeedbackService needs a session_factory to run agents"
            _RUNNING_TASKS[submission_id] = asyncio.create_task(
                _execute_agent_run(submission_id, self.checkpointer, self.store, self.session_factory)
            )

        queue = _subscribe(submission_id)
        try:
            while True:
                event = await queue.get()
                if event is None:  # sentinel: the run reached a terminal state
                    return
                yield event
        finally:
            _unsubscribe(submission_id, queue)

    @observe()
    async def review(self, submission_id: int, decision: dict) -> dict | None:
        langfuse_context.update_current_trace(
            name=f"feedback-{submission_id}-review", session_id=str(submission_id)
        )
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None

        if submission.status != "awaiting_review":
            raise SubmissionConflictError(submission.status)

        # Same class of bug as stream_run (see its docstring): resuming through
        # record_action can take minutes, and awaiting agent.ainvoke() directly inside
        # this request handler meant a client timeout/disconnect cancelled the resume
        # mid-flight - confirmed live (this exact review() call, hit by this repo's own
        # demo-seeding script's 60s client timeout, left the submission "failed" despite
        # the resume having made further checkpointed progress). Detach it into its own
        # task with its own session so a cancelled awaiter doesn't cancel the resume.
        existing = _RUNNING_TASKS.get(submission_id)
        if existing is not None and not existing.done():
            raise SubmissionConflictError("awaiting_review")

        assert self.session_factory is not None, "FeedbackService needs a session_factory to run agents"
        task = asyncio.create_task(
            _execute_review(submission_id, decision, self.checkpointer, self.store, self.session_factory)
        )
        _RUNNING_TASKS[submission_id] = task
        # No try/finally here to clear _RUNNING_TASKS: if this awaiting call is itself
        # cancelled (the exact failure mode being fixed), a finally here would run and
        # clear the entry while `task` is still executing, reopening the race a second
        # concurrent review() call is meant to be blocked by. _execute_review clears its
        # own entry when it actually finishes.
        #
        # asyncio.shield(), not a bare `await task`: Task.cancel() propagates into
        # whatever the task is *directly* awaiting (it calls `_fut_waiter.cancel()`), so
        # a plain `await task` here would still let a cancelled caller cancel the resume
        # right through this await - confirmed by a test that timed out this call and
        # found the detached task cancelled anyway. shield() is the stdlib primitive for
        # exactly this: a cancelled caller gets CancelledError here, the shielded task
        # keeps running.
        return await asyncio.shield(task)

    async def get(self, submission_id: int) -> dict | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None
        return _submission_to_dict(submission)

    async def list_actions(self, submission_id: int) -> list[dict] | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None
        rows = await crud.get_agent_actions(self.session, submission_id)
        return [
            {
                "id": row.id,
                "action_type": row.action_type,
                "detail": row.detail,
                "policy_reference": row.policy_reference,
                "created_at": row.created_at,
            }
            for row in rows
        ]

    async def list_submissions(self) -> list[dict]:
        submissions = await crud.list_feedback_submissions(self.session)
        return [_submission_to_dict(s) for s in submissions]

    async def run_batch(self, submission_ids: list[int]) -> dict:
        statuses: list[str] = []
        for submission_id in submission_ids:
            async for _chunk in self.stream_run(submission_id):
                pass
            submission = await crud.get_feedback_submission(self.session, submission_id)
            statuses.append(submission.status if submission else "not_found")

        rollup: dict[str, int] = {}
        for status in statuses:
            rollup[status] = rollup.get(status, 0) + 1
        results = [{"id": sid, "status": status} for sid, status in zip(submission_ids, statuses, strict=True)]
        return {"results": results, "rollup": rollup}

    async def list_attachments(self, submission_id: int) -> list[dict] | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None
        rows = await crud.get_attachments_for_submission(self.session, submission_id)
        return [
            {"id": row.id, "filename": row.filename, "mime_type": row.mime_type, "extracted_text": row.extracted_text}
            for row in rows
        ]

    async def get_attachment_content(self, submission_id: int, attachment_id: int) -> tuple[bytes, str] | None:
        row = await crud.get_attachment(self.session, submission_id, attachment_id)
        if row is None:
            return None
        content = await asyncio.to_thread(storage.get_object, row.object_key)
        return content, row.mime_type
