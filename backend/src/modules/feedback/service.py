import asyncio
import json
import logging
import uuid

from langfuse.decorators import langfuse_context, observe
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure import storage
from src.modules.feedback import attachments as attachments_mod
from src.modules.feedback import crud
from src.modules.feedback.agent.orchestrator import build_agent
from src.modules.feedback.models import FeedbackSubmission

logger = logging.getLogger(__name__)

_IN_FLIGHT_RUNS: set[int] = set()


class SubmissionConflictError(Exception):
    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(f"submission is not awaiting review (status={status})")


def _to_json(data) -> str:
    try:
        return json.dumps(data)
    except TypeError:
        return json.dumps(str(data))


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


class FeedbackService:
    def __init__(self, session: AsyncSession, checkpointer, store=None) -> None:
        self.session = session
        self.checkpointer = checkpointer
        self.store = store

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

        # A reconnect while status is still "processing" (browser retry, duplicate tab,
        # manual reload) would otherwise start a second concurrent agent.astream() against
        # the same checkpoint thread. Guard in-process against that; a real multi-worker
        # deployment would need a DB-level lock instead of this in-memory set.
        if submission_id in _IN_FLIGHT_RUNS:
            yield f"event: status\ndata: {json.dumps({'status': submission.status})}\n\n"
            return
        _IN_FLIGHT_RUNS.add(submission_id)

        try:
            if submission.status == "queued":
                submission.status = "processing"
                await self.session.commit()

            rows = await crud.get_attachments_for_submission(self.session, submission_id)
            content_blocks = [{"type": "text", "text": submission.text}]
            for row in rows:
                if row.mime_type in ("image/png", "image/jpeg"):
                    raw = await asyncio.to_thread(storage.get_object, row.object_key)
                    content_blocks.append(attachments_mod.build_image_content_block(row.mime_type, raw))
                elif row.extracted_text:
                    content_blocks.append({"type": "text", "text": row.extracted_text})

            agent, captured_reports, captured_classifications = build_agent(
                session=self.session,
                checkpointer=self.checkpointer,
                customer_id=submission.customer_id,
                submission_id=submission_id,
                auto_mode=submission.auto_mode,
                store=self.store,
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
                        await self.session.commit()
                        yield "event: interrupt\ndata: {}\n\n"
                        return
                    yield f"event: {mode}\ndata: {_to_json(data)}\n\n"
            except Exception:
                logger.exception("agent run failed for submission %s", submission_id)
                submission.status = "failed"
                await self.session.commit()
                yield f"event: error\ndata: {_to_json({'error': 'agent run failed, see server logs'})}\n\n"
                return

            if captured_reports:
                await crud.update_feedback_submission(
                    self.session,
                    submission,
                    classification=captured_classifications[-1] if captured_classifications else None,
                    report=captured_reports[-1],
                    status="completed",
                )
                yield f"event: done\ndata: {json.dumps(captured_reports[-1])}\n\n"
            else:
                logger.warning("agent finished without producing a report for submission %s", submission_id)
                submission.status = "failed"
                await self.session.commit()
                yield f"event: error\ndata: {_to_json({'error': 'agent finished without producing a report'})}\n\n"
        finally:
            _IN_FLIGHT_RUNS.discard(submission_id)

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

        # Captured before the agent runs: a retry-exhausted tool call inside the agent
        # run may call session.rollback(), which expires every attribute on `submission`
        # (independent of expire_on_commit) - reading it back afterward without an
        # explicit refresh would raise MissingGreenlet on a real async engine. Reading
        # via the submission_id parameter and this snapshot instead of `submission.*`
        # after the agent call sidesteps that entirely.
        existing_report = submission.report

        from langgraph.types import Command

        agent, captured_reports, captured_classifications = build_agent(
            session=self.session,
            checkpointer=self.checkpointer,
            customer_id=submission.customer_id,
            known_classification=submission.classification,
            submission_id=submission_id,
            auto_mode=submission.auto_mode,
            store=self.store,
        )
        config = {"configurable": {"thread_id": str(submission_id)}}
        try:
            await agent.ainvoke(Command(resume={"decisions": [decision]}), config=config, version="v2")
        except Exception:
            logger.exception("review resume failed for submission %s", submission_id)
            submission.status = "failed"
            await self.session.commit()
            return {"id": submission_id, "status": "failed", "report": existing_report}

        if captured_reports:
            status = "rejected" if decision.get("type") == "reject" else "completed"
            updated = await crud.update_feedback_submission(
                self.session,
                submission,
                classification=captured_classifications[-1] if captured_classifications else None,
                report=captured_reports[-1],
                status=status,
            )
            return {"id": updated.id, "status": updated.status, "report": updated.report}

        if decision.get("type") == "reject":
            status = "rejected"
        else:
            logger.warning("review produced no report for a non-reject decision on submission %s", submission_id)
            status = "failed"
        submission.status = status
        await self.session.commit()
        return {"id": submission_id, "status": status, "report": existing_report}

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
