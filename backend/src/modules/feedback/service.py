import json
import uuid

from langfuse.decorators import langfuse_context, observe
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure import storage
from src.modules.feedback import attachments as attachments_mod
from src.modules.feedback import crud
from src.modules.feedback.agent.orchestrator import build_agent


def _to_json(data) -> str:
    try:
        return json.dumps(data)
    except TypeError:
        return json.dumps(str(data))


class FeedbackService:
    def __init__(self, session: AsyncSession, checkpointer) -> None:
        self.session = session
        self.checkpointer = checkpointer

    async def create(
        self, customer_id: int | None, channel: str, text: str, files: list[tuple[str, str, bytes]]
    ) -> dict:
        submission = await crud.create_feedback_submission(self.session, customer_id, channel, text)
        for filename, mime_type, content in files:
            object_key = f"{submission.id}/{uuid.uuid4()}"
            storage.put_object(object_key, content, mime_type)
            extracted_text = attachments_mod.extract_text(mime_type, content)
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

        if submission.status != "processing":
            yield f"event: status\ndata: {json.dumps({'status': submission.status})}\n\n"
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

        try:
            async for mode, data in agent.astream(
                {"messages": [{"role": "user", "content": content_blocks}]},
                config=config,
                stream_mode=["messages", "updates"],
                version="v2",
            ):
                if mode == "updates" and "__interrupt__" in data:
                    submission.status = "awaiting_review"
                    await self.session.commit()
                    yield "event: interrupt\ndata: {}\n\n"
                    return
                yield f"event: {mode}\ndata: {_to_json(data)}\n\n"
        except Exception as exc:  # noqa: BLE001 - any agent/LLM failure must mark the submission failed
            submission.status = "failed"
            await self.session.commit()
            yield f"event: error\ndata: {_to_json({'error': str(exc)})}\n\n"
            return

        if captured_reports:
            await crud.update_feedback_submission(
                self.session,
                submission,
                classification=captured_classifications[-1] if captured_classifications else {},
                report=captured_reports[-1],
                status="completed",
            )
            yield f"event: done\ndata: {json.dumps(captured_reports[-1])}\n\n"

    @observe()
    async def review(self, submission_id: int, decision: dict) -> dict | None:
        langfuse_context.update_current_trace(
            name=f"feedback-{submission_id}-review", session_id=str(submission_id)
        )
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None

        if submission.status != "awaiting_review":
            return {"id": submission.id, "status": submission.status, "report": submission.report}

        from langgraph.types import Command

        agent, captured_reports, captured_classifications = build_agent(session=self.session, checkpointer=self.checkpointer)
        config = {"configurable": {"thread_id": str(submission_id)}}
        try:
            await agent.ainvoke(Command(resume={"decisions": [decision]}), config=config, version="v2")
        except Exception as exc:  # noqa: BLE001 - any agent/LLM failure must mark the submission failed
            submission.status = "failed"
            await self.session.commit()
            return {"id": submission.id, "status": submission.status, "error": str(exc)}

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
        rows = await crud.get_attachments_for_submission(self.session, submission_id)
        row = next((r for r in rows if r.id == attachment_id), None)
        if row is None:
            return None
        return storage.get_object(row.object_key), row.mime_type
