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
    return getattr(message_chunk, "type", None) == "ai"


def _extract_token_text(message_chunk) -> str:
    content = getattr(message_chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block.get("text", "") for block in content if isinstance(block, dict))
    return ""


def _message_to_json_safe(message) -> dict:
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
    try:
        return json.dumps(data, default=_json_default)
    except TypeError:
        return json.dumps(str(data))


def _extract_pending_interrupt(data) -> dict | None:
    interrupts = data.get("__interrupt__") if isinstance(data, dict) else None
    if not interrupts:
        return None
    first_interrupt = interrupts[0]
    if hasattr(first_interrupt, "value"):
        value = first_interrupt.value
    elif isinstance(first_interrupt, dict):
        value = first_interrupt.get("value")
    else:
        return None
    action_requests = value.get("action_requests") if isinstance(value, dict) else None
    if not action_requests:
        return None
    first_request = action_requests[0]
    if not isinstance(first_request, dict):
        return None
    return {"tool": first_request.get("name"), "args": first_request.get("args", {})}


def _is_middleware_bookkeeping(data) -> bool:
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
        "pending_interrupt": submission.pending_interrupt,
    }


async def _execute_agent_run(
    submission_id: int,
    checkpointer,
    store,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        submission = await crud.get_feedback_submission(session, submission_id)
        if submission is None:
            _broadcast(submission_id, None)
            return
        try:
            if submission.status == "queued":
                submission.status = "processing"
                await session.commit()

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
                    mode, data = chunk["type"], chunk["data"]
                    if mode == "updates" and "__interrupt__" in data:
                        pending_interrupt = _extract_pending_interrupt(data)
                        submission.status = "awaiting_review"
                        submission.classification = (
                            captured_classifications[-1] if captured_classifications else None
                        )
                        submission.pending_interrupt = pending_interrupt
                        await session.commit()
                        _broadcast(submission_id, f"event: interrupt\ndata: {_to_json(pending_interrupt or {})}\n\n")
                        return
                    if mode == "messages":
                        message_chunk = data[0] if isinstance(data, (list, tuple)) and data else None
                        if not _is_ai_message_chunk(message_chunk):
                            continue
                        text = _extract_token_text(message_chunk)
                        if not text:
                            continue
                        _broadcast(submission_id, f"event: messages\ndata: {_to_json({'text': text})}\n\n")
                        continue
                    if mode == "updates" and _is_middleware_bookkeeping(data):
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
            _broadcast(submission_id, None)


async def _execute_review(
    submission_id: int,
    decision: dict,
    checkpointer,
    store,
    session_factory: async_sessionmaker[AsyncSession],
) -> dict:
    async with session_factory() as session:
        submission = await crud.get_feedback_submission(session, submission_id)
        if submission is None:
            _RUNNING_TASKS.pop(submission_id, None)
            return {"id": submission_id, "status": "failed", "report": None}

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

            report = captured_reports[-1] if captured_reports else existing_report
            classification = captured_classifications[-1] if captured_classifications else existing_classification
            submission.report = report
            submission.classification = classification

            if result.interrupts:
                pending_interrupt = _extract_pending_interrupt({"__interrupt__": result.interrupts})
                submission.status = "awaiting_review"
                submission.pending_interrupt = pending_interrupt
                await session.commit()
                return {"id": submission_id, "status": "awaiting_review", "report": report}

            submission.pending_interrupt = None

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
                if event is None:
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

        existing = _RUNNING_TASKS.get(submission_id)
        if existing is not None and not existing.done():
            raise SubmissionConflictError("awaiting_review")

        assert self.session_factory is not None, "FeedbackService needs a session_factory to run agents"
        task = asyncio.create_task(
            _execute_review(submission_id, decision, self.checkpointer, self.store, self.session_factory)
        )
        _RUNNING_TASKS[submission_id] = task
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
