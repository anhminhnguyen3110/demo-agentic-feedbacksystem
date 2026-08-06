from langfuse.decorators import langfuse_context, observe
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.feedback import crud
from src.modules.feedback.agent.orchestrator import build_agent


class FeedbackService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @observe()
    async def submit(self, customer_id: int | None, channel: str, text: str) -> dict:
        submission = await crud.create_feedback_submission(self.session, customer_id, channel, text)
        langfuse_context.update_current_trace(name=f"feedback-{submission.id}", session_id=str(submission.id))
        agent, captured_reports, captured_classifications = build_agent(session=self.session)
        await agent.ainvoke({"messages": text})

        if not captured_reports:
            raise ValueError("agent did not produce a report")
        report_dict = captured_reports[-1]
        classification = (
            captured_classifications[-1]
            if captured_classifications
            else {"category": report_dict["category"], "urgency": report_dict["urgency"]}
        )

        await crud.update_feedback_submission(
            self.session,
            submission,
            classification=classification,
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
